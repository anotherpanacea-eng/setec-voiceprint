"""Regression cases for undefined versus measured zero voice distance."""

from pathlib import Path

import pytest

import voice_distance as vd
import vp_offline_prototype as proto


def _compare(draft, baseline):
    entries = [
        {"id": str(i), "path": f"{i}.txt", "text": text}
        for i, text in enumerate(baseline)
    ]
    return vd.compare_to_baseline(
        draft, entries, include_spacy=False,
        limits={f"char_ngrams_{n}": 0 for n in (3, 4, 5)},
    )


def test_empty_baseline_is_an_input_error():
    with pytest.raises(ValueError, match="no usable entries"):
        _compare("Who crossed the river?", [])


@pytest.mark.parametrize("baseline", [[""], ["Grey sky."], ["Grey sky."] * 2])
def test_no_estimable_variance_never_implies_closeness(baseline):
    result = _compare("Who crossed the river?", baseline)
    path = Path("draft.txt")
    env = vd.build_audit_payload(result, target_path=path)
    assert env["results"]["overall"]["weighted_delta"] is None
    assert env["results"]["overall"]["band"] == "Unavailable"
    assert any("baseline variance" in w for w in env["warnings"])
    assert env["claim_license"]["comparison_set"]["weighted_delta"] is None
    assert "No overall distance" in env["claim_license"]["licenses"]
    available, reason = proto.comparison_status(proto.DISTANCE, env)
    assert not available and "baseline variance" in reason
    report = vd.render_report(result, path, 5)
    assert "Unavailable" in report and "Close to baseline" not in report


def test_measured_zero_counts_in_the_weighted_mean():
    # At fixed length, only function words (weight 2) and punctuation
    # (weight 1) vary. The draft matches the function-word mean exactly.
    baseline = ["oak ash elm fir", "the, the, elm fir"]
    centered = _compare("the, ash elm fir", baseline)
    assert centered["overall"]["weighted_delta"] == 0.0
    shifted = _compare("the ash elm fir", baseline)
    punctuation = shifted["families"]["punctuation"]["burrows_delta"]
    assert punctuation > 0
    assert shifted["overall"]["weighted_delta"] == pytest.approx(punctuation / 3)
