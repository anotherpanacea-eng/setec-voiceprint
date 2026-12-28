#!/usr/bin/env python3
"""fetch_mage.py — fetch the MAGE benchmark from HuggingFace.

Companion to `fetch_raid.py`. Downloads MAGE (Li et al., ACL
2024) into `ai-prose-baselines-private/mage/` and writes a
NOTICE.md with attribution + license declaration.

The notice records the Hub declaration for one verified revision.
Check the terms of the underlying sources before sharing any material.

The full MAGE corpus is ~554 MB across three splits:

  - **train** (~319 K rows)
  - **validation** (~57 K rows)
  - **test** (~61 K rows)

Total ~437 K rows of binary human-or-machine labeled text.
Companion to RAID; the recommended calibration frame uses both
(plus EditLens for ESL-specific slices).

Usage:

    # Full default fetch (~554 MB, all splits):
    python3 scripts/calibration/fetch_mage.py

    # Just train split:
    python3 scripts/calibration/fetch_mage.py --split train

    # Force a fresh download into a new sibling directory, mage-second:
    python3 scripts/calibration/fetch_mage.py --refresh --snapshot-name second

Prerequisites:

  1. `pip install -r requirements-calibration.txt`
     (huggingface_hub + pyarrow).
  2. MAGE is public; no HF token required.

If huggingface_hub isn't installed, this script prints the
install command and exits cleanly. The normal fetch checks a single
MIT or Apache-2.0 declaration. Existing nonempty directories are preserved.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
PRIVATE_DIR = REPO_ROOT / "ai-prose-baselines-private"
TARGET_DIR = PRIVATE_DIR / "mage"

HF_REPO_ID = "yaful/MAGE"
LICENSES = {"mit": "mit", "apache-2.0": "apache-2.0",
            "apache 2.0": "apache-2.0", "apache2.0": "apache-2.0"}

KNOWN_SPLITS = ("train", "validation", "test", "all")


def _load_token(args: argparse.Namespace) -> str | None:
    if args.token:
        p = Path(args.token).expanduser()
        if p.is_file():
            return p.read_text(encoding="utf-8").strip()
        env_val = os.environ.get(args.token)
        if env_val:
            return env_val.strip()
        return args.token.strip()
    return os.environ.get("HF_TOKEN")


def _check_huggingface_hub() -> bool:
    try:
        import huggingface_hub  # noqa: F401
        return True
    except ImportError:
        sys.stderr.write(
            "huggingface_hub is not installed. Install with:\n"
            "  pip install -r requirements-calibration.txt\n"
        )
        return False


def _license(info) -> tuple[str, dict] | None:
    """Read the declaration on this snapshot. A tag cannot override a card."""
    card = info.card_data.get("license") if info.card_data else None
    if card is not None and not isinstance(card, str):
        return None
    if info.tags is not None and not isinstance(info.tags, (list, tuple)):
        return None
    tags = [tag for tag in (info.tags or []) if tag.lower().startswith("license:")]
    if len(tags) > 1:
        return None
    declared = (card or "").strip().lower()
    tag = tags[0].partition(":")[2].strip().lower() if tags else ""
    selected = LICENSES.get(declared or tag)
    if not selected or (tags and LICENSES.get(tag) != selected):
        return None
    return selected, {"card": card, "tags": tags}


def _select_files(
    repo_files: list[str], split: str,
) -> list[str]:
    """Select CSV and parquet files from the checked revision."""
    if split not in KNOWN_SPLITS:
        raise ValueError(
            f"Unknown split {split!r}. Known: "
            f"{', '.join(KNOWN_SPLITS)}."
        )
    candidates: list[str] = []
    for f in repo_files:
        if not f.endswith((".parquet", ".csv")):
            continue
        base = Path(f).name.lower()
        if split == "all":
            candidates.append(f)
            continue
        # Match split name in basename. Treat 'val' and
        # 'validation' as synonyms because MAGE's source CSVs
        # use either form.
        split_tokens = (
            {"val", "validation"} if split == "validation"
            else {split}
        )
        if any(tok in base for tok in split_tokens):
            candidates.append(f)
    return sorted(candidates)


def _check_names(names: list[str]) -> None:
    """Restrict selected paths to the portable forms used by MAGE."""
    if any(not name.isascii() for name in names):
        raise ValueError("unsupported filename")
    paths = {name.lower() for name in names}
    if len(names) != len(paths):
        raise ValueError("duplicate path")
    paths.add("notice.md")
    for name in names:
        parts = name.lower().split("/")
        for i, part in enumerate(parts):
            if (not re.fullmatch(r"[a-z0-9_-][a-z0-9_.-]*", part)
                    or part.endswith(".")
                    or re.fullmatch(r"con|prn|aux|nul|com[0-9]|lpt[0-9]", part.split(".")[0])
                    or "/".join(parts[:i]) in paths):
                raise ValueError("unsupported path")


def _identity(entry) -> tuple[int, str, str]:
    """LFS blob IDs identify pointer files. Use the payload digest for those."""
    size = entry.size
    if type(size) is not int or size < 0:
        raise ValueError("missing size")
    if entry.lfs is not None:
        try:
            payload_size, digest = entry.lfs.size, entry.lfs.sha256
        except AttributeError:
            # Older Hub clients return a plain mapping.
            payload_size, digest = entry.lfs["size"], entry.lfs["sha256"]
        if (type(payload_size) is not int or payload_size != size
                or not re.fullmatch("[0-9a-f]{64}", digest)):
            raise ValueError("invalid LFS metadata")
        return size, "sha256", digest
    if not re.fullmatch("[0-9a-f]{40}", entry.blob_id):
        raise ValueError("invalid Git identity")
    return size, "git", entry.blob_id


def _verify(path: Path, identity: tuple[int, str, str]) -> None:
    size, kind, expected = identity
    if path.stat().st_size != size:
        raise ValueError("incorrect size")
    if kind == "git":
        digest = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    else:
        digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError("unverified file")


def _write_receipts(directory: Path, record: dict) -> None:
    files = "\n".join(f"- `{name}`" for name in record["files"])
    notice = f"""# MAGE dataset

[Source revision](https://huggingface.co/datasets/{HF_REPO_ID}/tree/{record['revision']})
[Li et al., ACL 2024](https://aclanthology.org/2024.acl-long.3/)

Fetched on {record['fetch_date']} for local calibration.
Hub license check for this revision returned `{record['license']}`.
A skipped check provides no license information. Check the terms of each
source before sharing data or derived material.

## Files verified for the {record['split']} selection

{files}
"""
    (directory / "NOTICE.md").write_text(notice, encoding="utf-8")
    (directory / ".fetch_record.json").write_text(
        json.dumps(record, indent=2) + "\n", encoding="utf-8",
    )


class _SnapshotError(ValueError):
    """A user-facing message built only from local constants and checked names."""


def _redirected(target: Path) -> bool:
    # Directory junctions can resolve elsewhere without being symlinks.
    return target.is_symlink() or target.resolve() != target.parent.resolve() / target.name


def _install_snapshot(stage: Path, target: Path, *, windows: bool) -> None:
    if _redirected(target):
        raise _SnapshotError("Snapshot destination changed.")
    if windows and target.exists():
        # Windows cannot rename onto an empty directory. rmdir fails if
        # another fetch has already published its nonempty result here.
        target.rmdir()
    stage.rename(target)


def _publish(target: Path, record: dict, identities: dict, token: str | None,
             refresh: bool) -> None:
    from huggingface_hub import hf_hub_download  # type: ignore

    target.parent.mkdir(parents=True, exist_ok=True)
    # Publish only verified regular files. Keep the Hub's locks and caches apart.
    tmp = Path(tempfile.mkdtemp(dir=target.parent, prefix=".mage-"))
    try:
        stage = tmp / "snapshot"
        for name in record["files"]:
            try:
                fetched = hf_hub_download(
                    repo_id=HF_REPO_ID, filename=name, repo_type="dataset",
                    revision=record["revision"], local_dir=str(tmp / "download"),
                    token=token, force_download=refresh,
                )
            except Exception:
                # Even a Hub ValueError can expose private request details.
                raise _SnapshotError(f"Could not download {name}.") from None
            dst = stage / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(fetched, dst)
            try:
                _verify(dst, identities[name])
            except ValueError:
                raise _SnapshotError(f"Could not verify size or digest of {name}.") from None
        _write_receipts(stage, record)
        _install_snapshot(stage, target, windows=os.name == "nt")
    finally:
        try:
            shutil.rmtree(tmp)
        except OSError:
            # A busy Hub cache cannot invalidate a completed publication.
            sys.stderr.write(f"Could not remove temporary download directory {tmp}.\n")


def main(argv: list[str] | None = None) -> int:
    # Write UTF-8 even where Windows defaults to a local code page. Written out
    # here because this script also runs alone, without the setec package.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors=stream.errors)  # type: ignore[union-attr]
        except (AttributeError, OSError, TypeError, ValueError):
            pass
    parser = argparse.ArgumentParser(
        description="Fetch a verified MAGE snapshot for local calibration. "
                    "Checks for one MIT or Apache-2.0 declaration by default.",
    )
    parser.add_argument(
        "--split", default="all",
        choices=list(KNOWN_SPLITS),
        help=(
            "Which split to fetch. Default: all (train + "
            "validation + test)."
        ),
    )
    parser.add_argument(
        "--token", default=None,
        help=(
            "HF access token: a literal token, a file path, or "
            "an env-var name. MAGE is public; use this only "
            "behind authenticated proxies."
        ),
    )
    parser.add_argument(
        "--refresh", action="store_true",
        help="Request fresh transfers. Never replace an existing snapshot.",
    )
    parser.add_argument(
        "--skip-license-check", action="store_true",
        help=(
            "Skip the MIT or Apache-2.0 card check. Use only if you have "
            "verified the license through another channel."
        ),
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="List the files that would be downloaded and exit.",
    )
    parser.add_argument(
        "--snapshot-name", metavar="NAME",
        help="Use a new mage-NAME sibling (lowercase letters, digits and hyphens).",
    )
    args = parser.parse_args(argv)
    if args.snapshot_name is not None:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", args.snapshot_name):
            parser.error("Use a lowercase name with digits and optional hyphens.")
        return _fetch(args, TARGET_DIR.with_name("mage-" + args.snapshot_name))
    return _fetch(args, TARGET_DIR)


def _fetch(args: argparse.Namespace, target: Path) -> int:
    """Check and publish one selection at the caller-supplied destination."""
    try:
        if _redirected(target) or (target.exists() and (
                not target.is_dir() or any(target.iterdir()))):
            sys.stderr.write("Destination in use. Choose a fresh --snapshot-name.\n")
            return 5
    except (OSError, RuntimeError):
        sys.stderr.write("Cannot inspect the snapshot destination.\n")
        return 5

    if not _check_huggingface_hub():
        return 1
    from huggingface_hub import HfApi  # type: ignore

    try:
        token = _load_token(args)
        info = HfApi(token=token).dataset_info(HF_REPO_ID, files_metadata=True)
    except Exception:
        sys.stderr.write("Could not read the Hub dataset metadata.\n")
        return 3
    try:
        decision = ("skipped", None) if args.skip_license_check else _license(info)
    except (AttributeError, TypeError, ValueError):
        decision = None
    if not decision:
        sys.stderr.write("Expected one unambiguous MIT or Apache-2.0 declaration.\n")
        return 2

    observed, declaration = decision

    try:
        revision = info.sha
        if not re.fullmatch("[0-9a-f]{40}", revision or ""):
            raise ValueError("invalid revision")
        entries = info.siblings or []
        names = _select_files([s.rfilename for s in entries], args.split)
        _check_names(names)
        by_name = {s.rfilename: s for s in entries}
        identities = {name: _identity(by_name[name]) for name in names}
    except (AttributeError, KeyError, TypeError, ValueError):
        sys.stderr.write("Invalid Hub revision, file names or file metadata.\n")
        return 3

    if not names:
        sys.stderr.write(f"No matching files for split {args.split!r}.\n")
        return 4
    if args.dry_run:
        print(f"DRY-RUN: {HF_REPO_ID} at {revision}, license check {observed}, target {target}")
        for name in names:
            print(f"  {name}")
        return 0

    record = {
        "repo_id": HF_REPO_ID,
        "revision": revision,
        "fetch_date": _dt.date.today().isoformat(),
        "split": args.split,
        "license": observed,
        "license_observed": declaration,
        "files": names,
        "inventory": {
            name: {"size": size, "kind": kind, "digest": digest}
            for name, (size, kind, digest) in identities.items()
        },
    }
    try:
        _publish(target, record, identities, token, args.refresh)
    except _SnapshotError as error:
        sys.stderr.write(f"{error}\n")
        return 5
    except Exception as error:
        sys.stderr.write(f"Could not stage or publish the snapshot ({type(error).__name__}).\n")
        return 5
    print(f"Fetched {len(names)} verified files into {target}")
    print(f"  HF revision: {revision}\n  License check: {observed}\n  Split: {args.split}")
    print("Use only this directory as --source-dir and explicitly set both")
    print("--manifest and --text-dir under a separate fresh private directory.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
