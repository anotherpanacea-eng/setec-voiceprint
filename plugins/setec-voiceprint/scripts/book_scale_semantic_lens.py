#!/usr/bin/env python3
"""book_scale_semantic_lens.py — semantic self-similarity and novelty at book scale (Spec 85, M2).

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
from the splitter ``semantic_trajectory_audit`` uses, registered as
``setec.core.textprims.split_paragraphs_trajectory``, applied to the raw text,
then normalized inside each window), whose rows name each paragraph's most similar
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
that CLI will call. It shares ``setec.core.book_scale_common`` with the token
lens and imports no other surface. Needs numpy and sentence-transformers
(through ``setec.core.embedding_backend``). Descriptive: nothing here says who
or what wrote the text, or whether it is good.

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
from typing import Any, Callable

from setec.contract.claim_license import from_legacy
from setec.contract.output_schema import build_error_output, build_output
from setec.core.book_scale_common import (
    MIN_REFERENCES,
    MIN_WORDS,
    NORMALIZATION,
    REFERENCE_MANIFEST,
    SCRIPT_VERSION,
    SURFACE,
    TOOL_NAME,
    AuditError,
    Interrupted,
    MissingDependency,
    TextTooShort,
    UnitCache,
    _clean,
    _quantile,
    _raise_interrupted,
    _read_text,
    _sha,
    normalize,
    reference_positions,
    scale_band,
    word_count,
)
from setec.core.embedding_backend import (
    DEFAULT_MODEL,
    MODEL_ALIASES,
    VALID_DTYPES,
    EmbeddingBackend,
    EmbeddingBackendError,
    _resolve_dtype,
    resolve_model_arg,
)
from setec.core.hermetic import disabled_message, stub_active
from setec.core.script_console import enable_utf8_stdio
from setec.core.textprims import MAX_PARA_TOKENS, MIN_PARA_TOKENS, split_paragraphs_trajectory

TASK_SURFACE = SURFACE
LENS_VERSION = "1.3"  # 1.3: over-long sub-windows refused, so 1.2 units are not reused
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
    """The embedder failed while loading or encoding (reported as internal_error).

    Messages name the step and the exception type only: an embedder's own message
    can quote its input, which is manuscript text."""


_COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


def is_commit_sha(revision: Any) -> bool:
    """A full commit SHA pins a model; a branch or tag such as ``main`` can move."""
    return isinstance(revision, str) and _COMMIT_SHA.fullmatch(revision) is not None


# --------------------------------------------------------------------------
# Embedders
#
# An embedder is anything with ``identity()``, returning {model_id, revision,
# dtype} (bound into every cache entry and echoed in the envelope), and
# ``embed(texts)``, returning one vector per text, in order.

class BackendEmbedder:
    """``EmbeddingBackend`` (sentence-transformers) as an embedder.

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

    def identity(self) -> dict[str, Any]:
        # Before the find_spec probes and _resolve_dtype, which imports torch.
        if stub_active():
            raise MissingDependency(disabled_message("the semantic lens embedder"))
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
        # first batch (out of memory, say) is an encode failure, not a load failure.
        # The backend keeps the loaded model, so only the first call pays for the load.
        try:
            model = self._backend._load()
        except EmbeddingBackendError as exc:
            cause = exc.__cause__
            kind = type(cause or exc).__name__
            if isinstance(cause, ImportError):
                raise MissingDependency("the semantic lens needs sentence-transformers "
                                        "(pip install sentence-transformers)") from exc
            if isinstance(cause, (OSError, ValueError)):
                raise AuditError(f"the embedder could not be loaded ({kind}); check --model "
                                 "and --revision") from exc
            raise EmbedderFailed(f"loading the embedder failed ({kind}); check --device "
                                 "and --dtype") from exc
        check_input_lengths(model, texts)
        try:
            return self._backend.encode(texts, normalize=True)
        except EmbeddingBackendError as exc:
            raise EmbedderFailed(f"encoding failed ({type(exc.__cause__ or exc).__name__})") from exc


def check_input_lengths(model: Any, texts: list[str]) -> None:
    """Refuse a sub-window longer than the model reads: sentence-transformers cuts the tail
    silently, and the window's vector would then not cover the window."""
    tokenizer = getattr(model, "tokenizer", None)
    limit = getattr(model, "max_seq_length", None)
    if tokenizer is None or not isinstance(limit, int):
        return
    ids = tokenizer(texts, add_special_tokens=True, truncation=False)["input_ids"]
    longest = max((len(x) for x in ids), default=0)
    if longest > limit:
        raise AuditError(f"a sub-window of up to {SUB_WINDOW_MAX_CHARS} characters needs {longest} "
                         f"tokens, over this model's {limit}-token limit, so its tail would be cut "
                         "silently; choose an embedder that reads longer inputs")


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
    sees the text before NFKC or whitespace collapse; Spec 85, method). Blank ones are dropped."""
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
    """Paragraph windows from ``split_paragraphs_trajectory`` (semantic_trajectory_audit's
    paragraph strategy) on the raw paragraphs (short ones joined, long ones split at
    sentences), then normalized inside each window."""
    return [w for w in (normalize(x) for x in split_paragraphs_trajectory("\n\n".join(paras))) if w]


# --------------------------------------------------------------------------
# Vectors and descriptors

def window_vectors(windows: list[str], embedder: Any) -> Any:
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
        raw = embedder.embed(subs)
    except (MissingDependency, EmbedderFailed, AuditError):
        raise
    except Exception as exc:  # noqa: BLE001 - whatever else the embedder raises is its failure
        raise EmbedderFailed(f"the embedder raised {type(exc).__name__}") from exc
    try:
        vecs = np.asarray(raw, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise EmbedderFailed("embedder returned vectors that are not a numeric matrix") from exc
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


def cosine_matrix(vectors: Any) -> Any:
    """Cosine matrix (a numpy array) of the rows of ``vectors`` (rows need not be normalized),
    clamped to [-1, 1]."""
    np = _numpy()
    v = np.asarray(vectors, dtype=np.float64)
    if v.ndim != 2:
        raise AuditError("cosine matrix needs a 2-D matrix of vectors")
    norms = np.linalg.norm(v, axis=1)
    if np.any(norms == 0):
        raise AuditError("cosine matrix needs nonzero vectors")
    u = v / norms[:, None]
    return np.clip(u @ u.T, -1.0, 1.0)


def scale_descriptors(q: Any) -> dict[str, Any]:
    """The four descriptors (paper S2.3.3) from a cosine matrix in reading order."""
    np = _numpy()
    q = np.asarray(q, dtype=np.float64)
    n = len(q)
    if n < 2:
        raise ValueError("descriptors need at least 2 windows")
    earlier = np.tril(np.ones((n, n), dtype=bool), -1)              # [i, j] is j < i
    novelty = [_c(1.0 - x) for x in np.where(earlier, q, -np.inf)[1:].max(axis=1)]
    past = np.where(earlier, q, 0.0)[1:].sum(axis=1) / np.arange(1, n)
    ordered = sorted(novelty)
    return {
        "global_similarity": _c(q[~np.eye(n, dtype=bool)].mean()),
        "novelty": {
            "series": novelty,
            "mean": _c(sum(novelty) / len(novelty)),
            "final": novelty[-1],
            "quartiles": {"q1": _c(_quantile(ordered, 0.25)),
                          "median": _c(_quantile(ordered, 0.5)),
                          "q3": _c(_quantile(ordered, 0.75))},
        },
        "similarity_to_past": {"mean": _c(past.mean()), "final": _c(past[-1])},
        "local_flow": _c(np.diagonal(q, -1).mean()),
    }


def paragraph_rows(q: Any, chars: list[int]) -> dict[str, Any]:
    """Per-paragraph most similar earlier paragraph, and the five paragraphs most similar
    to an earlier one (descending; ties by earlier position). No threshold is applied.

    ``start_char`` / ``end_char`` locate each window in the normalized text (the windows
    joined by single spaces, which is the text ``char_count`` counts), so a reader can
    find a row even where the splitter joined or split the source paragraphs."""
    q = _numpy().asarray(q, dtype=float)
    rows: list[dict[str, Any]] = []
    start = 0
    for i, row in enumerate(q):
        span = {"index": i, "chars": chars[i], "start_char": start, "end_char": start + chars[i]}
        start += chars[i] + 1
        if i == 0:
            rows.append({**span, "most_similar_earlier_index": None,
                         "most_similar_earlier_similarity": None})
            continue
        j = int(row[:i].argmax())   # the first maximum, so ties go to the earlier window
        rows.append({**span, "most_similar_earlier_index": j,
                     "most_similar_earlier_similarity": _c(row[j])})
    ranked = sorted(rows[1:], key=lambda r: (-r["most_similar_earlier_similarity"], r["index"]))
    top = [{"index": r["index"], "most_similar_earlier_index": r["most_similar_earlier_index"],
            "similarity": r["most_similar_earlier_similarity"]} for r in ranked[:TOP_K]]
    return {"rows": rows, "most_similar_earlier_top5": top}


def _c(x: float) -> float:
    return _clean(float(x))


_EMPTY_VALUES: dict[str, Any] = {"global_similarity": None, "novelty": None,
                                 "similarity_to_past": None, "local_flow": None}


def measure_windows(windows: list[str], dropped: int, scale: str, embedder: Any,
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


_FLAT_NAMES = ("global_similarity", "novelty.mean", "novelty.final", "novelty.q1",
               "novelty.median", "novelty.q3", "similarity_to_past.mean",
               "similarity_to_past.final", "local_flow")


def flatten_scale(scale: str, block: dict[str, Any]) -> dict[str, float | None]:
    """Dotted descriptor name -> value for reference positions (None below the floor)."""
    p = f"semantic.{scale}."
    if block["status"] != "ok":
        return {p + name: None for name in _FLAT_NAMES}
    nov, past, quart = block["novelty"], block["similarity_to_past"], block["novelty"]["quartiles"]
    return {
        p + "global_similarity": block["global_similarity"],
        p + "novelty.mean": nov["mean"],
        p + "novelty.final": nov["final"],
        p + "novelty.q1": quart["q1"],
        p + "novelty.median": quart["median"],
        p + "novelty.q3": quart["q3"],
        p + "similarity_to_past.mean": past["mean"],
        p + "similarity_to_past.final": past["final"],
        p + "local_flow": block["local_flow"],
    }


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


_BLOCK_KEYS = {"status", "n_windows", "dropped_tail_chars", "global_similarity", "novelty",
               "similarity_to_past", "local_flow"}
_ROW_KEYS = {"index", "chars", "start_char", "end_char", "most_similar_earlier_index",
             "most_similar_earlier_similarity"}
_TOP_KEYS = {"index", "most_similar_earlier_index", "similarity"}


def valid_scale_block(block: Any, scale: str) -> bool:
    """The shape a fresh unit block has for its status and scale (applied to cache entries on
    resume): every field the envelope and the renderer read is present, and every descriptor
    is finite (or None below the window floor). Not a tamper check."""
    try:
        if not isinstance(block, dict) or not _BLOCK_KEYS <= set(block):
            return False
        if not isinstance(block["n_windows"], int) or not isinstance(block["dropped_tail_chars"], int):
            return False
        para = scale == PARAGRAPH
        if para and not ({"n_source_paragraphs", "rows", "most_similar_earlier_top5"} <= set(block)
                         and isinstance(block["rows"], list)
                         and isinstance(block["most_similar_earlier_top5"], list)):
            return False
        if block["status"] == "below_window_floor":
            return isinstance(block.get("reason"), str) and all(
                block[k] is None for k in ("global_similarity", "novelty", "similarity_to_past",
                                           "local_flow"))
        if block["status"] != "ok":
            return False
        series = block["novelty"]["series"]
        if not isinstance(series, list) or not all(_finite(x) for x in series):
            return False
        if para:
            rows, n = block["rows"], len(block["rows"])

            def at(i: Any) -> bool:   # an index the renderer can look up in rows
                return isinstance(i, int) and not isinstance(i, bool) and 0 <= i < n
            if not (all(isinstance(r, dict) and _ROW_KEYS <= set(r) for r in rows)
                    and all(isinstance(t, dict) and _TOP_KEYS <= set(t) and at(t["index"])
                            and at(t["most_similar_earlier_index"])
                            for t in block["most_similar_earlier_top5"])):
                return False
        return all(_finite(v) for v in flatten_scale(scale, block).values())
    except (KeyError, TypeError, AttributeError):
        return False


# --------------------------------------------------------------------------
# Unit cache binding. The cache is the token lens's (book_scale_common.UnitCache): each
# entry is named by its binding (text digest, lens, embedder model id / revision / dtype,
# scale, window spec, truncation, normalization, version), so other settings write their
# own entries; on resume a stored block must pass valid_scale_block.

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
                             f"add revision and dtype; it has {len(unknown)} other key(s)"
                             + ("" if "model_id" in declared else " and no model_id"))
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
            manifest = json.loads(_read_text(mpath))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AuditError(f"{REFERENCE_MANIFEST} is unreadable ({type(exc).__name__})") from exc
        if not isinstance(manifest, dict):
            raise AuditError(f"{REFERENCE_MANIFEST} must be a JSON object")
        declared = manifest.get("embedder")
        if declared is not None and not _declared_embedder_matches(declared, identity):
            raise AuditError(f"{REFERENCE_MANIFEST} declares a different embedder from this run's "
                             f"({identity['model_id']}); values from different embedders are not "
                             "comparable")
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


def run_semantic_lens(target: Path, *, embedder: Any, scales: list[str] | None = None,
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
    raw = _read_text(target)
    text = normalize(raw)
    words = word_count(text)
    if words < MIN_WORDS:
        raise TextTooShort(f"target has {words} words, below the {MIN_WORDS}-word floor; "
                           "per-passage reads are refused (Spec 85, scale)")
    length = len(text)
    paras = paragraph_form(raw) if PARAGRAPH in wanted else []

    target_windows = {s: _windows_for(s, text, paras) for s in wanted}
    eligible = [s for s in wanted if len(target_windows[s][0]) >= WINDOW_FLOOR]
    if not eligible:
        counts = ", ".join(f"{s}: {len(target_windows[s][0])}" for s in wanted)
        raise TextTooShort(f"no requested scale reaches {WINDOW_FLOOR} windows ({counts})")

    identity = embedder.identity()
    if cache_dir is not None and not is_commit_sha(identity.get("revision")):
        # A branch or tag (main) moves upstream, so cached units could mix model versions.
        raise AuditError("--cache-dir needs --revision pinned to a full 40-character commit SHA")
    cache = UnitCache(cache_dir, resume)

    refs: list[tuple[str, str, str]] = []  # (raw, normalized, normalized sha)
    n_skipped = n_target_copies = n_duplicates = 0
    seen = {_sha(text)}
    manifest: dict[str, Any] = {}
    if reference_dir is not None:
        files, manifest = reference_files(reference_dir, identity)
        for k, p in enumerate(files, 1):
            try:
                rraw = _read_text(p)
            except (OSError, UnicodeDecodeError) as exc:
                raise AuditError(f"reference file {k} of {len(files)} (in name order) could not be read "
                                 f"({type(exc).__name__})") from exc
            rtext = normalize(rraw)
            rsha = _sha(rtext)
            if rsha in seen:   # references must be distinct texts (Spec 85), as in the token lens
                if rsha == _sha(text):
                    n_target_copies += 1
                else:
                    n_duplicates += 1
                continue
            seen.add(rsha)
            if len(rtext) < length:
                n_skipped += 1
                continue
            refs.append((rraw, rtext, rsha))

    # A unit's cut returns (windows, dropped_tail_chars, n_source_paragraphs or None).
    def target_unit(scale: str) -> tuple[dict[str, Any], Callable[[], tuple[list[str], int, int | None]]]:
        # The paragraph digest covers the raw paragraphs: the normalized text loses the
        # breaks, so two texts differing only in paragraphing would otherwise collide.
        sha = _sha("\n\n".join(paras)) if scale == PARAGRAPH else _sha(text)
        n_paras = len(paras) if scale == PARAGRAPH else None
        return unit_binding(sha, identity, scale, "full"), lambda: (*target_windows[scale], n_paras)

    def ref_unit(rraw: str, rtext: str, rsha: str,
                 scale: str) -> tuple[dict[str, Any], Callable[[], tuple[list[str], int, int | None]]]:
        if scale == PARAGRAPH:
            rparas = paragraph_form(rraw)
            binding = unit_binding(_sha("\n\n".join(rparas)), identity, scale, length)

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
        block = cache.load(binding, lambda b: valid_scale_block(b, scale))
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

    band = scale_band(words)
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
        warnings.append("short band (750 to 7,500 words): outside the source study's validated "
                        "range, which found no novelty separation at the 2,048-character scale")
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
    if not is_commit_sha(identity.get("revision")):
        warnings.append("embedder revision not pinned to a commit SHA: values are not reproducible "
                        "across upstream model updates, and --cache-dir needs one")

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
        results["reference"] = reference_positions(target_flat, ref_flats, n_skipped)
        results["reference"]["n_skipped_target_copy"] = n_target_copies
        results["reference"]["n_skipped_duplicate"] = n_duplicates
        if n_target_copies:
            warnings.append(f"{n_target_copies} reference file(s) hold the target's own text and "
                            "were left out")
        if n_duplicates:
            warnings.append(f"{n_duplicates} reference file(s) duplicate an earlier reference and "
                            "were left out; n_used counts distinct texts")
        # With the paragraph scale the digest covers each reference's paragraphing too, as
        # its cache binding does, so two sets differing only in paragraph breaks differ here.
        ids = [f"{sha}:{_sha(chr(10).join(paragraph_form(rraw)))}" if PARAGRAPH in eligible else sha
               for rraw, _, sha in refs]
        comparison_set = {
            "kind": "operator_reference_truncated_to_target_chars",
            "reference_dir_sha256": hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest(),
            "n_used": len(refs), "n_skipped_short": n_skipped,
            "n_usable_by_scale": {s: (sum(1 for r in range(len(refs)) if blocks[(r, s)]["status"] == "ok")
                                      if measure_refs else 0) for s in eligible},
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


def semantic_envelope(target: Path | str, *, embedder: Any, scales: list[str] | None = None,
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
    except AuditError as exc:
        return error(f"{exc}", "bad_input")
    except (OSError, UnicodeDecodeError) as exc:
        return error(f"a file could not be read or written ({type(exc).__name__})", "bad_input")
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
                    help=f"embedder: {DEFAULT_MODEL} (default), another alias or a full model id that "
                         f"reads at least 512 tokens per input. Sub-windows run to {SUB_WINDOW_MAX_CHARS} "
                         "characters and sentence-transformers cuts longer inputs silently, so minilm "
                         "(256 tokens) is too short")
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
    enable_utf8_stdio()
    args = build_parser().parse_args(argv)
    old = {s: signal.signal(s, _raise_interrupted) for s in (signal.SIGINT, signal.SIGTERM)}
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
