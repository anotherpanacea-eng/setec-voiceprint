"""Tests for ``binoculars_calibrate.py``.

Pure helpers tested directly against synthetic distributions; the
calibration pipeline tested end-to-end with a stubbed audit_fn so
no real LLM loads or backends are needed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_SCRIPTS = _HERE.parent
import binoculars_calibrate as cal  # noqa: E402


# ============================================================
# Pure helpers: _distributions, _compute_auc, _derive_thresholds
# ============================================================


def test_distributions_empty():
    d = cal._distributions([])
    assert d["n"] == 0
    assert d["mean"] is None


def test_distributions_singleton():
    d = cal._distributions([3.0])
    assert d["n"] == 1
    assert d["mean"] == 3.0
    assert d["median"] == 3.0
    assert d["std"] == 0.0


def test_distributions_mean_and_median():
    d = cal._distributions([1.0, 2.0, 3.0, 4.0, 5.0])
    assert d["n"] == 5
    assert abs(d["mean"] - 3.0) < 1e-9
    assert abs(d["median"] - 3.0) < 1e-9


def test_distributions_percentiles():
    d = cal._distributions([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0])
    assert abs(d["p05"] - 1.45) < 1e-6
    assert abs(d["p25"] - 3.25) < 1e-6
    assert abs(d["p75"] - 7.75) < 1e-6
    assert abs(d["p95"] - 9.55) < 1e-6


def test_compute_auc_identical_distributions_is_half():
    s = [(1.0, 0), (1.0, 0), (1.0, 1), (1.0, 1)]
    auc = cal._compute_auc(s)
    assert auc == 0.5


def test_compute_auc_cleanly_separable_is_one():
    """Positives all have score 0.5, negatives all have score 1.5.
    Per the lower-is-AI convention, AUC = 1.0."""
    s = [(0.5, 1), (0.5, 1), (1.5, 0), (1.5, 0)]
    auc = cal._compute_auc(s)
    assert auc == 1.0


def test_compute_auc_inverted_is_zero():
    """Positives at HIGHER scores → AUC = 0 (the inverted-polarity case)."""
    s = [(1.5, 1), (1.5, 1), (0.5, 0), (0.5, 0)]
    auc = cal._compute_auc(s)
    assert auc == 0.0


def test_compute_auc_empty_returns_none():
    assert cal._compute_auc([]) is None
    assert cal._compute_auc([(1.0, 0)]) is None
    assert cal._compute_auc([(1.0, 1)]) is None


def test_derive_thresholds_clean_separation():
    """Positives at 0.3-0.5, negatives at 1.0-1.5. Expect threshold-low
    pulled below the negative-class p01 (no negatives below it) and
    threshold-high near the positive median."""
    pos = [(0.3, 1), (0.4, 1), (0.5, 1)] * 20  # 60 positives
    neg = [(1.0, 0), (1.2, 0), (1.5, 0)] * 20  # 60 negatives
    derived = cal._derive_thresholds(
        pos + neg, fpr_target=0.01, target_tpr=0.5,
    )
    assert derived["low"] is not None
    assert derived["high"] is not None
    # threshold-low should be at or below 1.0 (the lowest negative).
    assert derived["low"] <= 1.0
    # threshold-high should be in the positive range.
    assert 0.3 <= derived["high"] <= 0.5


def test_derive_thresholds_recovers_target_fpr():
    """With 100 distinct negatives uniformly in [0, 1], fpr_target=0.05
    should put threshold-low at roughly the 5th percentile = 0.05."""
    pos = [(0.5, 1)] * 30
    neg = [(i / 99.0, 0) for i in range(100)]
    derived = cal._derive_thresholds(pos + neg, fpr_target=0.05, target_tpr=0.5)
    # The 5th-percentile index of 100 sorted values is index 5 = 5/99.
    assert abs(derived["low"] - 5.0 / 99.0) < 0.05


def test_derive_thresholds_diagnostic_metrics_computed():
    pos = [(0.3, 1), (0.4, 1), (0.5, 1)] * 20
    neg = [(1.0, 0), (1.2, 0), (1.5, 0)] * 20
    derived = cal._derive_thresholds(pos + neg, fpr_target=0.01, target_tpr=0.5)
    assert derived["tpr_at_low"] is not None
    assert derived["fpr_at_high"] is not None
    assert derived["indeterminate_rate"] is not None


def test_false_positive_rate_is_the_share_of_negatives_read_as_ai():
    pos = [(0.1 * i, 1) for i in range(10)]
    neg = [(1.0 + 0.1 * i, 0) for i in range(10)]
    derived = cal._derive_thresholds(pos + neg, fpr_target=0.2, target_tpr=0.9)
    assert derived["fpr_at_low"] == 0.2
    assert derived["negatives_above_high"] == 1.0


def test_calibrate_flags_scores_from_two_versions(tmp_path):
    files = _make_text_files(tmp_path, 80)
    manifest = _make_manifest(tmp_path, [
        {"path": str(f), "ai_status": "ai_generated" if i % 2 else "pre_ai_human"}
        for i, f in enumerate(files)
    ])
    calls = []

    def audit_fn(text, scorer, observer, score_version):
        calls.append(text)
        n = len(calls)
        # Overlapping scores, so the two thresholds are in a usable order.
        return {"perplexity_ratio": n / 80 if n % 2 == 0 else 0.05 if n == 1 else 0.9 + n / 80,
                "score_version": "v1" if n <= 10 else "v2"}

    results = cal.calibrate(
        manifest_path=manifest, scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"}, negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    assert results["score_version"] == "mixed"
    assert any("v1 x10, v2 x70" in c for c in results["caveats"])
    report = cal.render_markdown(cal.compose_envelope(manifest_path=manifest, results=results))
    assert results["derived_thresholds"]["low"] < results["derived_thresholds"]["high"]
    assert all(results["gates"].values())
    assert "To use these thresholds" not in report
    assert "different score versions" in report and "degenerate threshold layout" not in report


@pytest.mark.parametrize("kept", (True, False))
def test_score_version_comes_from_the_scores_that_were_kept(tmp_path, kept):
    manifest = _resume_fixture(tmp_path)
    calls: list[str] = []

    def audit_fn(text, scorer, observer, score_version):
        calls.append(text)
        if len(calls) == 1 or not kept:
            return {"perplexity_ratio": None, "score_version": "v1"}
        return {"perplexity_ratio": len(calls) / 60, "score_version": "v2"}

    assert _calibrate(manifest, audit_fn)["score_version"] == ("v2" if kept else None)


def test_derive_thresholds_no_positives_returns_none():
    derived = cal._derive_thresholds([(1.0, 0)] * 30, fpr_target=0.01, target_tpr=0.5)
    assert derived["low"] is None
    assert derived["high"] is None


# ============================================================
# Gates + caveats
# ============================================================


def test_gates_polarity_correct_when_pos_mean_below_neg_mean():
    g = cal._evaluate_gates(
        pos_count=40, neg_count=40, auc=0.85,
        pos_mean=0.5, neg_mean=1.5,
    )
    assert g["polarity_correct"] is True


def test_gates_polarity_incorrect_when_pos_mean_above_neg_mean():
    g = cal._evaluate_gates(
        pos_count=40, neg_count=40, auc=0.85,
        pos_mean=1.5, neg_mean=0.5,
    )
    assert g["polarity_correct"] is False


def test_gates_sample_size_floor():
    g_few_pos = cal._evaluate_gates(
        pos_count=5, neg_count=40, auc=0.9,
        pos_mean=0.5, neg_mean=1.5,
    )
    assert g_few_pos["sufficient_positives"] is False
    g_few_neg = cal._evaluate_gates(
        pos_count=40, neg_count=5, auc=0.9,
        pos_mean=0.5, neg_mean=1.5,
    )
    assert g_few_neg["sufficient_negatives"] is False


def test_gates_auc_floor():
    g_low = cal._evaluate_gates(
        pos_count=40, neg_count=40, auc=0.55,
        pos_mean=0.5, neg_mean=1.5,
    )
    assert g_low["auc_sufficient"] is False
    g_high = cal._evaluate_gates(
        pos_count=40, neg_count=40, auc=0.85,
        pos_mean=0.5, neg_mean=1.5,
    )
    assert g_high["auc_sufficient"] is True


def test_caveats_fire_on_each_gate_failure():
    gates = {
        "polarity_correct": False,
        "sufficient_positives": False,
        "sufficient_negatives": False,
        "auc_sufficient": False,
    }
    cavs = cal._build_caveats(
        gates=gates, pos_count=5, neg_count=5, auc=0.4,
        derived={"low": None, "high": None},
    )
    assert any("polarity_inverted" in c for c in cavs)
    assert any("insufficient_positives" in c for c in cavs)
    assert any("insufficient_negatives" in c for c in cavs)
    assert any("low_auc" in c for c in cavs)


def test_caveats_quiet_when_all_gates_pass():
    gates = {
        "polarity_correct": True,
        "sufficient_positives": True,
        "sufficient_negatives": True,
        "auc_sufficient": True,
    }
    cavs = cal._build_caveats(
        gates=gates, pos_count=50, neg_count=50, auc=0.85,
        derived={"low": 0.5, "high": 1.0},
    )
    assert cavs == []


def test_caveats_degenerate_thresholds_when_low_ge_high():
    gates = {
        "polarity_correct": True,
        "sufficient_positives": True,
        "sufficient_negatives": True,
        "auc_sufficient": True,
    }
    cavs = cal._build_caveats(
        gates=gates, pos_count=50, neg_count=50, auc=0.7,
        derived={"low": 1.0, "high": 0.5},  # inverted: low > high
    )
    assert any("degenerate_thresholds" in c for c in cavs)


# ============================================================
# Manifest loading
# ============================================================


def _make_manifest(tmp_path: Path, entries: list[dict]) -> Path:
    p = tmp_path / "manifest.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return p


def test_load_manifest_skips_empty_lines(tmp_path):
    p = tmp_path / "manifest.jsonl"
    p.write_text('{"a": 1}\n\n{"b": 2}\n\n')
    entries = cal._load_manifest(p)
    assert len(entries) == 2


def test_load_manifest_errors_on_malformed_json(tmp_path):
    p = tmp_path / "manifest.jsonl"
    p.write_text("not json\n")
    with pytest.raises(ValueError, match="line 1"):
        cal._load_manifest(p)


# ============================================================
# calibrate() end-to-end with stubbed audit_fn
# ============================================================


class StubBackend:
    def __init__(self, model_id: str):
        self.model_id = model_id

    def identifier_block(self):
        return {"id": self.model_id, "alias": self.model_id, "method": "stub",
                "revision": None, "dtype_requested": "auto"}


def _make_text_files(tmp_path: Path, count: int) -> list[Path]:
    """Make ``count`` tiny text files; return their paths."""
    paths = []
    for i in range(count):
        p = tmp_path / f"text_{i}.txt"
        p.write_text(f"text content {i}\n")
        paths.append(p)
    return paths


def test_calibrate_assembles_scores_per_label(tmp_path):
    """Stub audit_fn returns fixed scores per (ai_status); calibrate
    aggregates them and exposes per-label distributions."""
    files = _make_text_files(tmp_path, 80)
    entries = []
    for i, f in enumerate(files):
        entries.append({
            "path": str(f),
            "ai_status": "ai_generated" if i < 40 else "pre_ai_human",
        })
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        # AI-likely → low score (0.5), human-likely → high score (1.5).
        score = 0.5 if "0\n" not in text else 0.5
        # Actually deterministic by file index: use len to vary.
        # Encoded via the path number — extract from text.
        idx = int(text.split()[2])  # "text content N"
        return {
            "perplexity_ratio": 0.5 if idx < 40 else 1.5,
            "score_version": "perplexity_ratio_v1",
        }

    scorer = StubBackend("scorer")
    observer = StubBackend("observer")
    results = cal.calibrate(
        manifest_path=manifest,
        scorer=scorer, observer=observer,
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    assert results["n_entries_scored"] == 80
    assert results["n_positives"] == 40
    assert results["n_negatives"] == 40
    assert results["distributions"]["positive"]["mean"] == 0.5
    assert results["distributions"]["negative"]["mean"] == 1.5
    assert results["auc"] == 1.0  # cleanly separable
    assert results["gates"]["polarity_correct"] is True
    assert results["gates"]["auc_sufficient"] is True


def test_calibrate_records_score_version_from_audit(tmp_path):
    files = _make_text_files(tmp_path, 30)
    entries = [
        {"path": str(f), "ai_status": "ai_generated"}
        for f in files
    ]
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        return {
            "perplexity_ratio": 0.5,
            "score_version": "binoculars_cross_perplexity_v2",
        }

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    assert results["score_version"] == "binoculars_cross_perplexity_v2"


def test_calibrate_skips_unlabelled_entries(tmp_path):
    files = _make_text_files(tmp_path, 5)
    entries = [
        {"path": str(files[0]), "ai_status": "ai_generated"},
        {"path": str(files[1]), "ai_status": "pre_ai_human"},
        {"path": str(files[2]), "ai_status": "mixed_authorship"},  # unlabelled
        {"path": str(files[3]), "ai_status": None},  # unlabelled
        {"path": str(files[4]), "ai_status": "unknown"},  # unlabelled
    ]
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        return {"perplexity_ratio": 1.0, "score_version": "v1"}

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    assert results["n_entries_scored"] == 2  # only labelled ones
    assert any("skipped_unlabelled_entries:3" in c for c in results["caveats"])


def test_calibrate_skips_missing_path(tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "nonexistent.txt"), "ai_status": "ai_generated"},
    ])

    def audit_fn(text, scorer, observer, score_version):
        return {"perplexity_ratio": 1.0, "score_version": "v1"}

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    assert results["n_entries_scored"] == 0
    assert any("skipped_missing_path" in c for c in results["caveats"])


def test_calibrate_skips_score_failures(tmp_path):
    files = _make_text_files(tmp_path, 5)
    entries = [
        {"path": str(f), "ai_status": "ai_generated"}
        for f in files
    ]
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        # All scores are None → all skipped.
        return {"perplexity_ratio": None, "score_version": "v1"}

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    assert results["n_entries_scored"] == 0
    assert any("skipped_score_failed:5" in c for c in results["caveats"])


def test_calibrate_max_entries_subsamples(tmp_path):
    files = _make_text_files(tmp_path, 100)
    entries = [
        {"path": str(f), "ai_status": "ai_generated" if i < 50 else "pre_ai_human"}
        for i, f in enumerate(files)
    ]
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        return {"perplexity_ratio": 1.0, "score_version": "v1"}

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        max_entries=20,
        audit_fn=audit_fn,
    )
    assert results["n_entries_scored"] == 20


# ============================================================
# Envelope + markdown
# ============================================================


def _make_full_results(tmp_path, n_pos=40, n_neg=40):
    """Build a clean fixture that:
    - passes all four discipline gates (polarity, sample-size, AUC),
    - produces non-degenerate thresholds (low < high),
    so the "all gates pass" rendering path is exercised.

    Distributions overlap (necessary for threshold-low < threshold-high
    given my percentile-of-class formula) but polarity is correct (pos
    mean < neg mean) and AUC stays well above 0.6.
    Positives: linspace(0.3, 1.0); negatives: linspace(0.5, 1.5)."""
    files = _make_text_files(tmp_path, n_pos + n_neg)
    entries = []
    for i, f in enumerate(files):
        entries.append({
            "path": str(f),
            "ai_status": "ai_generated" if i < n_pos else "pre_ai_human",
        })
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        idx = int(text.split()[2])
        if idx < n_pos:
            # Positives spread 0.3 to 1.0.
            score = 0.3 + 0.7 * (idx / max(1, n_pos - 1))
        else:
            j = idx - n_pos
            # Negatives spread 0.5 to 1.5.
            score = 0.5 + 1.0 * (j / max(1, n_neg - 1))
        return {
            "perplexity_ratio": score,
            "score_version": "binoculars_cross_perplexity_v2",
        }

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("scorer-model"),
        observer=StubBackend("observer-model"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    return manifest, results


def test_envelope_has_required_fields(tmp_path):
    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    assert envelope["schema_version"] == "1.0"
    assert envelope["task_surface"] == "calibration"
    assert envelope["tool"] == "binoculars_calibrate"
    assert envelope["available"] is True
    assert envelope["claim_license"]["task_surface"] == "calibration"


def test_envelope_records_model_pair_and_score_version_in_comparison_set(tmp_path):
    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    cs = envelope["claim_license"]["comparison_set"]
    assert cs["scorer_model"] == "scorer-model"
    assert cs["observer_model"] == "observer-model"
    assert cs["score_version"] == "binoculars_cross_perplexity_v2"


def test_envelope_includes_hans_reference(tmp_path):
    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    refs = envelope["claim_license"]["references"]
    assert any("Hans et al. 2024" in r for r in refs)


@pytest.mark.parametrize("requested,aligned,replay", [
    ("v1", True, "v1"), ("v2", False, "v1"), ("v2", True, "v2"), ("auto", True, "v2"),
])
def test_operator_command_round_trips_on_cold_and_resumed_runs(
    tmp_path, monkeypatch, capsys, requested, aligned, replay,
):
    """Run both parsers. Four decimal places used to turn a tie into a false positive."""
    import math
    import shlex

    low, high = 0.500061, 0.500079
    left, right = "toy/a model's $name", "--other"
    scores = [0.4] * 19 + [high] * 4 + [0.52] * 17 + [low] + [0.9] * 39
    files = _make_text_files(tmp_path, len(scores))
    manifest = _make_manifest(tmp_path, [
        {"path": str(f), "ai_status": "ai_generated" if i < 40 else "human"}
        for i, f in enumerate(files)
    ])

    class Backend:
        def __init__(self, model_id, revision, dtype):
            self.model_id, self.revision, self.dtype = model_id, revision, dtype

        def identifier_block(self):
            return {"id": self.model_id, "revision": self.revision, "dtype_requested": self.dtype}

        def score_text(self, text):
            i = int(text.split()[2])
            return [scores[i]] if self.model_id == left else [1.0]

        def tokenizer_identity(self):
            return {"tokenizer_class": "toy", "vocab_size": 2,
                    "vocab_sha256": "shared" if aligned else self.model_id}

        def score_text_with_distributions(self, text):
            # A uniform two-token distribution gives a denominator of ln(2).
            mismatch = self.model_id == right and text.startswith("fallback")
            return self.score_text(text), [[-math.log(2)] * 2], [0, int(mismatch)]

    monkeypatch.setattr(cal.bin_audit, "SurprisalBackend", Backend)
    cache, md = tmp_path / "checkpoint.json", tmp_path / "calibration.md"
    args = [
        str(manifest), f"--scorer={left}", f"--observer={right}",
        "--scorer-revision", "one", "--observer-revision", "two",
        "--surprisal-dtype", "fp32", "--score-version", requested,
        "--scores-cache", str(cache), "--out-md", str(md),
        "--out", str(tmp_path / "calibration.json"),
    ]
    target = tmp_path / "probe.txt"
    for resumed in (0, 80, 79):
        if resumed == 79:
            saved = json.loads(cache.read_text(encoding="utf-8"))
            saved["scored"].popitem()
            cache.write_text(json.dumps(saved), encoding="utf-8")
        assert cal.main(args + (["--resume"] if resumed else [])) == 0
        assert f"{resumed} resumed" in capsys.readouterr().err
        report = md.read_text(encoding="utf-8")
        assert str(low) in report and str(high) in report
        command = report.split("```")[1].replace("\\\n", " ")
        words = shlex.split(command)
        assert words[:3] == ["python3", "binoculars_audit.py", "TARGET.txt"]
        assert f"--score-version={replay}" in words
        version = cal.bin_audit.SCORE_VERSION_V2 if replay == "v2" else cal.bin_audit.SCORE_VERSION_V1
        saved_report = json.loads((tmp_path / "calibration.json").read_text(encoding="utf-8"))
        derived = saved_report["results"]["derived_thresholds"]
        flags = []
        for f in files:
            assert cal.bin_audit.main([str(f), *words[3:], "--json"]) == 0
            evidence = json.loads(capsys.readouterr().out)["results"]
            assert evidence["score_version"] == version
            flags.append(evidence["verdict_band"] == "ai_likely")
        assert sum(flags[:40]) / 40 == derived["tpr_at_low"] == 19 / 40
        assert sum(flags[40:]) / 40 == derived["fpr_at_low"] == 0
        probes = [math.nextafter(low, 0), low, (low + high) / 2, high, math.nextafter(high, 1)]
        for s, band in zip(probes, ["ai_likely"] + ["indeterminate"] * 3 + ["human_likely"]):
            target.write_text(f"probe score {len(scores)}")
            scores.append(s)
            rendered = tmp_path / "probe.md"
            assert cal.bin_audit.main([str(target), *words[3:], "--json", "--out-md", str(rendered)]) == 0
            assert "low=0.500061, high=0.500079" in rendered.read_text(encoding="utf-8")
            result = json.loads(capsys.readouterr().out)["results"]
            assert result["thresholds"] == {"low": low, "high": high}
            assert result["verdict_band"] == band
            assert result["score_version"] == version
            for role, model, rev in [("scorer", left, "one"), ("observer", right, "two")]:
                assert result[role]["model_id"] == model
                assert result[role]["revision"] == rev
                assert result[role]["identifier_block"]["dtype_requested"] == "fp32"

        if replay == "v2":
            target.write_text("fallback score 0")
            assert cal.bin_audit.main([str(target), *words[3:], "--json"]) == 0
            fallback = json.loads(capsys.readouterr().out)["results"]
            assert fallback["score_version"] == cal.bin_audit.SCORE_VERSION_V1
            assert fallback["verdict_band"] == "uncalibrated"
            assert "v2_thresholds_withheld_on_v1_fallback" in fallback["caveats"]


def test_replay_uses_only_contributing_versions(tmp_path):
    files = _make_text_files(tmp_path, 81)
    manifest = _make_manifest(tmp_path, [
        {"path": str(f), "ai_status": "ai_generated" if i <= 40 else "human"}
        for i, f in enumerate(files)
    ])

    def score(text, *_):
        i = int(text.split()[2])
        if i == 0:
            return {"perplexity_ratio": None, "score_version": cal.bin_audit.SCORE_VERSION_V1}
        ratio = i / 40 if i <= 40 else 0.4 + (i - 41) / 40
        return {"perplexity_ratio": ratio, "score_version": cal.bin_audit.SCORE_VERSION_V2}

    results = cal.calibrate(
        manifest_path=manifest, scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"}, negative_statuses={"human"}, audit_fn=score,
    )
    assert results["score_version"] == cal.bin_audit.SCORE_VERSION_V2
    report = cal.render_markdown(cal.compose_envelope(manifest_path=manifest, results=results))
    assert "--score-version=v2" in report
    assert "--scorer-revision" not in report and "--observer-revision" not in report


def test_replay_requires_consistent_settings_and_scores(tmp_path):
    import copy

    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    assert "python3 binoculars_audit.py" in cal.render_markdown(envelope)
    for path, value, reason in [
        (("score_version",), "unknown", "unknown score version"),
        (("per_entry_scores", 0, "score_version"), None, "inconsistent score versions"),
        (("per_entry_scores", 0, "score_version"), cal.bin_audit.SCORE_VERSION_V1, "inconsistent score versions"),
        (("observer", "identifier_block", "id"), "different", "inconsistent observer identity"),
        (("scorer", "identifier_block", "dtype_requested"), "fp16", "requested precision"),
        (("observer", "identifier_block", "revision"), "broken\nrevision", "cannot render --observer-revision"),
        (("derived_thresholds", "high"), float("inf"), "degenerate threshold layout"),
        (("gates", "sufficient_negatives"), False, "Replay withheld because of sufficient_negatives"),
    ]:
        # Mutate an existing report, since the schema rejects nonfinite values on creation.
        changed = copy.deepcopy(envelope)
        obj = changed["results"]
        for k in path[:-1]:
            obj = obj[k]
        obj[path[-1]] = value
        md = cal.render_markdown(changed)
        assert "INSPECTION ONLY" in md and "python3 binoculars_audit.py" not in md, path
        assert reason in md, path


def test_markdown_has_expected_sections(tmp_path):
    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    md = cal.render_markdown(envelope)
    assert "# Binoculars Threshold Calibration" in md
    assert "## Score distributions" in md
    assert "## Derived thresholds" in md
    assert "## Discipline gates" in md
    assert "## Caveats" in md
    assert "## Claim license" in md


def test_markdown_includes_threshold_replay_snippet(tmp_path):
    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    md = cal.render_markdown(envelope)
    # When thresholds are derived, the markdown shows a
    # copy-pasteable invocation of binoculars_audit.py.
    assert "binoculars_audit.py" in md
    assert "--threshold-low" in md
    assert "--threshold-high" in md


def test_markdown_renders_gate_pass_fail_markers(tmp_path):
    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    md = cal.render_markdown(envelope)
    # Gates pass → check mark; we have a clean fixture so all pass.
    assert "✓" in md


# ============================================================
# Polarity-inversion gate
# ============================================================


def test_polarity_inverted_fixture_flags_caveat(tmp_path):
    """A fixture where AI scores HIGHER than humans (the inverted-
    polarity case) must flag `polarity_inverted` in caveats."""
    files = _make_text_files(tmp_path, 80)
    entries = []
    for i, f in enumerate(files):
        entries.append({
            "path": str(f),
            "ai_status": "ai_generated" if i < 40 else "pre_ai_human",
        })
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        idx = int(text.split()[2])
        # INVERTED: positives at HIGHER scores.
        return {
            "perplexity_ratio": 1.5 if idx < 40 else 0.5,
            "score_version": "v1",
        }

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("s"), observer=StubBackend("o"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    assert results["gates"]["polarity_correct"] is False
    assert any("polarity_inverted" in c for c in results["caveats"])


# ============================================================
# Input validation (PR #115 P2 review fix)
# ============================================================


def test_calibrate_rejects_fpr_target_above_one(tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "x.txt"), "ai_status": "ai_generated"},
    ])
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(ValueError, match="fpr_target must be in"):
        cal.calibrate(
            manifest_path=manifest,
            scorer=StubBackend("s"), observer=StubBackend("o"),
            positive_statuses={"ai_generated"},
            negative_statuses={"pre_ai_human"},
            fpr_target=2.0,
            audit_fn=lambda t, s, o, sv: {"perplexity_ratio": 1.0, "score_version": "v1"},
        )


def test_calibrate_rejects_fpr_target_below_zero(tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "x.txt"), "ai_status": "ai_generated"},
    ])
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(ValueError, match="fpr_target must be in"):
        cal.calibrate(
            manifest_path=manifest,
            scorer=StubBackend("s"), observer=StubBackend("o"),
            positive_statuses={"ai_generated"},
            negative_statuses={"pre_ai_human"},
            fpr_target=-0.1,
            audit_fn=lambda t, s, o, sv: {"perplexity_ratio": 1.0, "score_version": "v1"},
        )


def test_calibrate_rejects_target_tpr_above_one(tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "x.txt"), "ai_status": "ai_generated"},
    ])
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(ValueError, match="target_tpr must be in"):
        cal.calibrate(
            manifest_path=manifest,
            scorer=StubBackend("s"), observer=StubBackend("o"),
            positive_statuses={"ai_generated"},
            negative_statuses={"pre_ai_human"},
            target_tpr=1.5,
            audit_fn=lambda t, s, o, sv: {"perplexity_ratio": 1.0, "score_version": "v1"},
        )


def test_calibrate_rejects_target_tpr_below_zero(tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "x.txt"), "ai_status": "ai_generated"},
    ])
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(ValueError, match="target_tpr must be in"):
        cal.calibrate(
            manifest_path=manifest,
            scorer=StubBackend("s"), observer=StubBackend("o"),
            positive_statuses={"ai_generated"},
            negative_statuses={"pre_ai_human"},
            target_tpr=-1.0,
            audit_fn=lambda t, s, o, sv: {"perplexity_ratio": 1.0, "score_version": "v1"},
        )


def test_calibrate_rejects_empty_positive_statuses(tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "x.txt"), "ai_status": "ai_generated"},
    ])
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(ValueError, match="positive_statuses must be non-empty"):
        cal.calibrate(
            manifest_path=manifest,
            scorer=StubBackend("s"), observer=StubBackend("o"),
            positive_statuses=set(),
            negative_statuses={"pre_ai_human"},
            audit_fn=lambda t, s, o, sv: {"perplexity_ratio": 1.0, "score_version": "v1"},
        )


def test_calibrate_rejects_empty_negative_statuses(tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "x.txt"), "ai_status": "ai_generated"},
    ])
    (tmp_path / "x.txt").write_text("x")
    with pytest.raises(ValueError, match="negative_statuses must be non-empty"):
        cal.calibrate(
            manifest_path=manifest,
            scorer=StubBackend("s"), observer=StubBackend("o"),
            positive_statuses={"ai_generated"},
            negative_statuses=set(),
            audit_fn=lambda t, s, o, sv: {"perplexity_ratio": 1.0, "score_version": "v1"},
        )


def test_calibrate_accepts_boundary_zero_and_one():
    """fpr_target=0 and target_tpr=1 are degenerate but valid rates.
    The script accepts them (operator's call); only out-of-range
    values are rejected."""
    # No manifest read needed; expect ValueError if rejected, no
    # error otherwise. Use a tmp manifest path that won't be read
    # since the boundary check happens first.
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        manifest = tdp / "manifest.jsonl"
        manifest.write_text("")  # empty manifest is OK; no entries
        # No raise on boundary values.
        cal.calibrate(
            manifest_path=manifest,
            scorer=StubBackend("s"), observer=StubBackend("o"),
            positive_statuses={"ai_generated"},
            negative_statuses={"pre_ai_human"},
            fpr_target=0.0,
            target_tpr=1.0,
            audit_fn=lambda t, s, o, sv: {"perplexity_ratio": 1.0, "score_version": "v1"},
        )


# ============================================================
# Provisional-threshold rendering (PR #115 P1 review fix)
# ============================================================


def test_markdown_emits_inspection_only_block_when_gates_fail(tmp_path):
    """When any discipline gate fails, the markdown must NOT render
    the copy-pasteable `binoculars_audit.py --threshold-low X
    --threshold-high Y` recommendation. It should emit an
    inspection-only block with explicit refusal language naming
    which gates failed.

    Fixture: small samples (8 each) → sufficient_positives /
    sufficient_negatives gates fail."""
    files = _make_text_files(tmp_path, 16)
    entries = [
        {"path": str(f), "ai_status": "ai_generated" if i < 8 else "pre_ai_human"}
        for i, f in enumerate(files)
    ]
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        idx = int(text.split()[2])
        return {
            "perplexity_ratio": 0.5 if idx < 8 else 1.5,
            "score_version": "v1",
        }

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("scorer"), observer=StubBackend("observer"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    md = cal.render_markdown(envelope)

    # The recommendation form must NOT appear.
    assert "To use these thresholds in subsequent audits" not in md
    # The inspection-only form MUST appear with refusal language.
    assert "INSPECTION ONLY" in md
    assert "DO NOT pass these" in md
    # The failing gate is named.
    assert "sufficient_positives" in md or "sufficient_negatives" in md


def test_markdown_emits_inspection_only_block_on_polarity_inversion(tmp_path):
    """Polarity-inverted fixture (gates report polarity_correct=False)
    must also surface as inspection-only."""
    files = _make_text_files(tmp_path, 80)
    entries = [
        {"path": str(f), "ai_status": "ai_generated" if i < 40 else "pre_ai_human"}
        for i, f in enumerate(files)
    ]
    manifest = _make_manifest(tmp_path, entries)

    def audit_fn(text, scorer, observer, score_version):
        idx = int(text.split()[2])
        # INVERTED: positives at HIGHER scores.
        return {
            "perplexity_ratio": 1.5 if idx < 40 else 0.5,
            "score_version": "v1",
        }

    results = cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("scorer"), observer=StubBackend("observer"),
        positive_statuses={"ai_generated"},
        negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn,
    )
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    md = cal.render_markdown(envelope)
    assert "To use these thresholds in subsequent audits" not in md
    assert "INSPECTION ONLY" in md
    assert "polarity_correct" in md


def test_markdown_emits_recommendation_block_when_all_gates_pass(tmp_path):
    """Sanity: with the clean fixture (≥30 per class, separable
    distributions, polarity correct, high AUC), the recommendation
    form is rendered."""
    manifest, results = _make_full_results(tmp_path)
    envelope = cal.compose_envelope(manifest_path=manifest, results=results)
    md = cal.render_markdown(envelope)
    assert "To use these thresholds in subsequent audits" in md
    assert "INSPECTION ONLY" not in md


# ============================================================
# CLI smoke
# ============================================================


def test_cli_returns_one_on_missing_manifest(tmp_path):
    rc = cal.main([str(tmp_path / "missing.jsonl")])
    assert rc == 1


def test_cli_returns_three_on_backend_construction_failure(monkeypatch, tmp_path):
    manifest = _make_manifest(tmp_path, [
        {"path": str(tmp_path / "x.txt"), "ai_status": "ai_generated"},
    ])
    (tmp_path / "x.txt").write_text("x")

    def failing_init(self, *args, **kwargs):
        raise cal.bin_audit.SurprisalBackendError("simulated load fail")

    monkeypatch.setattr(cal.bin_audit.SurprisalBackend, "__init__", failing_init)
    rc = cal.main([str(manifest)])
    assert rc == 3

# A passage-deduped manifest (rows carrying the spec-36 `passage_dedup` marker).
_GUARD_MARKED_ROWS = [
    {"id": "docA#p0000",
     "text": "The harbor lights came on one at a time along the western pier while the last of the fishing boats turned home tonight.",
     "passage_dedup": {"source_doc_id": "docA", "ordinal": 0}},
    {"id": "docB#p0000",
     "text": "Quantum entanglement continues to defy ordinary intuition about locality and separability in ways that still puzzle working physicists today somehow.",
     "passage_dedup": {"source_doc_id": "docB", "ordinal": 0}},
    {"id": "docC#p0000",
     "text": "Parliament debated the contentious measure for many hours before adjourning without any clear resolution late that long gray winter evening.",
     "passage_dedup": {"source_doc_id": "docC", "ordinal": 0}},
]


# --- spec 36: the pool guard must NOT creep onto this calibration set -------
#
# Contract 17 (negative control). binoculars_calibrate defines its own
# `_load_manifest`, so it matches the coverage sweep's loader pattern — but it
# loads a LABELED EVAL SET for calibration scoring, not a diversity pool. It must
# keep accepting a passage-deduped manifest.

def test_pool_guard_does_not_creep_onto_the_calibration_set(tmp_path):
    import pool_guard  # type: ignore

    m = tmp_path / "marked.jsonl"
    rows = [dict(r, ai_status="pre_ai_human") for r in _GUARD_MARKED_ROWS]
    m.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    assert len(pool_guard.scan_manifest_for_passage_dedup(m)) == 3
    entries = cal._load_manifest(m)
    assert [e["id"] for e in entries] == [r["id"] for r in rows]
    assert "pool_guard" not in (Path(cal.__file__).read_text(encoding="utf-8"))


# ============================================================
# Long-running surface: checkpoint + --resume (AGENTS.md belt/suspenders/buttons)
# ============================================================


class _HostHang(Exception):
    """Stands in for a kill or host hang partway through scoring."""


def _resume_fixture(tmp_path: Path, n: int = 60):
    files = _make_text_files(tmp_path, n)
    manifest = _make_manifest(tmp_path, [
        {"path": str(f), "ai_status": "ai_generated" if i % 2 else "pre_ai_human"}
        for i, f in enumerate(files)
    ])
    return manifest


def _scored_audit(calls: list[str], *, hang_after: int | None = None):
    def audit_fn(text, scorer, observer, score_version):
        if hang_after is not None and len(calls) >= hang_after:
            raise _HostHang()
        calls.append(text)
        idx = int(text.split()[2])
        ratio = None if idx == 7 else (0.4 + 0.01 * idx if idx % 2 else 1.2 + 0.01 * idx)
        return {"perplexity_ratio": ratio, "score_version": "perplexity_ratio_v1"}
    return audit_fn


def _calibrate(manifest, audit_fn, **kw):
    return cal.calibrate(
        manifest_path=manifest,
        scorer=StubBackend("scorer"), observer=kw.pop("observer", StubBackend("observer")),
        positive_statuses={"ai_generated"}, negative_statuses={"pre_ai_human"},
        audit_fn=audit_fn, **kw,
    )


@pytest.mark.parametrize("literal,status", [
    ("1", "ai_generated"), ('" 1 "', "ai_generated_from_outline"), ("1.0", "ai_edited"),
    ("0", "pre_ai_human"), ('" 0 "', "human"),
    ("true", "unknown"), ("false", "unknown"), ("null", "unknown"),
    ("-1", "unknown"), ("1.5", "unknown"), ('"01"', "unknown"), ('"1.0"', "unknown"),
    ('"private-token"', "unknown"), ("[]", "unknown"), ("{}", "unknown"),
    ("1e-400", "unknown"), ("1.00000000000000001", "unknown"),
])
def test_mage_rejects_invalid_or_contradictory_explicit_label(tmp_path, literal, status):
    manifest = tmp_path / "test.jsonl"
    row = '{"source":" MaGe ","ai_status":"%s","notes":{"label":%s}}' % (status, literal)
    manifest.write_bytes(b"{}\r\n\r\n" + row.encode())
    with pytest.raises(ValueError, match="line 3") as caught:
        _calibrate(manifest, _scored_audit([]))
    message = str(caught.value)
    assert "MAGE" in message and "rebuild" in message.lower() and "private-token" not in message


def test_loader_keeps_legacy_line_breaks_and_whitespace(tmp_path):
    manifest = tmp_path / "example.jsonl"
    manifest.write_bytes('{"item":1}\r\v\f\r{"item":2}\xa0\r\n{"item":3}\n'.encode())
    assert cal._load_manifest(manifest) == [{"item": 1}, {"item": 2}, {"item": 3}]
    manifest.write_bytes(b"{}\r\rnull")
    with pytest.raises(ValueError, match="line 3"):
        cal._load_manifest(manifest)


@pytest.mark.parametrize("row", [
    pytest.param(b'{"source":"mage","notes":{"label":' + b"1" * 5000 + b'}}', id="huge-label"),
    b'{"source":"mage","source":"other"}', b'{"notes":{"label":1,"label":0}}',
    b'{"source":"mage","ai_status":[]}', b'{"notes":{"label":NaN}}',
    b'{"private-token":', b'null', b'[]', b'# not JSON', b'\xff',
])
def test_binoculars_refuses_ambiguous_or_malformed_rows(tmp_path, row):
    manifest = tmp_path / "test.jsonl"
    manifest.write_bytes(b"{}\n\n" + row + b"\n")
    with pytest.raises(ValueError, match="line 3") as caught:
        _calibrate(manifest, _scored_audit([]))
    assert "private-token" not in str(caught.value)


@pytest.mark.parametrize("status,positive,negative,label", [
    ("custom", "custom", "human", 1), ("custom", "ai_generated", "custom", 0),
    ("both", "both", "both", 0), ("both", "both", "both", 1),
    ("ai_generated", "custom", "ai_generated", 0), ("human", "human", "custom", 1),
])
def test_mage_checks_both_configured_classes(tmp_path, status, positive, negative, label):
    manifest = _make_manifest(tmp_path, [
        {"source": "mage", "ai_status": status, "notes": {"label": label}},
    ])
    with pytest.raises(ValueError, match="MAGE"):
        cal.calibrate(manifest_path=manifest, scorer=StubBackend("left"),
                      observer=StubBackend("right"), positive_statuses={positive},
                      negative_statuses={negative}, audit_fn=_scored_audit([]))


def test_mage_valid_and_unrelated_rows_keep_their_original_classes(tmp_path):
    files = _make_text_files(tmp_path, 9)
    entries = [
        {"source": "mage", "ai_status": "custom", "notes": {"label": 0.0}},
        {"source": "mage", "ai_status": "human", "notes": {"label": " 1 "}},
        {"source": "mage", "ai_status": "human", "notes": {"label": 1.0}},
        {"source": "mage", "ai_status": "custom", "notes": {"label": " 0 "}},
        {"source": "mage", "ai_status": "custom", "notes": {}},
        {"source": "mage", "ai_status": "human", "notes": "legacy"},
        {"source": "other", "ai_status": "custom", "notes": {"label": False}},
        {"ai_status": "human", "notes": {"label": 0}},
        {"source": "mage", "ai_status": "unknown", "notes": {"label": 1}},
    ]
    manifest = _make_manifest(tmp_path, [dict(e, path=p.name) for e, p in zip(entries, files)])
    calls = []

    def score(text, *_):
        calls.append(text)
        return {"perplexity_ratio": 0.5, "score_version": cal.bin_audit.SCORE_VERSION_V1}

    r = cal.calibrate(manifest_path=manifest, scorer=StubBackend("left"),
                      observer=StubBackend("right"), positive_statuses={"custom"},
                      negative_statuses={"human"}, audit_fn=score)
    assert len(calls) == 8
    assert (r["n_positives"], r["n_negatives"]) == (4, 4)


@pytest.mark.parametrize("state", ["cold", "partial", "complete", "unselected"])
def test_mage_cli_checks_before_scoring_cache_access_and_publication(
    state, tmp_path, monkeypatch, capsys,
):
    import hashlib

    files = _make_text_files(tmp_path, 2)
    rows = [{"path": p.name, "source": "mage", "ai_status": "ai_generated",
             "notes": {"label": 0}} for p in files]
    manifest = _make_manifest(tmp_path, rows)
    cache, report, md = (tmp_path / name for name in ("scores.json", "out.json", "out.md"))
    monkeypatch.setattr(cal.bin_audit, "SurprisalBackend", lambda model_id, **kw: StubBackend(model_id))
    scored = []

    def record(text, **kw):
        scored.append(text)
        return {"perplexity_ratio": 0.4, "score_version": cal.bin_audit.SCORE_VERSION_V1}

    monkeypatch.setattr(cal.bin_audit, "audit", record)
    args = [str(manifest), "--scores-cache", str(cache), "--out", str(report), "--out-md", str(md)]
    if state in ("partial", "complete"):
        assert cal.main(args) == 0
        capsys.readouterr()
        args.append("--resume")
    if state == "unselected":
        sample = ["--max-entries", "1", "--max-entries-seed", "42"]
        assert cal.main([str(manifest), *sample, "--out", str(report), "--out-md", str(md)]) == 0
        assert scored == [files[1].read_text(encoding="utf-8")]
        capsys.readouterr()
        args.extend(sample)
    rows[0]["notes"]["label"] = 1
    _make_manifest(tmp_path, rows)
    if cache.exists():
        # Recreate an otherwise matching checkpoint from the old, permissive reader.
        saved = json.loads(cache.read_text(encoding="utf-8"))
        saved["meta"]["manifest_sha256"] = hashlib.sha256(manifest.read_bytes()).hexdigest()
        if state == "partial":
            saved["status"] = "in_progress"
            saved["scored"].popitem()
        cache.write_text(json.dumps(saved), encoding="utf-8")

    def artifacts():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (cache, report, md) if p.exists()}

    before = artifacts()
    with monkeypatch.context() as m:
        def unexpected(*args, **kw):
            pytest.fail("invalid manifest reached scoring or checkpoint I/O")
        m.setattr(cal.bin_audit, "audit", unexpected)
        m.setattr(cal, "_load_scores_cache", unexpected)
        m.setattr(cal, "_save_scores_cache", unexpected)
        assert cal.main(args) == 1
    message = capsys.readouterr().err
    assert "line 1" in message and "MAGE" in message and "rebuild" in message.lower()
    assert artifacts() == before


def test_manifest_fingerprint_covers_the_only_read(tmp_path, monkeypatch):
    import hashlib

    manifest = _resume_fixture(tmp_path, 2)
    original = manifest.read_bytes()
    cache = tmp_path / "scores.json"
    reads = []
    original_open = Path.open

    def track(path, *args, **kwargs):
        if path == manifest:
            reads.append(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track)
    _calibrate(manifest, _scored_audit([]), scores_cache=cache)
    assert len(reads) == 1
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert saved["meta"]["manifest_sha256"] == hashlib.sha256(original).hexdigest()


def test_interrupted_run_resumes_to_identical_results_without_rescoring(tmp_path):
    import io

    manifest = _resume_fixture(tmp_path)
    reference = _calibrate(manifest, _scored_audit([]), log=io.StringIO())

    cache = tmp_path / "scores.json"
    first: list[str] = []
    with pytest.raises(_HostHang):
        _calibrate(manifest, _scored_audit(first, hang_after=25),
                   scores_cache=cache, log=io.StringIO())
    assert len(first) == 25

    second: list[str] = []
    log = io.StringIO()
    resumed = _calibrate(manifest, _scored_audit(second),
                         scores_cache=cache, resume=True, log=log)

    assert resumed == reference
    assert len(second) == 60 - 25
    assert not set(second) & set(first)
    assert "60/60 entries (35 scored, 25 resumed" in log.getvalue()
    assert json.loads(cache.read_text())["status"] == "complete"


def test_existing_checkpoint_is_not_overwritten_without_resume(tmp_path):
    import io

    manifest = _resume_fixture(tmp_path)
    cache = tmp_path / "scores.json"
    with pytest.raises(_HostHang):
        _calibrate(manifest, _scored_audit([], hang_after=10),
                   scores_cache=cache, log=io.StringIO())
    before = cache.read_bytes()
    calls: list[str] = []
    with pytest.raises(cal.ScoresCacheError, match="--resume"):
        _calibrate(manifest, _scored_audit(calls), scores_cache=cache,
                   log=io.StringIO())
    assert calls == []
    assert cache.read_bytes() == before


def test_resume_refuses_checkpoint_from_a_different_model_pair(tmp_path):
    import io

    manifest = _resume_fixture(tmp_path)
    cache = tmp_path / "scores.json"
    _calibrate(manifest, _scored_audit([]), scores_cache=cache, log=io.StringIO())
    with pytest.raises(cal.ScoresCacheError, match="different run"):
        _calibrate(manifest, _scored_audit([]), scores_cache=cache, resume=True,
                   observer=StubBackend("other-observer"), log=io.StringIO())


def test_resume_rescores_an_entry_whose_text_changed(tmp_path):
    import io

    manifest = _resume_fixture(tmp_path, n=40)
    cache = tmp_path / "scores.json"
    _calibrate(manifest, _scored_audit([]), scores_cache=cache, log=io.StringIO())
    (tmp_path / "text_3.txt").write_text("text content 3 edited\n")
    calls: list[str] = []
    _calibrate(manifest, _scored_audit(calls), scores_cache=cache, resume=True,
               log=io.StringIO())
    assert calls == ["text content 3 edited\n"]


def test_cli_resume_requires_scores_cache(tmp_path):
    manifest = _resume_fixture(tmp_path, n=2)
    with pytest.raises(SystemExit) as exc:
        cal.main([str(manifest), "--resume"])
    assert exc.value.code == 2


def test_resume_without_a_checkpoint_starts_from_the_first_entry(tmp_path):
    import io

    manifest = _resume_fixture(tmp_path, n=40)
    cache = tmp_path / "scores.json"
    calls: list[str] = []
    result = _calibrate(manifest, _scored_audit(calls), scores_cache=cache,
                        resume=True, log=io.StringIO())
    assert len(calls) == 40
    assert result == _calibrate(manifest, _scored_audit([]), log=io.StringIO())


@pytest.mark.parametrize("damage", [
    lambda payload: payload.pop("scored"),
    lambda payload: payload.__setitem__("scored", ["not", "a", "map"]),
    lambda payload: payload["scored"].__setitem__(next(iter(payload["scored"])), "x"),
])
def test_resume_refuses_a_damaged_checkpoint_before_rescoring(tmp_path, damage):
    import io

    manifest = _resume_fixture(tmp_path, n=20)
    cache = tmp_path / "scores.json"
    _calibrate(manifest, _scored_audit([]), scores_cache=cache, log=io.StringIO())
    payload = json.loads(cache.read_text())
    damage(payload)
    cache.write_text(json.dumps(payload))
    calls: list[str] = []
    with pytest.raises(cal.ScoresCacheError, match="damaged"):
        _calibrate(manifest, _scored_audit(calls), scores_cache=cache,
                   resume=True, log=io.StringIO())
    assert calls == []


def test_interrupted_resume_keeps_checkpoint_records_it_has_not_reached(tmp_path):
    import io

    manifest = _resume_fixture(tmp_path, n=20)
    cache = tmp_path / "scores.json"
    _calibrate(manifest, _scored_audit([]), scores_cache=cache, log=io.StringIO())
    (tmp_path / "text_0.txt").write_text("text content 0 edited\n")
    (tmp_path / "text_1.txt").write_text("text content 1 edited\n")

    with pytest.raises(_HostHang):
        _calibrate(manifest, _scored_audit([], hang_after=1), scores_cache=cache,
                   resume=True, cache_flush_every=1, log=io.StringIO())
    assert len(json.loads(cache.read_text())["scored"]) == 20

    calls: list[str] = []
    resumed = _calibrate(manifest, _scored_audit(calls), scores_cache=cache,
                         resume=True, log=io.StringIO())
    assert calls == ["text content 1 edited\n"]
    assert resumed == _calibrate(manifest, _scored_audit([]), log=io.StringIO())
