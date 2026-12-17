"""book_scale_common.py — what the two lenses of book_scale_coherence_audit share (Spec 84).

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
SCRIPT_VERSION = "1.0"

NORMALIZATION = "nfkc+ws-collapse"
MIN_WORDS = 750
SHORT_MAX = 7_500
LONG_FORM_MAX = 75_000
MIN_REFERENCES = 20
REFERENCE_MANIFEST = "reference.json"

# The word tokens of the token lens's default wordpunct-v1 tokenizer.
_WORD_TOKEN = re.compile(r"\w+(?:['’-]\w+)*")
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
            entry["percentile"] = _clean(100.0 * sum(1 for v in vals if v <= x) / len(vals))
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

    The file name names the unit; the stored binding (text digest, lens, the
    lens's tokenizer or embedder, scale, truncation, normalization, version)
    must equal the live binding field for field on resume, and the stored
    descriptor block must match its digest and pass the lens's fresh-result
    check (``validate``)."""

    def __init__(self, root: Path | None, resume: bool):
        self.root = root
        self.resume = resume
        if root is not None:
            root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _digest(obj: Any) -> str:
        return hashlib.sha256(json.dumps(obj, sort_keys=True).encode("utf-8")).hexdigest()

    def _path(self, binding: dict[str, Any]) -> Path:
        assert self.root is not None
        name = f"{binding['text_sha256'][:24]}-{binding['lens']}-{binding['scale']}-{binding['truncation']}.json"
        return self.root / name

    def load(self, binding: dict[str, Any],
             validate: Callable[[Any], bool]) -> dict[str, Any] | None:
        if self.root is None or not self.resume:
            return None
        path = self._path(binding)
        if not path.exists():
            return None
        try:
            entry = json.loads(_read_text(path))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AuditError(f"cache entry {path.name} is unreadable: {exc}") from exc
        if not isinstance(entry, dict) or entry.get("binding") != binding:
            raise AuditError(f"cache entry {path.name} was written under a different binding "
                             f"(stored {entry.get('binding') if isinstance(entry, dict) else None!r}, "
                             f"live {binding!r}); use a fresh --cache-dir or drop --resume")
        block = entry.get("descriptors")
        if entry.get("descriptors_sha256") != self._digest(block) or not validate(block):
            raise AuditError(f"cache entry {path.name} fails validation (edited or corrupt)")
        return block

    def store(self, binding: dict[str, Any], block: dict[str, Any]) -> None:
        if self.root is None:
            return
        entry = {"binding": binding, "descriptors": block,
                 "descriptors_sha256": self._digest(block)}
        path = self._path(binding)
        fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(self.root))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(entry, fh, sort_keys=True)
            os.replace(tmp, path)
        except BaseException:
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
