"""Desktop policy and real local CLI round trips on synthetic prose. No models."""

import hashlib
import json
import os
import plistlib
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys

import pytest

from setec.paths import find_plugin_root

PLUGIN = find_plugin_root()
DESKTOP = PLUGIN.parents[1] / "desktop"
SIDECAR = DESKTOP / "sidecar/vp_sidecar.py"


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    monkeypatch.delenv("SETEC_PLUGIN_ROOT", raising=False)
    monkeypatch.setenv("setec_hermetic_backend", "stub")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "empty"))
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "SETEC_LOCAL_FILES_ONLY"):
        monkeypatch.setenv(key, "1")


def cli(*args, code=0):
    proc = subprocess.run([sys.executable, "-I", str(SIDECAR), *map(str, args)],
                          text=True, capture_output=True, timeout=60)
    assert proc.returncode == code, (proc.stdout, proc.stderr)
    return json.loads(proc.stdout)


@pytest.fixture
def writing(tmp_path):
    folder = tmp_path / "early writing"
    folder.mkdir()
    draft = tmp_path / "café draft.md"
    for i, path in enumerate([folder / "a.txt", folder / "b.txt", folder / "c.md", draft]):
        path.write_text(("The wind was quiet, but a black cat ran into the lane. "
                         "At the corner I heard it sing! " * (i + 4)
                         + "We rowed our boat and waited. " * (9 - i) + "\n\n") * 5,
                        encoding="utf-8")
    return draft, folder


def test_stdlib_startup_and_root_selection(tmp_path, monkeypatch):
    proc = subprocess.run([sys.executable, "-I", "-S", str(SIDECAR), "health"],
                          cwd=tmp_path, text=True, capture_output=True, check=True)
    health = json.loads(proc.stdout)
    assert health["ok"] and health["offline_enforced"] and health["setec_version"]
    assert Path(health["plugin_root"]) == PLUGIN
    assert health["platform"] == sys.platform and health["arch"] and health["python"]
    marker = tmp_path / ".claude-plugin"
    marker.mkdir()
    (marker / "plugin.json").write_text('{"version":"test"}', encoding="utf-8")
    monkeypatch.setenv("SETEC_PLUGIN_ROOT", str(tmp_path))
    assert cli("health")["setec_version"] == "test"
    assert cli("--plugin-root", PLUGIN, "health") == health


def test_pack_inventory_requires_both_pinned_weight_files(tmp_path):
    packs = cli("model-packs", "--pack-dir", tmp_path)["packs"]
    for key in ("luar_mud", "tinyllama_1_1b", "lapd_qwen25_0_5b"):
        assert not packs[key]["available"] and packs[key]["license"] == "Apache-2.0"
    base, aligned = packs["lapd_qwen25_0_5b"]["files"]
    assert base["sha256"].startswith("88c14255") and aligned["sha256"].startswith("fdf756fa")
    for part in (base, aligned):
        path = tmp_path / ("models--" + part["repo"].replace("/", "--")) / "snapshots"
        path = path / part["revision"] / "model.safetensors"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"synthetic placeholder")
        updated = cli("model-packs", "--pack-dir", tmp_path)["packs"]
        assert updated["lapd_qwen25_0_5b"]["available"] is (part is aligned)


def test_verify_stream_and_errors(tmp_path):
    payload = b"sample" * 250000
    file = tmp_path / "pack"
    file.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    args = ("verify-pack", "--file", file, "--expected-sha256")
    assert cli(*args, digest.upper()) == {
        "ok": True, "bytes": len(payload), "actual_sha256": digest, "expected_sha256": digest,
    }
    assert cli(*args, "0" * 64)["ok"] is False
    assert cli(*args, "z" * 64, code=2)["error"]


def test_picker_only_routes_offline_alpha_tools():
    matches = cli("recommend", "--situation", "Review voice distance and punctuation cadence")["recommendations"]
    assert "punctuation_cadence_audit" in {match["id"] for match in matches}
    assert all(m["tier"] != "api_llm" and m["id"] in {"voice_distance", "punctuation_cadence_audit"}
               for m in matches)


@pytest.mark.parametrize("tool", ["gmail_author_pipeline", "../setec_run", "voice_distance", "voice_fingerprint"])
def test_disallowed_tool_or_missing_baseline_is_usage_error(writing, tool):
    reply = cli("run-tool", "--tool", tool, "--draft", writing[0], code=2)
    assert not reply["ok"] and reply["error"]


def test_real_workflow_preserves_every_panel_and_optional_refusal(writing):
    draft, baseline = writing
    results = cli("run-first-workflow", "--draft", draft, "--baseline-dir", baseline,
                  "--no-spacy", "--include-luar")["results"]
    distance, cadence, luar = results
    for item in results:
        env = item["envelope"]
        assert item["warnings"] == env["warnings"]
        assert item["claim_license"] == env["claim_license"]
        assert item["explanation"].startswith("## What this is")
    assert distance["envelope"]["results"]["overall"]["weighted_delta"] is not None
    assert distance["claim_license"]["additional_caveats"]
    assert cadence["envelope"]["results"]["baseline_comparison"]["available"]
    assert luar["tool"] == "voice_fingerprint"
    assert luar["envelope"]["available"] is False


@pytest.mark.parametrize("tool", ["lapd_audit", "surprisal_audit"])
def test_dispatcher_refusal_is_preserved_verbatim(tool, writing):
    draft, _ = writing
    extra = ["--local-files-only", "--pair=qwen25_0_5b", "--max-tokens", "1024"] if tool == "lapd_audit" else []
    proc = subprocess.run([sys.executable, str(PLUGIN / "scripts/setec_run.py"),
                           tool, str(draft.resolve()), *extra, "--json"], capture_output=True, text=True)
    assert proc.returncode != 0
    reply = cli("run-tool", "--tool", tool, "--draft", draft)
    env = reply["envelope"]
    assert env == json.loads(proc.stdout)
    assert env["available"] is False and env["reason"] in reply["explanation"]
    assert env["reason_category"] == "missing_dependency"


def test_apple_cpu_lapd_defaults_and_every_subprocess_offline(monkeypatch, writing):
    bridge = runpy.run_path(str(SIDECAR))
    draft, baseline = writing
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("platform.machine", lambda: "arm64")
    calls = []
    flags = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "SETEC_LOCAL_FILES_ONLY")
    for key in flags:
        monkeypatch.setenv(key, "0")

    def fake(cmd, **kwargs):
        assert all(kwargs["env"][key] == "1" for key in flags)
        name = Path(cmd[1]).name
        if name == "setec_run.py":
            calls.append(cmd[2:])
            text = json.dumps({"available": True, "tool": cmd[2], "claim_license": {}, "warnings": []})
        elif name == "capabilities.py":
            text = json.dumps([{"id": "voice_distance", "entry": {
                "compute": {"tier": "api_llm"}, "json_delivery": "stdout"}}])
        else:
            assert name == "explain.py" and json.loads(kwargs["input"])["available"]
            text = "Explanation"
        return subprocess.CompletedProcess(cmd, 0, text, "")

    monkeypatch.setattr(subprocess, "run", fake)
    assert not bridge["recommend"](PLUGIN, "voice")["recommendations"]
    reply = bridge["run_tool"](PLUGIN, "voice_fingerprint", draft, baseline, device="mps")
    assert "--device=cpu" in calls[0] and "MPS" in reply["notes"][0]
    assert "--local-files-only" in calls[0]
    assert calls[0][calls[0].index("--revision") + 1] == "f1db50251805ed69b43cf4f72ea2f0e231f36a1c"
    bridge["run_tool"](PLUGIN, "lapd_audit", draft, device="mps")
    assert "--local-files-only" in calls[1] and "--pair=qwen25_0_5b" in calls[1]
    assert calls[1][calls[1].index("--max-tokens") + 1] == "1024"
    assert "--device=mps" in calls[1]
    bridge["run_tool"](PLUGIN, "surprisal_audit", draft)
    assert calls[2][calls[2].index("--revision") + 1] == "59f6f375b26bde864a6ca194a9a3044570490064"


def test_untrusted_prose_has_no_html_execution_or_network_path():
    frontend = DESKTOP / "frontend"
    js = (frontend / "app.js").read_text(encoding="utf-8")
    html = (frontend / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\s*\(", js)
    assert not re.search(r"<style\b|\s(?:style|on\w+)\s*=|https?://", html, re.I)
    assert re.findall(r"<script\b[^>]*>(.*?)</script>", html, re.S | re.I) == [""]
    tauri = DESKTOP / "src-tauri"
    config = json.loads((tauri / "tauri.conf.json").read_text(encoding="utf-8"))
    assert config["app"]["security"]["csp"] == (
        "default-src 'self'; connect-src 'none'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    resources = config["bundle"]["resources"]
    assert all((tauri / path.removesuffix("/*")).is_dir() for path in resources)


def test_tauri_resources_bundle_the_plugin_without_its_tests():
    # Tauri's resource map has no exclude, so the plugin is listed piece by
    # piece; its tests and fixtures overflow Windows' 260-character paths.
    tauri = DESKTOP / "src-tauri"
    resources = json.loads((tauri / "tauri.conf.json").read_text(encoding="utf-8"))["bundle"]["resources"]
    sources = {(tauri / key.removesuffix("/*")).resolve() for key in resources}
    plugin, scripts = DESKTOP.parent / "plugins/setec-voiceprint", DESKTOP.parent / "plugins/setec-voiceprint/scripts"
    assert plugin.resolve() in sources and scripts.resolve() in sources
    for parent in (plugin, scripts):
        for child in parent.iterdir():
            if child.is_dir() and child != scripts and child.name not in {"tests", "__pycache__", ".pytest_cache"}:
                assert child.resolve() in sources, f"{child} is not bundled"
    assert (scripts / "tests").resolve() not in sources


def test_luar_excludes_draft_copies_before_comparison(writing):
    draft, baseline = writing
    copy = baseline / "duplicate.txt"
    copy.write_text(draft.read_text(encoding="utf-8").replace(" ", "  "), encoding="utf-8")
    reply = cli("run-tool", "--tool", "voice_fingerprint", "--draft", draft,
                "--baseline-dir", baseline, code=2)
    assert copy.name in reply["error"]


def test_manifest_verification_and_inventory(tmp_path, monkeypatch):
    original = cli("model-packs")["packs"]
    luar = original["luar_mud"]["files"]
    assert {f["filename"] for f in luar if f["custom_code"]} == {"config.py", "model.py"}
    assert {f["expected_bytes"] for f in luar} == {330061440, 701, 8641}
    for pack in original.values():
        for file in pack["files"]:
            assert re.fullmatch("[0-9a-f]{64}", file["sha256"])
            assert Path(file["path"]).name == file["filename"]
    missing = cli("verify-manifest")
    assert not missing["ok"] and all(not p["ok"] for p in missing["packs"].values())
    assert cli("verify-manifest", "--pack", "unknown", code=2)["error"]

    # A copied sidecar and adjacent tiny manifest exercise the real CLI and
    # cache layout without the original model weights or a production override.
    script = tmp_path / SIDECAR.name
    shutil.copyfile(SIDECAR, script)
    manifest = json.loads(SIDECAR.with_name("pack_manifest.json").read_text())
    for pack in manifest.values():
        for model in pack["models"].values():
            snapshot = tmp_path / ("models--" + model["repo"].replace("/", "--")) / "snapshots" / model["revision"]
            snapshot.mkdir(parents=True)
            for pin in model["files"]:
                data = pin["filename"].encode()
                (snapshot / pin["filename"]).write_bytes(data)
                pin.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    script.with_name("pack_manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(sys.modules[__name__], "SIDECAR", script)
    args = ("verify-manifest", "--pack-dir", tmp_path)
    verified = cli(*args)
    assert verified["ok"] and set(verified["packs"]) == set(original)
    assert all(f["ok"] for p in verified["packs"].values() for f in p["files"])
    files = {f["filename"]: Path(f["path"]) for f in verified["packs"]["luar_mud"]["files"]}
    files["model.py"].write_bytes(b"tampered")
    files["config.py"].unlink()
    result = cli(*args, "--pack", "luar_mud")
    assert not result["ok"] and list(result["packs"]) == ["luar_mud"]
    assert {f["filename"]: f["ok"] for f in result["packs"]["luar_mud"]["files"]} == {
        "model.safetensors": True, "model.py": False, "config.py": False,
    }
    assert not cli("model-packs", "--pack-dir", tmp_path)["packs"]["luar_mud"]["available"]


@pytest.mark.parametrize("filename", ["config.py", "model.py"])
def test_luar_code_checked_before_launch(filename, writing, monkeypatch):
    bridge = runpy.run_path(str(SIDECAR))
    monkeypatch.delenv("setec_hermetic_backend")
    cache = Path(os.environ["HF_HUB_CACHE"])
    monkeypatch.setenv("VP_TEST_ROOT", str(cache.parent))
    monkeypatch.setenv("HF_HUB_CACHE", "${VP_TEST_ROOT}/" + cache.name)
    model = bridge["PACKS"]["luar_mud"]["models"]["encoder"]
    snapshot = cache / "models--rrivera1849--LUAR-MUD" / "snapshots" / model["revision"]
    snapshot.mkdir(parents=True)
    for pin in model["files"]:
        if pin.get("custom_code"):
            data = b"# synthetic"
            (snapshot / pin["filename"]).write_bytes(data)
            pin.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    calls = []

    def fake(cmd, **kwargs):
        calls.append(cmd)
        if Path(cmd[1]).name == "setec_run.py":
            assert kwargs["env"]["HF_HUB_CACHE"] == str(cache.resolve())
            assert not list(Path(kwargs["env"]["HF_MODULES_CACHE"]).iterdir())
            return subprocess.CompletedProcess(cmd, 0, '{"available":true}')
        return subprocess.CompletedProcess(cmd, 0, "Explanation")

    monkeypatch.setattr(subprocess, "run", fake)
    code = snapshot / filename
    code.write_bytes(b"# corrupted")
    with pytest.raises(ValueError, match=filename + ".*SHA-256"):
        bridge["run_tool"](PLUGIN, "voice_fingerprint", *writing)
    code.unlink()
    with pytest.raises(ValueError, match=filename + ".*Missing"):
        bridge["run_tool"](PLUGIN, "voice_fingerprint", *writing)
    assert not calls
    code.write_bytes(b"# synthetic")
    assert bridge["run_tool"](PLUGIN, "voice_fingerprint", *writing)["envelope"]["available"]


def test_surprisal_recommended_only_with_local_pack(tmp_path, monkeypatch):
    # capabilities checks dependency specs in the child without importing them.
    for module in ("torch", "transformers"):
        (tmp_path / f"{module}.py").touch()
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))

    def recommendations():
        return {row["id"] for row in cli("recommend", "--situation", "surprisal")["recommendations"]}

    assert "surprisal_audit" not in recommendations()
    weights = Path(cli("model-packs")["packs"]["tinyllama_1_1b"]["files"][0]["path"])
    weights.parent.mkdir(parents=True)
    weights.write_bytes(b"placeholder")
    assert "surprisal_audit" in recommendations()


def test_macos_dry_assembly(tmp_path):
    binary = tmp_path / "dummy desktop"
    binary.write_bytes(b"dummy")
    runtime = tmp_path / "runtime"
    (runtime / "bin").mkdir(parents=True)
    (runtime / "bin/python3").write_bytes(b"dummy python")
    (runtime / "test.pyc").touch()
    out = tmp_path / "output"
    proc = subprocess.run([
        sys.executable, "-I", "-S", str(DESKTOP / "scripts/package_macos_app.py"),
        "--out-dir", str(out), "--skip-cargo-build", "--binary", str(binary),
        "--python-runtime", str(runtime),
    ], capture_output=True, text=True, check=True)
    summary = json.loads(proc.stdout)
    contents = out / "SETEC Voiceprint.app/Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == "com.anotherpanacea.voiceprint"
    assert info["CFBundleVersion"] and info["NSHighResolutionCapable"] is True
    assert info["CFBundleExecutable"] == "setec-voiceprint-desktop"
    exe = contents / "MacOS" / info["CFBundleExecutable"]
    assert exe.read_bytes() == binary.read_bytes() and os.access(exe, os.X_OK)
    resources = contents / "Resources"
    assert info["CFBundleIconFile"] == "icon.icns" and (resources / "icon.icns").is_file()
    assert summary["python_runtime_bundled"] and (resources / "python/bin/python3").is_file()
    assert (resources / "plugins/setec-voiceprint/scripts/setec_run.py").is_file()
    assert not (resources / "plugins/setec-voiceprint/scripts/tests").exists()
    assert not any(p.name in {"__pycache__", ".pytest_cache"} or p.suffix == ".pyc"
                   for p in resources.rglob("*"))
    plugin = resources / "plugins/setec-voiceprint"
    health = subprocess.run([sys.executable, "-I", "-S", str(resources / "sidecar/vp_sidecar.py"),
                             "--plugin-root", str(plugin), "health"],
                            capture_output=True, text=True, check=True)
    assert json.loads(health.stdout)["ok"]
