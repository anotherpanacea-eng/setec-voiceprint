"""Regression checks for #963. All inputs are disposable and all scoring is local."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "calibration"))
import calibrate_thresholds as ct  # noqa: E402
from test_calibration_cache import _make_args, _write_real_manifest  # noqa: E402
from test_calibration_replay import _fixture, _flags, _run  # noqa: E402


def _record(entry, **kwargs):
    # Read on the old code path too, so the control can observe transient edits.
    text = kwargs["text"]
    if text is None:
        text = Path(entry["_resolved_path"]).read_text(encoding="utf8", errors="ignore")
    return {"id": entry["id"], "ai_status": entry["ai_status"], "sample": text[:12]}


@pytest.mark.parametrize("subject", ["manifest", "text"])
@pytest.mark.parametrize("cut", [1, 4, 7])
def test_drift_cannot_restamp_earlier_rows(tmp_path, monkeypatch, subject, cut):
    manifest = _write_real_manifest(tmp_path, n_entries=8)
    target = manifest if subject == "manifest" else tmp_path / "texts/essay_0.txt"
    prior = target.read_bytes()
    stamp = target.stat()
    edited = (prior.replace(b"ai_generated", b"pre_ai_human", 1) if subject == "manifest"
              else prior.replace(b"This", b"Else", 1))
    assert prior != edited and len(prior) == len(edited)
    cache = tmp_path / "scores.json"
    args = _make_args(manifest, records_cache_flush_every=3)
    scored, checkpoints = [], []

    def score(entry, **kwargs):
        result = _record(entry, **kwargs)
        scored.append(entry["id"])
        if len(scored) == cut:
            if cache.exists():
                checkpoints.append((cache.read_bytes(), cache.stat().st_mtime_ns))
            target.write_bytes(edited)
            os.utime(target, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        return result

    monkeypatch.setattr(ct, "score_smoothing_entry", score)
    with pytest.raises(SystemExit, match="changed"):
        ct.load_or_score_corpus(args, cache_path=cache)
    if cut == 1:
        assert not cache.exists()
    else:
        assert checkpoints == [(cache.read_bytes(), cache.stat().st_mtime_ns)]
        assert json.loads(checkpoints[0][0])["status"] == "in_progress"
    target.write_bytes(prior)
    resumed = []

    def stable(entry, **kwargs):
        resumed.append(entry["id"])
        return _record(entry, **kwargs)

    monkeypatch.setattr(ct, "score_smoothing_entry", stable)
    actual, meta, hit = ct.load_or_score_corpus(args, cache_path=cache)
    assert not hit
    assert resumed == [f"essay_{i}" for i in range(cut - 1, 8)]
    fresh, fresh_meta = ct.score_corpus(args)
    assert actual == fresh
    for key in ("manifest_sha256", "corpus_text_fingerprint"):
        assert meta[key] == fresh_meta[key]
    assert ct.load_or_score_corpus(args, cache_path=cache)[2]


@pytest.mark.parametrize("batched", [False, True, "fallback"])
def test_changed_bytes_cannot_reach_the_scorer_even_if_restored(tmp_path, monkeypatch, batched):
    manifest = _write_real_manifest(tmp_path, n_entries=6)
    target = tmp_path / "texts/essay_2.txt"
    original = target.read_bytes()
    trace = []

    class Backend:
        def __init__(self, **kw):
            pass

        def score_texts(self, texts, **kw):
            assert all("MARK" not in t for t in texts)
            if batched == "fallback":
                raise RuntimeError("synthetic fallback")
            return [[0.1] for _ in texts]

    monkeypatch.setitem(sys.modules, "surprisal_backend", SimpleNamespace(
        SurprisalBackend=Backend, resolve_model_arg=lambda _: "fixture"))
    args = _make_args(manifest, tier4=bool(batched), surprisal_batch_size=2)

    def score(entry, **kwargs):
        result = _record(entry, **kwargs)
        trace.append(result["id"])
        if entry["id"] == "essay_0":
            target.write_bytes(original.replace(b"This", b"MARK", 1))
        if entry["id"] == "essay_2":
            target.write_bytes(original)
        return result

    monkeypatch.setattr(ct, "score_smoothing_entry", score)
    with pytest.raises(SystemExit, match="changed"):
        ct.score_corpus(args)
    assert trace == ["essay_0", "essay_1"]


def test_unselected_text_and_universal_newlines(tmp_path, monkeypatch):
    manifest = _write_real_manifest(tmp_path, n_entries=10)
    args = _make_args(manifest, max_entries=6, max_entries_seed=0)
    entries = ct.load_manifest_entries(manifest)
    picked, _ = ct._sample_entries(entries, args)
    skip = next(e for e in entries if e not in picked)
    target = Path(picked[0]["_resolved_path"])
    target.write_bytes(b"A\r\nB\rC\xff\n")
    seen = {}

    def score(entry, **kwargs):
        seen[entry["id"]] = kwargs["text"]
        Path(skip["_resolved_path"]).write_bytes(b"not in the sample")
        return _record(entry, **kwargs)

    monkeypatch.setattr(ct, "score_smoothing_entry", score)
    records, meta = ct.score_corpus(args)
    assert len(records) == 6 and seen[picked[0]["id"]] == "A\nB\nC\n"
    assert meta["corpus_text_fingerprint"] == ct._corpus_text_fingerprint(picked)


def test_legacy_read_requires_explicit_complete_replay(tmp_path, monkeypatch, capsys):
    manifest = _write_real_manifest(tmp_path, n_entries=4)
    cache = tmp_path / "scores.json"
    args = _make_args(manifest)
    monkeypatch.setattr(ct, "score_smoothing_entry", _record)
    original, _, _ = ct.load_or_score_corpus(args, cache_path=cache)
    payload = json.loads(cache.read_bytes())
    payload["scoring_meta"].pop("input_snapshot", None)
    cache.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(ct, "score_smoothing_entry", lambda *a, **kw: pytest.fail("unexpected score"))
    with pytest.raises(SystemExit, match="legacy"):
        ct.load_or_score_corpus(args, cache_path=cache)
    args.require_cache_hit = True
    rows, _, hit = ct.load_or_score_corpus(args, cache_path=cache)
    assert hit and rows == original
    assert "unverified" in capsys.readouterr().err.lower()
    payload["status"] = "in_progress"
    payload["records"] = original[:2]
    cache.write_text(json.dumps(payload), encoding="utf-8")
    before = cache.read_bytes()
    args.require_cache_hit = False
    with pytest.raises(SystemExit, match="legacy"):
        ct.load_or_score_corpus(args, cache_path=cache)
    with pytest.raises(SystemExit, match="legacy"):
        ct.score_corpus(args, partial_cache_path=cache)
    assert cache.read_bytes() == before


def test_cli_drift_during_derivation_preserves_ledger_and_cache(tmp_path, monkeypatch):
    manifest = _fixture(tmp_path / "rows")
    cache = tmp_path / "scores.json"
    first = tmp_path / "original.json"
    flags = [*_flags(manifest), "--no-tier4", "--records-cache", str(cache)]
    assert ct.main([*flags, "--out", str(first)]) == 0
    frozen = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (first, cache)]
    second = tmp_path / "replay.json"
    derive = ct.derive_threshold_from_records

    def change_after_hit(*args, **kwargs):
        result = derive(*args, **kwargs)
        (manifest.parent / "artificial 1.txt").write_bytes(b"changed")
        return result

    monkeypatch.setattr(ct, "derive_threshold_from_records", change_after_hit)
    with pytest.raises(SystemExit, match="changed"):
        ct.main([*flags, "--require-cache-hit", "--out", str(second)])
    assert not second.exists()
    assert frozen == [(p.read_bytes(), p.stat().st_mtime_ns) for p in (first, cache)]


def test_report_digest_and_rows_come_from_one_manifest_read(tmp_path, monkeypatch):
    from setec.core.manifest_core import validate_manifest

    manifest = _write_real_manifest(tmp_path, n_entries=4)
    report = validate_manifest(manifest)
    entries = ct.load_manifest_entries(manifest)
    expected = ct._manifest_content_hash(manifest)
    read = Path.read_bytes
    calls = []

    def swap_after_read(path):
        data = read(path)
        if path == manifest:
            calls.append(path)
            path.write_bytes(data.replace(b"ai_generated", b"pre_ai_human", 1))
        return data

    monkeypatch.setattr(Path, "read_bytes", swap_after_read)
    assert ct.read_validated_manifest(manifest) == (report, expected, entries)
    assert calls == [manifest] and ct._manifest_content_hash(manifest) != expected
    manifest.write_bytes(b"{")
    report, digest, rows = ct.read_validated_manifest(manifest)
    assert report["n_errors"] and digest is None and rows == []


@pytest.mark.parametrize("change", ["during_read", "expected_digest"])
def test_preflight_preserves_cache_even_on_refresh(tmp_path, monkeypatch, change):
    manifest = _write_real_manifest(tmp_path, n_entries=4)
    args = _make_args(manifest)
    cache = tmp_path / "scores.json"
    monkeypatch.setattr(ct, "score_smoothing_entry", _record)
    ct.load_or_score_corpus(args, cache_path=cache)
    frozen = cache.read_bytes(), cache.stat().st_mtime_ns
    args.expect_manifest_sha256 = ct._manifest_content_hash(manifest)
    changed = manifest.read_bytes().replace(b"ai_generated", b"pre_ai_human", 1)
    read = ct.read_validated_manifest

    def swap(path):
        result = read(path)
        path.write_bytes(changed)
        return result

    if change == "during_read":
        monkeypatch.setattr(ct, "read_validated_manifest", swap)
    else:
        manifest.write_bytes(changed)
    monkeypatch.setattr(ct, "score_smoothing_entry", lambda *a, **kw: pytest.fail("unexpected score"))
    with pytest.raises(SystemExit, match="changed|differs"):
        ct.load_or_score_corpus(args, cache_path=cache, refresh=True)
    assert frozen == (cache.read_bytes(), cache.stat().st_mtime_ns)


@pytest.mark.parametrize("change", ["path", "id"])
def test_unresolved_row_or_ambiguous_batch_key_stops_scoring(tmp_path, monkeypatch, change):
    manifest = _write_real_manifest(tmp_path, n_entries=4)
    rows = [json.loads(s) for s in manifest.read_bytes().splitlines()]
    rows[0][change] = 1
    if change == "id":
        rows[1]["id"] = "line_1"  # Same key as the synthesized first id.
    manifest.write_bytes(b"".join((json.dumps(r) + "\n").encode() for r in rows))
    monkeypatch.setattr(ct, "score_smoothing_entry", lambda *a, **kw: pytest.fail("unexpected score"))
    with pytest.raises(SystemExit, match="Manifest|manifest|identifiers"):
        ct.score_corpus(_make_args(manifest))


def test_real_cli_labels_legacy_inspection_and_rejects_stale_inputs(tmp_path):
    manifest = _fixture(tmp_path / "rows")
    cache = tmp_path / "scores.json"
    out = tmp_path / "fresh.json"
    flags = [*_flags(manifest), "--no-tier4", "--records-cache", cache]
    assert _run(tmp_path, *flags, "--out", out).returncode == 0
    payload = json.loads(cache.read_bytes())
    assert payload["scoring_meta"].pop("input_snapshot") == "manifest-and-text-v1"
    cache.write_text(json.dumps(payload), encoding="utf-8")
    frozen = cache.read_bytes(), cache.stat().st_mtime_ns
    inspection = tmp_path / "inspection.json"
    refused = _run(tmp_path, *flags, "--out", inspection)
    assert refused.returncode and "legacy" in refused.stderr and not inspection.exists()
    historical = _run(tmp_path, *flags, "--require-cache-hit", "--out", inspection)
    assert historical.returncode == 0 and "unverified" in historical.stderr
    replay = json.loads(inspection.read_bytes())[0]["replay"]
    assert replay["input_verification"] == "unverified_legacy_cache"
    assert replay["pairs_sha256"] == json.loads(out.read_bytes())[0]["replay"]["pairs_sha256"]
    (manifest.parent / "artificial 1.txt").write_bytes(b"new")
    stale = tmp_path / "stale.json"
    refused = _run(tmp_path, *flags, "--require-cache-hit", "--out", stale)
    assert refused.returncode and "incompatible" in refused.stderr and not stale.exists()
    assert frozen == (cache.read_bytes(), cache.stat().st_mtime_ns)


def test_cached_routing_precedes_opening_text_files(tmp_path, monkeypatch):
    manifest = _write_real_manifest(tmp_path, n_entries=4)
    cache = tmp_path / "scores.json"
    cache.write_bytes(b'{"scoring_meta":{"judge":"fixture"}}')
    monkeypatch.setattr(ct, "_corpus_text_fingerprint",
                        lambda *a, **kw: pytest.fail("opened corpus before routing"))
    with pytest.raises(ct.CalibrationRoutingError, match="routing"):
        ct.load_or_score_corpus(_make_args(manifest), cache_path=cache)


def test_library_marks_legacy_metadata_and_records_only_entry(tmp_path, capsys):
    manifest = _fixture(tmp_path / "rows")
    args = _make_args(manifest)
    cache = tmp_path / "scores.json"
    ct.load_or_score_corpus(args, cache_path=cache)
    payload = json.loads(cache.read_bytes())
    payload["scoring_meta"].pop("input_snapshot")
    cache.write_text(json.dumps(payload), encoding="utf-8")
    before = cache.read_bytes()
    args.require_cache_hit = True
    rows, meta, hit = ct.load_or_score_corpus(args, cache_path=cache)
    assert hit and "unverified" in capsys.readouterr().err.lower()
    assert meta["input_verification"] == "unverified_legacy_cache"
    entry = ct.derive_threshold_from_records(rows, args=args, scoring_meta=meta)
    assert entry["replay"]["scope"] == "records_only"
    assert entry["replay"]["input_verification"] == "unverified_legacy_cache"
    assert cache.read_bytes() == before


def test_subsample_notice_on_cold_and_resumed_scoring_only(tmp_path, monkeypatch, capsys):
    manifest = _write_real_manifest(tmp_path, n_entries=10)
    args = _make_args(manifest, max_entries=6, max_entries_seed=0, records_cache_flush_every=3)
    cache = tmp_path / "scores.json"
    count = 0

    def interrupt(entry, **kw):
        nonlocal count
        count += 1
        if count == 4:
            raise KeyboardInterrupt
        return _record(entry, **kw)

    monkeypatch.setattr(ct, "score_smoothing_entry", interrupt)
    with pytest.raises(KeyboardInterrupt):
        ct.load_or_score_corpus(args, cache_path=cache)
    notice = "Sub-sampling: 6 of 10 entries (3 pos + 3 neg, seed=0)"
    assert capsys.readouterr().out.count(notice) == 1
    monkeypatch.setattr(ct, "score_smoothing_entry", _record)
    assert not ct.load_or_score_corpus(args, cache_path=cache)[2]
    assert capsys.readouterr().out.count(notice) == 1
    assert ct.load_or_score_corpus(args, cache_path=cache)[2]
    assert notice not in capsys.readouterr().out


@pytest.mark.parametrize("failure", [OSError, ValueError, RuntimeError])
def test_initial_read_failure_is_controlled(tmp_path, monkeypatch, failure):
    manifest = _write_real_manifest(tmp_path, n_entries=4)

    def fail(*a, **kw):
        raise failure("secret_marker")

    monkeypatch.setattr(ct, "read_validated_manifest", fail)
    with pytest.raises(SystemExit, match="Cannot read calibration manifest") as error:
        ct.score_corpus(_make_args(manifest))
    assert "secret_marker" not in str(error.value) and "resum" not in str(error.value)


@pytest.mark.parametrize("case", ["legacy", "partial", "unknown", "invalid", "late"])
def test_worker_releases_claim_on_source_refusal(tmp_path, monkeypatch, case):
    import shard_runner as sr

    manifest = _write_real_manifest(tmp_path, n_entries=8)
    base = ["--base-dir", str(tmp_path)]
    assert sr.main([*base, "shard", "--source-manifest", str(manifest),
                    "--run-id", "trial", "--shard-count", "1",
                    "--no-tier2", "--no-tier3", "--no-tier4"]) == 0
    state = sr.state_path(tmp_path, "trial")
    sid, = sr.read_state(state)["shards"]
    path = sr.shard_manifest_path(tmp_path, "trial", sid)
    cache = sr.shard_cache_path(tmp_path, "trial", sid)
    monkeypatch.setattr(ct, "score_smoothing_entry", _record)
    snapshots = []
    calls = []

    def stamp():
        return cache.read_bytes(), cache.stat().st_mtime_ns

    if case == "invalid":
        path.write_bytes(b'{"id":"hidden_row","path":"hidden_path"}' + b"\n")
    elif case != "late":
        ct.load_or_score_corpus(_make_args(path), cache_path=cache)
        payload = json.loads(cache.read_bytes())
        payload["scoring_meta"].pop("input_snapshot", None)
        if case == "unknown":
            payload["scoring_meta"]["input_snapshot"] = "fixture-v99"
        if case == "partial":
            payload["status"] = "in_progress"
            payload["records"] = payload["records"][:3]
        cache.write_text(json.dumps(payload), encoding="utf-8")
        snapshots.append(stamp())
    else:
        # Flush after rows 3 and 6. Change the manifest after row 7 so
        # only the completion check can catch the edit before publication.
        real = ct.load_or_score_corpus

        def short_flush(args, **kw):
            args.records_cache_flush_every = 3
            return real(args, **kw)

        monkeypatch.setattr(ct, "load_or_score_corpus", short_flush)

    def score(entry, **kw):
        calls.append(entry["id"])
        if case == "late" and len(calls) == 7:
            snapshots.append(stamp())
            with path.open("ab") as f:
                f.write(b"\n")
        return _record(entry, **kw)

    monkeypatch.setattr(ct, "score_smoothing_entry", score)
    assert sr.main([*base, "work", "--run-id", "trial"]) == 4
    shard = sr.read_state(state)["shards"][sid]
    assert shard["state"] == "failed"
    reason = shard["failure_reason"]
    assert "Calibration input or cache rejected" in reason
    assert "hidden_" not in reason and str(tmp_path) not in reason
    assert not sr.shard_claim_path(tmp_path, "trial", sid).exists()
    assert len(calls) == (8 if case == "late" else 0)
    if case == "invalid":
        assert not cache.exists()
    else:
        assert snapshots == [stamp()]
        if case == "late":
            assert len(json.loads(cache.read_bytes())["records"]) == 6


@pytest.mark.parametrize("kind", ["exit", "interrupt", "pause", "routing"])
def test_worker_adapter_preserves_control_flow(tmp_path, monkeypatch, kind):
    import shard_runner as sr
    import task_surfaces as ts

    original = {
        "exit": SystemExit("other exit"),
        "interrupt": KeyboardInterrupt(),
        "pause": sr.SigtermInterrupt(n_entries_flushed=1, n_entries_total=4),
        "routing": ts.ShardRoutingError("other route"),
    }[kind]

    def stop(*args, **kwargs):
        raise original

    monkeypatch.setattr(sr, "DEFAULT_SCORER", stop)
    with pytest.raises(type(original)) as failure:
        ts._score_shard_calibration_survey(
            shard_manifest_path=tmp_path / "rows.jsonl", cache_path=tmp_path / "scores.json",
            sigterm_event=None, flush_every=1, task_params={}, run_context=None,
        )
    assert failure.value is original


def test_checkpoint_rehashes_each_distinct_path_once(tmp_path, monkeypatch):
    manifest = _write_real_manifest(tmp_path, n_entries=4)
    rows = [json.loads(line) for line in manifest.read_bytes().splitlines()]
    rows[1]["path"] = rows[0]["path"]
    manifest.write_bytes(b"".join((json.dumps(row) + "\n").encode() for row in rows))
    inputs = ct._scoring_inputs(_make_args(manifest))
    called = []
    digest = ct._file_sha256

    def record(path):
        called.append(str(path))
        return digest(path)

    monkeypatch.setattr(ct, "_file_sha256", record)
    inputs.verify()
    assert sorted(called) == sorted({str(manifest), *(r["path"] for r in rows)})
    Path(rows[0]["path"]).write_bytes(b"changed")
    with pytest.raises(ct.CalibrationInputError, match="changed"):
        inputs.verify()
