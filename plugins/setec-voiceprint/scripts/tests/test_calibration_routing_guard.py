"""Synthetic regressions for issue #946. No model, external data or network."""
from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path
import subprocess
import sys

import pytest

CALIBRATION = Path(__file__).resolve().parents[1] / "calibration"
if str(CALIBRATION) not in sys.path:
    sys.path.insert(0, str(CALIBRATION))

import calibrate_thresholds as ct
import calibration_survey as cs
import shard_runner as sr
import task_surfaces as ts


SIGNAL = "surprisal_sd"
CONFLICT = "Calibration direction conflict"


def _args(tmp_path, **changes):
    values = dict(
        signal=SIGNAL, manifest=str(tmp_path / "fixture.jsonl"), use="validation",
        fpr_target=.01, bootstrap_seed=42, bootstrap_resamples=10,
        bootstrap_confidence=.95, slug="synthetic", notes=None, tier2=False,
        tier3=False, tier4=True, comparator_class=None, judge=None, generator=None,
    )
    values.update(changes)
    return argparse.Namespace(**values)


def _pairs():
    return [(i % 2, (1. if i % 2 else 4.) + i / 1000) for i in range(240)]


def _records():
    path = ct.COMPRESSION_HEURISTICS[SIGNAL].signal_path
    return [
        dict(label=y, usable_for_metrics=True, per_signal_scores={path: score})
        for y, score in _pairs()
    ]


@pytest.mark.parametrize("program", ["calibrate_thresholds", "calibration_survey"])
@pytest.mark.parametrize("cache_exists", [False, True])
def test_cli_refuses_before_scoring_or_writing(tmp_path, program, cache_exists):
    # Even a missing manifest must not be opened. Never touch earlier evidence.
    out, cache, checkpoint = [tmp_path / f"{k}.json" for k in ("out", "cache", "survey")]
    args = [sys.executable, "-I", "-B", "-S", str(CALIBRATION / (program + ".py")),
            "--manifest", str(tmp_path / "absent.jsonl"), "--comparator-class", "mage",
            "--records-cache", str(cache), "--out", str(out), "--tier4", "--fpr-target", "0.01",
            "--no-tier2", "--no-tier3"]
    if cache_exists:
        cache.write_bytes(b'{"scoring_meta":{"comparator_class":"mage"}}')
        checkpoint.write_bytes(b'{"rows":{}}')
    if program == "calibrate_thresholds":
        args += ["--allow-polarity-inversion"]
    else:
        args += ["--signal", "burstiness_B", "--survey-cache", str(checkpoint),
                 "--length-stratify", "10"]
    args += ["--signal", SIGNAL]

    def snapshot():
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}

    before = snapshot()
    result = subprocess.run(args, cwd=tmp_path, capture_output=True, timeout=30)
    assert result.returncode == 2, result.stderr
    assert CONFLICT.encode() in result.stderr and SIGNAL.encode() in result.stderr
    assert b"POLARITY INVERSION" not in result.stderr and not result.stdout
    assert snapshot() == before


@pytest.mark.parametrize("signal", ["surprisal_mean", SIGNAL, "surprisal_acf_lag1"])
@pytest.mark.parametrize("fast", [False, True])
def test_refuses_before_sweep_even_with_override(tmp_path, monkeypatch, signal, fast):
    args = _args(tmp_path, signal=signal, comparator_class="mage", allow_polarity_inversion=True)
    monkeypatch.setattr(ct, "sweep_threshold", lambda *a, **kw: pytest.fail("swept"))
    with pytest.raises(SystemExit, match=CONFLICT):
        ct.derive_threshold_from_records(
            [] if fast else _records(), args=args, scoring_meta={"comparator_class": "mage"},
            pre_extracted_pairs=_pairs() if fast else None,
        )


@pytest.mark.parametrize("fn", ["score_corpus", "load_or_score_corpus", "derive_threshold"])
def test_direct_score_refuses_before_cache_refresh(tmp_path, fn):
    args = _args(tmp_path, comparator_class="mage", refresh_cache=True)
    with pytest.raises(SystemExit, match=CONFLICT):
        kw = {"cache_path": None} if fn == "load_or_score_corpus" else {}
        getattr(ct, fn)(args, **kw)


def test_slice_routing_and_controls(tmp_path, monkeypatch):
    registry = ct.COMPRESSION_HEURISTICS
    original = registry[SIGNAL]
    table = {"raid": {"fixture": {"wrong": "gt", "matching": "lt"}}}

    def derive(**axes):
        return ct.derive_threshold_from_records(
            [], args=_args(tmp_path, **axes), scoring_meta=axes, pre_extracted_pairs=_pairs(),
        )

    default = derive()
    assert default["direction"] == "lt"
    with monkeypatch.context() as patch:
        patch.setitem(registry, SIGNAL, dataclasses.replace(
            original, direction_by_comparator_and_slice=table,
        ))
        for axes in (dict(comparator_class="raid"), dict(comparator_class="raid", judge="fixture"),
                     dict(comparator_class="raid", judge="fixture", generator="matching")):
            entry = derive(**axes)
            for field in ("direction", "derived_value", "calibration"):
                assert entry[field] == default[field]
            assert all(entry[key] == val for key, val in axes.items())
            row = cs.survey_one_signal(
                SIGNAL, _args(tmp_path, **axes), tpr_floor=.2, aggressiveness_tolerance=.1,
                cached_records=_records(), cached_scoring_meta=axes,
            )
            assert row.error is None and row.direction == "lt"
            assert row.direction_aware_auc == 1 and row.threshold == default["derived_value"]
        conflict = dict(comparator_class="raid", judge="fixture", generator="wrong")
        with pytest.raises(SystemExit, match=CONFLICT):
            derive(**conflict)
        with pytest.raises(SystemExit, match=CONFLICT):
            cs.survey_one_signal(
                SIGNAL, _args(tmp_path, **conflict), tpr_floor=.2, aggressiveness_tolerance=.1,
                cached_records=_records(), cached_scoring_meta=conflict,
            )
    assert registry[SIGNAL] is original


@pytest.mark.parametrize("expected,actual", [
    ({"comparator_class": "raid"}, {}), ({}, {"comparator_class": "mage"}),
    ({"generator": "g"}, {"generator": "other"}), ({"judge": "j"}, {}),
])
def test_mismatched_recorded_axes(tmp_path, expected, actual):
    with pytest.raises(SystemExit, match="routing"):
        ct.derive_threshold_from_records(
            [], args=_args(tmp_path, **expected), scoring_meta=actual, pre_extracted_pairs=_pairs(),
        )


@pytest.mark.parametrize("wrong", [{"signal": "burstiness_B"}, {"direction": "gt"}])
def test_refuses_inconsistent_survey_resume(tmp_path, monkeypatch, wrong):
    args = _args(tmp_path, survey_cache=str(tmp_path / "survey.json"))
    monkeypatch.setattr(cs.ct, "load_or_score_corpus", lambda *a, **kw: (_records(), {}, True))
    first = cs.run_survey(args, signals=[SIGNAL])
    assert first["rows"][0]["direction"] == "lt"
    path = Path(args.survey_cache)
    saved = json.loads(path.read_bytes())
    saved["rows"][SIGNAL].update(wrong)
    path.write_text(json.dumps(saved), encoding="utf8")
    before = path.read_bytes()
    with pytest.raises(SystemExit, match="checkpoint"):
        cs.run_survey(args, signals=[SIGNAL])
    assert path.read_bytes() == before


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("slot", ["root", "meta", "scoring_meta"])
def test_shard_cli_checks_even_late_routing_metadata(tmp_path, stream, slot):
    base = ["--base-dir", str(tmp_path)]
    source = tmp_path / "fixture.jsonl"
    source.write_text('{"text_id":"first"}\n{"text_id":"second"}\n', encoding="utf8")
    assert sr.main([*base, "shard", "--source-manifest", str(source), "--run-id", "test",
                    "--shard-size", "1", "--no-tier2", "--no-tier3"]) == 0
    path = sr.state_path(tmp_path, "test")
    state = sr.read_state(path)
    assert len(state["shards"]) == 2
    for i, (_, shard) in enumerate(sorted(state["shards"].items())):
        cp = tmp_path / f"cache{i}.json"
        data = {"records": _records(), "meta": {"scorer_version": "fixture"}, "scoring_meta": {}}
        if i:
            (data if slot == "root" else data[slot])["comparator_class"] = "mage"
        cp.write_text(json.dumps(data), encoding="utf8")
        shard.update(state="done", cache_path=str(cp), cache_sha256=sr.sha256_file(cp))
    sr.write_state(path, state)
    out = tmp_path / "summary.json"
    args = [*base, "aggregate", "--run-id", "test", "--out", str(out),
            "--bootstrap-resamples", "10", "--allow-partial"]
    if stream:
        args += ["--stream-pair-extraction", "--allow-unreadable-shards"]
    with pytest.raises(SystemExit, match="routing"):
        sr.main(args)
    assert not out.exists()


@pytest.mark.parametrize("where", ["state", "task_params", "meta", "args", "prior", "direction"])
def test_aggregate_refuses_before_checkpoint(tmp_path, where):
    out = tmp_path / "partial.json"
    args = _args(tmp_path, out=str(out))
    state = {"task_params": {}}
    meta = [{}, {}]
    prior = {"per_signal": {SIGNAL: {"signal": SIGNAL, "direction": "lt"}}}
    if where == "direction":
        prior["per_signal"][SIGNAL]["direction"] = "gt"
    else:
        {"state": state, "task_params": state["task_params"], "meta": meta[1],
         "args": vars(args), "prior": prior["per_signal"][SIGNAL]}[where]["judge"] = "fixture"
    out.write_text(json.dumps(prior), encoding="utf8")
    before = out.read_bytes()
    with pytest.raises(SystemExit, match="routing|checkpoint"):
        ts._aggregate_calibration_records(
            all_records=_records(), meta_list=meta, contributing_shards=["a", "b"],
            state=state, args=args,
        )
    assert out.read_bytes() == before


@pytest.mark.parametrize("source", ["state", "cache", "result"])
def test_worker_releases_its_claim_on_routing_failure(tmp_path, monkeypatch, source):
    base = ["--base-dir", str(tmp_path)]
    manifest = tmp_path / "fixture.jsonl"
    manifest.write_text('{"text_id":"synthetic"}\n', encoding="utf8")
    assert sr.main([*base, "shard", "--source-manifest", str(manifest),
                    "--run-id", "test", "--no-tier2", "--no-tier3"]) == 0
    path = sr.state_path(tmp_path, "test")
    state = sr.read_state(path)
    sid, = state["shards"]
    work = [*base, "work", "--run-id", "test"]
    if source == "state":
        state["judge"] = "fixture"
        sr.write_state(path, state)
        with pytest.raises(SystemExit, match="routing"):
            sr.main(work)
        assert sr.read_state(path)["shards"][sid] == state["shards"][sid]
    else:
        if source == "cache":
            cp = sr.shard_cache_path(tmp_path, "test", sid)
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_bytes(b'{"scoring_meta":{"comparator_class":"mage"}}')
            before = cp.read_bytes()
            monkeypatch.setattr(ct, "_require_valid_manifest", lambda *_: None)
            monkeypatch.setattr(ct, "score_corpus", lambda *a, **kw: pytest.fail("scored"))
        else:
            monkeypatch.setattr(sr, "DEFAULT_SCORER", lambda *a, **kw: {
                "records": [], "meta": {"generator": "fixture"},
            })
        assert sr.main(work) == 4
        assert sr.read_state(path)["shards"][sid]["state"] == "failed"
        if source == "cache":
            assert cp.read_bytes() == before
    assert not sr.shard_claim_path(tmp_path, "test", sid).exists()


@pytest.mark.parametrize("status", ["complete", "in_progress"])
def test_legacy_cache_cannot_supply_an_unrecorded_axis(tmp_path, monkeypatch, status):
    args = _args(tmp_path, comparator_class="raid")
    Path(args.manifest).write_bytes(b"")
    cache = tmp_path / "scores.json"
    cache.write_text(json.dumps({"scoring_meta": {}, "status": status}), encoding="utf8")
    before = cache.read_bytes()
    monkeypatch.setattr(ct, "_require_valid_manifest", lambda *_: None)
    monkeypatch.setattr(ct, "score_corpus", lambda *a, **kw: pytest.fail("scored"))
    with pytest.raises(SystemExit, match="routing"):
        ct.load_or_score_corpus(args, cache_path=cache)
    assert cache.read_bytes() == before


def test_missing_metadata_only_identifies_defaults(tmp_path, monkeypatch):
    expected = ct.derive_threshold_from_records(_records(), args=_args(tmp_path), scoring_meta={})
    entry = ct.derive_threshold_from_records(_records(), args=_args(tmp_path), scoring_meta=None)
    assert entry == expected
    monkeypatch.setattr(ct, "derive_threshold", lambda *_: pytest.fail("rescored"))
    for expected_axes in ({}, {"comparator_class": "raid"}):
        args = _args(tmp_path, **expected_axes)
        if expected_axes:
            with pytest.raises(SystemExit, match="routing"):
                cs.survey_one_signal(
                    SIGNAL, args, tpr_floor=.2, aggressiveness_tolerance=.1,
                    cached_records=_records(), cached_scoring_meta=None,
                )
        else:
            row = cs.survey_one_signal(
                SIGNAL, args, tpr_floor=.2, aggressiveness_tolerance=.1,
                cached_records=_records(), cached_scoring_meta=None,
            )
            assert row.direction == "lt" and row.threshold == expected["derived_value"]
    monkeypatch.setattr(sr, "DEFAULT_SCORER", lambda *a, **kw: {"records": [], "meta": None})
    result = ts._score_shard_calibration_survey(
        shard_manifest_path=tmp_path / "fixture.jsonl", cache_path=tmp_path / "scores.json",
        sigterm_event=None, flush_every=100, task_params={}, run_context=None,
    )
    assert result["meta"] == {}


@pytest.mark.parametrize("missing", ["absent", None, ""])
def test_legacy_survey_row_without_direction_is_reswept(tmp_path, monkeypatch, missing):
    path = tmp_path / "survey.json"
    args = _args(tmp_path, survey_cache=str(path))
    monkeypatch.setattr(cs.ct, "load_or_score_corpus", lambda *a, **kw: (_records(), None, True))
    first = cs.run_survey(args, signals=[SIGNAL])
    saved = json.loads(path.read_bytes())
    row = saved["rows"][SIGNAL]
    if missing == "absent":
        del row["direction"]
    else:
        row["direction"] = missing
    row["threshold"] = -1
    path.write_text(json.dumps(saved), encoding="utf8")
    resumed = cs.run_survey(args, signals=[SIGNAL])
    assert resumed["rows"] == first["rows"]
    assert resumed["rows"][0]["direction"] == "lt"
    assert resumed["rows"][0]["threshold"] > 0
