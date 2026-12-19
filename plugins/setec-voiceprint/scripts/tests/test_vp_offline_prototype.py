"""Flow tests for vp_offline_prototype.py (VP-APP-1 prototype).

No model is loaded. ``subprocess.run`` is monkeypatched: calls to
voice_fingerprint and voice_distance (a model load and a spaCy load) get
CANNED FIXTURE ENVELOPES written to their --out path; calls to
punctuation_cadence_audit and explain.py pass through to the real
launchers. Nothing here asserts anything about real voice similarity;
the canned numbers below are fixture data, not measurements.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import vp_offline_prototype as proto

REAL_RUN = subprocess.run

# Invented prose, two baseline files and a draft.
_BASE_A = (
    "The ferry left at dawn, and the river, grey and slow, carried it past "
    "the mills; nobody on board spoke much. We watched the banks. A heron "
    "stood in the shallows, patient as a clerk, and the engine coughed. "
) * 12
_BASE_B = (
    "By noon the market was full: onions, rope, tin cups, a crate of hens. "
    "My aunt bargained hard (she always did) and won, mostly. Then we ate "
    "bread on the steps and counted the change twice. "
) * 12
_DRAFT = (
    "The bus was late again; the driver, cheerful and unrepentant, waved us "
    "aboard. Outside, the fields went by in long brown strips. I read, then "
    "slept, then woke to rain on the glass. "
) * 12

# CANNED FIXTURE ENVELOPES (not measurements).
CANNED_FP_DIST = {"n": 9, "mean": 0.8123, "sd": 0.0456, "min": 0.7012,
                  "p10": 0.7311, "p50": 0.8222, "p90": 0.8777}
CANNED_WEIGHTED_DELTA = 1.2345
CANNED_FP_BASELINE_FILES = 3  # e.g. LuAR keeping a README the core tools skip


def _claim(surface: str, tag: str) -> dict:
    return {
        "task_surface": surface,
        "licenses": f"CANNED-LICENSES-{tag}",
        "does_not_license": f"CANNED-DOES-NOT-{tag}",
        "comparison_set": {}, "length_range_words": None,
        "register_match": [], "language_match": [], "fpr_target": None,
        "confidence_interval_95": None,
        "additional_caveats": [f"CANNED-CAVEAT-{tag}"],
        "references": [],
    }


def _envelope(tool: str, surface: str, results: dict, tag: str,
              n_baseline_files: int = 2) -> dict:
    return {
        "schema_version": "1.0", "task_surface": surface, "tool": tool,
        "version": "test", "available": True,
        "target": {"path": "draft.txt"},
        "baseline": {"n_files": n_baseline_files, "words": 1000},
        "results": results, "claim_license": _claim(surface, tag),
        "claim_license_rendered": "", "warnings": [f"CANNED-WARNING-{tag}"],
        "ai_status": None,
    }


def canned_fingerprint() -> dict:
    return _envelope("voice_fingerprint", "authorship_embedding", {
        "mode": "two_corpus", "n_windows": 9, "n_baseline_windows": 20,
        "cosine_distribution": dict(CANNED_FP_DIST),
        "model_id": "rrivera1849/LUAR-MUD",
        "windowing": {"strategy": "paragraph", "window_size": None},
    }, "FP", n_baseline_files=CANNED_FP_BASELINE_FILES)


def canned_distance() -> dict:
    return _envelope("voice_distance", "voice_coherence", {
        "overall": {"weighted_delta": CANNED_WEIGHTED_DELTA,
                    "band": "CANNED-BAND", "threshold_note": "canned"},
        "families": {"function_words": {"n_features": 100,
                                        "burrows_delta": 0.9876,
                                        "cosine_distance_to_centroid": 0.0123,
                                        "overall_delta_contribution_cap": 5.0,
                                        "capped_in_overall": False},
                     "pos_ngrams": {"n_features": 50, "burrows_delta": 8.0,
                                    "cosine_distance_to_centroid": 0.2,
                                    "overall_delta_contribution_cap": 5.0,
                                    "capped_in_overall": True}},
    }, "VD")


def _out_path(argv: list[str]) -> Path:
    return Path(argv[argv.index("--out") + 1])


class FakeRun:
    """Records every call; fakes the model tools; passes the rest through."""

    def __init__(self, fail: set[str] | None = None,
                 overrides: dict[str, dict] | None = None):
        self.calls: list[tuple[list[str], dict]] = []
        self.fail = fail or set()
        self.overrides = overrides or {}

    def tool_of(self, argv: list[str]) -> str:
        return Path(argv[1]).stem

    def started(self, tool: str) -> list[list[str]]:
        return [a for a, _ in self.calls if self.tool_of(a) == tool]

    def __call__(self, argv, **kw):
        argv = list(argv)
        self.calls.append((argv, dict(kw.get("env") or {})))
        tool = self.tool_of(argv)
        if tool in self.fail:
            return subprocess.CompletedProcess(argv, 3, "", f"{tool}: canned failure")
        if tool in self.overrides:
            value = self.overrides[tool]
            text = value if isinstance(value, str) else json.dumps(value)
            _out_path(argv).write_text(text, encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, "", "")
        if tool == "voice_fingerprint":
            _out_path(argv).write_text(json.dumps(canned_fingerprint()), encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, "", "")
        if tool == "voice_distance":
            _out_path(argv).write_text(json.dumps(canned_distance()), encoding="utf-8")
            return subprocess.CompletedProcess(argv, 0, "", "")
        return REAL_RUN(argv, **kw)  # punctuation_cadence_audit, explain


@pytest.fixture
def corpus(tmp_path):
    base = tmp_path / "baseline"
    base.mkdir()
    (base / "a.txt").write_text(_BASE_A, encoding="utf-8")
    (base / "b.txt").write_text(_BASE_B, encoding="utf-8")
    draft = tmp_path / "draft.txt"
    draft.write_text(_DRAFT, encoding="utf-8")
    return base, draft, tmp_path / "out"


def _run(monkeypatch, fake, *args) -> int:
    monkeypatch.setattr(subprocess, "run", fake)
    return proto.main([str(a) for a in args])


def test_full_run_report_carries_measurements_and_limits(monkeypatch, corpus):
    base, draft, out = corpus
    fake = FakeRun()
    rc = _run(monkeypatch, fake, base, draft, "--out-dir", out, "--device", "cuda:0")
    assert rc == 0
    report = (out / "report.md").read_text(encoding="utf-8")
    # canned LuAR and voice-distance figures are printed, not recomputed
    assert "0.812" in report and "0.701" in report and "0.878" in report
    assert "1.234" in report and "0.988" in report and "CANNED-BAND" in report
    # warnings, both claim-license statements and caveats, verbatim
    for tag in ("FP", "VD"):
        assert f"CANNED-WARNING-{tag}" in report
        assert f"CANNED-LICENSES-{tag}" in report
        assert f"CANNED-DOES-NOT-{tag}" in report
        assert f"CANNED-CAVEAT-{tag}" in report
    # the real cadence tool ran and compared against the baseline
    cad = json.loads((out / "punctuation_cadence_audit.json").read_text(encoding="utf-8"))
    assert cad["results"]["baseline_comparison"]["available"] is True
    dist = cad["results"]["baseline_comparison"]["punctuation_distribution_distance"]
    assert f"{dist:.3f}" in report
    for claim_text in (cad["claim_license"]["licenses"],
                       cad["claim_license"]["does_not_license"]):
        assert claim_text in report
    # the real explain.py rendered each envelope
    for tool in ("voice_fingerprint", "voice_distance", "punctuation_cadence_audit"):
        txt = (out / f"{tool}.explain.txt").read_text(encoding="utf-8")
        assert txt.startswith("## What this is")
        assert txt.strip().replace("## ", "#### ") in report
    assert "\n## What this is" not in report
    # fixed limits section
    assert "Not alpha" in report and "LAPD" in report and "Surprisal" in report
    assert "No verdict" in report
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert all(t["available"] for t in run["tools"].values())


def test_device_reaches_luar_and_launchers_exist(monkeypatch, corpus):
    base, draft, out = corpus
    fake = FakeRun()
    _run(monkeypatch, fake, base, draft, "--out-dir", out, "--device", "cuda:0")
    (fp_argv,) = fake.started("voice_fingerprint")
    assert fp_argv[fp_argv.index("--device") + 1] == "cuda:0"
    assert fp_argv[0] == sys.executable
    for argv, _ in fake.calls:
        assert Path(argv[1]).is_file(), argv[1]
    for tool in ("voice_distance", "punctuation_cadence_audit"):
        (argv,) = fake.started(tool)
        assert "--device" not in argv
        assert argv[argv.index("--baseline-dir") + 1] == str(base)


def test_skip_fingerprint_never_starts_luar(monkeypatch, corpus):
    base, draft, out = corpus
    fake = FakeRun()
    rc = _run(monkeypatch, fake, base, draft, "--out-dir", out, "--skip-fingerprint")
    assert rc == 0
    assert fake.started("voice_fingerprint") == []
    assert len(fake.started("voice_distance")) == 1
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "**not run** (--skip-fingerprint)" in report


def test_offline_env_forced_even_when_caller_disables_it(monkeypatch, corpus):
    base, draft, out = corpus
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "0")
    fake = FakeRun()
    _run(monkeypatch, fake, base, draft, "--out-dir", out)
    assert fake.calls
    for _, env in fake.calls:
        assert env.get("HF_HUB_OFFLINE") == "1"
        assert env.get("TRANSFORMERS_OFFLINE") == "1"


def test_failed_tool_is_absent_and_others_still_run(monkeypatch, corpus):
    base, draft, out = corpus
    fake = FakeRun(fail={"voice_fingerprint"})
    rc = _run(monkeypatch, fake, base, draft, "--out-dir", out)
    assert rc == 1
    assert len(fake.started("voice_distance")) == 1
    assert len(fake.started("punctuation_cadence_audit")) == 1
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "LuAR style embedding (voice_fingerprint): **absent**" in report
    assert "canned failure" in report
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["tools"]["voice_fingerprint"]["exit_code"] == 3
    assert run["tools"]["voice_fingerprint"]["available"] is False


def test_all_failed_exits_3(monkeypatch, corpus):
    base, draft, out = corpus
    fake = FakeRun(fail={"voice_fingerprint", "voice_distance",
                         "punctuation_cadence_audit"})
    assert _run(monkeypatch, fake, base, draft, "--out-dir", out) == 3


def test_exit_zero_without_comparison_is_reported_unavailable(monkeypatch, corpus):
    base, draft, out = corpus
    no_cmp = canned_distance()
    no_cmp["results"]["overall"]["weighted_delta"] = None
    fp_single = canned_fingerprint()
    fp_single["results"]["mode"] = "single"
    fake = FakeRun(overrides={"voice_distance": no_cmp, "voice_fingerprint": fp_single})
    rc = _run(monkeypatch, fake, base, draft, "--out-dir", out)
    assert rc == 1
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "**absent**: no weighted distance against the baseline" in report
    assert "not two_corpus" in report
    # Only the real cadence comparison succeeded. The other tools still
    # have standalone explanations, which must not contradict the report.
    assert report.count("### Plain-language explanation") == 1
    assert "CANNED-LICENSES-VD" not in report
    assert "CANNED-CAVEAT-VD" in report and "CANNED-WARNING-VD" in report
    assert "The audit ran" in (out / "voice_distance.explain.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("license_block", [
    None, {}, {"licenses": " ", "does_not_license": "identity"},
    {"licenses": "style", "does_not_license": 1},
    {"licenses": "style", "does_not_license": "identity", "task_surface": "other"},
])
def test_requires_claim_limits(license_block):
    env = canned_distance()
    env["claim_license"] = license_block
    available, reason = proto.comparison_status(proto.DISTANCE, env)
    assert not available and "claim_license" in reason


def _broken(kind: str):
    if kind == "truncated_json":
        return "voice_distance", json.dumps(canned_distance())[:40]
    if kind == "results_not_object":
        env = canned_distance()
        env["results"] = ["not", "an", "object"]
        return "voice_distance", env
    if kind == "nan_distance":
        env = canned_distance()
        env["results"]["overall"]["weighted_delta"] = float("nan")
        return "voice_distance", env
    if kind == "bool_distance":
        env = canned_distance()
        env["results"]["overall"]["weighted_delta"] = True
        return "voice_distance", env
    if kind == "negative_window_count":
        env = canned_fingerprint()
        env["results"]["cosine_distribution"]["n"] = -1
        return "voice_fingerprint", env
    if kind == "cadence_comparison_unavailable":
        env = _envelope("punctuation_cadence_audit", "voice_coherence", {
            "densities_per_1k": {"comma_per_1k": 50.0},
            "baseline_comparison": {"available": False, "reason": "CANNED-baseline empty"},
        }, "PC")
        return "punctuation_cadence_audit", env
    if kind == "cadence_available_string":
        env = _envelope("punctuation_cadence_audit", "voice_coherence", {
            "baseline_comparison": {"available": "false"},
        }, "PC")
        return "punctuation_cadence_audit", env
    if kind == "huge_integer_distance":
        env = canned_distance()
        env["results"]["overall"]["weighted_delta"] = 10 ** 309
        return "voice_distance", env
    if kind == "cadence_without_distance":
        env = _envelope("punctuation_cadence_audit", "voice_coherence", {
            "baseline_comparison": {"available": True},
        }, "PC")
        return "punctuation_cadence_audit", env
    if kind == "lone_surrogate_warning":
        # Reproduced RV-1 P1: the JSON escape decodes to a lone surrogate,
        # which used to crash the strict UTF-8 write of report.md.
        text = json.dumps(canned_distance()).replace(
            "CANNED-WARNING-VD", "CANNED-WARNING-VD \\ud800")
        assert "\\ud800" in text
        return "voice_distance", text
    if kind == "lone_surrogate_reason":
        return "voice_distance", '{"available": false, "reason": "\\udfff"}'
    if kind == "wrong_tool":
        # A valid-looking distance envelope from another producer.
        env = canned_distance()
        env["tool"] = "wrong_tool"
        return "voice_distance", env
    if kind == "wrong_surface":
        env = canned_fingerprint()
        env["task_surface"] = "voice_coherence"
        return "voice_fingerprint", env
    raise AssertionError(kind)


@pytest.mark.parametrize("kind", [
    "truncated_json", "results_not_object", "nan_distance", "bool_distance",
    "negative_window_count", "cadence_comparison_unavailable",
    "cadence_available_string", "huge_integer_distance", "cadence_without_distance",
    "lone_surrogate_warning", "lone_surrogate_reason", "wrong_tool", "wrong_surface",
])
def test_malformed_or_incomplete_envelope_is_absent_not_fatal(monkeypatch, corpus, kind):
    base, draft, out = corpus
    tool, payload = _broken(kind)
    fake = FakeRun(overrides={tool: payload})
    rc = _run(monkeypatch, fake, base, draft, "--out-dir", out)
    assert rc == 1
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["tools"][tool]["available"] is False
    assert sum(t["available"] for t in run["tools"].values()) == 2
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "**absent**" in report
    assert (out / f"{tool}.json").is_file()  # kept for diagnosis
    if kind == "cadence_comparison_unavailable":
        assert "CANNED-baseline empty" in report
    if kind.startswith("lone_surrogate"):
        assert "not valid Unicode" in report
    if kind == "wrong_tool":
        assert "came from tool 'wrong_tool'" in report
        assert "1.234" not in report  # its distance is not shown as a measurement
    if kind == "wrong_surface":
        assert ("expected tool 'voice_fingerprint' with surface "
                "'authorship_embedding'") in report


def test_report_states_cap_and_per_tool_baseline_counts(monkeypatch, corpus):
    base, draft, out = corpus
    (base / "README.md").write_text(_BASE_A, encoding="utf-8")
    rc = _run(monkeypatch, FakeRun(), base, draft, "--out-dir", out)
    assert rc == 0
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "(3 candidate .txt/.md files" in report
    assert f"Baseline files this tool used: {CANNED_FP_BASELINE_FILES} " in report
    # the real cadence tool skips README.md, so it reports 2 files
    cad = json.loads((out / "punctuation_cadence_audit.json").read_text(encoding="utf-8"))
    assert cad["baseline"]["n_files"] == 2
    assert "Baseline files this tool used: 2 " in report
    # the weighted-distance rules and the capped family are stated
    assert "counts at most 5.000 toward" in report and "Measured zeros count" in report
    assert "8.000 (capped at 5.000 in the weighted distance)" in report
    assert "0.988 (capped" not in report


def test_unknown_home_prefix_exits_2_before_any_tool(monkeypatch, corpus):
    import os
    base, draft, out = corpus
    # An unknown ~user leaves the path unexpanded, which pathlib reports
    # as RuntimeError; simulate that portably.
    monkeypatch.setattr(os.path, "expanduser", lambda p: p)
    fake = FakeRun()
    assert _run(monkeypatch, fake, base, "~nonexistent/draft.txt", "--out-dir", out) == 2
    assert fake.calls == []
    assert not out.exists()


@pytest.mark.parametrize("device", ["mps", "mps:0", " mps ", "MPS:0"])
def test_luar_mps_refused_before_launch(monkeypatch, corpus, capsys, device):
    base, draft, out = corpus
    fake = FakeRun()
    assert _run(monkeypatch, fake, base, draft, "--out-dir", out, "--device", device) == 2
    assert "--device cpu" in capsys.readouterr().err
    assert not fake.calls and not out.exists()
    assert _run(monkeypatch, fake, base, draft, "--out-dir", out,
                "--device", device, "--skip-fingerprint") == 0


def test_unicode_and_spaces_reach_real_launchers(monkeypatch, corpus):
    base, draft, out = corpus
    draft = draft.rename(draft.with_name("café 稿.txt"))
    out = out.with_name("résultats 01")
    assert _run(monkeypatch, FakeRun(), base, draft, "--out-dir", out) == 0
    assert str(draft.resolve()) in (out / "report.md").read_text(encoding="utf-8")


def test_draft_alias_in_baseline_is_refused(monkeypatch, corpus):
    base, draft, out = corpus
    alias = draft.with_name("alias.txt")
    try:
        alias.symlink_to(base / "a.txt")
    except OSError as exc:
        pytest.skip(f"symlinks unavailable: {exc}")
    fake = FakeRun()
    assert _run(monkeypatch, fake, base, alias, "--out-dir", out) == 2
    assert not fake.calls and not out.exists()


def test_output_resolution_failure_is_input_error(monkeypatch, corpus):
    base, draft, out = corpus
    resolve = Path.resolve

    def fail_output(path, *args, **kwargs):
        if path == out:
            raise OSError("cannot resolve output")
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", fail_output)
    fake = FakeRun()
    assert _run(monkeypatch, fake, base, draft, "--out-dir", out) == 2
    assert not fake.calls and not out.exists()


def test_embedded_heading_levels_shift_without_changing_standalone_text(monkeypatch, corpus):
    base, draft, out = corpus
    text = "# Title\n## Findings\n### Details\n#### Limits\nBody with # inside"
    fake = FakeRun(overrides={"explain": text})
    assert _run(monkeypatch, fake, base, draft, "--out-dir", out) == 0
    assert (out / "voice_distance.explain.txt").read_text(encoding="utf-8") == text
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "### Title\n#### Findings\n##### Details\n###### Limits\nBody with # inside" in report


def test_rejected_measure_omits_explanation_failure(monkeypatch, corpus):
    base, draft, out = corpus
    distance = canned_distance()
    distance["results"]["overall"]["weighted_delta"] = None
    fake = FakeRun(fail={"explain"}, overrides={"voice_distance": distance})
    assert _run(monkeypatch, fake, base, draft, "--out-dir", out) == 1
    report = (out / "report.md").read_text(encoding="utf-8")
    assert report.count("The plain-language explanation is missing") == 2
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert run["tools"]["voice_distance"]["explain"]["exit_code"] == 3


def test_explain_failure_is_reported_and_measure_stays(monkeypatch, corpus):
    base, draft, out = corpus
    fake = FakeRun(fail={"explain"})
    rc = _run(monkeypatch, fake, base, draft, "--out-dir", out)
    assert rc == 0
    report = (out / "report.md").read_text(encoding="utf-8")
    assert report.count("The plain-language explanation is missing: explain.py exited 3") == 3
    assert "0.812" in report


@pytest.mark.parametrize("case", [
    "missing_baseline", "empty_baseline", "missing_draft",
    "draft_in_baseline", "duplicate_text", "existing_out", "out_under_file",
])
def test_input_errors_exit_2_before_any_tool(monkeypatch, corpus, case):
    base, draft, out = corpus
    if case == "missing_baseline":
        base = base.parent / "nope"
    elif case == "empty_baseline":
        for p in base.iterdir():
            p.unlink()
        (base / "notes.json").write_text("{}", encoding="utf-8")
    elif case == "missing_draft":
        draft = draft.parent / "nope.txt"
    elif case == "draft_in_baseline":
        draft = base / "a.txt"
    elif case == "duplicate_text":
        (base / "copy.md").write_text("  " + _DRAFT.replace(" ", "\n", 3), encoding="utf-8")
    elif case == "existing_out":
        out.mkdir()  # even an empty existing folder is refused
    elif case == "out_under_file":
        blocker = out.parent / "a_file"
        blocker.write_text("x", encoding="utf-8")
        out = blocker / "out"
    fake = FakeRun()
    assert _run(monkeypatch, fake, base, draft, "--out-dir", out) == 2
    assert fake.calls == []


def test_cap_is_stated_when_no_family_is_capped(monkeypatch, corpus):
    base, draft, out = corpus
    env = canned_distance()
    del env["results"]["families"]["pos_ngrams"]
    rc = _run(monkeypatch, FakeRun(overrides={"voice_distance": env}),
              base, draft, "--out-dir", out)
    assert rc == 0
    report = (out / "report.md").read_text(encoding="utf-8")
    assert "counts at most 5.000 toward" in report
    assert "(capped at" not in report
