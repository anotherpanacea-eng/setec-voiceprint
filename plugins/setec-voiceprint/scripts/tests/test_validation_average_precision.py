"""Tied scores are one threshold, regardless of the order of the input file."""

import itertools
import json
from pathlib import Path
import subprocess
import sys

import pytest

from setec.core.validation_metrics import fallback_average_precision


@pytest.mark.parametrize(
    ("labels", "scores", "expected"),
    [
        ([], [], None),
        ([0, 0], [1, 1], None),
        ([1, 1], [1, 1], 1.0),
        ([1, 0, 1, 0], [-0.0, 0.0, 0.0, -0.0], 0.5),
        ([0, 1, 1], [3, 2, 2], 2 / 3),
        ([1, 0, 1, 0], [3, 2, 2, 1], (1 + 2 / 3) / 2),
        ([0, 1, 1, 0], [4, 3, 2, 1], (1 / 2 + 2 / 3) / 2),
    ],
)
def test_precision_after_admitting_a_whole_score_block(labels, scores, expected):
    for order in itertools.permutations(range(len(labels))):
        assert fallback_average_precision(
            [labels[i] for i in order], [scores[i] for i in order]
        ) == expected


def test_matches_optional_sklearn_with_repeated_scores():
    metrics = pytest.importorskip("sklearn.metrics")
    scores = [2, 2, 1, 1, 1, 0]
    for labels in itertools.product((0, 1), repeat=len(scores)):
        if any(labels):
            assert fallback_average_precision(labels, scores) == pytest.approx(
                metrics.average_precision_score(labels, scores), abs=1e-12
            )


def test_fallback_recomputes_legacy_intervals_and_resumes_new_ones(tmp_path):
    # Both classes have the same texts and scores. Sort positives first to
    # expose any accidental dependence on the order of tied observations.
    fixture = "The red kite fell. A blue bird sang on the ridge. " * 60
    manifest = tmp_path / "panel.jsonl"
    entries = []
    for status in ("ai_generated", "pre_ai_human"):
        for i in range(4):
            name = f"{status}-{i}"
            path = tmp_path / f"{name}.txt"
            path.write_text(fixture, encoding="utf-8")
            entries.append(json.dumps({
                "id": name, "path": path.name, "ai_status": status, "use": ["validation"],
            }))
    manifest.write_text("\n".join(entries) + "\n", encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "validation_harness.py"
    cache = tmp_path / "metrics.json"
    report = tmp_path / "report.json"

    def run():
        # Suppress site packages even on a developer machine with sklearn.
        result = subprocess.run(
            [sys.executable, "-S", str(script), str(manifest), "--json",
             "--no-tier2", "--no-tier3", "--seed", "42",
             "--metric-bootstrap-resamples", "24", "--metrics-cache", str(cache),
             "--scored-records-cache", str(tmp_path / "scores.json"), "--out", str(report)],
            cwd=tmp_path, capture_output=True, text=True, check=True,
        )
        overall = json.loads(report.read_text(encoding="utf-8"))["results"]["slices"]["overall"]
        return overall["ranking"], overall["per_signal_ranking"]["tier1.sentence_length.sd"], result.stderr

    initial, signal, _ = run()
    old = json.loads(cache.read_text(encoding="utf-8"))
    old["meta"].pop("fallback_average_precision", None)
    # A stale interval must never show up alongside a corrected point estimate.
    for key, interval in old["entries"].items():
        if "average_precision" in key:
            interval["ci_low"] = -9
    cache.write_text(json.dumps(old), encoding="utf-8")
    overall, per_signal, _ = run()
    for section in (overall, per_signal):
        assert section["method"] == "stdlib_fallback"
        assert section["average_precision_ci"]["ci_low"] >= 0
        assert section["average_precision"] == 0.5
    assert (overall, per_signal) == (initial, signal)
    again, repeated, log = run()
    assert (again, repeated) == (overall, per_signal)
    assert "Resuming metrics from cache" in log
