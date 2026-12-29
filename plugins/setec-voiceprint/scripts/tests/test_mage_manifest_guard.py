"""Reversed MAGE imports must fail before fresh scoring or a legacy cache hit."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from unittest import mock

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS / "calibration") not in sys.path:
    sys.path.insert(0, str(SCRIPTS / "calibration"))
import calibrate_thresholds as ct
from setec.core.manifest_core import validate_manifest


def _manifest(tmp_path, *rows):
    manifest = tmp_path / "manifest.jsonl"
    with manifest.open("w", encoding="utf-8") as output:
        for index, fields in enumerate(rows):
            path = tmp_path / f"sample{index}.txt"
            path.write_text("An ordinary sample for the test.", encoding="utf-8")
            row = {
                "id": str(index), "path": path.name, "source": "mage",
                "ai_status": "pre_ai_human", "use": ["validation"], **fields,
            }
            output.write(json.dumps(row) + "\n")
    return manifest


def _args(path):
    return argparse.Namespace(manifest=str(path), use="validation", tier2=False, tier3=False)


def _legacy_cache(path, status):
    # Reproduce a cache made by an older installation. Match both hashes,
    # even for a bad import. Building it through the new scorer would fail.
    entries = [e for e in ct.load_manifest_entries(path) if "exclude" not in e["use"]]
    meta = {
        "manifest_sha256": ct._manifest_content_hash(path),
        "corpus_text_fingerprint": ct._corpus_text_fingerprint(entries),
        "use": "validation", "scorer_version": ct.SCORER_CACHE_VERSION,
        "do_tier2": False, "do_tier3": False,
    }
    records = [
        {"id": e["id"], "ai_status": e["ai_status"]}
        for e in entries
    ]
    cache = path.with_name("cache.json")
    cache.write_text(json.dumps({
        "status": status, "scoring_meta": meta, "records": records,
    }), encoding="utf-8")
    return cache


@pytest.mark.parametrize("label,status", [
    ("0", "pre_ai_human"), (1, "ai_generated"),
    (" 1 ", "ai_generated_from_outline"), (1.0, "ai_edited"),
])
def test_source_conflict_identifies_the_row(tmp_path, label, status):
    manifest = _manifest(tmp_path, {"notes": {"label": 1}},
                         {"source": " MAGE ", "ai_status": status, "notes": {"label": label}})
    result = validate_manifest(manifest)
    assert result["n_errors"] == 1
    issue, = [i for i in result["issues"] if i["severity"] == "error"]
    assert issue["lineno"] == 2 and issue["field"] == "notes.label"
    assert "MAGE" in issue["message"] and "rebuild" in issue["message"].lower()


def test_explicit_invalid_labels_are_errors_even_on_unknown_status(tmp_path):
    malformed = [None, True, False, 0.8, 2, "01", "1.0", "+1", "０", [], {}, "private_marker"]
    rows = [{"notes": {"label": value}, "ai_status": "unknown"} for value in malformed]
    result = validate_manifest(_manifest(tmp_path, *rows))
    assert result["n_errors"] == len(malformed)
    assert "private_marker" not in json.dumps(result["issues"])


def test_consistent_unstamped_import_and_unrelated_rows_are_accepted(tmp_path):
    manifest = _manifest(
        tmp_path,
        {"notes": {"label": " 1 "}},
        {"notes": {"label": 0.0}, "ai_status": "ai_generated"},
        {"notes": {"label": "0"}, "ai_status": "ai_edited"},
        {"notes": {"label": 0}, "ai_status": "ai_generated_from_outline"},
        {"notes": {"label": 0}, "ai_status": "unknown"},
        {"source": "other", "notes": {"label": 0}},
        {"notes": {"split": "test"}}, {"notes": "legacy"}, {},
    )
    assert validate_manifest(manifest)["n_errors"] == 0
    cache = _legacy_cache(manifest, "complete")
    with mock.patch.object(ct, "score_corpus", side_effect=AssertionError("unexpected rescore")):
        args = _args(manifest)
        args.require_cache_hit = True  # Explicit read-only inspection of a legacy cache.
        records, _, hit = ct.load_or_score_corpus(args, cache_path=cache)
    assert hit and records == json.loads(cache.read_text(encoding="utf-8"))["records"]


@pytest.mark.parametrize("status", [None, "in_progress", "complete"])
def test_reversed_import_fails_before_score_or_cache_changes(tmp_path, status):
    manifest = _manifest(tmp_path, {"notes": {"label": "0"}},
                         {"notes": {"label": 1}, "ai_status": "ai_generated"})
    cache = _legacy_cache(manifest, status) if status else tmp_path / "new.json"
    if status:
        before = cache.read_bytes(), cache.stat().st_mtime_ns
    with mock.patch.object(ct, "score_smoothing_entry", side_effect=AssertionError("scored")):
        with pytest.raises(SystemExit, match="MAGE"):
            ct.load_or_score_corpus(_args(manifest), cache_path=cache)
    if status:
        assert (cache.read_bytes(), cache.stat().st_mtime_ns) == before
    else:
        assert not cache.exists()


def test_excluded_conflict_blocks_cache_as_it_blocks_fresh_scoring(tmp_path):
    manifest = _manifest(tmp_path, {"notes": {"label": 1}},
                         {"notes": {"label": 0}, "use": ["exclude"]})
    cache = _legacy_cache(manifest, "complete")
    with pytest.raises(SystemExit, match="MAGE"):
        ct.load_or_score_corpus(_args(manifest), cache_path=cache)


@pytest.mark.parametrize("operation", ["read_validated_manifest", "_corpus_text_fingerprint"])
def test_failed_cache_preflight_cannot_bypass_the_fingerprint(tmp_path, operation):
    manifest = _manifest(tmp_path, {"notes": {"label": 1}})
    cache = _legacy_cache(manifest, "complete")
    before = cache.read_bytes(), cache.stat().st_mtime_ns
    with mock.patch.object(ct, operation, side_effect=OSError("private_marker")):
        with pytest.raises(SystemExit) as exc:
            ct.load_or_score_corpus(_args(manifest), cache_path=cache)
    assert "private_marker" not in str(exc.value)
    assert (cache.read_bytes(), cache.stat().st_mtime_ns) == before


def test_cli_refuses_reversed_rows_before_writing_a_survey(tmp_path):
    manifest = _manifest(tmp_path, {"notes": {"label": "0"}})
    report = tmp_path / "survey.json"
    result = subprocess.run([
        sys.executable, str(SCRIPTS / "calibration" / "calibration_survey.py"),
        "--manifest", str(manifest), "--fpr-target", "0.01",
        "--signal", "burstiness_B", "--no-tier2", "--no-tier3", "--out", str(report),
    ], capture_output=True, text=True)
    assert result.returncode == 1 and "MAGE" in result.stderr
    assert not report.exists()
