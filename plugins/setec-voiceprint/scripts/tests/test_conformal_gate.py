#!/usr/bin/env python3
"""Tests for conformal_gate.py — split-conformal abstention gate."""

from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

import pytest

import conformal_gate as cg  # type: ignore  # noqa: E402
from output_schema import VALID_TASK_SURFACES  # type: ignore  # noqa: E402


def test_two_class_refuses_identical_labels():
    with pytest.raises(ValueError, match="distinct"):
        cg.gate_two_class([1.0, 2.0, 3.0], [10.0], 2.0, alpha=0.2,
                          direction="higher_is_nonconforming", reference_label="x",
                          positive_label="x")


def test_two_class_cli_refuses_identical_labels(tmp_path, capsys):
    assert cg.main(["--calibration", str(tmp_path / "ref.txt"),
                    "--calibration-positive", str(tmp_path / "pos.txt"), "--score", "2",
                    "--reference-label", "x", "--positive-label", "x"]) == 2
    assert "distinct class labels" in capsys.readouterr().err


@pytest.mark.parametrize("alpha", [float("nan"), 0.0, 1.0])
def test_direct_class_gates_refuse_invalid_alpha(alpha):
    with pytest.raises(ValueError, match="alpha"):
        cg.gate_one_class([1.0, 2.0, 3.0], 2.0, alpha=alpha,
                          direction="higher_is_nonconforming", reference_label="ref")


def test_task_surface_is_validation():
    assert cg.TASK_SURFACE == "validation"
    assert cg.TASK_SURFACE in VALID_TASK_SURFACES


def test_pvalue_formula():
    # cal=[1..5], score=3, higher_is_nonconforming: #{cal>=3}=3 => (1+3)/6
    p = cg.conformal_p([1, 2, 3, 4, 5], 3, direction="higher_is_nonconforming")
    assert abs(p - 4 / 6) < 1e-9


def test_coverage_guarantee_empirical():
    # Over many seeded draws where target is exchangeable with calibration,
    # the empirical rejection rate at alpha must be <= alpha (+ sampling slack).
    rng = random.Random(123)
    alpha = 0.2
    n = 50
    trials = 3000
    rejects = 0
    for _ in range(trials):
        cal = [rng.gauss(0, 1) for _ in range(n)]
        target = rng.gauss(0, 1)
        p = cg.conformal_p(cal, target, direction="two_sided")
        if p <= alpha:
            rejects += 1
    rate = rejects / trials
    assert rate <= alpha + 0.03


def test_two_sided_p_value_keeps_its_guarantee_on_a_small_calibration_set():
    rng = random.Random(7)
    trials, rejected = 20000, 0
    for _ in range(trials):
        *cal, target = (rng.gauss(0, 1) for _ in range(10))
        rejected += cg.conformal_p(cal, target, direction="two_sided") <= 0.1
    assert rejected / trials <= 0.108  # 0.1 plus four standard errors


def test_in_reference_when_typical():
    cal = list(range(1, 101))
    res = cg.gate_one_class(cal, 50, alpha=0.1,
                            direction="higher_is_nonconforming",
                            reference_label="reference")
    assert res["p_value"] > 0.1
    assert res["in_reference_set"] is True
    assert res["prediction_set"] == ["reference"]


def test_out_of_reference_when_extreme():
    cal = list(range(1, 101))
    res = cg.gate_one_class(cal, 1000, alpha=0.1,
                            direction="higher_is_nonconforming",
                            reference_label="reference")
    assert res["p_value"] <= 0.1
    assert res["in_reference_set"] is False
    assert res["prediction_set"] == []


def test_direction_lower():
    cal = list(range(1, 11))
    higher = cg.gate_one_class(cal, 0, alpha=0.1,
                               direction="higher_is_nonconforming",
                               reference_label="reference")
    lower = cg.gate_one_class(cal, 0, alpha=0.1,
                              direction="lower_is_nonconforming",
                              reference_label="reference")
    assert higher["in_reference_set"] is True   # 0 below all => conforming when higher=nc
    assert lower["in_reference_set"] is False    # 0 is extreme-low => nonconforming


def test_two_class_both_and_empty():
    ref = list(range(1, 11))
    pos = list(range(5, 15))
    both = cg.gate_two_class(ref, pos, 0, alpha=0.1,
                             direction="higher_is_nonconforming",
                             reference_label="reference", positive_label="positive")
    assert set(both["prediction_set"]) == {"reference", "positive"}
    empty = cg.gate_two_class(ref, pos, 10_000, alpha=0.1,
                              direction="higher_is_nonconforming",
                              reference_label="reference", positive_label="positive")
    assert empty["prediction_set"] == []


def test_alpha_monotonicity():
    cal = list(range(1, 101))
    small = cg.gate_one_class(cal, 90, alpha=0.05,
                              direction="higher_is_nonconforming",
                              reference_label="reference")
    big = cg.gate_one_class(cal, 90, alpha=0.5,
                            direction="higher_is_nonconforming",
                            reference_label="reference")
    assert len(big["prediction_set"]) <= len(small["prediction_set"])


def test_claim_license_refuses_ai_verdict():
    dn = cg._claim_license().does_not_license.lower()
    assert "ai" in dn and "verdict" in dn and "exchangeab" in dn


def test_empty_calibration_unavailable(tmp_path):
    f = tmp_path / "empty.txt"
    f.write_text("\n", encoding="utf-8")
    out = tmp_path / "o.json"
    assert cg.main(["--calibration", str(f), "--score", "1.0", "--json",
                    "--out", str(out)]) == 0
    payload = json.loads(out.read_text())
    assert payload["available"] is False


def test_malformed_json_list_clean_exit(tmp_path):
    # A JSON list with a non-numeric entry must yield a clean exit 2, not a traceback.
    f = tmp_path / "bad.txt"
    f.write_text('[1, 2, "x"]', encoding="utf-8")
    assert cg.main(["--calibration", str(f), "--score", "1.0", "--json"]) == 2


def test_malformed_line_clean_exit(tmp_path):
    f = tmp_path / "bad.txt"
    f.write_text("1.0\nnot_a_number\n3.0", encoding="utf-8")
    assert cg.main(["--calibration", str(f), "--score", "1.0", "--json"]) == 2


def test_json_list_and_newline_parse_equal(tmp_path):
    j = tmp_path / "a.json"
    j.write_text("[1, 2, 3, 4, 5]", encoding="utf-8")
    n = tmp_path / "b.txt"
    n.write_text("1\n2\n3\n4\n5\n", encoding="utf-8")
    assert cg.load_scores(j) == cg.load_scores(n) == [1.0, 2.0, 3.0, 4.0, 5.0]


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("nonfinite.json", "[1, NaN, 3]"),
        ("nonfinite.txt", "1\n-Infinity\n3\n"),
    ],
)
def test_nonfinite_calibration_input_is_rejected(tmp_path, name, content):
    calibration = tmp_path / name
    calibration.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="must be finite"):
        cg.load_scores(calibration)
    assert cg.main([
        "--calibration", str(calibration), "--score", "1.0", "--json",
    ]) == 2


def test_deterministic():
    cal = [1.0, 2.0, 3.0, 4.0, 5.0]
    a = cg.gate_one_class(cal, 2.5, alpha=0.1,
                          direction="higher_is_nonconforming",
                          reference_label="reference")
    b = cg.gate_one_class(cal, 2.5, alpha=0.1,
                          direction="higher_is_nonconforming",
                          reference_label="reference")
    assert a == b


def _exit_code(args):
    """Run main, normalizing an argparse SystemExit to its exit code.

    Some invalid values (e.g. '-inf') are rejected by argparse before main's
    own validation runs; both paths must reject with code 2.
    """
    try:
        return cg.main(args)
    except SystemExit as exc:
        return exc.code


def test_invalid_alpha_rejected(tmp_path):
    f = tmp_path / "cal.txt"
    f.write_text("\n".join(str(x) for x in range(1, 51)), encoding="utf-8")
    for bad in ("2.0", "0", "1", "-0.1", "nan", "inf"):
        assert _exit_code(["--calibration", str(f), "--score", "25",
                           "--alpha", bad, "--json"]) == 2


def test_non_finite_score_rejected(tmp_path):
    f = tmp_path / "cal.txt"
    f.write_text("\n".join(str(x) for x in range(1, 51)), encoding="utf-8")
    for bad in ("nan", "inf", "-inf"):
        assert _exit_code(["--calibration", str(f), "--score", bad, "--json"]) == 2


def test_cli_one_class_envelope(tmp_path):
    f = tmp_path / "cal.txt"
    f.write_text("\n".join(str(x) for x in range(1, 51)), encoding="utf-8")
    out = tmp_path / "o.json"
    assert cg.main(["--calibration", str(f), "--score", "25", "--json",
                    "--out", str(out)]) == 0
    payload = json.loads(out.read_text())
    assert payload["task_surface"] == "validation"
    assert payload["results"]["mode"] == "one_class"


def test_fpr_bound_n30_q005_picks_maximum_and_small_n_abstains():
    # EV-1: rank = ceil((n + 1)(1 - q)) = ceil(29.45) = 30 at n = 30, so the
    # threshold is the calibration maximum (marginal rate 1/31) and the gate
    # stays available; below 20 texts floor(q * n) = 0 and the gate abstains.
    cal = [float(x) for x in range(1, 31)]
    r = cg.threshold_at_fpr_bound(
        cal, fpr_bound=0.05, direction="higher_is_nonconforming")
    assert r["available"] is True
    assert r["order_statistic_rank"] == 30
    assert r["raw_score_threshold"] == 30.0
    for n in (19, 10):
        small = cg.threshold_at_fpr_bound(
            cal[:n], fpr_bound=0.05, direction="higher_is_nonconforming")
        assert small["available"] is False
        assert "too small" in small["reason"]


def test_fpr_bound_output_states_strict_rule_and_marginal_guarantee(tmp_path):
    f = tmp_path / "cal.txt"
    f.write_text("\n".join(str(x) for x in range(1, 31)), encoding="utf-8")
    out = tmp_path / "o.md"
    assert cg.main(["--calibration", str(f), "--fpr-bound", "0.05",
                    "--out", str(out)]) == 0
    report = out.read_text()
    assert "score > threshold" in report
    assert "marginal" in report
    r = cg.threshold_at_fpr_bound(
        [float(x) for x in range(1, 31)], fpr_bound=0.05,
        direction="higher_is_nonconforming")
    assert "marginal" in r["threshold_rule"]


@pytest.mark.parametrize("direction, sign", [
    ("higher_is_nonconforming", 1.0),
    ("lower_is_nonconforming", -1.0),
])
def test_fpr_bound_tied_score_is_not_flagged_and_keeps_bound(direction, sign):
    # EV-1 (2): with discretized scores a new point can tie the threshold. Under
    # exchangeability the marginal flag rate equals the leave-one-out rate over a
    # pool of n + 1 values; the tied extreme pair makes a non-strict rule flag
    # 2/21 > 0.05.
    pool = [sign * x for x in (*range(1, 20), 20.0, 20.0)]
    q = 0.05
    flagged = 0
    for i, held_out in enumerate(pool):
        r = cg.gate_fpr_bound(
            pool[:i] + pool[i + 1:], held_out, fpr_bound=q,
            direction=direction, reference_label="reference")
        if held_out == r["raw_score_threshold"]:
            assert r["in_reference_set"] is True
        flagged += not r["in_reference_set"]
    assert flagged / len(pool) <= q


def test_author_count_reported_and_warned(tmp_path):
    # 30 texts from 10 authors: the author is the exchangeable unit, and 10
    # authors cannot express q = 0.05.
    f = tmp_path / "cal.txt"
    f.write_text("\n".join(f"{x},author{x % 10}" for x in range(1, 31)),
                 encoding="utf-8")
    out = tmp_path / "o.json"
    assert cg.main(["--calibration", str(f), "--fpr-bound", "0.05", "--json",
                    "--out", str(out)]) == 0
    payload = json.loads(out.read_text())
    assert payload["results"]["n_calibration"] == 30
    assert payload["results"]["n_calibration_authors"] == 10
    [warning] = payload["warnings"]
    assert "exchangeable unit" in warning
    assert "does not carry its stated guarantee" in warning
    assert "10 authors cannot express fpr_bound = 0.05" in warning


def test_one_text_per_author_adds_no_warning(tmp_path):
    f = tmp_path / "cal.txt"
    f.write_text("\n".join(f"{x},author{x}" for x in range(1, 31)),
                 encoding="utf-8")
    out = tmp_path / "o.json"
    assert cg.main(["--calibration", str(f), "--score", "5", "--json",
                    "--out", str(out)]) == 0
    payload = json.loads(out.read_text())
    assert payload["results"]["n_calibration_authors"] == 30
    assert payload["warnings"] == []


def test_fpr_bound_warns_on_collapsed_calibration(tmp_path):
    # A constant calibration column still yields a valid threshold under the
    # strict rule, but it usually means the scores were misread upstream.
    f = tmp_path / "cal.txt"
    f.write_text("\n".join(["0.0"] * 30), encoding="utf-8")
    out = tmp_path / "o.json"
    assert cg.main(["--calibration", str(f), "--fpr-bound", "0.05", "--json",
                    "--out", str(out)]) == 0
    payload = json.loads(out.read_text())
    assert payload["available"] is True
    assert any("identical" in w for w in payload["warnings"])


def _both_reports(capsys, *args):
    cli = [str(x) for x in args]
    assert cg.main([*cli, "--json"]) == 0
    raw = capsys.readouterr().out
    payload = json.loads(raw)
    assert cg.main(cli) == 0
    md = capsys.readouterr().out
    assert all(w in md for w in payload["warnings"])
    assert "fixture_id_" not in raw + md
    if payload["available"]:
        r = payload["results"]
        if r["mode"] == "fpr_bound":
            assert f"Raw-score threshold:** {r['raw_score_comparator']} {r['raw_score_threshold']}" in md
            assert f"order-statistic rank {r['order_statistic_rank']}" in md
            assert f"in reference set: {r['in_reference_set']}" in md
        else:
            if r["mode"] == "one_class":
                assert f"p-value:** {r['p_value']}" in md
            else:
                assert f"p-values:** {r['p_values']}" in md
            assert f"Prediction set (coverage {r['coverage']}):** {r['prediction_set']}" in md
    return payload, md


@pytest.mark.parametrize("missing,annotated", [("", 29), (",  ", 29), (",", 0), ("", 15)])
def test_partial_author_panel_keeps_fpr_decision(tmp_path, capsys, missing, annotated):
    ref = tmp_path / "ref.txt"
    values = list(range(30))
    args = ["--calibration", ref, "--fpr-bound", "0.05", "--score", "29",
            "--calibration-positive", tmp_path / "ignored.txt"]
    ref.write_text(json.dumps(values), encoding="utf-8")
    bare, _ = _both_reports(capsys, *args)
    assert bare["warnings"] == []
    assert bare["results"]["in_reference_set"] is True
    rows = [f" {x} , fixture_id_{x % 10} " if x < annotated else f"{x}{missing}"
            for x in values]
    ref.write_text("# head\n" + "\n  # comment\n\n".join(rows), encoding="utf-8")
    partial, _ = _both_reports(capsys, *args)
    assert partial["results"] == bare["results"]
    assert cg.load_scores(ref) == values and cg.load_author_ids(ref) is None
    [warning] = partial["warnings"]
    assert f"Reference calibration has author IDs for {annotated} of 30" in warning
    assert "new author" in warning
    assert ("share an author" in warning) == (annotated > 10)
    assert ("at most 11 authors" in warning) == (annotated == 29)
    if annotated != 29:
        assert "cannot express" not in warning


@pytest.mark.parametrize("kind", ["pooled", "partial", "unique", "both"])
def test_positive_author_metadata_is_independent(tmp_path, capsys, kind):
    ref, pos = tmp_path / "ref.txt", tmp_path / "pos.txt"
    args = ["--calibration", ref, "--calibration-positive", pos, "--score", "2",
            "--reference-label", "left", "--positive-label", "right"]
    ref.write_text("0\n1\n2", encoding="utf-8")
    pos.write_text("2\n3\n4", encoding="utf-8")
    baseline, _ = _both_reports(capsys, *args)
    assert not baseline["warnings"]
    ref.write_text("0,fixture_id_x\n1,fixture_id_y\n2,fixture_id_" +
                   ("x" if kind == "both" else "z"), encoding="utf-8")
    last = {"pooled": ",fixture_id_a ", "partial": "", "unique": ",fixture_id_c",
            "both": ",fixture_id_b"}[kind]
    pos.write_text(f"2, fixture_id_a\n3,fixture_id_b\n4{last}", encoding="utf-8")
    result, _ = _both_reports(capsys, *args)
    assert result["results"].pop("n_calibration_authors") == (2 if kind == "both" else 3)
    assert result["results"] == baseline["results"]
    warnings = result["warnings"]
    assert len(warnings) == {"unique": 0, "both": 2}.get(kind, 1)
    if kind != "unique":
        [positive] = [w for w in warnings if "Positive calibration" in w]
        assert "new author" in positive
        assert ("2 of 3" if kind == "partial" else "3 texts from 2 authors") in positive
    if kind == "both":
        assert any("Reference calibration" in w for w in warnings)


def test_author_metadata_and_scores_share_each_read(tmp_path, capsys, monkeypatch):
    ref, pos = tmp_path / "ref.txt", tmp_path / "pos.txt"
    for path in (ref, pos):
        path.write_text("1,fixture_id_x\n2,\n3,fixture_id_x", encoding="utf-8")
    reads = {ref: 0, pos: 0}
    read = Path.read_text

    def once(path, *args, **kwargs):
        if path in reads:
            reads[path] += 1
            assert reads[path] == 1
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", once)
    assert cg.main(["--calibration", str(ref), "--calibration-positive", str(pos),
                    "--score", "2", "--json"]) == 0
    assert reads == {ref: 1, pos: 1}
    result = json.loads(capsys.readouterr().out)
    assert len(result["warnings"]) == 2
    assert "n_calibration_authors" not in result["results"]


def test_partial_authors_preserve_other_warnings_and_abstention(tmp_path, capsys):
    ref, pos = tmp_path / "ref.txt", tmp_path / "pos.txt"
    ref.write_text("1,fixture_id_x\n1\n" * 10, encoding="utf-8")
    one = ["--calibration", ref, "--score", "1"]
    payload, _ = _both_reports(capsys, *one)
    assert payload["results"]["p_value"] == 1 and len(payload["warnings"]) == 1
    bounded, _ = _both_reports(capsys, *one, "--fpr-bound", "0.05")
    assert len(bounded["warnings"]) == 2 and any("identical" in w for w in bounded["warnings"])
    pos.write_text("", encoding="utf-8")
    for extra, reason in [(["--fpr-bound", "0.01"], "too small"),
                          (["--calibration-positive", pos], "Positive calibration file is empty")]:
        out, md = _both_reports(capsys, *one, *extra)
        assert not out["available"] and not out["results"]
        assert "No calibration scores" not in md and reason in md
        assert len(out["warnings"]) == 2
    empty, md = _both_reports(capsys, "--calibration", pos, "--score", "1")
    assert not empty["available"] and "Calibration file is empty" in md


def test_author_warning_survives_extreme_finite_fpr_bound(tmp_path, capsys):
    path = tmp_path / "scores.txt"
    path.write_text("0,fixture_id_a\n1,fixture_id_a", encoding="utf-8")
    out, md = _both_reports(capsys, "--calibration", path, "--fpr-bound", "1e-310")
    assert not out["available"] and len(out["warnings"]) == 2
    assert "too small" in md and "cannot express" in md


def test_author_support_minimum_matches_gate_through_launcher(tmp_path):
    script = Path(__file__).resolve().parents[1] / "conformal_gate.py"
    ref = tmp_path / "scores.txt"

    def launch(n, q, *, repeat=False):
        ref.write_text("\n".join(f"{i},fixture_id_{i % 10 if repeat else i}"
                                 for i in range(n)), encoding="utf-8")
        args = [sys.executable, "-I", "-B", "-X", "utf8", str(script),
                "--calibration", str(ref), "--fpr-bound", q, "--score", str(n - 1)]
        md = subprocess.check_output(args, cwd=tmp_path, encoding="utf-8")
        raw = subprocess.check_output([*args, "--json"], cwd=tmp_path, encoding="utf-8")
        out = json.loads(raw)
        assert "fixture_id_" not in raw + md and all(w in md for w in out["warnings"])
        return out, md

    small, md = launch(15, "0.05")
    assert not small["available"] and "too small" in md and "No calibration scores" not in md
    for q, minimum in (("0.05", 20), ("0.04999999999", 20), ("0.04999999995", 21)):
        pooled, md = launch(30, q, repeat=True)
        assert pooled["results"]["n_calibration_authors"] == 10
        assert f"at least {minimum} authors" in md
        assert not launch(minimum - 1, q)[0]["available"]
        ok, md = launch(minimum, q)
        assert ok["available"] and ok["results"]["in_reference_set"]
        assert f"Raw-score threshold:** > {minimum - 1}.0" in md
        assert "in reference set: True" in md
