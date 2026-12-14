"""Desktop policy and real local CLI round trips on synthetic prose. No models."""

import hashlib
import json
from pathlib import Path
import re
import runpy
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
    assert env["reason_category"] in {"missing_dependency", "bad_input"}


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
    bridge["run_tool"](PLUGIN, "lapd_audit", draft, device="mps")
    assert "--local-files-only" in calls[1] and "--pair=qwen25_0_5b" in calls[1]
    assert calls[1][calls[1].index("--max-tokens") + 1] == "1024"
    assert "--device=mps" in calls[1]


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
    assert all((tauri / path).is_dir() for path in config["bundle"]["resources"])


def test_luar_excludes_draft_copies_before_comparison(writing):
    draft, baseline = writing
    copy = baseline / "duplicate.txt"
    copy.write_text(draft.read_text(encoding="utf-8").replace(" ", "  "), encoding="utf-8")
    reply = cli("run-tool", "--tool", "voice_fingerprint", "--draft", draft,
                "--baseline-dir", baseline, code=2)
    assert copy.name in reply["error"]
