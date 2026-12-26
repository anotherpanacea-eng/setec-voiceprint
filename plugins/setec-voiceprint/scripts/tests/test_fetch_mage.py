#!/usr/bin/env python3
"""Regression tests for fetch_mage.py.

Mirrors test_fetch_raid.py's strategy: mock huggingface_hub via
sys.modules injection. Verify file selection, license
verification, and CLI behavior.
"""

from __future__ import annotations

import hashlib
import json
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
def _module_cleanup():
    """Snapshot sys.modules entries the tests overwrite, and
    restore them after each test."""
    saved = {
        name: sys.modules.get(name)
        for name in ("huggingface_hub", "fetch_mage")
    }
    try:
        yield
    finally:
        for name, mod in saved.items():
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod


class Hub:
    """The remote head changes after the first metadata read."""

    def __init__(self):
        self.sha = "a" * 40
        self.license = "apache-2.0"
        self.tags = ["license:apache-2.0"]
        self.files = {"data/train.csv": b"train", "valid.csv": b"dev", "test.csv": b"test"}
        self.calls = []
        self.info_calls = 0
        self.before_download = lambda path: None
        self.siblings = [self.entry(k, v) for k, v in self.files.items()]

    @staticmethod
    def entry(name, data):
        header = f"blob {len(data)}\0".encode()
        blob = hashlib.sha1(header + data, usedforsecurity=False).hexdigest()
        lfs = None
        if name == "valid.csv":
            lfs = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            blob = "b" * 40  # A pointer, not an identity for the downloaded bytes.
        return types.SimpleNamespace(
            rfilename=name, blob_id=blob, size=len(data), lfs=lfs,
        )

    def dataset_info(self, repo_id, *, files_metadata=False):
        self.info_calls += 1
        return types.SimpleNamespace(
            sha=self.sha if self.info_calls == 1 else "c" * 40,
            card_data={"license": self.license}, tags=self.tags,
            siblings=self.siblings if files_metadata else None,
        )

    def download(self, *, repo_id, filename, repo_type, token, local_dir,
                 revision=None, force_download=False):
        self.calls.append((filename, revision, force_download))
        self.before_download(filename)
        dst = Path(local_dir) / filename
        assert dst.resolve().is_relative_to(Path(local_dir).resolve())
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(self.files[filename] if revision == self.sha else b"other head")
        return str(dst)


@pytest.fixture
def client(monkeypatch, tmp_path):
    hub = Hub()
    module = types.ModuleType("huggingface_hub")
    module.HfApi = lambda token=None: hub
    module.hf_hub_download = hub.download
    monkeypatch.setitem(sys.modules, "huggingface_hub", module)
    fm = _import_fetch_mage()
    monkeypatch.setattr(fm, "TARGET_DIR", tmp_path / "private" / "mage")
    monkeypatch.setattr(fm, "REPO_ROOT", tmp_path)
    return fm, hub


def _import_fetch_mage():
    if "fetch_mage" in sys.modules:
        del sys.modules["fetch_mage"]
    import fetch_mage  # type: ignore
    return fetch_mage


# ---------- File selection ----------


class TestSelectFiles:
    def test_train_split(self):
        fm = _import_fetch_mage()
        files = fm._select_files([
            "data/train-x.parquet",
            "data/validation-x.parquet",
            "data/test-x.parquet",
        ], "train")
        assert files == ["data/train-x.parquet"]

    def test_validation_synonym_val(self):
        fm = _import_fetch_mage()
        files = fm._select_files([
            "data/val-x.parquet",
            "data/validation-x.parquet",
            "data/train-x.parquet",
        ], "validation")
        # Both val and validation should match.
        assert "data/val-x.parquet" in files
        assert "data/validation-x.parquet" in files
        assert "data/train-x.parquet" not in files

    def test_all_returns_every_parquet(self):
        fm = _import_fetch_mage()
        files = fm._select_files([
            "data/train.parquet",
            "data/val.parquet",
            "data/test.parquet",
            "README.md",
        ], "all")
        assert len(files) == 3
        assert all(f.endswith(".parquet") for f in files)

    def test_unknown_split_raises(self):
        fm = _import_fetch_mage()
        with pytest.raises(ValueError, match="Unknown split"):
            fm._select_files([], "completely_unknown")


# ---------- License verification ----------


@pytest.mark.parametrize("declaration,tags,accepted", [
    ("MIT", ["license:mit"], True),
    ("apache 2.0", ["license:apache-2.0"], True),
    (None, ["other-tag", "license:apache2.0"], True),
    ("cc-by-nc-sa-4.0", [], False),
    ("mit-extra", [], False),
    ("apache-2.0-with-restrictions", [], False),
    (["mit", "apache-2.0"], [], False),
    ("mit", ["license:apache-2.0"], False),
    (None, ["license:mit", "license:other"], False),
    (None, [], False),
])
def test_dry_run_license_selection(client, capsys, declaration, tags, accepted):
    fm, hub = client
    hub.license, hub.tags = declaration, tags
    rc = fm.main(["--dry-run"])
    assert rc == (0 if accepted else 2)
    if accepted:
        output = capsys.readouterr().out
        assert "DRY-RUN" in output and "train.csv" in output and hub.sha in output
    assert not fm.TARGET_DIR.parent.exists() and not hub.calls


def test_full_flow_uses_checked_commit_and_exact_bytes(client):
    fm, hub = client
    fm.TARGET_DIR.mkdir(parents=True)
    assert fm.main([]) == 0
    assert hub.info_calls == 1
    assert sorted(hub.calls) == [(name, hub.sha, False) for name in sorted(hub.files)]
    for name, data in hub.files.items():
        assert (fm.TARGET_DIR / name).read_bytes() == data
    notice = (fm.TARGET_DIR / "NOTICE.md").read_text(encoding="utf-8")
    assert "MAGE" in notice and hub.sha in notice and "apache-2.0" in notice
    assert "MIT" not in notice and "privacy: public" not in notice
    record = json.loads((fm.TARGET_DIR / ".fetch_record.json").read_bytes())
    assert record["repo_id"] == "yaful/MAGE" and record["split"] == "all"
    assert record["revision"] == hub.sha and record["fetch_date"]
    assert record["license"] == "apache-2.0"
    assert record["files"] == sorted(hub.files)


def test_skip_does_not_assert_rights_or_skip_pinning(client):
    fm, hub = client
    hub.license, hub.tags = "other", []
    assert fm.main(["--skip-license-check", "--split", "validation"]) == 0
    assert hub.calls == [("valid.csv", hub.sha, False)]
    record = json.loads((fm.TARGET_DIR / ".fetch_record.json").read_bytes())
    notice = (fm.TARGET_DIR / "NOTICE.md").read_text(encoding="utf-8")
    assert record["license"] == "skipped" and "skipped" in notice
    assert "MIT" not in notice and "Permissive" not in notice


@pytest.mark.parametrize("fault", [
    "short-revision", "missing-identity", "lfs-size", "git-content",
    "lfs-content", "late-error", "traversal", "case-alias", "windows-name",
])
def test_invalid_snapshot_never_publishes(client, fault, capsys):
    fm, hub = client
    if fault == "short-revision":
        hub.sha = "abcd"
    elif fault == "missing-identity":
        hub.siblings[0].blob_id = None
    elif fault == "lfs-size":
        hub.siblings[1].lfs["size"] += 1
    elif fault == "git-content":
        hub.files["test.csv"] = b"fail"  # Correct size, wrong Git content.
    elif fault == "lfs-content":
        hub.files["valid.csv"] = b"bad"  # Same for LFS.
    elif fault == "late-error":
        def fail(name):
            if name == "valid.csv":
                raise OSError("synthetic transport detail")
        hub.before_download = fail
    else:
        name = {"traversal": "../test.csv", "case-alias": "Test.csv",
                "windows-name": "CON.csv"}[fault]
        hub.siblings.append(hub.entry(name, b"test"))
    assert fm.main(["--skip-license-check"]) != 0
    assert not fm.TARGET_DIR.exists()
    assert not list(fm.REPO_ROOT.rglob("*.csv"))
    assert "synthetic transport detail" not in capsys.readouterr().err
    if fault in {"traversal", "case-alias", "windows-name", "short-revision"}:
        assert not hub.calls


def test_refresh_protects_nonempty_directory_and_allows_fresh_split(client):
    fm, hub = client
    fm.TARGET_DIR.mkdir(parents=True)
    old = fm.TARGET_DIR / "test.csv"
    old.write_bytes(b"earlier")
    assert fm.main(["--refresh", "--split", "train"]) != 0
    assert hub.info_calls == 0 and not hub.calls
    assert list(fm.TARGET_DIR.iterdir()) == [old]
    assert fm.main(["--refresh", "--split", "test", "--snapshot-name", "next"]) == 0
    assert hub.calls == [("test.csv", hub.sha, True)]
    assert old.read_bytes() == b"earlier"
    new = fm.TARGET_DIR.with_name("mage-next")
    assert (new / "test.csv").read_bytes() == b"test"
    assert not (new / "valid.csv").exists()


def test_racing_publish_preserves_winner(client):
    fm, hub = client
    winner = fm.TARGET_DIR / "test.csv"

    def race(name):
        if name == "valid.csv":
            winner.parent.mkdir(parents=True, exist_ok=True)
            winner.write_bytes(b"other process")

    hub.before_download = race
    assert fm.main([]) != 0
    assert winner.read_bytes() == b"other process"
    assert list(fm.TARGET_DIR.iterdir()) == [winner]


@pytest.mark.parametrize("name", ["..", "../sibling", r"x\y", "x.", "A:old", ""])
def test_invalid_snapshot_name_is_rejected_before_fetch(client, name):
    fm, hub = client
    with pytest.raises(SystemExit) as error:
        fm.main(["--snapshot-name", name])
    assert error.value.code == 2
    assert hub.info_calls == 0 and not fm.TARGET_DIR.parent.exists()


if __name__ == "__main__":
    if pytest is None:
        sys.stderr.write("pytest not installed; cannot run tests.\n")
        sys.exit(2)
    sys.exit(pytest.main([__file__, "-v"]))
