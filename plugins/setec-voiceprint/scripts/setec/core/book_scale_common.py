"""book_scale_common.py — what the two lenses of book_scale_coherence_audit share (Spec 85).

The token lens (``book_scale_coherence_audit.py``, M1) and the semantic lens
(``book_scale_semantic_lens.py``, M2) read a text through this module: the
tool's identity, the paper's normalization, the word floor and scale bands,
matched-length reference positions, and the per-unit cache that makes long
runs recoverable. It is a library (no CLI, no envelope), so both lenses share
it without one surface importing the other. ``book_scale_coherence_audit.py``
restates ``SURFACE`` as its literal ``TASK_SURFACE``, which the capability
drift gate reads.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, Callable

SURFACE = "smoothing_diagnosis"
TOOL_NAME = "book_scale_coherence_audit"
SCRIPT_VERSION = "1.2"

NORMALIZATION = "nfkc+ws-collapse"
MIN_WORDS = 750
SHORT_MAX = 7_500
LONG_FORM_MAX = 75_000
MIN_REFERENCES = 20
REFERENCE_MANIFEST = "reference.json"

# The word tokens of the token lens's default wordpunct-v1 tokenizer. Letters
# and digits only: "_" is punctuation, so Gutenberg's _italic_ markup does not
# mint new word types.
_WORD_TOKEN = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
_SPACE = re.compile(r"\s+")


class AuditError(ValueError):
    """Bad input reported as a bad_input envelope."""


class TextTooShort(AuditError):
    """Below the word floor; reported as text_too_short."""


class MissingDependency(RuntimeError):
    """An optional dependency the requested option needs is absent."""


class Interrupted(BaseException):
    """SIGINT or SIGTERM arrived; the unit in progress is abandoned."""


def _raise_interrupted(signum: int, _frame: Any) -> None:
    raise Interrupted(signum)


# --------------------------------------------------------------------------
# Normalization and scale

def normalize(text: str) -> str:
    """NFKC, then collapse every whitespace run to one space (paper S2.1)."""
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", text)).strip()


def word_count(text: str) -> int:
    """Words as the default tokenizer counts them (its word tokens)."""
    return len(_WORD_TOKEN.findall(text))


def script_warnings(text: str) -> list[str]:
    """Warn where wordpunct-v1 word boundaries are unreliable for the script."""
    marks = cjk = letters = 0
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Mn", "Mc") and not ("\u0300" <= ch <= "\u036f"):
            marks += 1
        elif cat.startswith("L"):
            letters += 1
            if ("\u3040" <= ch <= "\u30ff" or "\u3400" <= ch <= "\u9fff"
                    or "\u0e00" <= ch <= "\u0eff"):
                cjk += 1
    out = []
    if letters and marks / letters > 0.01:
        out.append("text uses combining marks (for example Devanagari or pointed Hebrew) that "
                   "wordpunct-v1 splits words on; token counts are unreliable for this script")
    if letters and cjk / letters > 0.05:
        out.append("text includes scripts written without spaces between words (Chinese, Japanese, "
                   "Thai or similar); wordpunct-v1 counts a whole run as one word, so token measures "
                   "are unreliable")
    return out


def scale_band(words: int) -> str:
    if words >= LONG_FORM_MAX:
        return "book"
    if words >= SHORT_MAX:
        return "long_form"
    return "short"


# --------------------------------------------------------------------------
# Small numeric helpers

def _clean(x: float) -> float:
    """Round away float noise so equal inputs give byte-identical output."""
    r = round(x, 12)
    return 0.0 if r == 0 else r


def _quantile(sorted_values: list[float], q: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


# --------------------------------------------------------------------------
# Reference positions

def reference_positions(target_flat: dict[str, float | None],
                        ref_flats: list[dict[str, float | None]],
                        n_skipped_short: int) -> dict[str, Any]:
    out: dict[str, Any] = {"n_used": len(ref_flats), "n_skipped_short": n_skipped_short}
    if len(ref_flats) < MIN_REFERENCES:
        out["status"] = "reference_too_small"
        out["reason"] = (f"{len(ref_flats)} usable reference text(s); positions need "
                         f"at least {MIN_REFERENCES}")
        out["descriptors"] = {}
        return out
    out["status"] = "ok"
    desc: dict[str, Any] = {}
    for name, x in target_flat.items():
        vals = sorted(r[name] for r in ref_flats if r.get(name) is not None)
        if len(vals) < MIN_REFERENCES:
            desc[name] = {"status": "reference_too_small", "n": len(vals)}
            continue
        median = _quantile(vals, 0.5)
        iqr = _quantile(vals, 0.75) - _quantile(vals, 0.25)
        entry: dict[str, Any] = {"n": len(vals), "median": _clean(median), "iqr": _clean(iqr)}
        if x is None:
            entry.update(status="undefined", position=None, percentile=None)
        else:
            below = sum(1 for v in vals if v < x)
            equal = sum(1 for v in vals if v == x)
            entry["percentile"] = _clean(100.0 * (below + 0.5 * equal) / len(vals))
            if _clean(iqr) == 0:
                entry.update(status="zero_iqr", position=None)
            else:
                entry.update(status="ok", position=_clean((x - median) / iqr))
        desc[name] = entry
    out["descriptors"] = desc
    return out


# --------------------------------------------------------------------------
# Unit cache (recoverable, visible, continuable)

class UnitCache:
    """Per-unit atomic cache. A unit is one text x lens x scale x truncation.

    Each entry is named by the SHA-256 of its canonical binding (text digest,
    lens, the lens's tokenizer or embedder, scale, truncation, normalization,
    script version), so a
    run under other settings or another script version writes its own entries.
    On resume an entry is reused only when its stored binding equals the live
    one and the block passes the lens's ``validate`` check, if it gives one;
    anything else is refused. Bump SCRIPT_VERSION whenever a computation
    changes, so stale entries are never reused."""

    def __init__(self, root: Path | None, resume: bool):
        self.root = root
        self.resume = resume
        if root is not None:
            root.mkdir(parents=True, exist_ok=True)

    def _path(self, binding: dict[str, Any]) -> Path:
        assert self.root is not None
        key = hashlib.sha256(json.dumps(binding, sort_keys=True).encode("utf-8")).hexdigest()
        return self.root / f"{key}.json"

    def load(self, binding: dict[str, Any],
             validate: Callable[[Any], bool] | None = None) -> dict[str, Any] | None:
        if self.root is None or not self.resume:
            return None
        path = self._path(binding)
        if not path.exists():
            return None
        try:
            entry = json.loads(_read_text(path))
            if entry["binding"] != binding:
                raise AuditError(f"cache entry {path.name[:12]}... does not match this run's settings; "
                                 "use a fresh --cache-dir or drop --resume")
            block = entry["descriptors"]
            if validate is not None and not validate(block):
                raise AuditError(f"cache entry {path.name[:12]}... fails validation (not a block this lens writes)")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError,
                AttributeError) as exc:
            raise AuditError(f"cache entry {path.name[:12]}... is unreadable "
                             f"({type(exc).__name__})") from exc
        return block

    def store(self, binding: dict[str, Any], block: dict[str, Any]) -> None:
        if self.root is None:
            return
        entry = {"binding": binding, "descriptors": block}
        path = self._path(binding)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(self.root))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(entry, fh, sort_keys=True)
            os.replace(tmp, path)
        except BaseException:  # an interrupt or error mid-write leaves no partial entry
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


# --------------------------------------------------------------------------
# Input

def _read_text(path: Path) -> str:
    # utf-8-sig: a leading BOM would otherwise count as a token.
    return path.read_text(encoding="utf-8-sig")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
