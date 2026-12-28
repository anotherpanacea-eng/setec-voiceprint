"""End-to-end, offline regression tests for issue #947."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

CAL = Path(__file__).resolve().parents[1] / "calibration"
if str(CAL) not in sys.path:
    sys.path.insert(0, str(CAL))

import calibrate_thresholds as ct


def _fixture(folder):
    folder.mkdir()
    path = folder / "private manifest.jsonl"
    with path.open("x", encoding="utf8") as f:
        for i in range(240):
            target = folder / f"artificial {i}.txt"
            sentences = ["The rest of the pattern uses ordinary words."] * 44 if i % 2 and i < 200 else [
                "Test.", "A longer sentence in the output varies the number of simple tokens in this test example."
            ] * 22
            target.write_text(f"Fixture number {i}. " + " ".join(sentences), encoding="utf8")
            print(json.dumps(dict(id=f"fixture{i}", path=target.name, source="synthetic",
                                  ai_status="ai_generated" if i % 2 else "pre_ai_human",
                                  use=["validation"])), file=f)
    return path


def _flags(manifest):
    return ["--manifest", str(manifest), "--signal", "burstiness_B", "--fpr-target", "0.01",
            "--bootstrap-resamples", "10", "--bootstrap-seed", "91",
            "--no-tier2", "--no-tier3", "--slug", "fixture_only"]


def _run(folder, *args, script=None, ascii_output=False):
    # Use the real script from an unrelated cwd. For the missing-output
    # test, run a disposable copy in case the old implicit write returns.
    code = """
import runpy,sys
class BlockModels:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('torch','transformers','sentence_transformers','spacy'):
            raise ImportError('model dependency disabled for offline test')
sys.meta_path.insert(0, BlockModels())
sys.path[:0] = sys.argv[1:3]
del sys.argv[:3]
try:
    runpy.run_path(sys.argv[0], run_name='__main__')
finally:
    assert not {'torch','transformers','sentence_transformers','spacy'}.intersection(sys.modules)
"""
    if ascii_output:
        code = "import sys;sys.stdout.reconfigure(encoding='ascii',errors='strict')\n" + code
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", code,
         str(CAL.parent), str(CAL), str(script or CAL / "calibrate_thresholds.py"),
         *map(str, args)], cwd=folder, text=True, encoding="utf8",
        capture_output=True, timeout=120,
        env=dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                 HF_TOKEN="fixture_credential", HOME=str(folder / "fixture_home")),
    )
    assert "Traceback" not in result.stderr, result.stderr
    return result


def _materialize(entry, **bindings):
    replay = entry["replay"]
    assert replay["version"] == 1
    assert replay["entrypoint"] == "plugins/setec-voiceprint/scripts/calibration/calibrate_thresholds.py"
    return [str(bindings[x["input"]]) if isinstance(x, dict) else x for x in replay["argv"]]


def _one(path):
    entry, = json.loads(path.read_bytes())
    return entry


def test_exact_cpu_replay_outside_checkout(tmp_path):
    fixture = tmp_path / "operator's files & spaces"
    manifest = _fixture(fixture)
    (fixture / ".fetch_record.json").write_text(json.dumps(dict(
        repo_id="fixture/unrelated", revision="unverified", license="unverified",
    )), encoding="utf8")
    out = tmp_path / "private result.json"
    first = _run(tmp_path, *_flags(manifest), "--notes", "fixture_caveat", "--out", out)
    assert first.returncode == 0, first.stderr
    entry = _one(out)
    assert entry["slug"] == "fixture_only"
    assert entry["corpus"]["license"] == entry["corpus"]["revision"] == "unknown"
    assert entry["corpus"]["name"] == "unknown"
    for secret in ("fixture_credential", "fixture_caveat", "fixture_home", "private manifest",
                   "operator's files", "unverified", "fixture/unrelated", "private result"):
        assert secret not in json.dumps(entry)
    replay = entry["replay"]
    assert replay["scope"] == "standalone"
    assert replay["manifest_sha256"] == ct._manifest_content_hash(manifest)
    assert replay["n_entries_scored"] == replay["n_pairs"] == 240
    assert entry["harness_command"].startswith("# ")
    dest = tmp_path / "new result.json"
    argv = _materialize(entry, manifest=manifest, fresh_output=dest)
    assert {"--no-tier2", "--no-tier3", "--no-tier4"} <= set(argv)
    assert not {"--replace", "--update-ledger", "--refresh-cache", "--notes"} & set(argv)
    second = _run(fixture, *argv)
    assert second.returncode == 0, second.stderr
    again = _one(dest)
    for key in ("slug", "derived_value", "calibration", "signal", "direction", "corpus"):
        assert again[key] == entry[key]
    assert again["calibration"]["bootstrap_seed"] == 91
    assert again["calibration"]["bootstrap_resamples"] == 10
    assert again["calibration"]["tpr_ci_95"] == pytest.approx([.7841052631578947, .870516862170088])
    assert again["replay"]["pairs_sha256"] == replay["pairs_sha256"]
    assert replay["calibrator_sha256"] == ct._manifest_content_hash(CAL / "calibrate_thresholds.py")
    before = (dest.read_bytes(), dest.stat().st_mtime_ns)
    assert _run(fixture, *argv).returncode != 0
    assert (dest.read_bytes(), dest.stat().st_mtime_ns) == before
    rejected = tmp_path / "wrong-input.json"
    manifest.write_bytes(manifest.read_bytes() + b"\n")
    wrong = _run(tmp_path, *_materialize(entry, manifest=manifest, fresh_output=rejected))
    assert wrong.returncode and "Manifest differs" in wrong.stderr and not rejected.exists()


def test_no_implicit_destination_or_modified_bundle(tmp_path):
    script = tmp_path / "plugins" / "example" / "scripts" / "calibration" / "calibrate_thresholds.py"
    script.parent.mkdir(parents=True)
    marker = script.parents[2] / ".claude-plugin" / "plugin.json"
    marker.parent.mkdir()
    marker.write_bytes(b"{}")
    shutil.copytree(CAL.parent / "setec", script.parents[1] / "setec",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(CAL.parents[1] / "register_tiers.d", script.parents[2] / "register_tiers.d")
    script.write_bytes((CAL / script.name).read_bytes())
    bundled = script.with_name("thresholds_calibrated.json")
    bundled.write_bytes(b"[]")
    args = _flags(tmp_path / "absent.jsonl")
    missing = _run(tmp_path, *args, script=script)
    assert missing.returncode == 2 and "--out" in missing.stderr
    assert not (tmp_path / "scripts").exists()
    for flag in ("--out", "--records-cache"):
        flags = [flag, bundled, "--update-ledger"] if flag == "--out" else [
            "--out", tmp_path / "new.json", flag, bundled, "--refresh-cache"]
        result = _run(tmp_path, *args, *flags, script=script)
        assert result.returncode and "bundled" in result.stderr.lower()
    assert bundled.read_bytes() == b"[]"


def test_read_only_replay_of_sampled_cache(tmp_path):
    manifest = _fixture(tmp_path / "inputs")
    cache, out, dest = [tmp_path / p for p in ("fixture_cache.json", "original.json", "target.json")]
    cmd = _flags(manifest) + [
        "--records-cache", cache, "--max-entries", "220", "--max-entries-seed", "0",
        "--comparator-class", "raid", "--bootstrap-confidence", "0.9",
        "--polarity-inversion-margin", "0.03", "--allow-polarity-inversion",
        "--records-cache-flush-every", "90", "--out", out,
    ]
    first = _run(tmp_path, *cmd)
    assert first.returncode == 0, first.stderr
    entry = _one(out)
    assert "fixture_cache" not in json.dumps(entry)
    assert entry["replay"]["scope"] == "subsample"
    assert entry["sub_sample"]["seed"] == 0
    assert entry["calibration"]["bootstrap_confidence"] == .9
    assert entry["calibration"]["tpr_ci_95"] is None and entry["calibration"]["tpr_ci"]
    argv = _materialize(entry, manifest=manifest, fresh_output=dest, records_cache=cache)
    assert {"--require-cache-hit", "--allow-polarity-inversion"} <= set(argv)
    assert argv[argv.index("--max-entries-seed") + 1] == "0"
    assert argv[argv.index("--polarity-inversion-margin") + 1] == "0.03"
    before = (cache.read_bytes(), cache.stat().st_mtime_ns)
    second = _run(tmp_path, *argv)
    assert second.returncode == 0 and "Cache hit:" in second.stdout, second.stderr
    assert _one(dest)["calibration"] == entry["calibration"]
    assert (cache.read_bytes(), cache.stat().st_mtime_ns) == before
    rejected = tmp_path / "rejected.json"
    argv = _materialize(entry, manifest=manifest, fresh_output=rejected, records_cache=cache)
    for payload in ({"status": "in_progress"}, {"status": "complete"}):
        original = json.loads(before[0])
        original.update(payload)
        original["records"].reverse()
        cache.write_text(json.dumps(original), encoding="utf8")
        saved = cache.read_bytes()
        assert _run(tmp_path, *argv).returncode != 0
        assert cache.read_bytes() == saved and not rejected.exists()
    missing = tmp_path / "missing.json"
    argv = _materialize(entry, manifest=manifest, fresh_output=rejected, records_cache=missing)
    assert _run(tmp_path, *argv).returncode != 0
    assert not missing.exists() and not rejected.exists()


@pytest.mark.parametrize("slot", ["out", "cache", "cache-temp", "manifest"])
def test_alias_refused_before_scoring(tmp_path, slot):
    source = tmp_path / "x.json"
    source.write_bytes(b"[]")
    out, cache = tmp_path / "out.json", tmp_path / "cache.json"
    if slot == "out":
        out = cache
    if slot == "cache":
        cache = source
    if slot == "cache-temp":
        out = cache.with_suffix(".json.tmp")
    if slot == "manifest":
        out = source
    result = _run(tmp_path, *_flags(source), "--out", out, "--records-cache", cache, "--refresh-cache")
    assert result.returncode != 0 and "distinct" in result.stderr
    assert source.read_bytes() == b"[]" and list(tmp_path.iterdir()) == [source]


def test_model_settings_and_private_slots(tmp_path, monkeypatch):
    manifest = tmp_path / "fixture.jsonl"
    manifest.write_text("synthetic", encoding="utf8")
    out = tmp_path / "audit.json"
    rows = _rows()

    def score(args, **kwargs):
        return rows, {"comparator_class": "raid", "judge": "chatgpt", "generator": "gpt-4o",
                      "surprisal_dtype_resolved": "fp32", "embedding_dtype_resolved": "bf16",
                      "manifest_sha256": ct._manifest_content_hash(manifest)}, False

    monkeypatch.setattr(ct, "load_or_score_corpus", score)
    assert ct.main([
        "--manifest", str(manifest), "--signal", "surprisal_sd", "--fpr-target", ".01",
        "--tier2", "--tier3", "--tier4", "--surprisal-model", "gpt2",
        "--embedding-model", str(tmp_path / "fixture_model"), "--embedding-device", "cpu",
        "--surprisal-revision", "a" * 40, "--embedding-revision", "fixture_private",
        "--embedding-dtype", "bf16", "--surprisal-dtype", "fp32", "--surprisal-batch-size", "7",
        "--comparator-class", "raid", "--judge", "chatgpt", "--generator", "gpt-4o",
        "--bootstrap-resamples", "10", "--out", str(out),
    ]) == 0
    entry = _one(out)
    assert "fixture_model" not in json.dumps(entry) and "fixture_private" not in json.dumps(entry)
    assert not entry["slug"].startswith("editlens_")
    assert entry["replay"]["selected_models"] == {
        "embedding": "<operator-input>", "surprisal": "openai-community/gpt2",
    }
    assert entry["replay"]["surprisal_dtype_resolved"] == "fp32"
    assert entry["replay"]["embedding_dtype_resolved"] == "bf16"
    inputs = tmp_path / "original.json"
    assert entry["replay"]["local_input_names"] == ["embedding_model", "embedding_revision"]
    inputs.write_text(json.dumps(dict(embedding_model=str(tmp_path / "fixture_model"),
                                      embedding_revision="fixture_private")), encoding="utf8")
    argv = _materialize(entry, manifest=manifest, fresh_output="fresh.json", expect_local_inputs=inputs,
                        embedding_model="bound model", embedding_revision="bound revision")
    assert {"--tier2", "--tier3", "--tier4"} <= set(argv)
    for key, value in [
        ("surprisal-model", "gpt2"), ("surprisal-revision", "a" * 40),
        ("embedding-model", "bound model"), ("embedding-revision", "bound revision"),
        ("embedding-device", "cpu"), ("embedding-dtype", "bf16"),
        ("surprisal-dtype", "fp32"), ("surprisal-batch-size", "7"),
        ("comparator-class", "raid"), ("judge", "chatgpt"), ("generator", "gpt-4o"),
    ]:
        assert argv[argv.index("--" + key) + 1] == value

    fresh = tmp_path / "verified.json"
    original = _materialize(entry, manifest=manifest, fresh_output=fresh, expect_local_inputs=inputs,
                            embedding_model=tmp_path / "fixture_model", embedding_revision="fixture_private")
    assert ct.main(original) == 0
    assert _one(fresh)["calibration"] == entry["calibration"]
    monkeypatch.setattr(ct, "load_or_score_corpus", lambda *a, **kw: pytest.fail("started scoring"))
    for key, bad in [
        ("embedding-model", "fixture/other"), ("embedding-revision", "other-revision"),
        ("embedding-device", "cuda"), ("embedding-dtype", "fp32"),
        ("surprisal-model", "fixture/other"), ("surprisal-revision", "b" * 40),
        ("surprisal-dtype", "bf16"), ("surprisal-batch-size", "8"),
        ("bootstrap-seed", "90"), ("bootstrap-resamples", "100"),
    ]:
        wrong = original.copy()
        wrong[wrong.index("--out") + 1] = str(tmp_path / "unused.json")
        wrong[wrong.index("--" + key) + 1] = bad
        with pytest.raises(SystemExit, match="Settings differ"):
            ct.main(wrong)
        assert not (tmp_path / "unused.json").exists()


def _rows():
    column = ct.COMPRESSION_HEURISTICS["surprisal_sd"].signal_path
    return [dict(label=i % 2, usable_for_metrics=True,
                 per_signal_scores={column: (1 if i % 2 else 4) + i / 1000}) for i in range(240)]


def _mock_cli(tmp_path, monkeypatch):
    manifest = tmp_path / "fixture.jsonl"
    manifest.write_bytes(b"fixture")
    def score(args, **kw):
        return _rows(), {"manifest_sha256": ct._manifest_content_hash(manifest)}, False
    monkeypatch.setattr(ct, "load_or_score_corpus", score)
    return ["--manifest", str(manifest), "--signal", "surprisal_sd", "--fpr-target", ".01",
            "--no-tier2", "--no-tier3", "--bootstrap-resamples", "10"]


def test_source_declaration_must_bind_this_manifest(tmp_path, monkeypatch):
    folder = tmp_path / "nested"
    folder.mkdir()
    flags = _mock_cli(folder, monkeypatch)
    manifest = Path(flags[1])
    valid = dict(repo_id="yaful/MAGE", revision="a" * 40, license="MIT",
                 manifest_sha256=ct._manifest_content_hash(manifest))
    (tmp_path / ".fetch_record.json").write_text(json.dumps(valid), encoding="utf8")
    record = folder / ".fetch_record.json"
    for index, payload in enumerate([
        None, [], {**valid, "revision": "moving"},
        {**valid, "manifest_sha256": "sha256:" + "0" * 64},
        {**valid, "repo_id": "fixture/private"},
        {**valid, "license": "fixture_unknown"}, valid,
    ]):
        if payload is not None:
            record.write_text(json.dumps(payload), encoding="utf8")
        out = folder / f"result{index}.json"
        assert ct.main([*flags, "--out", str(out)]) == 0
        corpus = _one(out)["corpus"]
        assert corpus["license"] == ("MIT" if payload == valid else "unknown")
        if index < 5:
            assert corpus["name"] == corpus["source"] == corpus["revision"] == "unknown"
        else:
            assert corpus["name"] == valid["repo_id"] and corpus["revision"] == valid["revision"]
        assert "fixture_" not in str(corpus)


def test_deliberate_legacy_update_and_slug_protection(tmp_path, monkeypatch):
    args = _mock_cli(tmp_path, monkeypatch)
    out = tmp_path / "ledger.json"
    legacy = {"slug": "first", "signal": "surprisal_sd", "calibration": {},
              "derived_value": 2, "harness_command": "historical display"}
    out.write_text(json.dumps([legacy]), encoding="utf8")
    args += ["--out", str(out)]
    before = out.read_bytes()
    for extra in ([], ["--replace"], ["--update-ledger", "--slug", "first"],
                  ["--update-ledger", "--replace", "--slug", "absent"]):
        with pytest.raises(SystemExit):
            ct.main([*args, *extra])
        assert out.read_bytes() == before
    assert ct.main([*args, "--update-ledger", "--slug", "second"]) == 0
    one, two = json.loads(out.read_bytes())
    assert one == legacy and two["slug"] == "second"
    assert "--update-ledger" not in two["replay"]["argv"]
    assert ct.main([*args, "--update-ledger", "--replace", "--slug", "first"]) == 0
    replaced, other = json.loads(out.read_bytes())
    assert replaced["slug"] == "first" and replaced["derived_value"] == 4
    assert other == two


@pytest.mark.parametrize("content", [b"{}", b"[{}]", b"not json", b'["unknown"]',
    b'[{"slug":"a","slug":"b","signal":"s","calibration":{},"derived_value":1}]'])
def test_refuse_malformed_ledger_without_scoring(tmp_path, monkeypatch, content):
    args = _mock_cli(tmp_path, monkeypatch)
    monkeypatch.setattr(ct, "derive_threshold", lambda *_: pytest.fail("scored"))
    out = tmp_path / "ledger.json"
    out.write_bytes(content)
    with pytest.raises(SystemExit, match="ledger"):
        ct.main([*args, "--out", str(out), "--update-ledger"])
    assert out.read_bytes() == content


@pytest.mark.parametrize("update", [False, True])
def test_preserve_concurrent_writer(tmp_path, monkeypatch, update):
    out = tmp_path / "ledger.json"
    args = _mock_cli(tmp_path, monkeypatch) + ["--out", str(out)]
    if update:
        out.write_bytes(b"[]")
        args.append("--update-ledger")
    score = ct.load_or_score_corpus

    def concurrent(*a, **kw):
        out.write_bytes(b"new evidence")
        return score(*a, **kw)

    monkeypatch.setattr(ct, "load_or_score_corpus", concurrent)
    if update:
        with pytest.raises(SystemExit, match="changed"):
            ct.main(args)
    else:
        assert ct.main(args) != 0
    assert out.read_bytes() == b"new evidence"
    assert not list(tmp_path.glob(".calibration-*")) and not list(tmp_path.glob("*.lock"))


@pytest.mark.parametrize("fast", [False, True])
def test_no_standalone_command_for_records_or_pairs(tmp_path, fast):
    import argparse
    args = argparse.Namespace(
        signal="surprisal_sd", use="validation", fpr_target=.01, bootstrap_resamples=10,
        bootstrap_confidence=.95, bootstrap_seed=91, manifest=str(tmp_path / "fixture.jsonl"),
        notes="fixture_caveat", slug="sharded_fixture", tier3=True, tier4=True,
    )
    entry = ct.derive_threshold_from_records(
        [] if fast else _rows(), args=args, scoring_meta={},
        pre_extracted_pairs=[(i % 2, 1 if i % 2 else 4) for i in range(240)] if fast else None,
    )
    assert entry["replay"]["scope"] == ("pairs_only" if fast else "records_only")
    assert entry["replay"]["argv"] is None
    assert entry["replay"]["redacted_routing"] == []
    assert "No standalone replay" in entry["harness_command"]
    assert "fixture_caveat" not in json.dumps(entry)


@pytest.mark.parametrize("slot", ["cache", "temporary"])
def test_do_not_refresh_over_earlier_evidence(tmp_path, monkeypatch, slot):
    args = _mock_cli(tmp_path, monkeypatch)
    monkeypatch.setattr(ct, "derive_threshold", lambda *_: pytest.fail("scored"))
    cache = tmp_path / "cache.json"
    old = cache if slot == "cache" else cache.with_suffix(".json.tmp")
    old.write_bytes(b'[{"slug":"earlier"}]')
    out = tmp_path / "new.json"
    with pytest.raises(SystemExit, match="cache|refresh"):
        ct.main([*args, "--out", str(out), "--records-cache", str(cache), "--refresh-cache"])
    assert old.read_bytes() == b'[{"slug":"earlier"}]' and not out.exists()


def test_noop_cap_replays_full_cache(tmp_path):
    manifest = _fixture(tmp_path / "fixture")
    cache, out, dest = [tmp_path / p for p in ("scores.json", "original.json", "again.json")]
    run = _run(tmp_path, *_flags(manifest), "--records-cache", cache,
               "--max-entries", "240", "--out", out)
    assert run.returncode == 0, run.stderr
    entry = _one(out)
    assert "sub_sample" not in entry and entry["replay"]["scope"] == "standalone"
    argv = _materialize(entry, manifest=manifest, fresh_output=dest, records_cache=cache)
    replay = _run(tmp_path, *argv)
    assert replay.returncode == 0 and "Cache hit:" in replay.stdout, replay.stderr
    assert _one(dest)["calibration"] == entry["calibration"]


@pytest.mark.parametrize("value", ["NaN", "Infinity", "1e999"])
def test_nonfinite_prior_metric_stops_before_scoring(tmp_path, monkeypatch, value):
    args = _mock_cli(tmp_path, monkeypatch)
    monkeypatch.setattr(ct, "derive_threshold", lambda *_: pytest.fail("scored"))
    ledger = tmp_path / "prior.json"
    raw = ('[{"slug":"a","signal":"s","calibration":{"auc":' +
           value + '},"derived_value":1}]').encode()
    ledger.write_bytes(raw)
    with pytest.raises(SystemExit, match="ledger"):
        ct.main([*args, "--out", str(ledger), "--update-ledger"])
    assert ledger.read_bytes() == raw


@pytest.mark.parametrize("value", [b'{"x":1}', b'null', b'not json',
    b'{"scoring_meta":{"manifest_sha256":"stale"},"records":[]}', b'{"records":[]}'])
def test_ordinary_cache_use_preserves_unrelated_or_stale_files(tmp_path, monkeypatch, value):
    path = tmp_path / "fixture.jsonl"
    path.write_bytes(b"")
    target = tmp_path / "settings.json"
    target.write_bytes(value)
    out = tmp_path / "result.json"
    monkeypatch.setattr(ct, "_require_valid_manifest", lambda *_: None)
    monkeypatch.setattr(ct, "score_corpus", lambda *a, **kw: pytest.fail("scored"))
    with pytest.raises(SystemExit, match="cache"):
        ct.main([*_flags(path), "--records-cache", str(target), "--out", str(out)])
    assert target.read_bytes() == value and not out.exists()


def test_public_ledger_is_legacy_readable():
    raw = (CAL / "thresholds_calibrated.json").read_bytes()
    assert ct._ledger_rows(raw) == json.loads(raw)


def test_private_routing_is_bound_without_copying_ids(tmp_path):
    manifest = _fixture(tmp_path / "inputs")
    out = tmp_path / "original.json"
    private_id = "fixture/private-model"
    run = _run(tmp_path, *_flags(manifest), "--generator", private_id, "--out", out)
    assert run.returncode == 0, run.stderr
    entry = _one(out)
    assert private_id not in json.dumps(entry)
    assert entry["replay"]["redacted_routing"] == ["generator"]
    dest = tmp_path / "result.json"
    inputs = tmp_path / "original inputs.json"
    assert entry["replay"]["local_input_names"] == ["generator"]
    # Two private IDs must produce identical public settings metadata.
    other = tmp_path / "different.json"
    other_id = "fixture/different-model"
    run = _run(tmp_path, *_flags(manifest), "--generator", other_id, "--out", other)
    assert run.returncode == 0
    assert _one(other)["replay"] == entry["replay"]
    for raw in (None, b"[]", b"{}", b'{"generator":"x","generator":"y"}', b'{"out":"x"}'):
        if raw is not None:
            inputs.write_bytes(raw)
        flags = _materialize(entry, manifest=manifest, fresh_output=dest,
                             generator=private_id, expect_local_inputs=inputs)
        assert _run(tmp_path, *flags).returncode != 0 and not dest.exists()
    inputs.write_text(json.dumps({"generator": private_id}), encoding="utf8")
    for value in (other_id, private_id):
        flags = _materialize(entry, manifest=manifest, fresh_output=dest,
                             generator=value, expect_local_inputs=inputs)
        replay = _run(tmp_path, *flags)
        if value == private_id:
            assert replay.returncode == 0 and _one(dest)["calibration"] == entry["calibration"]
        else:
            assert replay.returncode and "Settings differ" in replay.stderr
            assert not dest.exists()


def test_redirected_ascii_output_with_unicode_paths(tmp_path):
    folder = tmp_path / "fichiers été"
    manifest = _fixture(folder)
    out, cache = folder / "résultat.json", folder / "cache.json"
    args = [*_flags(manifest), "--records-cache", cache, "--out", out]
    first = _run(tmp_path, *args, ascii_output=True)
    assert first.returncode == 0, first.stderr
    entry = _one(out)
    fresh = folder / "résultat suivant.json"
    argv = _materialize(entry, manifest=manifest, fresh_output=fresh, records_cache=cache)
    result = _run(tmp_path, *argv, ascii_output=True)
    assert result.returncode == 0 and "Cache hit:" in result.stdout
    assert _one(fresh)["calibration"] == entry["calibration"]


def test_nonfinite_score_is_excluded_from_replay_count(tmp_path, monkeypatch):
    flags = _mock_cli(tmp_path, monkeypatch)
    rows = _rows()
    rows[0]["per_signal_scores"][ct.COMPRESSION_HEURISTICS["surprisal_sd"].signal_path] = float("nan")
    monkeypatch.setattr(ct, "load_or_score_corpus", lambda *a, **kw: (rows, {}, False))
    out = tmp_path / "new.json"
    assert ct.main([*flags, "--out", str(out)]) == 0
    entry = _one(out)
    assert entry["replay"]["n_pairs"] == 239
    assert entry["calibration"]["n_neg"] == 119
    assert entry["calibration"]["n_pos"] == 120


def test_fpr_upper_endpoint_is_replayable(tmp_path, monkeypatch):
    flags = _mock_cli(tmp_path, monkeypatch)
    flags[flags.index("--fpr-target") + 1] = "1"
    out = tmp_path / "new.json"
    assert ct.main([*flags, "--out", str(out)]) == 0
    argv = _materialize(_one(out), manifest=flags[1], fresh_output=tmp_path / "again.json")
    assert argv[argv.index("--fpr-target") + 1] == "1.0"
    assert ct.main(argv) == 0


def test_each_cli_option_has_an_explicit_replay_policy(tmp_path, monkeypatch):
    flags = _mock_cli(tmp_path, monkeypatch)
    parsed = set()
    check = ct._check_destinations

    def inspect_options(args):
        parsed.update(vars(args))
        return check(args)

    monkeypatch.setattr(ct, "_check_destinations", inspect_options)
    out = tmp_path / "new.json"
    assert ct.main([*flags, "--out", str(out)]) == 0
    replay = _one(out)["replay"]
    literal_flags = {
        item[2:].replace("-", "_").removeprefix("no_")
        for item in replay["argv"] if isinstance(item, str) and item.startswith("--")
    }
    conditional = {
        "max_entries", "max_entries_seed", "bootstrap_device", "bootstrap_chunk_size",
        "embedding_model", "embedding_revision", "embedding_device",
        "surprisal_model", "surprisal_revision", "comparator_class", "judge", "generator",
        "records_cache", "require_cache_hit", "allow_polarity_inversion", "expect_local_inputs",
    }
    # Omit free text, write permissions and cache management on every replay.
    omit = {"notes", "replace", "update_ledger", "refresh_cache", "records_cache_flush_every"}
    assert not literal_flags & omit
    assert parsed == literal_flags | conditional | omit


def test_first_cache_hit_checks_the_original_scoring_request(tmp_path):
    manifest = _fixture(tmp_path / "inputs")
    cache = tmp_path / "scores.json"
    base = _flags(manifest) + ["--records-cache", cache]
    assert _run(tmp_path, *base, "--out", tmp_path / "initial.json").returncode == 0
    # Simulate cached tier metadata. The measured signal is model-free.
    # No model tier runs, even on the mismatch path.
    data = json.loads(cache.read_bytes())
    meta = data["scoring_meta"]
    meta.update(do_tier4=True, surprisal_batch_size=5,
                surprisal_dtype_requested="fp32", surprisal_dtype_resolved=None,
                do_tier3=True, embedding_model="minilm",
                embedding_dtype_requested="bf16", embedding_dtype_resolved=None)
    cache.write_text(json.dumps(data), encoding="utf8")
    before = (cache.read_bytes(), cache.stat().st_mtime_ns)
    args = base + ["--tier4", "--surprisal-batch-size", "5", "--surprisal-dtype", "fp32",
                   "--tier3", "--embedding-model", "minilm", "--embedding-dtype", "bf16"]
    match = tmp_path / "match.json"
    run = _run(tmp_path, *args, "--require-cache-hit", "--out", match)
    assert run.returncode == 0 and "Cache hit:" in run.stdout, run.stderr
    expected = {"surprisal_batch_size": 5, "surprisal_dtype": "fp32", "embedding_dtype": "bf16"}
    assert _one(match)["replay"]["score_request"] == expected
    unused = tmp_path / "wrong.json"
    for key, wrong in [("--surprisal-batch-size", "13"), ("--surprisal-dtype", "bf16"),
                       ("--embedding-dtype", "fp32")]:
        changed = args.copy()
        changed[changed.index(key) + 1] = wrong
        run = _run(tmp_path, *changed, "--out", unused)
        assert run.returncode and "scoring request" in run.stderr
        assert not unused.exists() and "Cache hit:" not in run.stdout
        assert before == (cache.read_bytes(), cache.stat().st_mtime_ns)

    # A complete legacy cache can still be read. No absent setting can
    # be attributed to the original scorer, or extended on a partial run.
    del meta["surprisal_batch_size"]
    cache.write_text(json.dumps(data), encoding="utf8")
    legacy = tmp_path / "legacy.json"
    run = _run(tmp_path, *args, "--require-cache-hit", "--out", legacy)
    assert run.returncode == 0, run.stderr
    assert _one(legacy)["replay"]["score_request"] == {**expected, "surprisal_batch_size": None}
    data["status"] = "in_progress"
    cache.write_text(json.dumps(data), encoding="utf8")
    before = cache.read_bytes()
    failed = _run(tmp_path, *args, "--out", unused)
    assert failed.returncode and "scoring request" in failed.stderr
    assert not unused.exists() and cache.read_bytes() == before


def test_invalid_cache_controls_and_update_lock_stop_before_scoring(tmp_path, monkeypatch):
    flags = _mock_cli(tmp_path, monkeypatch)
    monkeypatch.setattr(ct, "derive_threshold", lambda *_: pytest.fail("started scoring"))
    cache = tmp_path / "scores.json"
    cache.write_text(json.dumps({"records": [], "scoring_meta": {"manifest_sha256": "fixture"}}))
    before = cache.read_bytes()
    out = tmp_path / "ledger.json"
    for option in (["--records-cache-flush-every", "0"], ["--tier4", "--surprisal-batch-size", "0"]):
        with pytest.raises(SystemExit, match="positive"):
            ct.main([*flags, *option, "--out", str(out), "--records-cache", str(cache), "--refresh-cache"])
        assert cache.read_bytes() == before and not out.exists()
    out.write_bytes(b"[]")
    lock = out.with_name(out.name + ".lock")
    lock.mkdir()
    with pytest.raises(SystemExit, match="update lock"):
        ct.main([*flags, "--out", str(out), "--update-ledger"])
    assert lock.is_dir() and out.read_bytes() == b"[]"
