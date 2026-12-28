#!/usr/bin/env python3
"""Regression tests for mage_to_manifest.py.

Same pyarrow-mock strategy as test_raid_to_manifest.py.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CALIB_DIR = ROOT / "calibration"
if str(CALIB_DIR) not in sys.path:
    sys.path.insert(0, str(CALIB_DIR))

try:
    import pytest  # type: ignore
except ImportError:  # pragma: no cover
    pytest = None


@pytest.fixture(autouse=True)
def _pyarrow_cleanup():
    """See test_raid_to_manifest.py — restores sys.modules after
    each test so the pyarrow mock doesn't leak and break
    downstream tests that import sklearn (which reads
    pyarrow.__version__)."""
    saved = {
        name: sys.modules.get(name)
        for name in ("pyarrow", "pyarrow.parquet", "mage_to_manifest")
    }
    try:
        yield
    finally:
        for name, mod in saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod


def _install_mock_pyarrow(rows_by_file: dict[str, list[dict]]) -> None:
    fake_pa = types.ModuleType("pyarrow")
    fake_pq = types.ModuleType("pyarrow.parquet")
    fake_pa.__version__ = "0.0.0-mock"
    fake_pq.__version__ = "0.0.0-mock"

    class _FakeBatch:
        def __init__(self, rows):
            self._rows = rows

        def to_pylist(self):
            return list(self._rows)

    class _FakeParquetFile:
        def __init__(self, path):
            self._path = Path(path)
            rows = rows_by_file.get(self._path.name) or []
            self.schema_arrow = types.SimpleNamespace(names=list(rows[0]) if rows else [])

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def iter_batches(self):
            yield _FakeBatch(
                rows_by_file.get(self._path.name, []),
            )

    fake_pq.ParquetFile = _FakeParquetFile
    fake_pa.parquet = fake_pq
    sys.modules["pyarrow"] = fake_pa
    sys.modules["pyarrow.parquet"] = fake_pq


def _import_mage_to_manifest():
    if "mage_to_manifest" in sys.modules:
        del sys.modules["mage_to_manifest"]
    import mage_to_manifest  # type: ignore
    return mage_to_manifest


def _write_fake_parquet(dirpath: Path, name: str) -> Path:
    p = dirpath / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"\x00FAKE PARQUET\x00")
    return p


def _write_real_csv(
    dirpath: Path, name: str, rows: list[dict],
) -> Path:
    """Drop a real CSV file with the supplied rows. HF ships
    MAGE as CSV at the repo root, so this is the on-disk shape
    the converter sees in production."""
    import csv as _csv
    p = dirpath / name
    p.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        p.write_text("", encoding="utf-8")
        return p
    fieldnames = sorted({k for r in rows for k in r.keys()})
    with p.open("w", encoding="utf-8", newline="") as fh:
        writer = _csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
    return p


# ---------- Label mapping ----------


class TestAiStatusForLabel:
    def test_label_1_is_human(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._ai_status_for_label(1) == "pre_ai_human"

    def test_label_0_is_ai(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._ai_status_for_label(0) == "ai_generated"

    def test_unknown_label_returns_unknown(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._ai_status_for_label("not-a-number") == "unknown"
        assert mt._ai_status_for_label(None) == "unknown"
        assert mt._ai_status_for_label(99) == "unknown"


def test_published_mage_labels_through_cli(tmp_path):
    """The authors document 0 for machine and 1 for human in the data guide.
    https://github.com/yafuly/MAGE/blob/6d11f851184b9f04166f952ddc1f47727f36710f/README.md
    """
    data = tmp_path / "input"
    data.mkdir()
    (data / "test_ood_set_gpt_para.csv").write_text(
        'text,label,src\r\n"One line,\r\nthen two.",1,cnn_human\r\n'
        'Synthetic rewrite.,0,cnn_human_para\r\n'
        'Invalid.,01,ignore_me\r\n'
        'Generated and rewritten.,0,cnn_gpt4_para\r\n'
        'Still human.,1,paraphrase_control\r\n',
        encoding="utf-8-sig", newline="",
    )
    manifest = tmp_path / "manifest.jsonl"
    command = [
        sys.executable, str(CALIB_DIR / "mage_to_manifest.py"),
        "--source-dir", str(data), "--manifest", str(manifest),
        "--text-dir", str(tmp_path / "text"), "--allow-public-output",
        "--outline-sources", "paraphrase_control",
    ]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    entries = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()]
    assert "1 unknown label" in result.stdout
    assert [
        (e["source_id"], e["notes"]["label"], e["ai_status"]) for e in entries
    ] == [
        ("cnn_human", "1", "pre_ai_human"),
        ("cnn_human_para", "0", "ai_generated"),
        ("cnn_gpt4_para", "0", "ai_generated"),
        ("paraphrase_control", "1", "pre_ai_human"),
    ]
    assert entries[2]["id"] == "mage_test_ood_gpt_para_0000003"
    assert all(e["notes"]["split"] == "test_ood_gpt_para" for e in entries)
    assert all("attack" not in e["notes"] for e in entries)
    assert all(e["notes"]["label_convention"] == "0=machine,1=human" for e in entries)
    import manifest_validator as mv
    validated = mv.validate_manifest(str(manifest))
    assert validated["n_errors"] == 0, validated["issues"]


def test_no_usable_label_fails(tmp_path, capsys):
    data = tmp_path / "input"
    _write_real_csv(data, "test.csv", [{"text": "Invalid.", "label": "1e0"}])
    mt = _import_mage_to_manifest()
    manifest = tmp_path / "rows.jsonl"
    manifest.write_text("previous run", encoding="utf-8")
    code = mt.main([
        "--source-dir", str(data), "--manifest", str(manifest),
        "--text-dir", str(tmp_path / "text"), "--allow-public-output",
    ])
    assert code != 0
    assert manifest.read_text(encoding="utf-8") == "previous run"
    assert "1 unknown label" in capsys.readouterr().out


def test_binary_labels_without_casting_invalid_values():
    mt = _import_mage_to_manifest()
    for zero in (" 0 ", 0, -0.0):
        assert mt._ai_status_for_label(zero) == "ai_generated"
    for one in (" 1 ", 1, 1.0):
        assert mt._ai_status_for_label(one) == "pre_ai_human"
    for invalid in (True, False, 0.8, -0.1, float("inf"), float("nan"), "01", "1e0"):
        assert mt._ai_status_for_label(invalid) == "unknown"


# ---------- Split inference ----------


class TestSplitForParquet:
    def test_train_inferred(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_parquet(
            "train-00000.parquet"
        ) == "train"

    def test_validation_inferred(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_parquet(
            "validation-x.parquet"
        ) == "val"

    def test_val_inferred(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_parquet("val-x.parquet") == "val"

    def test_test_inferred(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_parquet("test-x.parquet") == "test"

    def test_unknown_split(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_parquet("random.parquet") == "unknown"


# ---------- End-to-end ----------


class TestManifestValidatorRoundTrip:
    """End-to-end: the converter's output must pass
    `manifest_validator.validate_manifest` cleanly. v1.42.3
    maps converter output to the validator's allowed
    vocabularies and omits the `register` field rather than
    asserting a bogus value."""

    def test_converted_manifest_passes_validator(self, tmp_path):
        rows = [
            {"text": "Human prose.", "label": "1",
             "src": "cmv_human"},
            {"text": "Machine prose.", "label": "0",
             "src": "gpt-4-turbo"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(source_dir, "train.csv", rows)
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        assert mt.convert(args) == 0
        import manifest_validator as mv  # type: ignore
        result = mv.validate_manifest(str(manifest_path))
        assert result["n_errors"] == 0, result["issues"]


    def test_register_field_omitted(self, tmp_path):
        # MAGE entries should NOT carry a `register` field —
        # the source dataset varies per row and no single
        # validator-allowed value fits honestly.
        rows = [{"text": "x", "label": "0", "src": "s"}]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(source_dir, "train.csv", rows)
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(source_dir / "manifest.jsonl"),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        assert mt.convert(args) == 0
        entry = json.loads(
            (source_dir / "manifest.jsonl").read_text(
                encoding="utf-8",
            ).strip().splitlines()[0]
        )
        assert "register" not in entry


class TestConvertEndToEndCSV:
    """End-to-end on the CSV input path. HF ships MAGE as
    `train.csv`, `valid.csv`, `test.csv`, plus two OOD slices
    (`test_ood_set_gpt.csv`, `test_ood_set_gpt_para.csv`)."""

    def test_csv_basic_conversion(self, tmp_path):
        rows = [
            {"text": "Human text here.", "label": "1",
             "source": "cnn_dailymail"},
            {"text": "Machine text here.", "label": "0",
             "source": "gpt-4-turbo"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(source_dir, "train.csv", rows)
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 0
        entries = [
            json.loads(line)
            for line in manifest_path.read_text(
                encoding="utf-8",
            ).strip().splitlines()
        ]
        assert len(entries) == 2
        assert [e["ai_status"] for e in entries] == ["pre_ai_human", "ai_generated"]
        # Notes block points at the CSV.
        for e in entries:
            assert e["notes"]["source_file"] == "train.csv"
            assert e["notes"]["split"] == "train"

    def test_ood_split_inferred_from_csv_name(self, tmp_path):
        # MAGE's OOD slices should be distinguishable in the
        # manifest so calibration runs can slice on them.
        rows = [{"text": "x", "label": "0", "source": "s"}]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(
            source_dir, "test_ood_set_gpt_para.csv", rows,
        )
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 0
        entry = json.loads(
            manifest_path.read_text(
                encoding="utf-8",
            ).strip().splitlines()[0]
        )
        assert entry["notes"]["split"] == "test_ood_gpt_para"


class TestSplitForSourceFile:
    """The renamed helper recognizes both parquet- and CSV-style
    filename conventions, including MAGE's OOD slice names."""

    def test_recognizes_ood_gpt(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_source_file(
            "test_ood_set_gpt.csv"
        ) == "test_ood_gpt"

    def test_recognizes_ood_para(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_source_file(
            "test_ood_set_gpt_para.csv"
        ) == "test_ood_gpt_para"

    def test_valid_csv_is_val(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._split_for_source_file("valid.csv") == "val"

    def test_backwards_compatible_alias(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        # External callers that imported the old name still work.
        assert mt._split_for_parquet is mt._split_for_source_file


class TestConvertEndToEnd:
    def test_basic_conversion(self, tmp_path):
        rows = [
            {"text": "Human text here.", "label": 1, "source": "cnn_dailymail"},
            {"text": "Machine text here.", "label": 0, "source": "gpt-4-turbo"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_fake_parquet(source_dir, "train-x.parquet")
        (source_dir / ".fetch_record.json").write_text(
            json.dumps({"repo_id": "yaful/MAGE", "revision": "abc"}),
            encoding="utf-8",
        )
        _install_mock_pyarrow({"train-x.parquet": rows})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 0
        entries = [
            json.loads(line)
            for line in manifest_path.read_text(
                encoding="utf-8",
            ).strip().splitlines()
        ]
        assert len(entries) == 2
        assert [e["ai_status"] for e in entries] == ["pre_ai_human", "ai_generated"]
        for e in entries:
            assert e["source"] == "mage"
            assert e["privacy"] == "shareable"
            assert e["language_status"] == "native"
            assert e["notes"]["hf_revision"] == "unknown"
            assert e["editing_status"] == "raw_draft"
            assert "register" not in e
            text_file = manifest_path.parent / e["path"]
            assert text_file.is_file()

    def test_unknown_label_rows_skipped(self, tmp_path):
        rows = [
            {"text": "valid", "label": 0, "source": "a"},
            {"text": "weird", "label": "nan", "source": "b"},
            {"text": "valid", "label": 1, "source": "c"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_fake_parquet(source_dir, "train-x.parquet")
        _install_mock_pyarrow({"train-x.parquet": rows})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 0
        entries = [
            json.loads(line)
            for line in manifest_path.read_text(
                encoding="utf-8",
            ).strip().splitlines()
        ]
        assert len(entries) == 2

    def test_empty_text_skipped(self, tmp_path):
        rows = [
            {"text": "", "label": 0, "source": "a"},
            {"text": "real", "label": 0, "source": "b"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_fake_parquet(source_dir, "train-x.parquet")
        _install_mock_pyarrow({"train-x.parquet": rows})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(source_dir / "manifest.jsonl"),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 0
        entries = [
            json.loads(line)
            for line in (
                source_dir / "manifest.jsonl"
            ).read_text(encoding="utf-8").strip().splitlines()
        ]
        assert len(entries) == 1

    def test_split_recorded_in_notes(self, tmp_path):
        rows = [{"text": "x", "label": 0, "source": "s"}]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_fake_parquet(source_dir, "validation-x.parquet")
        _install_mock_pyarrow({"validation-x.parquet": rows})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(source_dir / "manifest.jsonl"),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 0
        entry = json.loads(
            (source_dir / "manifest.jsonl").read_text(
                encoding="utf-8",
            ).strip().splitlines()[0]
        )
        assert entry["notes"]["split"] == "val"

    def test_missing_source_dir_returns_1(self, tmp_path):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        import argparse
        args = argparse.Namespace(
            source_dir=str(tmp_path / "nope"),
            manifest=str(tmp_path / "m.jsonl"),
            text_dir=str(tmp_path / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 1

    def test_privacy_guard_blocks_public_output(self, tmp_path):
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_fake_parquet(source_dir, "train-x.parquet")
        _install_mock_pyarrow({
            "train-x.parquet": [
                {"text": "x", "label": 0, "source": "s"},
            ],
        })
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(tmp_path / "PUBLIC" / "manifest.jsonl"),
            text_dir=str(tmp_path / "PUBLIC" / "text"),
            limit=0, allow_public_output=False,
        )
        rc = mt.convert(args)
        assert rc == 2


# ---------- v1.50.0+ (B.4): authorship-state refinements ----------


class TestB4OutlineSourceRouting:
    """``_ai_status_for_label(label, src, outline_sources)`` should
    return ``ai_generated_from_outline`` instead of ``ai_generated``
    when the row's src is in the configured outline-sources set.

    Case-insensitive + whitespace-tolerant — different MAGE exports
    use different src-column conventions (e.g.,
    ``"Hello-SimpleAI/HC3"`` vs ``"hello-simpleai-hc3"``), so the
    operator's outline-sources list should match without exact
    casing pedantry.
    """

    def test_default_outline_sources_is_empty(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        # Empty default = no row gets the outline refinement
        # without operator opt-in. Honest about the framework's
        # uncertainty about which MAGE subsets used outline-based
        # generation.
        assert mt.DEFAULT_OUTLINE_SOURCES == frozenset()

    def test_outline_source_routes_to_ai_generated_from_outline(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        result = mt._ai_status_for_label(
            0, src="hello-simpleai/hc3",
            outline_sources=frozenset({"hello-simpleai/hc3"}),
        )
        assert result == "ai_generated_from_outline"

    def test_outline_source_lookup_is_case_insensitive(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        result = mt._ai_status_for_label(
            0, src="Hello-SimpleAI/HC3",
            outline_sources=frozenset({"hello-simpleai/hc3"}),
        )
        assert result == "ai_generated_from_outline"

    def test_non_outline_source_stays_ai_generated(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        result = mt._ai_status_for_label(
            0, src="grover",
            outline_sources=frozenset({"hello-simpleai/hc3"}),
        )
        assert result == "ai_generated"

    def test_label_1_unaffected_by_outline_sources(self):
        """Human rows (label 1) should never become
        ai_generated_from_outline regardless of src match."""
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        result = mt._ai_status_for_label(
            1, src="hello-simpleai/hc3",
            outline_sources=frozenset({"hello-simpleai/hc3"}),
        )
        assert result == "pre_ai_human"


class TestB4ParaphraseDetection:
    """``_is_paraphrase_src`` heuristic + the convert() main loop
    flip from ai_generated → ai_edited when the heuristic fires."""

    def test_paraphrase_substring_matches(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._is_paraphrase_src("custom-export-paraphrased") is True
        assert mt._is_paraphrase_src("dipper-attack") is True
        assert mt._is_paraphrase_src("foo_DIPPER_bar") is True
        # Case-insensitive.
        assert mt._is_paraphrase_src("PARAPHRASED") is True

    def test_non_paraphrase_returns_false(self):
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        assert mt._is_paraphrase_src("hc3") is False
        assert mt._is_paraphrase_src("grover") is False
        assert mt._is_paraphrase_src(None) is False
        assert mt._is_paraphrase_src("") is False

    def test_convert_remaps_paraphrase_row_to_ai_edited(self, tmp_path):
        """End-to-end: a row whose src indicates DIPPER paraphrase
        should land with ai_status=ai_edited and a
        notes.attack=dipper_paraphrase annotation."""
        rows = [
            {"text": "Original prose.", "label": "0", "src": "gpt4"},
            {"text": "Paraphrased prose.", "label": "0",
             "src": "custom-export-paraphrased"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(source_dir, "test-ood-para.csv", rows)
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
            outline_sources="",
            no_paraphrase_detection=False,
        )
        assert mt.convert(args) == 0
        entries = [
            json.loads(line) for line in manifest_path.read_text().splitlines()
            if line
        ]
        assert len(entries) == 2
        # First row: normal ai_generated.
        assert entries[0]["ai_status"] == "ai_generated"
        assert "attack" not in entries[0].get("notes", {})
        # Second row: detected as paraphrase, remapped + annotated.
        assert entries[1]["ai_status"] == "ai_edited"
        assert entries[1]["notes"]["attack"] == "dipper_paraphrase"

    def test_no_paraphrase_detection_flag_disables_remap(self, tmp_path):
        """Operator can opt out of B.4 paraphrase detection via
        --no-paraphrase-detection. The paraphrase row then stays
        ai_generated with no attack annotation."""
        rows = [
            {"text": "Paraphrased prose.", "label": "0",
             "src": "custom-export-paraphrased"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(source_dir, "test-ood-para.csv", rows)
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
            outline_sources="",
            no_paraphrase_detection=True,  # opt-out
        )
        assert mt.convert(args) == 0
        entry = json.loads(manifest_path.read_text().strip())
        assert entry["ai_status"] == "ai_generated"
        assert "attack" not in entry.get("notes", {})


class TestB4OutlineSourceEndToEnd:
    """End-to-end: a row whose src matches --outline-sources should
    land with ai_status=ai_generated_from_outline."""

    def test_outline_source_via_convert(self, tmp_path):
        rows = [
            {"text": "Outline-based prose.", "label": "0",
             "src": "hello-simpleai/hc3"},
            {"text": "Thin-prompt prose.", "label": "0",
             "src": "gpt4"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(source_dir, "train.csv", rows)
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
            outline_sources="hello-simpleai/hc3",
            no_paraphrase_detection=False,
        )
        assert mt.convert(args) == 0
        entries = [
            json.loads(line) for line in manifest_path.read_text().splitlines()
            if line
        ]
        assert entries[0]["ai_status"] == "ai_generated_from_outline"
        assert entries[1]["ai_status"] == "ai_generated"


class TestB4BackwardsCompatibility:
    """The existing tests construct argparse.Namespace without the
    new outline_sources / no_paraphrase_detection fields. convert()
    must tolerate the missing attributes via getattr defaults so
    older test fixtures and any external callers don't break."""

    def test_convert_without_new_args_still_works(self, tmp_path):
        rows = [
            {"text": "Human prose.", "label": "1", "src": "cmv_human"},
            {"text": "AI prose.", "label": "0", "src": "gpt4"},
        ]
        private_dir = tmp_path / "private"
        source_dir = private_dir / "mage"
        source_dir.mkdir(parents=True)
        _write_real_csv(source_dir, "train.csv", rows)
        _install_mock_pyarrow({})
        mt = _import_mage_to_manifest()
        mt.PRIVATE_DIR = private_dir
        import argparse
        manifest_path = source_dir / "manifest.jsonl"
        # Namespace built without outline_sources / no_paraphrase_detection.
        args = argparse.Namespace(
            source_dir=str(source_dir),
            manifest=str(manifest_path),
            text_dir=str(source_dir / "text"),
            limit=0, allow_public_output=False,
        )
        assert mt.convert(args) == 0
        entries = [
            json.loads(line) for line in manifest_path.read_text().splitlines()
            if line
        ]
        assert entries[0]["ai_status"] == "pre_ai_human"
        assert entries[1]["ai_status"] == "ai_generated"




@pytest.fixture
def disposable_import(tmp_path):
    # Run the actual script with disposable defaults even if it ignores --source-dir.
    data = tmp_path / "inputs"
    data.mkdir()
    tool = tmp_path / "a" / "b" / "c" / "d" / "mage_to_manifest.py"
    tool.parent.mkdir(parents=True)
    tool.write_bytes((CALIB_DIR / tool.name).read_bytes())
    # Restrict imports to the disposable script tree and standard library.
    for name in ("setec/__init__.py", "setec/core/__init__.py", "setec/core/script_console.py"):
        target = tool.parent.parent / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())

    def invoke(*args, private=False, ascii_output=False):
        # Match the child and reader even if the Windows locale is not UTF-8.
        flags = ["-I", "-X", "utf8"]
        if ascii_output:
            # Force a real reporting failure even when the CLI configures UTF-8.
            # A strict codec writer over the binary buffer cannot be reconfigured.
            flags.extend(["-c", (
                "import codecs,runpy,sys;"
                "sys.stdout=codecs.getwriter('ascii')(sys.stdout.buffer,errors='strict');"
                "sys.argv.pop(0);runpy.run_path(sys.argv[0],run_name='__main__')"
            )])
        result = subprocess.run(
            [sys.executable, "-B", "-S", *flags, str(tool), "--source-dir", str(data),
             *([] if private else ["--allow-public-output"]), *map(str, args)],
            cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=30,
        )
        assert "Traceback" not in result.stderr, result.stderr
        return result

    return data, invoke


def _one_csv(path, body=b"text,label,src\r\nexample,1,fixture\r\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


def _saved_files(root):
    return {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


def _check_import(manifest):
    import manifest_validator as mv
    result = mv.validate_manifest(str(manifest))
    assert result["n_errors"] == 0, result["issues"]
    return [json.loads(line) for line in manifest.read_bytes().splitlines()]


def test_private_guard_follows_source_defaults(disposable_import, tmp_path):
    data, run = disposable_import
    _one_csv(data / "test.csv")
    before = _saved_files(tmp_path)
    result = run(private=True)
    assert result.returncode == 2 and "private" in result.stderr
    assert _saved_files(tmp_path) == before


def test_reporting_failure_after_publication(disposable_import):
    data, run = disposable_import
    _one_csv(data / "test.csv")
    out = data / "\u4f8b" / "rows.jsonl"
    result = run("--manifest", out, "--text-dir", out.parent / "text", ascii_output=True)
    assert result.returncode == 1
    assert "UnicodeEncodeError" in result.stderr
    assert len(_check_import(out)) == 1
    assert "Manifest published" in result.stderr
    assert "No manifest published" not in result.stderr


def test_source_defaults_then_fresh_limited_run(disposable_import, tmp_path):
    data, run = disposable_import
    for name in ("train", "valid", "test", "test_ood_set_gpt", "test_ood_set_gpt_para"):
        _one_csv(data / (name + ".csv"), f"text,label,src\n{name},1,fixture\n".encode())
    result = run()
    assert result.returncode == 0, result.stderr
    assert str((data / "manifest.jsonl").resolve()) in result.stdout
    entries = _check_import(data / "manifest.jsonl")
    assert {e["id"] for e in entries} == {
        f"mage_{split}_0000000"
        for split in ("train", "val", "test", "test_ood_gpt", "test_ood_gpt_para")
    }
    for e in entries:
        assert (data / e["path"]).read_bytes() == Path(e["notes"]["source_file"]).stem.encode()
    before = _saved_files(tmp_path)
    assert run("--limit", "1").returncode != 0
    assert run().returncode != 0
    assert _saved_files(tmp_path) == before
    fresh = data / "new" / "smoke.jsonl"
    rc = run("--manifest", fresh, "--text-dir", fresh.parent / "nested" / "text", "--limit", "1")
    assert rc.returncode == 0, rc.stderr
    assert len(_check_import(fresh)) == 1
    assert before.items() <= _saved_files(tmp_path).items()


@pytest.mark.parametrize("first,second", [
    ("a/train.csv", "b/train.csv"), ("valid.csv", "validation.csv"),
    ("one.csv", "two.csv"), ("test_ood_set_gpt.csv", "nested/test_ood.csv"),
])
def test_ambiguous_split_refused_before_limit(disposable_import, tmp_path, first, second):
    data, run = disposable_import
    _one_csv(data / first)
    _one_csv(data / second)
    saved = _saved_files(tmp_path)
    for args in ([], ["--limit", "1"]):
        rc = run(*args)
        assert rc.returncode != 0 and "split" in rc.stderr.lower()
        assert _saved_files(tmp_path) == saved


@pytest.mark.parametrize("case", [
    "only-manifest", "only-text", "sibling", "same", "occupied-manifest",
    "occupied-text", "empty-text", "ancestor", "input", "negative-limit",
])
def test_bad_destination_does_not_touch_evidence(disposable_import, tmp_path, case):
    data, run = disposable_import
    _one_csv(data / "test.csv")
    ledger = tmp_path / "out" / "rows.jsonl"
    text = ledger.parent / "text"
    if case == "occupied-manifest":
        _one_csv(ledger, b"prior")
    if case == "occupied-text":
        _one_csv(text / "prior.txt", b"prior")
    if case == "empty-text":
        text.mkdir(parents=True)
    if case == "sibling":
        text = tmp_path / "elsewhere"
    if case == "same":
        text = ledger
    if case == "ancestor":
        text = ledger / "text"
    if case == "input":
        ledger, text = data / "test.csv", data / "text"
    args = [] if case == "only-text" else ["--manifest", ledger]
    if case != "only-manifest":
        args += ["--text-dir", text]
    if case == "negative-limit":
        args += ["--limit", "-1"]
    saved = _saved_files(tmp_path)
    result = run(*args)
    assert result.returncode != 0 and result.stderr
    assert _saved_files(tmp_path) == saved
    assert not list(tmp_path.rglob(".mage-import-*"))


@pytest.mark.parametrize("late", [b"\xff", b'text,label,src\n"unterminated,1,fixture\n'])
def test_bad_late_input_publishes_nothing(disposable_import, tmp_path, late):
    data, run = disposable_import
    _one_csv(data / "test.csv")
    _one_csv(data / "z" / "train.csv", late)
    assert sorted(data.rglob("*.csv"))[0] == data / "test.csv"
    before = _saved_files(tmp_path)
    rc = run("--manifest", data / "rows.jsonl", "--text-dir", data / "text")
    assert rc.returncode != 0 and rc.stderr
    assert _saved_files(tmp_path) == before
    assert not list(data.glob(".mage-import-*"))
    assert not (data / "text").exists()


def test_existing_redirects_are_occupied(disposable_import, tmp_path):
    data, run = disposable_import
    _one_csv(data / "train.csv")
    dest = tmp_path / "other"
    manifest = data / "output.jsonl"
    try:
        manifest.symlink_to(dest)
    except OSError:
        pytest.skip("symlinks unavailable")
    rc = run("--manifest", manifest, "--text-dir", data / "text")
    assert rc.returncode != 0 and manifest.is_symlink() and not dest.exists()
    directory = data / "spill"
    directory.symlink_to(dest, target_is_directory=True)
    assert run("--manifest", data / "new.jsonl", "--text-dir", directory).returncode != 0
    assert directory.is_symlink() and not dest.exists()


def test_text_spill_preserves_source_line_endings(disposable_import):
    data, run = disposable_import
    contents = b"first\r\nsecond\nthird"
    _one_csv(data / "test.csv", b'text,label,src\r\n"' + contents + b'",1,example\r\n')
    assert run().returncode == 0
    entry, = _check_import(data / "manifest.jsonl")
    assert (data / entry["path"]).read_bytes() == contents


@pytest.mark.parametrize("case", ["competing-manifest", "unsupported", "interrupted", "competing-text"])
def test_final_publication_is_exclusive(tmp_path, monkeypatch, case):
    import os
    mt = _import_mage_to_manifest()
    _one_csv(tmp_path / "test.csv")
    out = tmp_path / "rows.jsonl"
    text = tmp_path / "texts"
    original = os.link
    mkdir = Path.mkdir

    def link(source, dest, *args, **kwargs):
        if case == "unsupported":
            raise OSError("unsupported")
        if Path(dest) == out:
            if case == "interrupted":
                raise KeyboardInterrupt()
            if case == "competing-manifest":
                out.write_bytes(b"winner")
        return original(source, dest, *args, **kwargs)

    def reserve(path, *args, **kwargs):
        if path == text and case == "competing-text":
            mkdir(path)
            (path / "winner").write_bytes(b"earlier")
        return mkdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "link", link)
    monkeypatch.setattr(Path, "mkdir", reserve)
    args = ["--source-dir", str(tmp_path), "--manifest", str(out),
            "--text-dir", str(text), "--allow-public-output"]
    if case == "interrupted":
        with pytest.raises(KeyboardInterrupt):
            mt.main(args)
    else:
        assert mt.main(args) != 0
    if case == "competing-manifest":
        assert out.read_bytes() == b"winner"
    else:
        assert not out.exists()
    if case == "unsupported":
        assert not text.exists()
    if case == "competing-text":
        assert list(text.iterdir()) == [text / "winner"]
        assert (text / "winner").read_bytes() == b"earlier"
    assert not list(tmp_path.glob(".mage-import-*"))

if __name__ == "__main__":
    if pytest is None:
        sys.stderr.write("pytest not installed; cannot run tests.\n")
        sys.exit(2)
    sys.exit(pytest.main([__file__, "-v"]))


_REVISION = "a1" * 20


def _receipt(data, *names):
    """Build the fetcher's wire format without a Hub client."""
    inventory = {}
    for name in names:
        body = (data / name).read_bytes()
        if name == names[0]:
            kind = "git"
            digest = hashlib.sha1(
                b"blob %d\0" % len(body) + body, usedforsecurity=False,
            ).hexdigest()
        else:
            kind = "sha256"
            digest = hashlib.sha256(body).hexdigest()
        inventory[name] = {"size": len(body), "kind": kind, "digest": digest}
    record = data / ".fetch_record.json"
    info = {
        "repo_id": "yaful/MAGE", "revision": _REVISION,
        "license": "skipped", "license_observed": None,
        "fetch_date": "2026-01-01", "split": "all",
        "files": list(names), "inventory": inventory,
    }
    record.write_text(json.dumps(info), encoding="utf-8")
    return record, info


def _refuses_snapshot(data, run, *args):
    before = _saved_files(data)
    result = run(*args)
    assert result.returncode == 1 and result.stderr
    assert "fixture" not in result.stderr and "example" not in result.stderr
    assert _saved_files(data) == before
    assert not (data / "text").exists() and not list(data.glob(".mage-import-*"))


def test_matching_fetch_inventory_through_cli(disposable_import):
    data, run = disposable_import
    _one_csv(data / "a/valid.csv", b'\xef\xbb\xbftext,label,src\r\n"one,\r\ntwo",0,fixture\r\n')
    _one_csv(data / "test_ood_set_gpt_para.csv")
    # Inventory order, disk order and logical split names can differ.
    _receipt(data, "test_ood_set_gpt_para.csv", "a/valid.csv")
    result = run()
    assert result.returncode == 0 and "unverified" not in result.stderr.lower()
    rows = _check_import(data / "manifest.jsonl")
    assert [r["notes"]["source_file"] for r in rows] == ["valid.csv", "test_ood_set_gpt_para.csv"]
    assert [r["notes"]["split"] for r in rows] == ["val", "test_ood_gpt_para"]
    assert [r["ai_status"] for r in rows] == ["ai_generated", "pre_ai_human"]
    assert all(r["notes"]["hf_revision"] == _REVISION for r in rows)
    assert (data / rows[0]["path"]).read_bytes() == b"one,\r\ntwo"


@pytest.mark.parametrize("case", ["no-record", "pre-inventory"])
def test_unverified_import_never_attributes_a_revision(disposable_import, case):
    data, run = disposable_import
    _one_csv(data / "train.csv")
    if case == "pre-inventory":
        (data / ".fetch_record.json").write_text(json.dumps({
            "repo_id": "yaful/MAGE", "revision": _REVISION,
            "fetch_date": "2026-01-01", "split": "all",
        }), encoding="utf-8")
    result = run()
    assert result.returncode == 0 and "unverified" in result.stderr.lower()
    row, = _check_import(data / "manifest.jsonl")
    assert row["notes"]["hf_revision"] == "unknown"


@pytest.mark.parametrize("change", [
    "label", "late", "truncated", "extra", "missing", "renamed", "directory",
    "partial", "no-inventory", "malformed", "duplicate-key", "duplicate-path",
    "case", "repo", "revision", "bool-size", "wrong-kind", "invalid-digest",
])
def test_verify_entire_inventory_before_publishing(disposable_import, change):
    data, run = disposable_import
    early, late = data / "test.csv", data / "z/train.csv"
    _one_csv(early)
    _one_csv(late)
    if change == "bool-size":
        # True would compare equal to the correct integer size.
        late.write_bytes(b"x")
    record, info = _receipt(data, "test.csv", "z/train.csv")
    identity = info["inventory"]["test.csv"]
    if change in ("label", "late"):
        path = early if change == "label" else late
        path.write_bytes(path.read_bytes().replace(b",1,", b",0,"))
    elif change == "truncated":
        late.write_bytes(b"")
    elif change == "extra":
        _one_csv(data / "valid.csv")
    elif change == "missing":
        late.unlink()
    elif change == "renamed":
        late.rename(data / "train.csv")
    elif change == "directory":
        record.unlink()
        record.mkdir()
    elif change == "malformed":
        record.write_text("not-json-example", encoding="utf-8")
    elif change == "duplicate-key":
        original = record.read_text(encoding="utf-8")
        record.write_text(original.replace('"size":', '"size":0,"size":', 1), encoding="utf-8")
    else:
        if change == "partial":
            del info["inventory"], info["files"]
        elif change == "no-inventory":
            del info["inventory"]
        elif change == "duplicate-path":
            info["files"].append("test.csv")
        elif change == "case":
            info["files"][1] = "Z/train.csv"
            info["inventory"]["Z/train.csv"] = info["inventory"].pop("z/train.csv")
        elif change == "repo":
            info["repo_id"] = "other/data"
        elif change == "revision":
            info["revision"] = "abc"
        elif change == "bool-size":
            info["inventory"]["z/train.csv"]["size"] = True
        elif change == "wrong-kind":
            identity["kind"] = "other"
        elif change == "invalid-digest":
            identity["digest"] = "0" * 39
        else:
            raise AssertionError(change)
        record.write_text(json.dumps(info), encoding="utf-8")
    _refuses_snapshot(data, run, "--limit", "1")


def test_limit_verifies_but_does_not_parse_later_parquet(disposable_import):
    data, run = disposable_import
    _one_csv(data / "test.csv")
    late = _write_fake_parquet(data, "train.parquet")
    _receipt(data, "test.csv", late.name)
    # The isolated subprocess has no third-party modules.
    args = ["--limit", "1", "--manifest", data / "first.jsonl", "--text-dir", data / "first"]
    assert run(*args).returncode == 0
    row, = _check_import(data / "first.jsonl")
    assert row["notes"]["hf_revision"] == _REVISION
    late.write_bytes(b"x" * late.stat().st_size)
    _refuses_snapshot(data, run, "--limit", "1")


@pytest.mark.parametrize("legacy", [False, True])
def test_unverified_cache_links_remain_usable(disposable_import, tmp_path, legacy):
    data, run = disposable_import
    cache = tmp_path / "cache"
    _one_csv(cache / "blob")
    _one_csv(cache / "train.csv")
    try:
        (data / "test.csv").symlink_to(cache / "blob")
        (data / "other").symlink_to(cache, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks unavailable")
    if legacy:
        (data / ".fetch_record.json").write_text(json.dumps({
            "repo_id": "yaful/MAGE", "revision": _REVISION,
        }), encoding="utf-8")

    result = run()
    assert result.returncode == 0 and "unverified" in result.stderr.lower()
    row, = _check_import(data / "manifest.jsonl")
    assert row["notes"]["source_file"] == "test.csv"
    assert row["notes"]["hf_revision"] == "unknown"


@pytest.mark.parametrize("redirect", ["record", "file", "folder"])
def test_redirect_cannot_supply_a_matching_snapshot(disposable_import, tmp_path, redirect):
    data, run = disposable_import
    path = data / "nested/test.csv"
    _one_csv(path)
    record, _ = _receipt(data, "nested/test.csv")
    original = {"record": record, "file": path, "folder": path.parent}[redirect]
    moved = tmp_path / "elsewhere"
    original.rename(moved)
    try:
        original.symlink_to(moved, target_is_directory=moved.is_dir())
    except OSError:
        pytest.skip("symlinks unavailable")
    _refuses_snapshot(data, run)


def test_reader_uses_the_bytes_that_were_checked(tmp_path, monkeypatch):
    mt = _import_mage_to_manifest()
    path = tmp_path / "test.csv"
    _one_csv(path)
    _receipt(tmp_path, path.name)
    original = mt.csv.DictReader

    def change_original_before_read(*args, **kwargs):
        path.write_bytes(path.read_bytes().replace(b",1,", b",0,"))
        return original(*args, **kwargs)

    monkeypatch.setattr(mt.csv, "DictReader", change_original_before_read)
    assert mt.main(["--source-dir", str(tmp_path), "--allow-public-output"]) == 0
    assert b",0," in path.read_bytes()
    row, = _check_import(tmp_path / "manifest.jsonl")
    assert (row["ai_status"], row["notes"]["hf_revision"]) == ("pre_ai_human", _REVISION)


def test_digest_valid_csv_cannot_overwrite_a_label(disposable_import):
    data, run = disposable_import
    _one_csv(data / "test.csv", b"text,label,label,src\nexample,1,0,fixture\n")
    _receipt(data, "test.csv")
    _refuses_snapshot(data, run)


@pytest.mark.parametrize("duplicate", [False, True])
def test_real_parquet_inventory(tmp_path, duplicate):
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    path = tmp_path / "test.parquet"
    names = ["text", "label", "label" if duplicate else "src"]
    columns = [["example"], [1], [0] if duplicate else ["fixture"]]
    pq.write_table(pa.table(columns, names=names), path)
    _receipt(tmp_path, path.name)
    result = subprocess.run([
        sys.executable, "-B", "-I", "-X", "utf8", str(CALIB_DIR / "mage_to_manifest.py"),
        "--source-dir", str(tmp_path), "--allow-public-output",
    ], capture_output=True, encoding="utf-8", timeout=60)
    assert "Traceback" not in result.stderr, result.stderr
    if duplicate:
        assert result.returncode == 1 and "example" not in result.stderr
        assert not (tmp_path / "manifest.jsonl").exists() and not (tmp_path / "text").exists()
    else:
        assert result.returncode == 0, result.stderr
        row, = _check_import(tmp_path / "manifest.jsonl")
        assert (row["notes"]["hf_revision"], row["ai_status"]) == (_REVISION, "pre_ai_human")
