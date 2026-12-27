"""Plugin CLIs under a Windows code page, which cannot encode every character."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from setec.core.script_console import enable_utf8_stdio


SCRIPTS = Path(__file__).resolve().parents[1]
HELP_CASES = (
    ("calibration/pan_replay.py", "Δ"),
    ("adversarial_robustness_card.py", "Δ"),
    ("bigram_diff.py", "α"),
    ("cosine_explanation.py", "→"),
    ("argument_certainty_calibration.py", "↔"),
    ("argument_decision_audit.py", "→"),
    ("biber_features.py", "→"),
    ("document_layout_audit.py", "→"),
    ("lambdag_audit.py", "λ"),
    ("manuscript_bigram_diff.py", "α"),
    ("model_family_attribution.py", "→"),
    ("originality_audit.py", "−"),
    ("rank_turbulence_audit.py", "Σ"),
    ("reference_ecology_audit.py", "→"),
    ("rewriting_invariance_audit.py", "⇒"),
    ("calibration/aitdna_to_manifest.py", "τ"),
    ("calibration/fetch_aitdna.py", "τ"),
    ("calibration/polarity_audit.py", "→"),
    ("calibration/slice_bakeoff_v2.py", "→"),
)


def code_page_env(code_page="cp1252"):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = code_page
    env["PYTHONUTF8"] = "0"
    return env


def _run_cp1252(script, *args, code_page="cp1252"):
    return subprocess.run([sys.executable, str(SCRIPTS / script), *args],
                          env=code_page_env(code_page), capture_output=True, timeout=120)


@pytest.mark.parametrize("script, symbol", HELP_CASES)
def test_help_prints_under_a_windows_code_page(script, symbol):
    result = _run_cp1252(script, "--help")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert symbol in result.stdout.decode("utf-8")


def test_reports_print_under_a_windows_code_page(tmp_path):
    before = tmp_path / "before.md"
    before.write_text("The harbour was quiet. " * 60, encoding="utf-8")
    result = _run_cp1252("capabilities.py", "list")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    result = _run_cp1252("semantic_preservation_check.py", "--before", str(before),
                         "--after", str(before))
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert "✓" in result.stdout.decode("utf-8")


@pytest.mark.parametrize("script, code_page, symbol", (
    ("setec_run.py", "cp932", "—"),
    ("calibration/polarity_audit.py", "cp1251", "×"),
    ("evidence_pack.py", "cp932", "—"),
))
def test_help_prints_under_other_code_pages(script, code_page, symbol):
    result = _run_cp1252(script, "--help", code_page=code_page)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert symbol in result.stdout.decode("utf-8")


@pytest.mark.parametrize("script, options", (
    ("chapter_distinctiveness_audit.py", []),
    ("manuscript_repetition_audit.py", ["--baseline-dir", "baseline"]),
))
def test_chapter_titles_print_under_a_windows_code_page(tmp_path, monkeypatch, script, options):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "baseline").mkdir()
    (tmp_path / "baseline" / "a.txt").write_text("The hill was steep. " * 60, encoding="utf-8")
    book = tmp_path / "book.md"
    book.write_text("\n\n".join(
        f"# Chapter {n} Łódź\n\n" + f"The {word} harbour was quiet and the {word} road was long. " * 40
        for n, word in ((1, "grey"), (2, "green"))), encoding="utf-8")
    result = _run_cp1252(script, str(book), *options)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert "Łódź" in result.stdout.decode("utf-8")


def test_feature_dedup_summary_prints_under_a_windows_code_page(tmp_path):
    source = tmp_path / "candidates.jsonl"
    source.write_text(json.dumps({"feature_id": "a1", "name": "pace"}) + "\n", encoding="utf-8")
    result = _run_cp1252("replication/feature_dedup.py", "--candidates-jsonl", str(source),
                         "--out-jsonl", str(tmp_path / "out.jsonl"), "--no-embed")
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert "→" in result.stdout.decode("utf-8")


def test_dispatcher_carries_any_character_from_a_script(monkeypatch):
    import setec_run

    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    result = setec_run._run_subprocess([sys.executable, "-c", "print('\\u0394 \\u0141\\u00f3d\\u017a')"])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Δ Łódź"


@pytest.mark.parametrize("runner", ("consumer client", "external mirror", "gmail pipeline"))
def test_other_runners_carry_any_character_from_a_script(tmp_path, monkeypatch, runner):
    from setec.consumer_client import run_setec_script
    from setec.external_mirror.workflow import _default_runner
    from setec.surfaces.gmail_author_pipeline import _run_child

    script = tmp_path / "speak.py"
    script.write_text("print('\\u0394 \\u0141\\u00f3d\\u017a')", encoding="ascii")
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    command = [sys.executable, str(script)]
    if runner == "consumer client":
        location = SimpleNamespace(scripts_dir=tmp_path, version_str="test")
        result = run_setec_script(script.name, [], location=location, capture_output=True)
    elif runner == "external mirror":
        result = _default_runner(command)
    else:
        result = _run_child(tmp_path, "stage", "check", command)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "Δ Łódź"


@pytest.mark.parametrize("script, symbol", (
    ("setec/external_mirror/build_prompts.py", ""),
    ("setec/acquisition_sources/build_opengrants_zenodo_source_list.py", ""),
    ("setec/surfaces/evidence_pack.py", "—"),
    ("calibration/fetch_aitdna.py", "τ"),
    ("calibration/polarity_audit.py", "→"),
    ("external_mirror/ingest_outputs.py", ""),
    ("replication/pipeline.py", ""),
))
def test_standalone_script_needs_no_package_on_the_path(tmp_path, script, symbol):
    # Safe-path mode hides the script's own folder, and the only setec that can
    # be found is an unrelated one.
    (tmp_path / "other" / "setec").mkdir(parents=True)
    (tmp_path / "other" / "setec" / "__init__.py").write_text("", encoding="utf-8")
    env = {**code_page_env(), "PYTHONSAFEPATH": "1", "PYTHONPATH": str(tmp_path / "other")}
    result = subprocess.run([sys.executable, str(SCRIPTS / script), "--help"],
                            env=env, cwd=tmp_path, capture_output=True, timeout=120)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    assert symbol in result.stdout.decode("utf-8")


def test_text_wrappers_keep_stream_identity_and_each_error_policy(monkeypatch):
    out_bytes, err_bytes = io.BytesIO(), io.BytesIO()
    out = io.TextIOWrapper(out_bytes, encoding="cp1252", errors="strict")
    err = io.TextIOWrapper(err_bytes, encoding="cp1252", errors="backslashreplace")
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", out)
        patch.setattr(sys, "stderr", err)
        enable_utf8_stdio()
        enable_utf8_stdio()
        assert sys.stdout is out and sys.stderr is err
        assert (out.encoding, out.errors) == ("utf-8", "strict")
        assert (err.encoding, err.errors) == ("utf-8", "backslashreplace")
        out.write("Δ")
        err.write("→")
        out.flush()
        err.flush()
    assert out_bytes.getvalue() == "Δ".encode("utf-8")
    assert err_bytes.getvalue() == "→".encode("utf-8")
    out.close()
    err.close()


def test_unsupported_none_and_closed_streams_are_best_effort(monkeypatch):
    class Unsupported:
        errors = "strict"

        def reconfigure(self, **_kwargs):
            raise OSError("unsupported")

    closed = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    closed.close()
    good = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="replace")
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", None)
        patch.setattr(sys, "stderr", good)
        enable_utf8_stdio()
        assert good.encoding == "utf-8"
        patch.setattr(sys, "stdout", Unsupported())
        patch.setattr(sys, "stderr", closed)
        enable_utf8_stdio()
    good.close()


