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

OFFLINE = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "SETEC_LOCAL_FILES_ONLY": "1"}
DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "plugins" / "setec-voiceprint"
TOOLS = {
    "voice_distance": None,
    "punctuation_cadence_audit": None,
    "voice_fingerprint": "luar_mud",
    "surprisal_audit": "tinyllama_1_1b",
    "lapd_audit": "lapd_qwen25_0_5b",
}
TINY_REVISION = "59f6f375b26bde864a6ca194a9a3044570490064"
BASE_REVISION = "060db6499f32faf8b98477b0a26969ef7d8b9987"
ALIGNED_REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
PACKS = {
    "luar_mud": ("330 MB", [
        ("rrivera1849/LUAR-MUD", "f1db50251805ed69b43cf4f72ea2f0e231f36a1c", None),
    ]),
    "tinyllama_1_1b": ("4.4 GB", [
        ("TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T",
         TINY_REVISION, None),
    ]),
    "lapd_qwen25_0_5b": ("1.98 GB", [
        ("Qwen/Qwen2.5-0.5B", BASE_REVISION,
         "88c142557820ccad55bb59756bfcfcf891de9cc6202816bd346445188a0ed342"),
        ("Qwen/Qwen2.5-0.5B-Instruct", ALIGNED_REVISION,
         "fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe"),
    ]),
}


def pack_status(directory=None):
    cache = Path(os.environ.get("XDG_CACHE_HOME", "~/.cache"))
    home = Path(os.environ.get("HF_HOME", cache / "huggingface"))
    hub = os.environ.get("HUGGINGFACE_HUB_CACHE", home / "hub")
    root = Path(directory or os.environ.get("HF_HUB_CACHE", hub)).expanduser().resolve()
    packs = {}
    for key, (size, models) in PACKS.items():
        files = []
        for repo, revision, digest in models:
            repo_dir = root / ("models--" + repo.replace("/", "--"))
            path = repo_dir / "snapshots" / revision / "model.safetensors"
            files.append({"repo": repo, "revision": revision, "sha256": digest,
                          "path": str(path), "present": path.is_file() and path.stat().st_size > 0})
        packs[key] = {"license": "Apache-2.0", "approx_size": size, "files": files,
                      "available": all(f["present"] for f in files)}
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


def launch(root, script, *argv, stdin=None, surprisal_device=None):
    env = {**os.environ, **OFFLINE, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    if surprisal_device:
        env["SETEC_SURPRISAL_DEVICE"] = surprisal_device
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / script), *argv],
        env=env,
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
        if sys.platform == "darwin" and platform.machine() == "arm64":
            device = "cpu"
            notes.append("LuAR uses --device cpu on Apple silicon because MPS fails during scoring.")
    if tool == "surprisal_audit":
        args.extend(["--revision", TINY_REVISION])
    if tool == "lapd_audit":
        if max_tokens < 2:
            raise ValueError("--max-tokens must be at least 2.")
        args.extend(["--local-files-only", f"--pair={pair}", "--max-tokens", str(max_tokens)])
        if pair == "qwen25_0_5b":
            args.extend(["--base-revision", BASE_REVISION, "--aligned-revision", ALIGNED_REVISION])
    if device and tool in ("voice_fingerprint", "lapd_audit"):
        args.append(f"--device={device}")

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
