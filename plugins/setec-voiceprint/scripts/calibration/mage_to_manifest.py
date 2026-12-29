#!/usr/bin/env python3
"""mage_to_manifest.py — convert MAGE CSV or parquet files into a SETEC
manifest slice.

Companion to `fetch_mage.py`. Walks the local MAGE CSV or parquet
files (under `ai-prose-baselines-private/mage/`), iterates
rows, spills per-row text to bucketed dirs, and emits a
manifest JSONL the harnesses consume.

MAGE schema, as documented by the dataset authors:
https://github.com/yafuly/MAGE/blob/6d11f851184b9f04166f952ddc1f47727f36710f/README.md

  - `text`    the text body (what SETEC's tools see)
  - `label`   0 = machine, 1 = human
  - `src`     source dataset / generator name (e.g.,
              "cmv_human", "xsum_machine_specified_GLM130B").
              (The HF dataset card calls this column `source`;
              the actual CSV header uses `src`. The converter
              accepts either.)

The CSVs ship with a UTF-8 BOM; the converter reads them with
``utf-8-sig`` encoding to strip the BOM transparently.

Manifest mapping (aligned with
`manifest_validator.ALLOWED_*` vocabularies):

  - `id`              mage_<split>_<row_index>
  - `path`            relative path under --text-dir to the
                      spilled text file
  - `ai_status`       "pre_ai_human" if label == 1;
                      "ai_generated" if label == 0.
                      v1.50.0+ (B.4) refinements for machine rows only:
                      * `src` listed in --outline-sources →
                        "ai_generated_from_outline"
                      * `src` matches DIPPER paraphrase tokens
                        ('paraphrase' or 'dipper') → "ai_edited"
                        with `notes.attack: "dipper_paraphrase"`
                        (disable via --no-paraphrase-detection)
  - `editing_status`  "raw_draft" (MAGE doesn't expose edit
                      provenance; raw_draft is the validator's
                      most honest default)
  - `register`        OMITTED. MAGE spans 10 source datasets
                      with per-row variation; no single register
                      value is honest, and the validator doesn't
                      include a "mixed" value. The original
                      source dataset is preserved in
                      `notes.original_source` for slicing.
  - `language_status` "native" (MAGE is English-only)
  - `use`             "validation" by default
  - `privacy`         "shareable" is the existing manifest category.
                      Check source terms before sharing any output.
  - `source`          "mage"
  - `source_id`       the row's `src` field (the original
                      generator / dataset name; the HF dataset
                      card calls this `source` but the on-disk
                      CSV uses `src`)
  - `notes`           {label, label_convention, original_source, split,
                      source_file, hf_revision}

When a fetch inventory is present, every CSV and parquet file under the
source directory must match it, even for --limit. Allow temporary space
for the largest input file. A recorded revision means the input bytes
match the local declaration. It does not authenticate the declaration
or the license. The record must be a regular file. Older exports and
ad hoc files, including cached file symlinks, are imported with an
unknown revision. A malformed or incomplete record stops the import.

Usage:

    python3 scripts/calibration/mage_to_manifest.py

    # Smoke test or regenerate with BOTH outputs under a fresh private path:
    python3 scripts/calibration/mage_to_manifest.py --limit 100 \\
        --manifest <fresh-dir>/rows.jsonl --text-dir <fresh-dir>/text

One file per logical split. Existing outputs are never reused. The text
directory must be beneath the manifest's parent. Outputs default to the
selected source directory. Specify separate paths to keep a snapshot
unchanged. Publication requires local hard-link support for the manifest.
After interruption, inspect any unreferenced text or staging folder and
choose fresh destinations. A successful exit confirms publication.

Defaults:
  --source-dir  ai-prose-baselines-private/mage/
  --manifest    ai-prose-baselines-private/mage/manifest.jsonl
  --text-dir    ai-prose-baselines-private/mage/text/
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import stat
import sys
import tempfile
from contextlib import ExitStack, closing
from numbers import Real
from pathlib import Path
from typing import Any, BinaryIO, Generator, Iterator

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from setec.core.script_console import enable_utf8_stdio  # noqa: E402

PRIVATE_DIR = REPO_ROOT / "ai-prose-baselines-private"
DEFAULT_SOURCE_DIR = PRIVATE_DIR / "mage"
DEFAULT_MANIFEST = DEFAULT_SOURCE_DIR / "manifest.jsonl"
DEFAULT_TEXT_DIR = DEFAULT_SOURCE_DIR / "text"


def _check_columns(names: list[str]) -> None:
    # Both DictReader and Arrow can collapse repeated names to the last value.
    if (names.count("text") != 1 or names.count("label") != 1
            or names.count("src") > 1 or names.count("source") > 1):
        raise ValueError("missing or duplicate MAGE fields")


def _read_rows(source: Path, verified: BinaryIO | None = None) -> Iterator[dict[str, Any]]:
    """Yield dict rows from a parquet or CSV file. CSV uses
    stdlib `csv.DictReader`; parquet uses pyarrow batch iteration.

    HuggingFace ships RAID/MAGE as CSV at the repo root; the
    parquet view in the HF data viewer is a downstream auto-
    conversion. Both extensions are supported.
    """
    suffix = source.suffix.lower()
    if suffix == ".csv":
        try:
            csv.field_size_limit(sys.maxsize)
        except (OverflowError, ValueError):
            csv.field_size_limit(2**31 - 1)
        # ``utf-8-sig`` strips MAGE's UTF-8 BOM. Without this,
        # DictReader.fieldnames would have `﻿text` as its
        # first entry and every `row.get("text")` would return
        # None, dropping every row as "empty."
        raw = verified if verified is not None else source.open("rb")
        with io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, strict=True)
            _check_columns(reader.fieldnames or [])
            for row in reader:
                yield dict(row)
        return

    if suffix == ".parquet":
        try:
            import pyarrow.parquet as pq  # type: ignore
        except ImportError:
            sys.stderr.write(
                "pyarrow is required for parquet input. Install with:\n"
                "  pip install -r requirements-calibration.txt\n"
            )
            raise SystemExit(1)
        with pq.ParquetFile(str(source) if verified is None else verified) as pf:
            _check_columns(pf.schema_arrow.names)
            for batch in pf.iter_batches():
                yield from batch.to_pylist()
        return

    raise ValueError(
        f"Unsupported file extension {suffix!r}: {source}. "
        "Expected .csv or .parquet."
    )


def _bucketed_text_path(text_dir: Path, row_id: str) -> Path:
    h = hashlib.sha256(row_id.encode("utf-8")).hexdigest()
    return text_dir / h[:2] / h[2:4] / f"{row_id}.txt"


class _SnapshotError(ValueError):
    """A local receipt cannot account for the inputs. Never echo its fields."""


def _source_files(root: Path, inventory: dict[str, dict]) -> list[Path]:
    if not inventory:
        # Preserve the older discovery rules, including file symlinks into
        # a local cache. Never attribute a revision to these inputs.
        return sorted([*root.rglob("*.csv"), *root.rglob("*.parquet")])

    # rglob can silently omit an unreadable subtree. Do not follow any
    # redirect while matching a declared inventory.
    def failed(error: OSError) -> None:
        raise error

    files = []
    for current, dirs, names in os.walk(root, onerror=failed):
        folder = Path(current)
        for name in dirs:
            path = folder / name
            if path.is_symlink() or path.resolve() != path:
                raise _SnapshotError
        for name in names:
            if name.lower().endswith((".csv", ".parquet")):
                path = folder / name
                if not stat.S_ISREG(path.lstat().st_mode):
                    raise _SnapshotError
                files.append(path)
    if {p.relative_to(root).as_posix() for p in files} != inventory.keys():
        raise _SnapshotError
    return sorted(files)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    data = dict(pairs)
    if len(pairs) != len(data):
        raise _SnapshotError
    return data


def _invalid_number(_: str) -> None:
    raise _SnapshotError


def _load_revision_record(source_dir: Path) -> tuple[str, dict[str, dict]]:
    """Return only claims backed by a complete local inventory, never a Hub attestation."""
    record = source_dir / ".fetch_record.json"
    try:
        mode = record.lstat().st_mode
    except FileNotFoundError:
        return "unknown", {}
    if not stat.S_ISREG(mode):
        raise _SnapshotError
    try:
        data = json.loads(record.read_text(encoding="utf-8"),
                          object_pairs_hook=_unique, parse_constant=_invalid_number)
    except (ValueError, OSError):
        raise _SnapshotError from None
    if not isinstance(data, dict) or data.get("repo_id") != "yaful/MAGE":
        raise _SnapshotError
    revision = data.get("revision")
    if not isinstance(revision, str) or not revision.strip():
        raise _SnapshotError
    if data.keys() <= {"repo_id", "revision", "fetch_date", "split"}:
        # The older fetcher recorded no file identities.
        return "unknown", {}

    names, inventory = data.get("files"), data.get("inventory")
    if (not re.fullmatch("[0-9a-f]{40}", revision)
            or not isinstance(names, list) or not all(isinstance(n, str) for n in names)
            or len(names) != len({n.casefold() for n in names})
            or not isinstance(inventory, dict) or not inventory
            or set(names) != inventory.keys()
            or not all(isinstance(v, dict) for v in inventory.values())):
        raise _SnapshotError
    return revision, inventory


def _verify(source: Path, identity: dict, copy: BinaryIO | None = None) -> None:
    """Hash raw bytes, including any BOM and CRLF, as in fetch_mage."""
    size, kind = identity.get("size"), identity.get("kind")
    if type(size) is not int or size < 0 or size != source.stat().st_size:
        raise _SnapshotError
    if kind == "git":
        digest = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    elif kind == "sha256":
        digest = hashlib.sha256()
    else:
        raise _SnapshotError

    count = 0
    with source.open("rb") as raw:
        for block in iter(lambda: raw.read(1024 * 1024), b""):
            count += len(block)
            if count > size:
                raise _SnapshotError
            digest.update(block)
            if copy is not None:
                copy.write(block)
    if count != size or digest.hexdigest() != identity.get("digest"):
        raise _SnapshotError


def _checked_rows(
    source: Path, identity: dict | None,
) -> Generator[dict[str, Any], None, None]:
    if identity is None:
        yield from _read_rows(source)
        return
    # Parse the verified stream, never a reopened path. Use one auto-deleting
    # file separate from the output staging even for --allow-public-output.
    with tempfile.TemporaryFile() as copy:
        _verify(source, identity, copy)
        copy.seek(0)
        yield from _read_rows(source, copy)


def _split_for_source_file(source_name: str) -> str:
    """Infer the split (train/val/test/test_ood) from a source
    filename.

    MAGE ships these splits on HF:
      - train.csv         → "train"
      - valid.csv         → "val"
      - test.csv          → "test"
      - test_ood_set_gpt.csv      → "test_ood_gpt"
      - test_ood_set_gpt_para.csv → "test_ood_gpt_para"

    OOD slices are kept distinct from the standard test split so
    downstream calibration runs can slice on them without
    treating them as part of the in-distribution test.
    """
    name = source_name.lower()
    if "train" in name:
        return "train"
    if "ood" in name and "para" in name:
        return "test_ood_gpt_para"
    if "ood" in name:
        return "test_ood_gpt"
    if "val" in name:
        return "val"
    if "test" in name:
        return "test"
    return "unknown"


# Backwards-compatible alias for the previous private name; some
# external callers may have imported it.
_split_for_parquet = _split_for_source_file


# B.4 (v1.50.0+): MAGE source subsets known to use documented
# outline-based generation, where the LLM was given a substantive
# human seed (outline, brief, point-by-point structure). The exact
# set depends on the maintainer's MAGE export — different MAGE
# distributions on HF use different `src` column conventions — so
# the module ships an empty default and operators opt in via
# ``--outline-sources``. See internal/SPEC_authorship_states.md
# §7.2 for the policy and which subsets warrant the refined value
# (Hello-SimpleAI-hardcoded subsets, when present).
DEFAULT_OUTLINE_SOURCES: frozenset[str] = frozenset()


# B.4: substring tokens that mark a `src` value as a DIPPER (or
# similar) adversarial-paraphrase rewrite. When a row's src matches,
# the row's ai_status flips from ai_generated → ai_edited (the
# paraphrased text is a human-or-AI source rewritten by an LLM —
# closer to ai_edited semantically) and a ``notes.attack`` field is
# emitted. Default-on per SPEC §7.2 bullet 4; ``--no-paraphrase-
# detection`` disables.
PARAPHRASE_SRC_TOKENS: tuple[str, ...] = ("paraphrase", "dipper")


def _ai_status_for_label(
    label: Any,
    src: Any = None,
    *,
    outline_sources: frozenset[str] | set[str] = DEFAULT_OUTLINE_SOURCES,
) -> str:
    """MAGE encodes the human class as 1 and the machine class as 0.

    Maps to manifest_validator.ALLOWED_AI_STATUS:
      1 → "pre_ai_human"
      0 → "ai_generated" — unless the row's ``src`` is in
           ``outline_sources``, in which case we emit
           "ai_generated_from_outline" per SPEC §7.2 (B.4).
      anything else → "unknown"

    The ``src`` lookup is case-insensitive and whitespace-tolerant so
    a MAGE export with ``"Hello-SimpleAI/HC3"`` matches an
    outline-sources entry of ``"hello-simpleai/hc3"`` (and vice
    versa).
    """
    # CSV contains single digits. Parquet may expose numbers. Converting
    # arbitrary inputs with int() would also turn 0.8 into a machine label.
    if isinstance(label, str):
        label = label.strip()
        if label not in ("0", "1"):
            return "unknown"
        label = int(label)
    elif isinstance(label, bool) or not isinstance(label, Real) or label not in (0, 1):
        return "unknown"

    if label == 1:
        return "pre_ai_human"
    if src is not None and outline_sources:
        normalized = str(src).strip().lower()
        if normalized in {s.lower() for s in outline_sources}:
            return "ai_generated_from_outline"
    return "ai_generated"


def _is_paraphrase_src(src: Any) -> bool:
    """B.4 heuristic for exports with explicit paraphrase markers.

    The original MAGE *_human_para and *_gpt4_para sources use a GPT
    paraphraser. Keep their machine label without claiming a DIPPER attack.
    """
    if src is None:
        return False
    low = str(src).lower()
    return any(token in low for token in PARAPHRASE_SRC_TOKENS)


def _output_path(raw: str | Path) -> Path:
    path = Path(raw).expanduser()
    if (not str(raw).strip() or not path.name or path.name == ".."
            or path.is_symlink() or path.is_junction()):
        raise ValueError("invalid or redirected destination")
    # Avoid Windows file streams and aliases before probing the final name.
    if os.name == "nt" and any(
        ":" in part or part.endswith((" ", ".")) or Path(part).is_reserved()
        for part in path.parts if part not in (path.anchor, "..")
    ):
        raise ValueError("unsupported destination name")
    return path.parent.resolve() / path.name


def _publish(staging: Path, manifest: Path, text_dir: Path) -> None:
    """Claim the text directory exclusively, then publish the manifest last."""
    temporary = staging / "pending"
    # Check support before touching the final text tree. Never replace a file
    # on a filesystem without atomic no-overwrite publication.
    os.link(temporary, staging / "probe")
    if os.path.lexists(manifest):
        raise FileExistsError
    text_dir.mkdir(parents=True)
    try:
        # At most 256 hash buckets, all inside our newly reserved directory.
        for bucket in (staging / "text").iterdir():
            dest = text_dir / bucket.name
            if os.path.lexists(dest):
                raise FileExistsError
            bucket.rename(dest)
        os.link(temporary, manifest)
    except BaseException:
        sys.stderr.write(
            f"Import interrupted. Inspect unreferenced text at {text_dir}. "
            "Use fresh paths before retrying.\n"
        )
        raise


class _Publication:
    # Cleanup and console I/O can still fail after the final link succeeds.
    published: bool = False


def convert(args: argparse.Namespace) -> int:
    state = _Publication()
    try:
        return _convert(args, state)
    except (OSError, ValueError, RuntimeError, csv.Error) as error:
        if state.published:
            sys.stderr.write(
                f"Manifest published. Cleanup or reporting failed ({type(error).__name__}). "
                "Validate the existing import before retrying.\n"
            )
            return 1
        if isinstance(error, _SnapshotError):
            sys.stderr.write(
                "Invalid MAGE fetch record or mismatched source files. Check the "
                "original snapshot and its inventory. No manifest published.\n"
            )
            return 1
        if isinstance(error, FileExistsError):
            sys.stderr.write("Destination in use. Choose a fresh --manifest and --text-dir.\n")
            return 1
        # A parse error may contain source text. Report the class only.
        sys.stderr.write(
            f"MAGE import failed ({type(error).__name__}). Check the input, output "
            "paths and filesystem hard-link support. No manifest published.\n"
        )
    return 1


def _convert(args: argparse.Namespace, state: _Publication) -> int:
    source_dir = Path(args.source_dir).expanduser().resolve()
    if not source_dir.is_dir():
        sys.stderr.write(f"--source-dir not found: {source_dir}\n")
        return 1

    # B.4: parse --outline-sources once at startup. ``getattr`` so
    # callers that build a Namespace directly (tests, other
    # callers in the framework) don't have to include the new
    # arguments.
    outline_sources_raw = getattr(args, "outline_sources", "") or ""
    outline_sources: frozenset[str] = frozenset(
        s.strip() for s in outline_sources_raw.split(",") if s.strip()
    )
    detect_paraphrase = not getattr(
        args, "no_paraphrase_detection", False,
    )

    revision, inventory = _load_revision_record(source_dir)
    source_files = _source_files(source_dir, inventory)
    if not source_files:
        sys.stderr.write(
            f"No .csv or .parquet files under {source_dir}. Run "
            "scripts/calibration/fetch_mage.py first.\n"
        )
        return 1

    splits = [_split_for_source_file(path.name) for path in source_files]
    if len(splits) != len(set(splits)):
        sys.stderr.write("Ambiguous MAGE split. Use only one export per split.\n")
        return 1
    if args.limit is not None and args.limit < 0:
        sys.stderr.write("--limit must be nonnegative.\n")
        return 1
    if (args.manifest is None) != (args.text_dir is None):
        sys.stderr.write("Supply both --manifest and --text-dir or neither.\n")
        return 1
    manifest_path = _output_path(
        source_dir / "manifest.jsonl" if args.manifest is None else args.manifest
    )
    text_dir = _output_path(source_dir / "text" if args.text_dir is None else args.text_dir)
    if (not text_dir.is_relative_to(manifest_path.parent)
            or text_dir == manifest_path.parent or text_dir.is_relative_to(manifest_path)):
        sys.stderr.write("--text-dir must be below the manifest parent and separate from the file.\n")
        return 1

    if not args.allow_public_output:
        for p in (manifest_path, text_dir):
            try:
                p.relative_to(PRIVATE_DIR)
            except ValueError:
                sys.stderr.write(
                    "Refusing output outside the private area. Check the source "
                    "terms before using --allow-public-output.\n"
                )
                return 2

    if not inventory:
        sys.stderr.write(
            "Warning: unverified MAGE input (no fetch inventory). "
            "Recording an unknown revision.\n"
        )

    n_written = 0
    n_skipped_empty = 0
    n_skipped_unknown_label = 0

    # Delay all output until the first usable row, preserving skip counts.
    with ExitStack() as stack:
        fh_out = None
        for source_file in source_files:
            name = source_file.relative_to(source_dir).as_posix()
            identity = inventory[name] if inventory else None
            if args.limit and n_written >= args.limit:
                if identity is None:
                    break
                _verify(source_file, identity)
                continue
            split = _split_for_source_file(source_file.name)
            rows = stack.enter_context(closing(_checked_rows(source_file, identity)))
            for row_index, row in enumerate(rows):
                text = row.get("text")
                if not isinstance(text, str) or not text.strip():
                    n_skipped_empty += 1
                    continue

                src_value = row.get("src") or row.get("source")
                ai_status = _ai_status_for_label(
                    row.get("label"),
                    src=src_value,
                    outline_sources=outline_sources,
                )
                if ai_status == "unknown":
                    n_skipped_unknown_label += 1
                    continue

                # B.4: adversarial-paraphrase rows (DIPPER and
                # similar) are operationally human/AI source text
                # rewritten by an LLM — ai_edited is the more
                # accurate state than ai_generated. Skip the
                # remapping for pre_ai_human rows (no AI in the
                # pipeline → no remap).
                attack_label: str | None = None
                if (
                    detect_paraphrase
                    and ai_status in ("ai_generated", "ai_generated_from_outline")
                    and _is_paraphrase_src(src_value)
                ):
                    attack_label = "dipper_paraphrase"
                    ai_status = "ai_edited"

                if fh_out is None:
                    if os.path.lexists(manifest_path) or os.path.lexists(text_dir):
                        raise FileExistsError
                    manifest_path.parent.mkdir(parents=True, exist_ok=True)
                    staging = Path(stack.enter_context(tempfile.TemporaryDirectory(
                        dir=manifest_path.parent, prefix=".mage-import-",
                        ignore_cleanup_errors=True,
                    )))
                    fh_out = stack.enter_context(
                        (staging / "pending").open("x", encoding="utf-8", newline="\n")
                    )
                row_id = f"mage_{split}_{row_index:07d}"
                text_path = _bucketed_text_path(text_dir, row_id)
                staged = staging / "text" / text_path.relative_to(text_dir)
                staged.parent.mkdir(parents=True, exist_ok=True)
                with staged.open("xb") as stream:
                    stream.write(text.encode("utf-8"))

                # MAGE spans 10 source datasets with per-row
                # source variation; no single `register` value
                # is honest. We omit the field entirely (it's
                # optional in the manifest schema) and preserve
                # the source dataset in `notes.original_source`
                # for any calibration run that wants to slice
                # per-source.
                entry = {
                    "id": row_id,
                    "path": str(text_path.relative_to(
                        manifest_path.parent
                    )),
                    "ai_status": ai_status,
                    # The validator's allowed editing_status set
                    # is {raw_draft, revised_human,
                    # published_cleaned, coauthored}. MAGE
                    # doesn't expose edit provenance; `raw_draft`
                    # is the most honest default.
                    "editing_status": "raw_draft",
                    "language_status": "native",
                    # ``use`` is list-typed per manifest spec.
                    "use": ["validation"],
                    # MAGE's HF card declares Apache-2.0
                    # (verified 2026-05-10) — permissive but
                    # attribution-required. `shareable` is the
                    # right manifest tier; `public_domain` would
                    # be wrong (MIT/Apache retain copyright).
                    "privacy": "shareable",
                    "source": "mage",
                    "source_id": src_value,
                    "notes": {
                        "label": row.get("label"),
                        "label_convention": "0=machine,1=human",
                        "original_source": src_value,
                        "split": split,
                        "source_file": source_file.name,
                        "hf_revision": revision,
                    },
                }
                # B.4: attach attack annotation when the row was
                # detected as adversarial-paraphrase, and record
                # composite_states when ai_status was flipped to
                # mixed (currently only outline-detection produces
                # mixed; this branch is forward-compat).
                if attack_label is not None:
                    entry["notes"]["attack"] = attack_label
                if ai_status == "mixed":
                    entry["notes"].setdefault(
                        "composite_states", ["ai_edited"],
                    )
                fh_out.write(
                    json.dumps(entry, default=str) + "\n",
                )
                n_written += 1
                if args.limit and n_written >= args.limit:
                    rows.close()
                    break

        if fh_out is not None:
            fh_out.flush()
            os.fsync(fh_out.fileno())
            fh_out.close()
            _publish(staging, manifest_path, text_dir)
            state.published = True

    if not n_written:
        sys.stdout.write(f"Skipped: {n_skipped_empty} empty, {n_skipped_unknown_label} unknown label\n")
        sys.stderr.write("No nonempty MAGE rows with valid binary labels. Manifest unchanged.\n")
        return 1

    sys.stdout.write(
        f"Wrote {n_written} manifest entries to {manifest_path}\n"
        f"  Text spilled to {text_dir}\n"
        f"  Skipped: {n_skipped_empty} empty, "
        f"{n_skipped_unknown_label} unknown label\n"
        f"  HF revision: {revision}\n"
    )
    sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(
        description=(
            "Convert one MAGE export per split. For regeneration or a smoke "
            "test, pass both --manifest and --text-dir with fresh paths. "
            "Existing outputs are protected. The manifest requires hard links. "
            "All files in a fetch inventory are verified, even with --limit."
        )
    )
    parser.add_argument(
        "--source-dir", default=str(DEFAULT_SOURCE_DIR),
        help=(
            "Directory containing MAGE CSV or parquet files "
            "(default: ai-prose-baselines-private/mage/)."
        ),
    )
    parser.add_argument(
        "--manifest", default=None,
        help=(
            "Fresh manifest file. Set both output paths or neither (default: "
            "<source-dir>/manifest.jsonl)."
        ),
    )
    parser.add_argument(
        "--text-dir", default=None,
        help=(
            "New directory below the manifest parent (default: "
            "<source-dir>/text/)."
        ),
    )
    parser.add_argument(
        "--limit", type=int, default=0,
        help=(
            "Stop after N manifest entries (smoke-test mode). "
            "Default 0 = no limit."
        ),
    )
    parser.add_argument(
        "--allow-public-output", action="store_true",
        help=(
            "Permit writing the manifest and text files "
            "outside the private area. Verify source terms separately."
        ),
    )
    # B.4 (v1.50.0+): per SPEC_authorship_states.md §7.2, certain
    # MAGE subsets used documented outline-based generation and
    # should map to ``ai_generated_from_outline`` rather than the
    # default ``ai_generated``. The exact src strings depend on the
    # operator's MAGE export, so we ship an empty default and let
    # the operator opt in.
    parser.add_argument(
        "--outline-sources",
        default="",
        help=(
            "Comma-separated MAGE `src` values to map to "
            "ai_status=ai_generated_from_outline instead of "
            "ai_generated. Case-insensitive. Example: "
            "'hello-simpleai/hc3,hello-simpleai-finance'. "
            "Default empty (everything stays ai_generated). "
            "See internal/SPEC_authorship_states.md §7.2."
        ),
    )
    parser.add_argument(
        "--no-paraphrase-detection",
        action="store_true",
        default=False,
        help=(
            "Disable B.4 adversarial-paraphrase detection. Default: "
            "machine rows whose `src` contains 'paraphrase' or 'dipper' are "
            "remapped to ai_status=ai_edited with "
            "notes.attack=dipper_paraphrase. See SPEC §7.2 bullet 4."
        ),
    )
    return convert(parser.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
