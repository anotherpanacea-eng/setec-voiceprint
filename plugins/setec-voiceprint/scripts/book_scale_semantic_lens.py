#!/usr/bin/env python3
"""book_scale_semantic_lens.py — semantic self-similarity and novelty at book scale (Spec 84, M2).

The semantic lens of ``book_scale_coherence_audit``, after Nhek, Biancolillo
and Defenu, "Natural in form, artificial in meaning: AI writing at book scale"
(arXiv 2612.06971, S2.3). The text is cut into non-overlapping character
windows of 2,048, 8,000 and 40,000 characters (a trailing window shorter than
half the scale is dropped and counted). Each window is split into equal
sub-windows of at most 1,024 characters, each sub-window is embedded, and the
window vector is the L2-normalized mean of its L2-normalized sub-window vectors
(so every sub-window weighs the same, whatever the embedder). From the
cosine matrix Q of the window vectors, in reading order, each scale reports:

* ``global_similarity``: the mean of Q over i != j;
* ``novelty``: for each window after the first, 1 - its largest cosine to any
  earlier window (series, mean, final value, quartiles);
* ``similarity_to_past``: for each window after the first, its mean cosine to
  the earlier windows (mean, final value);
* ``local_flow``: the mean cosine between adjacent windows.

A scale with fewer than 8 windows reports ``below_window_floor`` and no values;
when no requested scale reaches 8 windows the run is refused as
``text_too_short``, and so is any text under 750 words, the paragraph lens
included. ``--scale paragraph`` adds an exploratory paragraph lens (paragraphs
from ``semantic_trajectory_audit.split_windows`` applied to the raw text, then
normalized inside each window), whose rows name each paragraph's most similar
earlier paragraph and its character offsets, and whose results list the five
paragraphs most similar to an earlier one. That list is a reading aid: it
applies no threshold and names nothing a restatement, and the paper found no
novelty separation at this scale.

``--reference-dir`` measures operator-supplied texts truncated to the target's
character count at the same scales and reports the target's position among
them (with fewer than 20 usable references nothing is embedded for them).
``--cache-dir`` (which needs a pinned ``--revision``) and ``--resume`` make
long runs recoverable unit by unit (one text x one scale x one truncation),
with one progress line per unit on stderr.

This module has its own CLI until ``--lens semantic`` is wired into
``book_scale_coherence_audit.py``; ``run_semantic_lens`` is the library entry
that CLI will call. Needs numpy and sentence-transformers (through
``setec.core.embedding_backend``). Descriptive: nothing here says who or what
wrote the text, or whether it is good.

TASK_SURFACE: smoothing_diagnosis (the book_scale_coherence_audit fragment).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import re
import signal
import sys
from pathlib import Path
from typing import Any, Callable, Protocol

import book_scale_coherence_audit as bsc
from book_scale_coherence_audit import (
    MIN_REFERENCES,
    MIN_WORDS,
    NORMALIZATION,
    REFERENCE_MANIFEST,
    AuditError,
    Interrupted,
    MissingDependency,
    TextTooShort,
    normalize,
    word_count,
)
from setec.contract.claim_license import from_legacy
from setec.contract.output_schema import build_error_output, build_output
from setec.core.embedding_backend import (
    DEFAULT_MODEL,
    MODEL_ALIASES,
    VALID_DTYPES,
    EmbeddingBackend,
    EmbeddingBackendError,
    _resolve_dtype,
    resolve_model_arg,
)
from setec.surfaces.semantic_trajectory_audit import (
    MAX_PARA_TOKENS,
    MIN_PARA_TOKENS,
    split_windows,
)

TASK_SURFACE = bsc.TASK_SURFACE
TOOL_NAME = bsc.TOOL_NAME
SCRIPT_VERSION = bsc.SCRIPT_VERSION
LENS_VERSION = "1.1"
# Bound into every cache entry: the token lens's version and this lens's.
UNIT_VERSION = f"{SCRIPT_VERSION}/semantic-{LENS_VERSION}"

CHAR_SCALES = (2048, 8000, 40000)
PARAGRAPH = "paragraph"
SCALES = tuple(str(s) for s in CHAR_SCALES) + (PARAGRAPH,)
SUB_WINDOW_MAX_CHARS = 1024
WINDOW_FLOOR = 8
TOP_K = 5

_BLANK_LINE = re.compile(r"\n\s*\n")


class EmbedderFailed(RuntimeError):
    """The embedder loaded but failed while encoding (reported as internal_error)."""


# --------------------------------------------------------------------------
# Embedders

class Embedder(Protocol):
    """What the lens needs from an embedder.

    ``identity()`` returns {model_id, revision, dtype} (bound into every cache
    entry and echoed in the envelope); ``embed(texts)`` returns one vector per
    text, in order."""

    def identity(self) -> dict[str, Any]: ...

    def embed(self, texts: list[str]) -> Any: ...


class BackendEmbedder:
    """``EmbeddingBackend`` (sentence-transformers) behind the Embedder protocol.

    Construction is cheap; dependencies are checked and the dtype is resolved
    on the first ``identity()`` call, so a refused run never imports torch.
    Sub-window vectors are requested L2-normalized, so each sub-window weighs
    the same in its window's mean whatever the model's own output norms."""

    def __init__(self, model: str | None = None, revision: str | None = None,
                 dtype: str = "auto", device: str | None = None):
        try:
            self._backend = EmbeddingBackend(model_id=resolve_model_arg(model), revision=revision,
                                             dtype=dtype, device=device)
        except EmbeddingBackendError as exc:
            raise AuditError(str(exc)) from exc
        self._identity: dict[str, Any] | None = None
        self._loaded = False

    def identity(self) -> dict[str, Any]:
        if self._identity is None:
            for module, pip in (("numpy", "numpy"), ("sentence_transformers", "sentence-transformers")):
                if importlib.util.find_spec(module) is None:
                    raise MissingDependency(f"the semantic lens needs {module} (pip install {pip})")
            try:
                _, dtype = _resolve_dtype(self._backend.dtype)
            except EmbeddingBackendError as exc:
                raise MissingDependency(str(exc)) from exc
            self._identity = {"model_id": self._backend.model_id,
                              "revision": self._backend.revision, "dtype": dtype}
        return self._identity

    def embed(self, texts: list[str]) -> Any:
        # Load and encode are separate steps, so a model that loads and then fails on its
        # first batch (out of memory, say) is an encode failure, not a missing dependency.
        if not self._loaded:
            try:
                self._backend._load()
            except EmbeddingBackendError as exc:
                raise MissingDependency(f"the embedder could not be loaded: {exc}") from exc
            self._loaded = True
        try:
            return self._backend.encode(texts, normalize=True)
        except EmbeddingBackendError as exc:
            raise EmbedderFailed(str(exc)) from exc


def _numpy() -> Any:
    try:
        import numpy as np  # noqa: PLC0415 - optional tier
    except ImportError as exc:
        raise MissingDependency("the semantic lens needs numpy (pip install numpy)") from exc
    return np


# --------------------------------------------------------------------------
# Windows

def char_windows(text: str, scale: int) -> tuple[list[str], int]:
    """Non-overlapping windows at exact character offsets.

    Returns (windows, dropped_tail_chars): a trailing window shorter than half
    the scale is dropped and its length reported."""
    windows = [text[i:i + scale] for i in range(0, len(text), scale)]
    dropped = 0
    if windows and len(windows[-1]) < scale / 2:
        dropped = len(windows.pop())
    return windows, dropped


def sub_windows(window: str, max_chars: int = SUB_WINDOW_MAX_CHARS) -> list[str]:
    """Split into the fewest equal parts of at most ``max_chars`` (sizes differ by at most 1)."""
    n = len(window)
    k = max(1, math.ceil(n / max_chars))
    return [window[(i * n) // k:((i + 1) * n) // k] for i in range(k)]


def paragraph_form(raw: str) -> list[str]:
    """Paragraphs split on blank lines in the raw text, stripped but otherwise raw (the splitter
    sees the text before NFKC or whitespace collapse; Spec 84, method). Blank ones are dropped."""
    return [p.strip() for p in _BLANK_LINE.split(raw) if normalize(p)]


def _raw_cut(p: str, room: int) -> str:
    """The longest raw prefix of ``p`` whose normalized form is at most ``room`` characters."""
    lo, hi = 0, len(p)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if len(normalize(p[:mid])) <= room:
            lo = mid
        else:
            hi = mid - 1
    return p[:lo]


def truncate_paragraphs(paras: list[str], length: int) -> list[str]:
    """Keep the leading raw paragraphs whose normalized, space-joined length is at most
    ``length`` characters, cutting the last one. Normalizing the joined result gives the
    text's normalized prefix of that length (shorter by a character or two only when NFKC
    expands a character, such as an ellipsis, across the cut)."""
    out: list[str] = []
    used = 0
    for p in paras:
        room = length - used - (1 if out else 0)
        if room <= 0:
            break
        n = len(normalize(p))
        if n <= room:
            used += n + (1 if out else 0)
            out.append(p)
            continue
        cut = _raw_cut(p, room)
        if normalize(cut):
            out.append(cut)
        break
    return out


def paragraph_windows(paras: list[str]) -> list[str]:
    """Paragraph windows from ``split_windows(strategy="paragraph")`` on the raw paragraphs
    (short ones joined, long ones split at sentences), then normalized inside each window."""
    return [w for w in (normalize(x) for x in split_windows("\n\n".join(paras), "paragraph")) if w]


# --------------------------------------------------------------------------
# Vectors and descriptors

def window_vectors(windows: list[str], embedder: Embedder) -> Any:
    """One L2-normalized vector per window: the mean of its L2-normalized sub-window vectors,
    normalized. Normalizing each sub-window first gives every sub-window equal weight whatever
    norms the embedder returns, so the window vector does not depend on that choice."""
    np = _numpy()
    subs: list[str] = []
    spans: list[tuple[int, int]] = []
    for w in windows:
        parts = sub_windows(w)
        spans.append((len(subs), len(subs) + len(parts)))
        subs.extend(parts)
    try:
        vecs = np.asarray(embedder.embed(subs), dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise EmbedderFailed(f"embedder returned vectors that are not a numeric matrix: {exc}") from exc
    if vecs.ndim != 2 or vecs.shape[0] != len(subs) or vecs.shape[1] == 0:
        raise EmbedderFailed(f"embedder returned shape {vecs.shape} for {len(subs)} sub-windows")
    if not np.all(np.isfinite(vecs)):
        raise EmbedderFailed("embedder returned a non-finite vector")
    sub_norms = np.linalg.norm(vecs, axis=1)
    if np.any(sub_norms == 0):
        raise EmbedderFailed("embedder returned a zero vector, so its direction is undefined")
    vecs = vecs / sub_norms[:, None]
    means = np.stack([vecs[a:b].mean(axis=0) for a, b in spans])
    norms = np.linalg.norm(means, axis=1)
    if np.any(norms == 0):
        raise EmbedderFailed("a window's mean vector is zero, so its cosines are undefined")
    return means / norms[:, None]


def cosine_matrix(vectors: Any) -> list[list[float]]:
    """Cosine matrix of the rows of ``vectors`` (rows need not be normalized), clamped to [-1, 1]."""
    np = _numpy()
    v = np.asarray(vectors, dtype=np.float64)
    if v.ndim != 2:
        raise AuditError("cosine matrix needs a 2-D matrix of vectors")
    norms = np.linalg.norm(v, axis=1)
    if np.any(norms == 0):
        raise AuditError("cosine matrix needs nonzero vectors")
    u = v / norms[:, None]
    return np.clip(u @ u.T, -1.0, 1.0).tolist()


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def scale_descriptors(q: list[list[float]]) -> dict[str, Any]:
    """The four descriptors (paper S2.3.3) from a cosine matrix in reading order."""
    n = len(q)
    if n < 2:
        raise ValueError("descriptors need at least 2 windows")
    off = [q[i][j] for i in range(n) for j in range(n) if i != j]
    novelty = [_c(1.0 - max(q[i][:i])) for i in range(1, n)]
    past = [_mean(q[i][:i]) for i in range(1, n)]
    ordered = sorted(novelty)
    return {
        "global_similarity": _c(_mean(off)),
        "novelty": {
            "series": novelty,
            "mean": _c(_mean(novelty)),
            "final": novelty[-1],
            "quartiles": {"q1": _c(bsc._quantile(ordered, 0.25)),
                          "median": _c(bsc._quantile(ordered, 0.5)),
                          "q3": _c(bsc._quantile(ordered, 0.75))},
        },
        "similarity_to_past": {"mean": _c(_mean(past)), "final": _c(past[-1])},
        "local_flow": _c(_mean([q[i][i - 1] for i in range(1, n)])),
    }


def paragraph_rows(q: list[list[float]], chars: list[int]) -> dict[str, Any]:
    """Per-paragraph most similar earlier paragraph, and the five paragraphs most similar
    to an earlier one (descending; ties by earlier position). No threshold is applied.

    ``start_char`` / ``end_char`` locate each window in the normalized text (the windows
    joined by single spaces, which is the text ``char_count`` counts), so a reader can
    find a row even where the splitter joined or split the source paragraphs."""
    rows: list[dict[str, Any]] = []
    start = 0
    for i, row in enumerate(q):
        span = {"index": i, "chars": chars[i], "start_char": start, "end_char": start + chars[i]}
        start += chars[i] + 1
        if i == 0:
            rows.append({**span, "most_similar_earlier_index": None,
                         "most_similar_earlier_similarity": None})
            continue
        j = max(range(i), key=lambda k: (row[k], -k))
        rows.append({**span, "most_similar_earlier_index": j,
                     "most_similar_earlier_similarity": _c(row[j])})
    ranked = sorted(rows[1:], key=lambda r: (-r["most_similar_earlier_similarity"], r["index"]))
    top = [{"index": r["index"], "most_similar_earlier_index": r["most_similar_earlier_index"],
            "similarity": r["most_similar_earlier_similarity"]} for r in ranked[:TOP_K]]
    return {"rows": rows, "most_similar_earlier_top5": top}


def _c(x: float) -> float:
    return bsc._clean(x)


_EMPTY_VALUES: dict[str, Any] = {"global_similarity": None, "novelty": None,
                                 "similarity_to_past": None, "local_flow": None}


def measure_windows(windows: list[str], dropped: int, scale: str, embedder: Embedder,
                    n_source_paragraphs: int | None = None) -> dict[str, Any]:
    """One unit's block: status, window count, dropped tail, and (at the floor) the descriptors.
    The paragraph scale also reports how many blank-line paragraphs the windows came from."""
    block: dict[str, Any] = {"status": "ok", "n_windows": len(windows), "dropped_tail_chars": dropped}
    if scale == PARAGRAPH:
        block["n_source_paragraphs"] = n_source_paragraphs
    if len(windows) < WINDOW_FLOOR:
        block.update(status="below_window_floor",
                     reason=f"{len(windows)} window(s); the descriptors need at least {WINDOW_FLOOR}",
                     **_EMPTY_VALUES)
        if scale == PARAGRAPH:
            block.update(rows=[], most_similar_earlier_top5=[])
        return block
    q = cosine_matrix(window_vectors(windows, embedder))
    block.update(scale_descriptors(q))
    if scale == PARAGRAPH:
        block.update(paragraph_rows(q, [len(w) for w in windows]))
    return block


def flatten_scale(scale: str, block: dict[str, Any]) -> dict[str, float | None]:
    """Dotted descriptor name -> value for reference positions (None below the floor)."""
    p = f"semantic.{scale}."
    ok = block["status"] == "ok"
    nov = block["novelty"] if ok else {}
    past = block["similarity_to_past"] if ok else {}
    quart = nov.get("quartiles", {})
    return {
        p + "global_similarity": block["global_similarity"],
        p + "novelty.mean": nov.get("mean"),
        p + "novelty.final": nov.get("final"),
        p + "novelty.q1": quart.get("q1"),
        p + "novelty.median": quart.get("median"),
        p + "novelty.q3": quart.get("q3"),
        p + "similarity_to_past.mean": past.get("mean"),
        p + "similarity_to_past.final": past.get("final"),
        p + "local_flow": block["local_flow"],
    }


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _count(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def _in(x: Any, lo: float, hi: float) -> bool:
    return _finite(x) and lo <= x <= hi


def _valid_paragraph_rows(block: dict[str, Any], n: int) -> bool:
    rows, top = block["rows"], block["most_similar_earlier_top5"]
    if len(rows) != n or len(top) != min(TOP_K, n - 1):
        return False
    start = 0
    for i, r in enumerate(rows):
        if r["index"] != i or not _count(r["chars"]) or r["start_char"] != start \
                or r["end_char"] != start + r["chars"]:
            return False
        start = r["end_char"] + 1
        j, sim = r["most_similar_earlier_index"], r["most_similar_earlier_similarity"]
        if i == 0:
            if j is not None or sim is not None:
                return False
        elif not (_count(j) and j < i and _in(sim, -1.0, 1.0)):
            return False
    for t in top:
        i = t["index"]
        if not (_count(i) and 1 <= i < n) or t["most_similar_earlier_index"] != \
                rows[i]["most_similar_earlier_index"] \
                or t["similarity"] != rows[i]["most_similar_earlier_similarity"]:
            return False
    return True


def valid_scale_block(block: Any, scale: str) -> bool:
    """The check a fresh unit block passes (applied to cache entries on resume): shape,
    finiteness, and range (cosines in [-1, 1], novelty in [0, 2], ordered quartiles)."""
    if not isinstance(block, dict) or not _count(block.get("n_windows")) \
            or not _count(block.get("dropped_tail_chars")):
        return False
    if scale == PARAGRAPH and not _count(block.get("n_source_paragraphs")):
        return False
    n = block["n_windows"]
    if block.get("status") == "below_window_floor":
        return n < WINDOW_FLOOR and all(block.get(k) is None for k in _EMPTY_VALUES)
    if block.get("status") != "ok" or n < WINDOW_FLOOR:
        return False
    try:
        nov, past, quart = block["novelty"], block["similarity_to_past"], block["novelty"]["quartiles"]
        series = nov["series"]
        cosines = [block["global_similarity"], block["local_flow"], past["mean"], past["final"]]
        novelties = [nov["mean"], nov["final"], *quart.values(), *series]
        if len(series) != n - 1 or set(quart) != {"q1", "median", "q3"} \
                or not all(_in(x, -1.0, 1.0) for x in cosines) \
                or not all(_in(x, 0.0, 2.0) for x in novelties) \
                or not quart["q1"] <= quart["median"] <= quart["q3"] \
                or nov["final"] != series[-1]:
            return False
        if scale == PARAGRAPH and not _valid_paragraph_rows(block, n):
            return False
    except (KeyError, TypeError, AttributeError, IndexError):
        return False
    return True


# --------------------------------------------------------------------------
# Unit cache: M1's atomic per-unit store, with this lens's validation on load

class SemanticUnitCache(bsc.UnitCache):
    """Same file layout and atomic store as the token lens. On resume the stored
    binding must equal the live binding field for field (text digest, lens, embedder
    model id / revision / dtype, scale, window spec, truncation, normalization,
    version), and the stored block must match its digest and pass the fresh-block
    check; anything else is refused, never recomputed or trusted."""

    def load(self, binding: dict[str, Any]) -> dict[str, Any] | None:
        if self.root is None or not self.resume:
            return None
        path = self._path(binding)
        if not path.exists():
            return None
        try:
            entry = json.loads(bsc._read_text(path))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AuditError(f"cache entry {path.name} is unreadable: {exc}") from exc
        if not isinstance(entry, dict) or entry.get("binding") != binding:
            stored = entry.get("binding") if isinstance(entry, dict) else None
            raise AuditError(f"cache entry {path.name} was written under a different binding "
                             f"(stored {stored!r}, live {binding!r}); use a fresh --cache-dir "
                             "or drop --resume")
        block = entry.get("descriptors")
        if entry.get("descriptors_sha256") != self._digest(block) \
                or not valid_scale_block(block, binding["scale"]):
            raise AuditError(f"cache entry {path.name} fails validation (edited or corrupt)")
        return block


def _window_spec(scale: str) -> str:
    if scale == PARAGRAPH:
        return (f"paragraph:split_windows(min_tokens={MIN_PARA_TOKENS},max_tokens={MAX_PARA_TOKENS})"
                f":sub<={SUB_WINDOW_MAX_CHARS}")
    return f"chars:{scale}:tail<half-dropped:sub<={SUB_WINDOW_MAX_CHARS}"


def unit_binding(text_sha: str, identity: dict[str, Any], scale: str,
                 truncation: int | str) -> dict[str, Any]:
    return {"text_sha256": text_sha, "lens": "semantic",
            "embedder_model_id": identity["model_id"], "embedder_revision": identity["revision"],
            "embedder_dtype": identity["dtype"], "scale": scale, "window_spec": _window_spec(scale),
            "truncation": truncation, "normalization": NORMALIZATION, "script_version": UNIT_VERSION}


# --------------------------------------------------------------------------
# Reference folder

_EMBEDDER_KEYS = ("model_id", "revision", "dtype")


def _declared_embedder_matches(declared: Any, identity: dict[str, Any]) -> bool:
    if isinstance(declared, str):
        return MODEL_ALIASES.get(declared, declared) == identity["model_id"]
    if isinstance(declared, dict):
        unknown = sorted(set(declared) - set(_EMBEDDER_KEYS))
        if unknown or "model_id" not in declared:
            raise AuditError(f"{REFERENCE_MANIFEST}: an 'embedder' object needs model_id and may "
                             f"add revision and dtype; got keys {sorted(declared)}")
        for key in _EMBEDDER_KEYS:
            if key not in declared:
                continue
            want = declared[key]
            if key == "model_id" and isinstance(want, str):
                want = MODEL_ALIASES.get(want, want)
            if want != identity[key]:
                return False
        return True
    raise AuditError(f"{REFERENCE_MANIFEST}: 'embedder' must be a model id or an object "
                     "with model_id (and optionally revision and dtype)")


def reference_files(ref_dir: Path, identity: dict[str, Any]) -> tuple[list[Path], dict[str, Any]]:
    """The folder's .txt files, and its optional manifest. A declared embedder that differs
    from the run's is refused. (A declared tokenizer is the token lens's check.)"""
    if not ref_dir.is_dir():
        raise AuditError(f"--reference-dir {ref_dir} is not a directory")
    manifest: dict[str, Any] = {}
    mpath = ref_dir / REFERENCE_MANIFEST
    if mpath.exists():
        try:
            manifest = json.loads(bsc._read_text(mpath))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AuditError(f"{REFERENCE_MANIFEST} is unreadable: {exc}") from exc
        if not isinstance(manifest, dict):
            raise AuditError(f"{REFERENCE_MANIFEST} must be a JSON object")
        declared = manifest.get("embedder")
        if declared is not None and not _declared_embedder_matches(declared, identity):
            raise AuditError(f"reference set was built with embedder {declared!r}; this run uses "
                             f"{identity!r}, and values from different embedders are not comparable")
    files = sorted(p for p in ref_dir.iterdir() if p.is_file() and p.suffix.lower() == ".txt")
    return files, manifest


# --------------------------------------------------------------------------
# Run

def _scales(scales: list[str] | None) -> list[str]:
    if not scales:
        return [str(s) for s in CHAR_SCALES]
    bad = [s for s in scales if s not in SCALES]
    if bad:
        raise AuditError(f"unknown scale(s) {bad}; expected some of {SCALES}")
    return [s for s in SCALES if s in scales]


def _windows_for(scale: str, text: str, paras: list[str]) -> tuple[list[str], int]:
    if scale == PARAGRAPH:
        return paragraph_windows(paras), 0
    return char_windows(text, int(scale))


def run_semantic_lens(target: Path, *, embedder: Embedder, scales: list[str] | None = None,
                      reference_dir: Path | None = None, cache_dir: Path | None = None,
                      resume: bool = False,
                      progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Measure ``target`` with the semantic lens.

    Returns {"results", "run", "warnings", "words", "comparison_set"}, shaped as the
    token lens's ``run_audit`` returns them; ``results["semantic"]`` is the lens block.
    Raises TextTooShort, MissingDependency, EmbedderFailed or AuditError (bad input);
    SIGINT/SIGTERM surface as Interrupted with no partial cache entry written."""
    if resume and cache_dir is None:
        raise AuditError("--resume needs --cache-dir")
    wanted = _scales(scales)
    raw = bsc._read_text(target)
    text = normalize(raw)
    words = word_count(text)
    if words < MIN_WORDS:
        raise TextTooShort(f"target has {words} words, below the {MIN_WORDS}-word floor; "
                           "per-passage reads are refused (Spec 84, scale)")
    length = len(text)
    paras = paragraph_form(raw) if PARAGRAPH in wanted else []

    target_windows = {s: _windows_for(s, text, paras) for s in wanted}
    eligible = [s for s in wanted if len(target_windows[s][0]) >= WINDOW_FLOOR]
    if not eligible:
        counts = ", ".join(f"{s}: {len(target_windows[s][0])}" for s in wanted)
        raise TextTooShort(f"no requested scale reaches {WINDOW_FLOOR} windows ({counts})")

    identity = embedder.identity()
    if cache_dir is not None and identity.get("revision") is None:
        # Without a pinned revision the model can change upstream between runs, and the
        # binding could not tell the cached units apart from fresh ones.
        raise AuditError("--cache-dir needs a pinned --revision: an unpinned embedder can change "
                         "between runs, so cached units could silently mix model versions")
    cache = SemanticUnitCache(cache_dir, resume)

    refs: list[tuple[str, str, str]] = []  # (raw, normalized, normalized sha)
    n_skipped = 0
    manifest: dict[str, Any] = {}
    if reference_dir is not None:
        files, manifest = reference_files(reference_dir, identity)
        for p in files:
            rraw = bsc._read_text(p)
            rtext = normalize(rraw)
            if len(rtext) < length:
                n_skipped += 1
                continue
            refs.append((rraw, rtext, bsc._sha(rtext)))

    # A unit's cut returns (windows, dropped_tail_chars, n_source_paragraphs or None).
    def target_unit(scale: str) -> tuple[dict[str, Any], Callable[[], tuple[list[str], int, int | None]]]:
        # The paragraph digest covers the raw paragraphs: the normalized text loses the
        # breaks, so two texts differing only in paragraphing would otherwise collide.
        sha = bsc._sha("\n\n".join(paras)) if scale == PARAGRAPH else bsc._sha(text)
        n_paras = len(paras) if scale == PARAGRAPH else None
        return unit_binding(sha, identity, scale, "full"), lambda: (*target_windows[scale], n_paras)

    def ref_unit(rraw: str, rtext: str, rsha: str,
                 scale: str) -> tuple[dict[str, Any], Callable[[], tuple[list[str], int, int | None]]]:
        if scale == PARAGRAPH:
            rparas = paragraph_form(rraw)
            binding = unit_binding(bsc._sha("\n\n".join(rparas)), identity, scale, length)

            def cut() -> tuple[list[str], int, int | None]:
                kept = truncate_paragraphs(rparas, length)
                return paragraph_windows(kept), 0, len(kept)
            return binding, cut
        return (unit_binding(rsha, identity, scale, length),
                lambda: (*char_windows(rtext[:length], int(scale)), None))

    units = [(None, s, *target_unit(s)) for s in eligible]
    # Positions need MIN_REFERENCES usable references; below that nothing is embedded for them.
    measure_refs = len(refs) >= MIN_REFERENCES
    if measure_refs:
        units += [(r, s, *ref_unit(*refs[r], s)) for r in range(len(refs)) for s in eligible]
    total = len(units)
    blocks: dict[tuple[int | None, str], dict[str, Any]] = {}
    computed = reused = 0
    if progress is not None:
        progress(f"[start] {total} unit(s): target{f' + {len(refs)} reference(s)' if measure_refs else ''}"
                 f" x scale(s) {', '.join(eligible)}; semantic lens, embedder {identity['model_id']}")
    for i, (ref_index, scale, binding, cut) in enumerate(units, 1):
        block = cache.load(binding)
        if block is None:
            windows, dropped, n_paras = cut()
            block = measure_windows(windows, dropped, scale, embedder, n_paras)
            cache.store(binding, block)
            computed += 1
            how = "computed"
        else:
            reused += 1
            how = "reused"
        blocks[(ref_index, scale)] = block
        if progress is not None:
            progress(f"[unit {i}/{total}] {binding['text_sha256'][:12]} semantic scale={scale} "
                     f"truncation={binding['truncation']} {how}")

    scale_blocks: dict[str, Any] = {}
    for s in wanted:
        if s in eligible:
            scale_blocks[s] = blocks[(None, s)]
        else:
            windows, dropped = target_windows[s]
            n_paras = len(paras) if s == PARAGRAPH else None
            scale_blocks[s] = measure_windows(windows, dropped, s, embedder, n_paras)  # below the floor: no embedding

    band = bsc.scale_band(words)
    results: dict[str, Any] = {
        "scale_band": band,
        "word_count": words,
        "normalization": NORMALIZATION,
        "semantic": {
            "lens_version": LENS_VERSION,
            "embedder": dict(identity),
            "char_count": length,
            "window_floor": WINDOW_FLOOR,
            "sub_window_max_chars": SUB_WINDOW_MAX_CHARS,
            "scales": scale_blocks,
        },
    }
    warnings: list[str] = []
    if band == "short":
        warnings.append("short band (750 to 7,500 words): only the 2,048-character scale can reach "
                        "8 windows, and the source study found no novelty separation at that scale")
    elif band == "long_form":
        warnings.append("long_form band: outside the source study's validated range (75,000 words); "
                        "compare only against a reference truncated to the same length")
    if PARAGRAPH in wanted:
        warnings.append("paragraph lens is exploratory: the source study found no novelty separation "
                        "at its smallest (about 400-word) scale, and the paragraph ranking is a "
                        "reading aid, not a finding of restatement")
        n_win = len(target_windows[PARAGRAPH][0])
        if len(paras) != n_win:
            warnings.append(f"paragraph windows are not one per paragraph: {len(paras)} blank-line "
                            f"paragraph(s) became {n_win} window(s) (paragraphs under "
                            f"{MIN_PARA_TOKENS} words are joined, ones over {MAX_PARA_TOKENS} split "
                            "at sentences); use each row's start_char/end_char to find it")
    if identity.get("revision") is None:
        warnings.append("embedder revision not pinned: values and cached units are not reproducible "
                        "across upstream model updates")

    comparison_set: dict[str, Any] = {}
    if reference_dir is not None:
        target_flat: dict[str, float | None] = {}
        for s in eligible:
            target_flat.update(flatten_scale(s, blocks[(None, s)]))
        ref_flats: list[dict[str, float | None]] = []
        if measure_refs:
            for r in range(len(refs)):
                flat: dict[str, float | None] = {}
                for s in eligible:
                    flat.update(flatten_scale(s, blocks[(r, s)]))
                ref_flats.append(flat)
            for s in eligible:
                short = sum(1 for r in range(len(refs)) if blocks[(r, s)]["status"] != "ok")
                if short:
                    warnings.append(f"{short} of {len(refs)} reference(s) fall below the "
                                    f"{WINDOW_FLOOR}-window floor at scale {s}; its descriptors are "
                                    f"positioned among the other {len(refs) - short} only, and need "
                                    f"{MIN_REFERENCES} of them")
        else:
            # Not measured (too few to position against): only the count is reported.
            ref_flats = [{} for _ in refs]
        results["reference"] = bsc.reference_positions(target_flat, ref_flats, n_skipped)
        comparison_set = {
            "kind": "operator_reference_truncated_to_target_chars",
            "reference_dir_sha256": hashlib.sha256(
                "\n".join(sha for _, _, sha in refs).encode("utf-8")).hexdigest(),
            "n_used": len(refs), "n_skipped_short": n_skipped,
            "truncation_chars": length, "embedder": dict(identity),
            "provenance": manifest.get("provenance", "operator-supplied; not shipped with the kit"),
        }
        if results["reference"]["status"] != "ok":
            warnings.append(results["reference"]["reason"])
    run = {"units_total": total, "units_computed": computed, "units_reused": reused}
    return {"results": results, "run": run, "warnings": warnings, "words": words,
            "comparison_set": comparison_set}


# --------------------------------------------------------------------------
# Claim license and envelope

def _claim_license() -> dict[str, str]:
    return {
        "licenses": (
            "Descriptive measurement of semantic self-similarity (global similarity, similarity to "
            "past windows, local flow) and novelty (one minus a window's largest similarity to any "
            "earlier window) at the stated character-window scales, from one named embedder, and, "
            "with an operator-supplied reference truncated to the same character count, the "
            "target's position among those references. The measures are descriptive; any "
            "downstream use is outside this license. The scale floors still bind."
        ),
        "does_not_license": (
            "This does NOT say a text is machine-written or human-written, and it does not judge "
            "quality, factual accuracy or comprehension. It refuses per-passage reads below 750 "
            "words and does not license reading pseudo-books concatenated from unrelated passages "
            "(each new passage registers as novel by construction). Values from different "
            "embedders, revisions or dtypes are not comparable. No single descriptor is a quality "
            "verdict, and no cut-off is calibrated. The paragraph lens is exploratory: the source "
            "study found no novelty separation at its smallest scale (2,048 characters), and the "
            "paragraph ranking names no paragraph a restatement."
        ),
        "gray_zone": (
            "The source study (arXiv 2612.06971) used one generator (a 7B instruct model from 2024) "
            "at high sampling temperature, one self-conditioning framework, and Project Gutenberg as "
            "the only natural reference (public-domain, one language, underrepresenting contemporary "
            "prose), with no frontier, human-edited or collaboratively written texts in the "
            "comparison; the separating descriptors and their size may move with generator, decoding "
            "and editing. Novelty separated there only at 40,000 characters (weakly at 8,000, not at "
            "2,048). The source study embedded with gte-Qwen2-7B-instruct; the kit's default embedder "
            "differs, and its values are not the paper's."
        ),
    }


def semantic_envelope(target: Path | str, *, embedder: Embedder, scales: list[str] | None = None,
                      reference_dir: Path | None = None, cache_dir: Path | None = None,
                      resume: bool = False,
                      progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """``run_semantic_lens`` wrapped in the schema 1.0 envelope (or an error envelope)."""
    def error(reason: str, category: str) -> dict[str, Any]:
        return build_error_output(task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
                                  target_path=str(target), reason=reason, reason_category=category)

    try:
        out = run_semantic_lens(Path(target), embedder=embedder, scales=scales,
                                reference_dir=reference_dir, cache_dir=cache_dir, resume=resume,
                                progress=progress)
    except TextTooShort as exc:
        return error(str(exc), "text_too_short")
    except MissingDependency as exc:
        return error(str(exc), "missing_dependency")
    except EmbedderFailed as exc:
        return error(f"embedder failed: {exc}", "internal_error")
    except (OSError, UnicodeDecodeError, AuditError) as exc:
        return error(f"{exc}", "bad_input")
    except Exception as exc:  # noqa: BLE001 - anything else an embedder raises: report, never traceback
        return error(f"unexpected {type(exc).__name__}: {exc}", "internal_error")
    lic = from_legacy(_claim_license(), task_surface=TASK_SURFACE)
    lic.comparison_set = out["comparison_set"]
    lic.references = ["Nhek, Biancolillo and Defenu, Natural in form, artificial in meaning: "
                      "AI writing at book scale, arXiv 2612.06971 (2026)"]
    return build_output(
        task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
        target_path=str(target), target_words=out["words"], baseline=None,
        results=out["results"], warnings=out["warnings"], claim_license=lic,
        extra={"run": out["run"]}, validate_bounds=True,
    )


def render_markdown(envelope: dict[str, Any]) -> str:
    lines = [f"# {TOOL_NAME}: semantic lens", ""]
    if not envelope.get("available", True):
        lines += [f"Not available: {envelope.get('reason')} ({envelope.get('reason_category')})", ""]
        return "\n".join(lines)
    res = envelope["results"]
    sem = res["semantic"]
    emb = sem["embedder"]
    lines += [f"Scale band: {res['scale_band']} ({res['word_count']} words, {sem['char_count']} "
              f"characters). Embedder: {emb['model_id']} (revision {emb['revision']}, {emb['dtype']}).",
              "", "| Scale | Status | Windows | Global similarity | Novelty mean | Novelty final | "
              "Similarity to past | Local flow |", "|---|---|---|---|---|---|---|---|"]
    for scale, b in sem["scales"].items():
        ok = b["status"] == "ok"
        lines.append(f"| {scale} | {b['status']} | {b['n_windows']} | {b['global_similarity']} | "
                     f"{b['novelty']['mean'] if ok else None} | {b['novelty']['final'] if ok else None} | "
                     f"{b['similarity_to_past']['mean'] if ok else None} | {b['local_flow']} |")
    para = sem["scales"].get(PARAGRAPH)
    if para and para["status"] == "ok":
        lines += ["", "Paragraph windows most similar to an earlier one (a reading aid; no threshold). "
                      "Character offsets are in the normalized text "
                      f"({para['n_source_paragraphs']} blank-line paragraphs, {para['n_windows']} windows):",
                  ""]
        rows = para["rows"]
        for r in para["most_similar_earlier_top5"]:
            a, b = rows[r["index"]], rows[r["most_similar_earlier_index"]]
            lines.append(f"- window {a['index']} (chars {a['start_char']}-{a['end_char']}) ~ window "
                         f"{b['index']} (chars {b['start_char']}-{b['end_char']}), cosine {r['similarity']}")
    ref = res.get("reference")
    if ref:
        lines += ["", f"Reference: {ref['status']}, {ref['n_used']} used, "
                      f"{ref['n_skipped_short']} shorter than the target skipped."]
        if ref["descriptors"]:
            lines += ["", "| Descriptor | Median | IQR | Position | Percentile | Status |",
                      "|---|---|---|---|---|---|"]
            for name, d in ref["descriptors"].items():
                lines.append(f"| {name} | {d.get('median')} | {d.get('iqr')} | {d.get('position')} | "
                             f"{d.get('percentile')} | {d['status']} |")
    lines += ["", "Descriptive only: no verdict on authorship or quality (see claim_license).", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# CLI

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="target .txt file (one long text: a chapter, manuscript or book)")
    ap.add_argument("--scale", action="append", choices=SCALES,
                    help="window scale; repeatable (default: 2048, 8000 and 40000)")
    ap.add_argument("--model", default=DEFAULT_MODEL,
                    help=f"embedder: an alias ({', '.join(sorted(MODEL_ALIASES))}) or a full model id")
    ap.add_argument("--revision", help="pin the embedder's model revision (commit SHA)")
    ap.add_argument("--dtype", choices=VALID_DTYPES, default="auto",
                    help="inference precision; auto resolves per host and the resolved dtype is recorded")
    ap.add_argument("--device", help="explicit device for the embedder (e.g. cuda:1)")
    ap.add_argument("--reference-dir", help="folder of reference .txt texts, each truncated to the "
                    f"target's character count; optional {REFERENCE_MANIFEST} with embedder/provenance")
    ap.add_argument("--cache-dir", help="write each finished unit atomically here (needs --revision)")
    ap.add_argument("--resume", action="store_true", help="reuse matching units in --cache-dir")
    ap.add_argument("--quiet", action="store_true", help="no per-unit progress lines on stderr")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--markdown-out")
    return ap


def _run(args: argparse.Namespace) -> dict[str, Any]:
    def progress(line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    try:
        embedder = BackendEmbedder(args.model, args.revision, args.dtype, args.device)
    except AuditError as exc:
        return build_error_output(task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
                                  target_path=args.target, reason=str(exc), reason_category="bad_input")
    return semantic_envelope(
        args.target, embedder=embedder, scales=args.scale,
        reference_dir=Path(args.reference_dir) if args.reference_dir else None,
        cache_dir=Path(args.cache_dir) if args.cache_dir else None,
        resume=args.resume, progress=None if args.quiet else progress)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    old = {s: signal.signal(s, bsc._raise_interrupted) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        envelope = _run(args)
    except Interrupted as exc:
        print(f"interrupted by signal {exc.args[0]}; finished units stay in the cache, "
              "the unit in progress was not written", file=sys.stderr)
        return 130
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    text = json.dumps(envelope, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    if args.markdown_out:
        Path(args.markdown_out).write_text(render_markdown(envelope), encoding="utf-8")
    if args.json or not args.out:
        print(text)
    return 0 if envelope.get("available", True) else 3


if __name__ == "__main__":
    raise SystemExit(main())
