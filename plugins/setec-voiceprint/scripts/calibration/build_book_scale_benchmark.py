#!/usr/bin/env python3
"""build_book_scale_benchmark.py — public-domain reference figures for book_scale_coherence_audit.

Measures a manifest-listed set of public-domain books (Project Gutenberg) with
the Spec 85 token lens and, with ``--semantic``, the semantic lens, and writes
per-book descriptors plus the median, quartiles and range across the set. Two
conditions per book:

* ``whole``: the book after removing the Gutenberg header and licence footer;
* ``prefix``: the first ``prefix_chars`` characters of that text after the
  kit's normalization (NFKC, whitespace collapsed), so every book is compared
  at the same length.

Only files the manifest names are read, so a folder that also holds other
texts cannot leak them into the output. No text is written out: the output
holds descriptors, word and character counts, and a SHA-256 of each book's
normalized text so a rerun can confirm it measured the same edition.

Descriptive figures only: a reference distribution for orientation, not a
threshold. Values depend on the tokenizer, the embedder (model and revision)
and the edition; see the claim license of book_scale_coherence_audit.

Usage (from the plugin's scripts/ directory, so ``setec`` imports; or set
PYTHONPATH to it):
    python3 -m calibration.build_book_scale_benchmark --manifest manifest.json --texts-dir DIR \
        --out-dir OUT [--semantic --m2-scripts-dir DIR --revision REV --device cuda:0]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
from setec.core.script_console import enable_utf8_stdio  # noqa: E402

try:
    from setec.paths import scripts_dir
except ImportError as exc:  # run as a bare script from calibration/
    raise SystemExit("run from the plugin's scripts/ directory: "
                     "python3 -m calibration.build_book_scale_benchmark ...") from exc

TOKEN_LENS_NAME = "book_scale_coherence_audit.py"
SEMANTIC_LENS_NAME = "book_scale_semantic_lens.py"
DEFAULT_PREFIX_CHARS = 450_000
SEMANTIC_SCALES = ["2048", "8000", "40000"]
_START = re.compile(r"^\*\*\*\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*$", re.I | re.M)
_END = re.compile(r"^\*\*\*\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*$", re.I | re.M)


def strip_gutenberg(text: str) -> str:
    """The text between the Gutenberg START and END markers (whole text if absent)."""
    start = _START.search(text)
    if start:
        text = text[start.end():]
    end = _END.search(text)
    if end:
        text = text[:end.start()]
    return text.strip()


def normalize(text: str) -> str:
    """The kit's normalization: NFKC, whitespace runs collapsed (paper S2.1)."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def _quantile(values: list[float], q: float) -> float:
    v = sorted(values)
    pos = q * (len(v) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _clean(x: float) -> float:
    r = round(x, 12)
    return 0.0 if r == 0 else r


def flatten(node: Any, prefix: str = "") -> dict[str, float | None]:
    """Dotted name -> value for every {value, status} descriptor (orders named orderN)."""
    out: dict[str, float | None] = {}
    if isinstance(node, dict):
        if "value" in node and "status" in node:
            return {prefix.rstrip("."): node["value"]}
        for key, child in node.items():
            out.update(flatten(child, f"{prefix}{key}."))
    elif isinstance(node, list):
        for i, child in enumerate(node):
            name = f"order{child['order']}" if isinstance(child, dict) and "order" in child else str(i)
            out.update(flatten(child, f"{prefix}{name}."))
    return out


def run_lens(argv: list[str]) -> dict[str, Any]:
    """Run a lens CLI and return its envelope; stop on a refusal."""
    proc = subprocess.run([sys.executable, *argv, "--quiet", "--json"], capture_output=True,
                          text=True, encoding="utf-8")
    try:
        env = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{Path(argv[0]).name} gave no envelope: {proc.stderr.strip()[-500:]}") from exc
    if not env.get("available", True):
        raise SystemExit(f"{Path(argv[0]).name}: {env.get('reason')}")
    return env


def summarize(rows: list[dict[str, float | None]]) -> dict[str, Any]:
    """Per descriptor: n, min, q25, median, q75, max over the books that define it."""
    names = sorted({k for r in rows for k in r})
    out: dict[str, Any] = {}
    for name in names:
        vals = [r[name] for r in rows if r.get(name) is not None]
        if not vals:
            out[name] = {"n": 0}
            continue
        out[name] = {"n": len(vals), "min": _clean(min(vals)),
                     "q25": _clean(_quantile(vals, 0.25)),
                     "median": _clean(_quantile(vals, 0.5)),
                     "q75": _clean(_quantile(vals, 0.75)), "max": _clean(max(vals))}
    return out


def load_manifest(path: Path) -> dict[str, Any]:
    manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    books = manifest.get("books")
    if not isinstance(books, list) or not books:
        raise SystemExit("manifest needs a non-empty 'books' list")
    for b in books:
        if not isinstance(b, dict) or not isinstance(b.get("file"), str):
            raise SystemExit("each book needs a 'file' name")
    return manifest


def measure(path: Path, semantic: list[str] | None) -> dict[str, Any]:
    env = run_lens([str(scripts_dir() / TOKEN_LENS_NAME), str(path)])
    tokens = {k: v for k, v in env["results"]["tokens"].items()
              if k in ("distribution", "recurrence", "predictability")}
    row: dict[str, Any] = {"words": env["results"]["word_count"],
                           "token_count": env["results"]["tokens"]["token_count"],
                           "tokens": flatten(tokens)}
    if semantic is not None:
        senv = run_lens(semantic + [str(path), "--scale", "2048", "--scale", "8000",
                                    "--scale", "40000"])
        sem = senv["results"]["semantic"]
        row["semantic"] = {}
        for scale, b in sem["scales"].items():
            nov = b.get("novelty") or {}
            past = b.get("similarity_to_past") or {}
            for key, value in (("global_similarity", b.get("global_similarity")),
                               ("local_flow", b.get("local_flow")),
                               ("novelty.mean", nov.get("mean")),
                               ("novelty.median", (nov.get("quartiles") or {}).get("median")),
                               ("similarity_to_past.mean", past.get("mean"))):
                row["semantic"][f"semantic.{scale}.{key}"] = value
        row["embedder"] = sem["embedder"]
    return row


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--texts-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--semantic", action="store_true", help="also run the semantic lens (Spec 85 M2)")
    ap.add_argument("--m2-scripts-dir", help="scripts folder holding book_scale_semantic_lens.py")
    ap.add_argument("--model", default=None)
    ap.add_argument("--revision", default=None, help="pinned embedder revision (recorded in the output)")
    ap.add_argument("--device", default=None)
    args = ap.parse_args(argv)

    manifest = load_manifest(Path(args.manifest))
    prefix_chars = int(manifest.get("prefix_chars", DEFAULT_PREFIX_CHARS))
    texts_dir, out_dir = Path(args.texts_dir), Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    semantic: list[str] | None = None
    if args.semantic:
        lens = (Path(args.m2_scripts_dir) if args.m2_scripts_dir else scripts_dir()) / SEMANTIC_LENS_NAME
        if not lens.is_file():
            raise SystemExit(f"--semantic needs {SEMANTIC_LENS_NAME} (pass --m2-scripts-dir)")
        semantic = [str(lens)]
        for flag, value in (("--model", args.model), ("--revision", args.revision),
                            ("--device", args.device)):
            if value:
                semantic += [flag, value]

    books_out: list[dict[str, Any]] = []
    for i, meta in enumerate(manifest["books"], 1):
        raw = (texts_dir / meta["file"]).read_text(encoding="utf-8-sig")
        norm = normalize(strip_gutenberg(raw))
        if len(norm) < prefix_chars:
            raise SystemExit(f"{meta['file']}: {len(norm)} normalized characters, under prefix_chars "
                             f"{prefix_chars}")
        entry: dict[str, Any] = {
            **{k: v for k, v in meta.items() if k != "file"},
            "normalized_sha256": hashlib.sha256(norm.encode("utf-8")).hexdigest(),
            "normalized_chars": len(norm),
        }
        with tempfile.TemporaryDirectory() as tmp:
            for cond, text in (("whole", norm), ("prefix", norm[:prefix_chars])):
                path = Path(tmp) / f"{cond}.txt"
                path.write_text(text, encoding="utf-8")
                measured = measure(path, semantic)
                measured["chars"] = len(text)
                if "embedder" in measured:
                    entry["embedder"] = measured.pop("embedder")
                entry[cond] = measured
        books_out.append(entry)
        print(f"[{i}/{len(manifest['books'])}] {meta.get('title', meta['file'])}", file=sys.stderr, flush=True)

    result: dict[str, Any] = {
        "benchmark": manifest.get("name", "book_scale_gutenberg"),
        "tokenizer": "wordpunct-v1",
        "normalization": "nfkc+ws-collapse",
        "prefix_chars": prefix_chars,
        "semantic_scales": SEMANTIC_SCALES if semantic is not None else [],
        "books": books_out,
        "summary": {
            cond: {
                "tokens": summarize([b[cond]["tokens"] for b in books_out]),
                **({"semantic": summarize([b[cond]["semantic"] for b in books_out])}
                   if semantic is not None else {}),
            }
            for cond in ("whole", "prefix")
        },
    }
    (out_dir / "benchmark.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                                            encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
