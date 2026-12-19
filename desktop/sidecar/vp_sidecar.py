"""Offline Voiceprint desktop bridge. One JSON request result per invocation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

OFFLINE = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "SETEC_LOCAL_FILES_ONLY": "1"}
DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "plugins" / "setec-voiceprint"
TOOLS = {
    "voice_distance": None,
    "punctuation_cadence_audit": None,
    "voice_fingerprint": "luar_mud",
    "surprisal_audit": "tinyllama_1_1b",
    "lapd_audit": "lapd_qwen25_0_5b",
}
PACKS = json.loads(Path(__file__).resolve().with_name("pack_manifest.json").read_text(encoding="utf-8"))


def hub_cache(directory=None):
    if directory is not None:
        return Path(directory).expanduser().resolve()
    # Match huggingface_hub's expansion order without importing model dependencies.
    cache = os.environ.get("XDG_CACHE_HOME", "~/.cache")
    home = os.environ.get("HF_HOME", os.path.join(cache, "huggingface"))
    home = os.path.expandvars(os.path.expanduser(home))
    legacy = os.environ.get("HUGGINGFACE_HUB_CACHE", os.path.join(home, "hub"))
    hub = os.environ.get("HF_HUB_CACHE", legacy)
    return Path(os.path.expandvars(os.path.expanduser(hub))).resolve()


def pack_files(root, key):
    for model in PACKS[key]["models"].values():
        repo, revision = model["repo"], model["revision"]
        snapshot = root / ("models--" + repo.replace("/", "--")) / "snapshots" / revision
        for pin in model["files"]:
            path = snapshot / pin["filename"]
            yield {"repo": repo, "revision": revision, "filename": pin["filename"],
                   "sha256": pin["sha256"], "expected_bytes": pin["bytes"],
                   "custom_code": pin.get("custom_code", False), "path": str(path),
                   "present": path.is_file() and path.stat().st_size > 0}


def pack_status(directory=None):
    root = hub_cache(directory)
    packs = {}
    for key, pack in PACKS.items():
        files = list(pack_files(root, key))
        packs[key] = {"license": pack["license"], "approx_size": pack["approx_size"],
                      "files": files, "available": all(f["present"] for f in files)}
    return {"pack_dir": str(root), "packs": packs}


def verify_pack(path, expected):
    if not re.fullmatch(r"[0-9a-fA-F]{64}", expected):
        raise ValueError("Expected a 64-digit SHA-256 hex digest.")
    if not path.is_file():
        raise ValueError("Choose a regular file.")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    return {"ok": digest.hexdigest() == expected.lower(), "actual_sha256": digest.hexdigest(),
            "expected_sha256": expected.lower(), "bytes": size}


def verify_file(file):
    try:
        result = verify_pack(Path(file["path"]), file["sha256"])
    except (OSError, ValueError) as exc:
        return {**file, "ok": False, "error": str(exc) if file["present"] else "Missing file"}
    result["ok"] = result["ok"] and result["bytes"] == file["expected_bytes"]
    if not result["ok"]:
        result["error"] = "SHA-256 or byte count mismatch"
    return {**file, **result}


def verify_manifest(directory=None, pack=None):
    root = hub_cache(directory)
    packs = {}
    for key in ([pack] if pack else PACKS):
        files = [verify_file(file) for file in pack_files(root, key)]
        packs[key] = {"files": files, "ok": all(file["ok"] for file in files)}
    return {"pack_dir": str(root), "packs": packs, "ok": all(p["ok"] for p in packs.values())}


def check_luar_code(cache):
    failures = []
    for file in pack_files(cache, "luar_mud"):
        if file["custom_code"]:
            result = verify_file(file)
            if not result["ok"]:
                failures.append(f"{file['filename']}: {result['error']}")
    if failures:
        raise ValueError("LuAR custom code verification failed. Restore the pinned local pack "
                         f"in {cache}. " + ", ".join(failures))


def launch(root, script, *argv, stdin=None, surprisal_device=None, modules_cache=None, cache=None):
    env = {**os.environ, **OFFLINE, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    if modules_cache:
        env["HF_MODULES_CACHE"] = modules_cache
        env["HF_HUB_CACHE"] = env["TRANSFORMERS_CACHE"] = str(cache)
    if surprisal_device:
        env["SETEC_SURPRISAL_DEVICE"] = surprisal_device
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / script), *argv],
        env=env, cwd=modules_cache,
        input=stdin, text=True, encoding="utf-8", capture_output=True,
    )
    # setec_run also writes envelopes on nonzero exits. Never discard a refusal.
    if result.returncode and script != "setec_run.py":
        raise RuntimeError(f"{script} exited with status {result.returncode}.")
    if script == "explain.py":
        return result.stdout
    data = json.loads(result.stdout)
    if script == "setec_run.py" and (not isinstance(data, dict)
            or not isinstance(data.get("available"), bool)
            or (result.returncode and data["available"])):
        raise RuntimeError("Invalid dispatcher response.")
    return data


def recommend(root, situation):
    rows = launch(root, "capabilities.py", "recommend", f"--situation={situation}",
                  "--available", "--format", "json")
    packs = pack_status()["packs"]
    choices = []
    for row in rows:
        tool, entry = row["id"], row["entry"]
        if tool not in TOOLS or not entry.get("json_delivery"):
            continue
        tier = entry["compute"]["tier"]
        if tier == "api_llm":
            continue
        if TOOLS[tool] and not packs[TOOLS[tool]]["available"]:
            continue
        choices.append({"id": tool, "tier": tier, "purpose": entry["purpose"],
                        "matched_keywords": row["matched_keywords"]})
    return {"recommendations": choices}


def check_luar_baseline(draft, folder):
    # LuAR includes every text in the folder in its centroid, even draft copies.
    def normalized(path):
        return path.read_text(encoding="utf-8", errors="ignore").split()

    words = normalized(draft)
    for pattern in ("*.txt", "*.md"):
        for path in folder.glob(pattern):
            if path.is_file() and normalized(path) == words:
                raise ValueError(f"Remove the draft copy {path.name} from the baseline.")


def run_tool(root, tool, draft, baseline_dir=None, *, pair="qwen25_0_5b", max_tokens=1024,
             device=None, no_spacy=False):
    if tool not in TOOLS:
        raise ValueError(f"Unsupported desktop tool: {tool}")
    if tool in ("voice_distance", "voice_fingerprint") and not baseline_dir:
        raise ValueError(f"{tool} requires --baseline-dir.")
    if not draft.is_file():
        raise ValueError("Choose an existing draft file.")
    args = [tool, str(draft.resolve())]
    notes = []
    if baseline_dir and tool in ("voice_distance", "voice_fingerprint", "punctuation_cadence_audit"):
        if not baseline_dir.is_dir():
            raise ValueError("Choose an existing baseline directory.")
        if draft.resolve().is_relative_to(baseline_dir.resolve()):
            raise ValueError("Keep the draft outside the baseline directory.")
        args.extend(["--baseline-dir", str(baseline_dir.resolve())])
    if tool == "voice_distance" and no_spacy:
        args.append("--no-spacy")
    if tool == "voice_fingerprint":
        check_luar_baseline(draft, baseline_dir)
        model = PACKS["luar_mud"]["models"]["encoder"]
        args.extend(["--model", model["repo"], "--revision", model["revision"], "--local-files-only"])
        if sys.platform == "darwin" and platform.machine() == "arm64":
            device = "cpu"
            notes.append("LuAR uses --device cpu on Apple silicon because MPS fails during scoring.")
    if tool == "surprisal_audit":
        model = PACKS["tinyllama_1_1b"]["models"]["scorer"]
        args.extend(["--model", model["repo"], "--revision", model["revision"]])
    if tool == "lapd_audit":
        if max_tokens < 2:
            raise ValueError("--max-tokens must be at least 2.")
        args.extend(["--local-files-only", f"--pair={pair}", "--max-tokens", str(max_tokens)])
        if pair == "qwen25_0_5b":
            models = PACKS["lapd_qwen25_0_5b"]["models"]
            args.extend(["--base-revision", models["base"]["revision"],
                         "--aligned-revision", models["aligned"]["revision"]])
    if device and tool in ("voice_fingerprint", "lapd_audit"):
        args.append(f"--device={device}")

    if tool == "voice_fingerprint" and os.environ.get("setec_hermetic_backend") != "stub":
        cache = hub_cache()
        if os.path.expandvars(str(cache)) != str(cache):
            raise ValueError("Set HF_HUB_CACHE to an absolute path without nested variables.")
        check_luar_code(cache)
        # Transformers can reuse an old executable copy in its modules cache.
        # Start empty and avoid resolving a relative model ID against the caller's cwd.
        with tempfile.TemporaryDirectory() as modules:
            envelope = launch(root, "setec_run.py", *args, "--json", modules_cache=modules, cache=cache)
    else:
        envelope = launch(root, "setec_run.py", *args, "--json",
                          surprisal_device=device if tool == "surprisal_audit" else None)
    explanation = launch(root, "explain.py", "-", stdin=json.dumps(envelope))
    return {"tool": tool, "envelope": envelope, "warnings": envelope.get("warnings", []),
            "claim_license": envelope.get("claim_license"), "explanation": explanation,
            "notes": notes}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parse(argv):
    parser = Parser(allow_abbrev=False)
    parser.add_argument("--plugin-root", type=Path, default=os.getenv("SETEC_PLUGIN_ROOT", DEFAULT_ROOT))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("health")
    sub.add_parser("model-packs").add_argument("--pack-dir", type=Path)
    manifest = sub.add_parser("verify-manifest")
    manifest.add_argument("--pack-dir", type=Path)
    manifest.add_argument("--pack", choices=PACKS)
    verify = sub.add_parser("verify-pack")
    verify.add_argument("--file", type=Path, required=True)
    verify.add_argument("--expected-sha256", required=True)
    sub.add_parser("recommend").add_argument("--situation", required=True)
    tool = sub.add_parser("run-tool")
    tool.add_argument("--tool", choices=TOOLS, required=True)
    tool.add_argument("--pair", default="qwen25_0_5b")
    tool.add_argument("--max-tokens", type=int, default=1024)
    tool.add_argument("--device")
    workflow = sub.add_parser("run-first-workflow")
    workflow.add_argument("--include-luar", action="store_true")
    for cmd in (tool, workflow):
        cmd.add_argument("--draft", type=Path, required=True)
        cmd.add_argument("--baseline-dir", type=Path, required=cmd is workflow)
        cmd.add_argument("--no-spacy", action="store_true")
    return parser.parse_args(argv)


def dispatch(args):
    root = args.plugin_root.expanduser().resolve()
    if args.command == "health":
        version = json.loads((root / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
        return {"ok": True, "setec_version": version, "python": platform.python_version(),
                "platform": sys.platform, "arch": platform.machine(), "offline_enforced": True,
                "plugin_root": str(root)}
    if args.command == "model-packs":
        return pack_status(args.pack_dir)
    if args.command == "verify-manifest":
        return verify_manifest(args.pack_dir, args.pack)
    if args.command == "verify-pack":
        return verify_pack(args.file, args.expected_sha256)
    if args.command == "recommend":
        return recommend(root, args.situation)
    if args.command == "run-tool":
        return run_tool(root, args.tool, args.draft, args.baseline_dir, pair=args.pair,
                        max_tokens=args.max_tokens, device=args.device, no_spacy=args.no_spacy)
    tools = ["voice_distance", "punctuation_cadence_audit"]
    if args.include_luar:
        tools.append("voice_fingerprint")
    return {"results": [run_tool(root, name, args.draft, args.baseline_dir,
                                 device="cpu", no_spacy=args.no_spacy) for name in tools]}


def main(argv=None):
    try:
        print(json.dumps(dispatch(parse(argv)), allow_nan=False))
        return 0
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
