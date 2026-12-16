#!/usr/bin/env python3
"""book_scale_coherence_audit.py — token statistics at book scale (Spec 84, M1 token lens).

After Nhek, Biancolillo and Defenu, "Natural in form, artificial in meaning:
AI writing at book scale" (arXiv 2612.06971). The paper compared about a
thousand Project Gutenberg books with book-length texts from one 7B model and
found that token statistics separate them (Heaps exponent most strongly, then
vocabulary size, Zipf exponent and the median repeat gap) while the scaling
and informational descriptors (Hurst, spectral, entropy rate) do not. This
script measures the separating token family on one long text:

* distribution: vocabulary size, type-token ratio, hapax shares, the share of
  the commonest token and of the ten commonest, the Zipf exponent and the Heaps
  exponent (each with its fit R-squared);
* recurrence: the gap from each repeated token to its previous occurrence
  (mean, mean and median log2 gap, coefficient of variation, burstiness,
  entropy of the dyadic gap bins);
* predictability: plug-in entropies S0 to S4, redundancy, entropy gain and the
  slope of Sk over k, with an undersampling status for each order.

``--reference-dir`` measures operator-supplied reference texts truncated to
the target's token count and reports where the target sits among them (median,
IQR, position = (x - median) / IQR, percentile). ``--cache-dir`` and
``--resume`` make long reference runs recoverable unit by unit.

Scale binds. Texts under 750 words are refused; 750 to 7,500 words is the
``short`` band, 7,500 to 75,000 ``long_form`` and 75,000 or more ``book`` (the
paper's validated range). Passage-length reads and pseudo-books stitched from
unrelated passages are outside the claim license. The semantic lens (Spec 84
M2) is not built yet.

Stdlib only by default; ``--tokenizer cl100k`` needs tiktoken. Descriptive:
nothing here says who or what wrote the text, or whether it is good.

TASK_SURFACE: smoothing_diagnosis (existing fragment).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import signal
import sys
import tempfile
import threading
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from setec.contract.claim_license import from_legacy
from setec.contract.output_schema import build_error_output, build_output

TASK_SURFACE = "smoothing_diagnosis"
TOOL_NAME = "book_scale_coherence_audit"
SCRIPT_VERSION = "1.1"

NORMALIZATION = "nfkc+ws-collapse"
TOKENIZERS = ("wordpunct-v1", "cl100k")
LENSES = ("tokens",)
MIN_WORDS = 750
SHORT_MAX = 7_500
LONG_FORM_MAX = 75_000
HEAPS_START = 1_000
HEAPS_POINTS = 32
HEAPS_DECADE = 10_000
MAX_ORDER = 4
UNDERSAMPLED_BELOW = 2.0
MIN_REFERENCES = 20
ZIPF_MIN_POINTS = 3
REFERENCE_MANIFEST = "reference.json"
PROVENANCE_MAX_CHARS = 500

# Letters and digits only: "_" is punctuation, so Gutenberg's _italic_ markup
# does not mint new word types.
_WORD_TOKEN = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
_WORDPUNCT = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*|[^\w\s]|_")
_SPACE = re.compile(r"\s+")
_CL100K_MARKS = re.compile(r"([.,!?;:])")


class AuditError(ValueError):
    """Bad input reported as a bad_input envelope."""


class TextTooShort(AuditError):
    """Below the word floor; reported as text_too_short."""


class MissingDependency(RuntimeError):
    """An optional dependency the requested option needs is absent."""


class Interrupted(BaseException):
    """SIGINT or SIGTERM arrived; the unit in progress is abandoned."""


# --------------------------------------------------------------------------
# Normalization, tokenization, scale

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
                    or "\uac00" <= ch <= "\ud7af" or "\u0e00" <= ch <= "\u0eff"):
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


def _tokenize_wordpunct(text: str) -> list[str]:
    return _WORDPUNCT.findall(text)


def _tokenize_cl100k(text: str) -> list[int]:
    try:
        import tiktoken  # noqa: PLC0415 - optional, imported only on request
    except ImportError as exc:
        raise MissingDependency(
            "--tokenizer cl100k needs tiktoken (pip install tiktoken)") from exc
    spaced = _SPACE.sub(" ", _CL100K_MARKS.sub(r" \1 ", text)).strip()
    return tiktoken.get_encoding("cl100k_base").encode(spaced, disallowed_special=())


def tokenize(text: str, tokenizer: str) -> list:
    if tokenizer == "wordpunct-v1":
        return _tokenize_wordpunct(text)
    if tokenizer == "cl100k":
        return _tokenize_cl100k(text)
    raise AuditError(f"unknown tokenizer {tokenizer!r}; expected one of {TOKENIZERS}")


# --------------------------------------------------------------------------
# Small numeric helpers

def _ok(value: float, status: str = "ok", **extra: Any) -> dict[str, Any]:
    return {"value": value, "status": status, **extra}


def _undefined(reason: str, **extra: Any) -> dict[str, Any]:
    return {"value": None, "status": "undefined", "reason": reason, **extra}


def _ols(xs: list[float], ys: list[float]) -> tuple[float, float | None]:
    """Slope and R-squared of y on x. R-squared is None when y does not vary."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    if max(ys) == min(ys):  # constant y: R-squared is undefined (float averaging hides syy == 0)
        return slope, None
    syy = sum((y - my) ** 2 for y in ys)
    intercept = my - slope * mx
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys))
    return slope, 1.0 - ss_res / syy


def _clean(x: float) -> float:
    """Round away float noise so equal inputs give byte-identical output."""
    r = round(x, 12)
    return 0.0 if r == 0 else r


def _entropy_bits(counts: Counter | list[int], total: int | None = None) -> float:
    vals = list(counts.values()) if isinstance(counts, Counter) else list(counts)
    total = total if total is not None else sum(vals)
    h = -sum((c / total) * math.log2(c / total) for c in vals if c)
    return _clean(h)


def _quantile(sorted_values: list[float], q: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


# --------------------------------------------------------------------------
# Descriptors

def heaps_prefixes(n: int) -> list[int]:
    """Up to 32 rounded, deduplicated log-spaced prefix lengths from min(1000, n) to n."""
    start = min(HEAPS_START, n)
    if start <= 0:
        return []
    if start == n:
        return [n]
    lo, hi = math.log10(start), math.log10(n)
    pts = {int(round(10 ** (lo + (hi - lo) * i / (HEAPS_POINTS - 1)))) for i in range(HEAPS_POINTS)}
    pts.add(n)
    return sorted(p for p in pts if start <= p <= n)


def distribution(tokens: list) -> dict[str, Any]:
    n = len(tokens)
    freq = Counter(tokens)
    v = len(freq)
    ordered = sorted(freq.values(), reverse=True)
    v1 = sum(1 for c in ordered if c == 1)
    out: dict[str, Any] = {
        "vocabulary_size": _ok(v),
        "type_token_ratio": _ok(_clean(v / n)),
        "hapax_type_share": _ok(_clean(v1 / v)),
        "hapax_token_share": _ok(_clean(v1 / n)),
        "top1_token_share": _ok(_clean(ordered[0] / n)),
        "top10_token_share": _ok(_clean(sum(ordered[:10]) / n)),
    }
    recurring = [c for c in ordered if c >= 2]
    if len(recurring) < ZIPF_MIN_POINTS:
        out["zipf_exponent"] = _undefined(
            f"Zipf fit needs at least {ZIPF_MIN_POINTS} types with frequency 2 or more",
            fit_points=len(recurring), r_squared=None)
    else:
        xs = [math.log10(r) for r in range(1, len(recurring) + 1)]
        ys = [math.log10(c) for c in recurring]
        slope, r2 = _ols(xs, ys)
        out["zipf_exponent"] = _ok(_clean(-slope), fit_points=len(recurring),
                                   r_squared=None if r2 is None else _clean(r2))
    prefixes = heaps_prefixes(n)
    if len(prefixes) < 3:
        out["heaps_exponent"] = _undefined(
            f"Heaps fit needs at least 3 prefix points from min({HEAPS_START}, n) to n",
            fit_points=len(prefixes), r_squared=None)
    else:
        seen: set = set()
        growth = []
        want = iter(prefixes)
        nxt = next(want)
        for i, tok in enumerate(tokens, 1):
            seen.add(tok)
            if i == nxt:
                growth.append((i, len(seen)))
                nxt = next(want, None)
                if nxt is None:
                    break
        slope, r2 = _ols([math.log10(m) for m, _ in growth], [math.log10(g) for _, g in growth])
        out["heaps_exponent"] = _ok(
            _clean(slope), "short_range" if n < HEAPS_DECADE else "ok",
            fit_points=len(growth), r_squared=None if r2 is None else _clean(r2))
    return out


_RECURRENCE_KEYS = ("mean_gap", "mean_log2_gap", "median_log2_gap", "gap_cv",
                    "burstiness", "log_bin_entropy_bits")


def recurrence(tokens: list) -> dict[str, Any]:
    last: dict = {}
    gaps: list[int] = []
    for i, tok in enumerate(tokens):
        if tok in last:
            gaps.append(i - last[tok])
        last[tok] = i
    freq = Counter(tokens)
    single = sum(1 for c in freq.values() if c == 1) / len(freq)
    out: dict[str, Any] = {"gap_count": len(gaps), "single_occurrence_type_share": _clean(single)}
    if not gaps:
        for key in _RECURRENCE_KEYS:
            out[key] = _undefined("no token recurs, so there are no repeat gaps")
        return out
    m = len(gaps)
    mean = sum(gaps) / m
    sd = math.sqrt(sum((g - mean) ** 2 for g in gaps) / m)
    logs = sorted(math.log2(g) for g in gaps)
    mid = m // 2
    median_log = logs[mid] if m % 2 else (logs[mid - 1] + logs[mid]) / 2
    bins = Counter(int(math.floor(math.log2(g))) for g in gaps)
    out.update({
        "mean_gap": _ok(_clean(mean)),
        "mean_log2_gap": _ok(_clean(sum(logs) / m)),
        "median_log2_gap": _ok(_clean(median_log)),
        "gap_cv": _ok(_clean(sd / mean)),
        "burstiness": _ok(_clean((sd - mean) / (sd + mean))),
        "log_bin_entropy_bits": _ok(_entropy_bits(bins, m)),
    })
    return out


def conditional_entropy(tokens: list, k: int) -> tuple[float, int, int]:
    """Plug-in H(X_t | previous k tokens) in bits over overlapping windows.

    Returns (entropy, windows, distinct contexts)."""
    n = len(tokens)
    windows = n - k
    if k == 0:
        return _entropy_bits(Counter(tokens), n), n, 1
    joint: Counter = Counter()
    ctx: Counter = Counter()
    for i in range(k, n):
        c = tuple(tokens[i - k:i])
        ctx[c] += 1
        joint[(c, tokens[i])] += 1
    h = -sum((cnt / windows) * math.log2(cnt / ctx[c]) for (c, _), cnt in joint.items())
    return _clean(h), windows, len(ctx)


def predictability(tokens: list) -> dict[str, Any]:
    n = len(tokens)
    orders = []
    entropies: list[float | None] = []
    for k in range(MAX_ORDER + 1):
        if n - k < 1:
            orders.append({"order": k, "conditional_entropy_bits": _undefined(
                "text shorter than the order"), "contexts_per_occurrence": None})
            entropies.append(None)
            continue
        h, windows, distinct = conditional_entropy(tokens, k)
        cpo = _clean(windows / distinct)
        status = "plug_in_undersampled" if cpo < UNDERSAMPLED_BELOW else "ok"
        orders.append({"order": k, "conditional_entropy_bits": _ok(h, status),
                       "contexts_per_occurrence": cpo})
        entropies.append(h)
    s0 = entropies[0]
    for row, sk in zip(orders, entropies):
        if row["order"] == 0:
            continue
        if sk is None or s0 is None:
            row["redundancy"] = _undefined("conditional entropy undefined at this order")
            row["entropy_gain_diff_bits"] = _undefined("conditional entropy undefined at this order")
            continue
        row["entropy_gain_diff_bits"] = _ok(_clean(s0 - sk))
        if s0 == 0:
            row["redundancy"] = _undefined("order-0 entropy is 0 (one repeated token)")
        else:
            row["redundancy"] = _ok(_clean(1 - sk / s0))
    if any(e is None for e in entropies):
        slope = _undefined("conditional entropy undefined at some order")
    else:
        slope = _ok(_clean(_ols(list(range(MAX_ORDER + 1)), entropies)[0]))
    return {"orders": orders, "entropy_slope_per_order_delta": slope}


def token_descriptors(tokens: list) -> dict[str, Any]:
    if not tokens:
        raise AuditError("text has no tokens")
    return {
        "distribution": distribution(tokens),
        "recurrence": recurrence(tokens),
        "predictability": predictability(tokens),
    }


def iter_descriptors(block: dict[str, Any]):
    """Yield (dotted name, descriptor) for every {value, status} descriptor."""
    for group in ("distribution", "recurrence"):
        for key, d in block[group].items():
            if isinstance(d, dict) and "value" in d:
                yield f"{group}.{key}", d
    for row in block["predictability"]["orders"]:
        for key in ("conditional_entropy_bits", "redundancy", "entropy_gain_diff_bits"):
            if key in row:
                yield f"predictability.order{row['order']}.{key}", row[key]
    yield ("predictability.entropy_slope_per_order_delta",
           block["predictability"]["entropy_slope_per_order_delta"])


def flatten_descriptors(block: dict[str, Any]) -> dict[str, float | None]:
    """Dotted descriptor name -> value."""
    return {name: d["value"] for name, d in iter_descriptors(block)}


_DISTRIBUTION_KEYS = frozenset({
    "vocabulary_size", "type_token_ratio", "hapax_type_share", "hapax_token_share",
    "top1_token_share", "top10_token_share", "zipf_exponent", "heaps_exponent"})
_STATUSES = frozenset({"ok", "undefined", "short_range", "plug_in_undersampled"})


def _valid_descriptor(d: Any) -> bool:
    if not isinstance(d, dict) or d.get("status") not in _STATUSES or "value" not in d:
        return False
    v = d["value"]
    if v is None:
        return d["status"] == "undefined"
    return (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
            and d["status"] != "undefined")


def _valid_descriptor_block(block: Any) -> bool:
    """The shape a fresh block has: every descriptor present, a known status, and
    a finite value or null-with-undefined; orders 0 to MAX_ORDER in sequence."""
    try:
        if not isinstance(block, dict) or set(block) != {"distribution", "recurrence", "predictability"}:
            return False
        dist, rec, pred = block["distribution"], block["recurrence"], block["predictability"]
        if set(dist) != _DISTRIBUTION_KEYS:
            return False
        if set(rec) != {"gap_count", "single_occurrence_type_share", *_RECURRENCE_KEYS}:
            return False
        orders = pred["orders"]
        if [row["order"] for row in orders] != list(range(MAX_ORDER + 1)):
            return False
        for row in orders[1:]:
            if "redundancy" not in row or "entropy_gain_diff_bits" not in row:
                return False
        return all(_valid_descriptor(d) for _, d in iter_descriptors(block))
    except (KeyError, TypeError, AttributeError):
        return False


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

    The file name names the unit; the stored binding (text digest, lens,
    tokenizer, scale, truncation, normalization, script version) must equal
    the live binding field for field on resume, and the stored descriptor
    block must match its digest and pass the fresh-result check."""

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
        # Every binding field is in the name (normalization and script version
        # through a short digest), so a run under another tokenizer or version
        # writes its own entries and never overwrites finished ones.
        tail = hashlib.sha256(f"{binding['normalization']}|{binding['script_version']}".encode(
            "utf-8")).hexdigest()[:8]
        name = (f"{binding['text_sha256'][:24]}-{binding['lens']}-{binding['tokenizer']}-"
                f"{binding['scale']}-{binding['truncation']}-{tail}.json")
        return self.root / name

    def load(self, binding: dict[str, Any]) -> dict[str, Any] | None:
        if self.root is None or not self.resume:
            return None
        path = self._path(binding)
        if not path.exists():
            return None
        try:
            entry = json.loads(_read_text(path))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AuditError(f"cache entry {path.name} is unreadable: {exc}") from exc
        stored = entry.get("binding") if isinstance(entry, dict) else None
        if not isinstance(stored, dict) or stored != binding:
            fields = (sorted(k for k in set(stored) | set(binding) if stored.get(k) != binding.get(k))
                      if isinstance(stored, dict) else ["binding"])
            raise AuditError(f"cache entry {path.name} was written under a different binding "
                             f"(fields that differ: {', '.join(map(str, fields))}); use a fresh "
                             "--cache-dir or drop --resume")
        block = entry.get("descriptors")
        if (entry.get("entry_sha256") != self._digest({"binding": binding, "descriptors": block})
                or not _valid_descriptor_block(block)):
            raise AuditError(f"cache entry {path.name} fails validation (edited or corrupt)")
        return block

    def store(self, binding: dict[str, Any], block: dict[str, Any]) -> None:
        if self.root is None:
            return
        entry = {"binding": binding, "descriptors": block,
                 "entry_sha256": self._digest({"binding": binding, "descriptors": block})}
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


def _binding(text_sha: str, tokenizer: str, truncation: int | str) -> dict[str, Any]:
    return {"text_sha256": text_sha, "lens": "tokens", "tokenizer": tokenizer, "scale": "tokens",
            "truncation": truncation, "normalization": NORMALIZATION,
            "script_version": SCRIPT_VERSION}


# --------------------------------------------------------------------------
# Claim license

def _claim_license() -> dict[str, str]:
    return {
        "licenses": (
            "Descriptive measurement, at the stated scale band, of vocabulary growth (Heaps), the token "
            "inventory (vocabulary size, type-token ratio, hapax shares, Zipf), token recurrence (repeat "
            "gaps, burstiness) and local predictability (plug-in conditional entropies of order 0 to 4), "
            "and, with an operator-supplied reference truncated to the same token count, the target's "
            "position among those references. The measures are descriptive; any downstream use is "
            "outside this license. The scale floors still bind."
        ),
        "does_not_license": (
            "This does NOT say a text is machine-written or human-written, and it does not judge "
            "quality, factual accuracy or comprehension. It refuses per-passage reads below 750 words "
            "and does not license reading pseudo-books concatenated from unrelated passages (each new "
            "passage adds vocabulary and topic-switch gaps by construction). Values from different "
            "tokenizers are not comparable. No single descriptor is a quality verdict, and no cut-off is "
            "calibrated. A reference position compares the whole target with prefixes of longer "
            "references, which is this kit's own method: the source study measured natural books whole "
            "within length bins, so positions here are not comparable with its published IQR offsets."
        ),
        "gray_zone": (
            "The source study (arXiv 2612.06971) used one generator (a 7B instruct model from 2024) at "
            "high sampling temperature, one self-conditioning framework, and Project Gutenberg as the "
            "only natural reference (public-domain, one language, underrepresenting contemporary "
            "prose), with no frontier, human-edited or collaboratively written texts in the comparison; "
            "the separating descriptors and their size may move with generator, decoding and editing. "
            "The default wordpunct-v1 tokenizer deviates from the paper's cl100k subword tokens."
        ),
    }


# --------------------------------------------------------------------------
# Run

def _read_text(path: Path) -> str:
    # utf-8-sig: a leading BOM would otherwise count as a token.
    return path.read_text(encoding="utf-8-sig")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _reject_constant(name: str) -> None:
    raise ValueError(f"non-finite constant {name} is not allowed")


def _reference_files(ref_dir: Path, tokenizer: str) -> tuple[list[Path], dict[str, Any]]:
    if not ref_dir.is_dir():
        raise AuditError(f"--reference-dir {ref_dir} is not a directory")
    manifest: dict[str, Any] = {}
    mpath = ref_dir / REFERENCE_MANIFEST
    if mpath.exists():
        try:
            manifest = json.loads(_read_text(mpath), parse_constant=_reject_constant)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            raise AuditError(f"{REFERENCE_MANIFEST} is unreadable: {exc}") from exc
        if not isinstance(manifest, dict):
            raise AuditError(f"{REFERENCE_MANIFEST} must be a JSON object")
        declared = manifest.get("tokenizer")
        if declared is not None and declared != tokenizer:
            raise AuditError(f"reference set was built with tokenizer {declared!r}; this run uses "
                             f"{tokenizer!r}, and values from different tokenizers are not comparable")
        prov = manifest.get("provenance")
        if "provenance" in manifest and (not isinstance(prov, str) or not prov.strip()
                                         or len(prov) > PROVENANCE_MAX_CHARS):
            raise AuditError(f"{REFERENCE_MANIFEST} provenance must be a non-empty string of at most "
                             f"{PROVENANCE_MAX_CHARS} characters")
    files = sorted(p for p in ref_dir.iterdir() if p.is_file() and p.suffix.lower() == ".txt")
    return files, manifest


def run_audit(target: Path, *, tokenizer: str = "wordpunct-v1", reference_dir: Path | None = None,
              cache_dir: Path | None = None, resume: bool = False,
              progress: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Measure ``target`` and return {"results", "run", "warnings", "words", "comparison_set"}.

    Raises TextTooShort, MissingDependency, or AuditError (bad input)."""
    if resume and cache_dir is None:
        raise AuditError("--resume needs --cache-dir")
    raw = _read_text(target)
    text = normalize(raw)
    words = word_count(text)
    if words < MIN_WORDS:
        raise TextTooShort(f"target has {words} words, below the {MIN_WORDS}-word floor; "
                           "per-passage reads are refused (Spec 84, scale)")
    cache = UnitCache(cache_dir, resume)
    tokens = tokenize(text, tokenizer)
    n = len(tokens)
    target_sha = _sha(text)
    warnings: list[str] = script_warnings(text)

    files: list[Path] = []
    manifest: dict[str, Any] = {}
    if reference_dir is not None:
        files, manifest = _reference_files(reference_dir, tokenizer)
    total = 1 + len(files)
    counts = {"computed": 0, "reused": 0}

    def measure(binding: dict[str, Any], toks: list) -> tuple[dict[str, Any], str]:
        block = cache.load(binding)
        if block is None:
            block = token_descriptors(toks)
            cache.store(binding, block)
            counts["computed"] += 1
            return block, "computed"
        counts["reused"] += 1
        return block, "reused"

    def say(i: int, line: str) -> None:
        if progress is not None:
            progress(f"[unit {i}/{total}] {line}")

    target_block, how = measure(_binding(target_sha, tokenizer, "full"), tokens)
    say(1, f"{target_sha[:12]} target truncation=full {how}")

    # References stream one file at a time: read, tokenize, measure, keep only
    # the flat descriptors, so memory does not grow with the reference set.
    ref_flats: list[dict[str, float | None]] = []
    ref_shas: list[str] = []
    seen = {target_sha}
    n_skipped = n_target_copies = n_duplicates = 0
    for i, p in enumerate(files, 2):
        try:
            rtext = normalize(_read_text(p))
            rsha = _sha(rtext)
            if rsha == target_sha:
                n_target_copies += 1
                say(i, f"{rsha[:12]} skipped: same text as the target")
                continue
            if rsha in seen:
                n_duplicates += 1
                say(i, f"{rsha[:12]} skipped: duplicate of an earlier reference")
                continue
            seen.add(rsha)
            rtok = tokenize(rtext, tokenizer)
        except (OSError, UnicodeDecodeError) as exc:
            raise AuditError(f"reference {p.name}: {exc}") from exc
        if len(rtok) < n:
            n_skipped += 1
            say(i, f"{rsha[:12]} skipped: shorter than the target")
            continue
        block, how = measure(_binding(rsha, tokenizer, n), rtok[:n])
        del rtok
        ref_flats.append(flatten_descriptors(block))
        ref_shas.append(rsha)
        say(i, f"{rsha[:12]} reference truncation={n} {how}")
    computed, reused = counts["computed"], counts["reused"]
    total = computed + reused

    band = scale_band(words)
    results: dict[str, Any] = {
        "scale_band": band,
        "word_count": words,
        "normalization": NORMALIZATION,
        "tokens": {"tokenizer": tokenizer, "token_count": n, **target_block},
    }
    if band != "book":
        warnings.append(f"{band} band: outside the paper's validated range (75,000 words or more); "
                        "length-dependent descriptors compare only against a same-length reference")
    if target_block["distribution"]["heaps_exponent"]["status"] == "short_range":
        warnings.append(f"Heaps fit spans under a decade of prefixes (under {HEAPS_DECADE:,} tokens)")
    undersampled = [row["order"] for row in target_block["predictability"]["orders"]
                    if row["conditional_entropy_bits"]["status"] == "plug_in_undersampled"]
    if undersampled:
        warnings.append("plug-in conditional entropy undersampled at order(s) "
                        f"{', '.join(map(str, undersampled))} (under {UNDERSAMPLED_BELOW:g} "
                        "occurrences per context)")
    comparison_set: dict[str, Any] = {}
    if reference_dir is not None:
        results["reference"] = reference_positions(flatten_descriptors(target_block), ref_flats,
                                                   n_skipped)
        results["reference"]["n_skipped_target_copy"] = n_target_copies
        results["reference"]["n_skipped_duplicate"] = n_duplicates
        if n_target_copies:
            warnings.append(f"{n_target_copies} reference file(s) hold the target's own text and "
                            "were left out")
        if n_duplicates:
            warnings.append(f"{n_duplicates} reference file(s) duplicate an earlier reference and "
                            "were left out; n_used counts distinct texts")
        # Content digests, sorted: independent of file names and platform.
        comparison_set = {
            "kind": "operator_reference_truncated_to_target_tokens",
            "reference_dir_sha256": hashlib.sha256(
                "\n".join(sorted(ref_shas)).encode("utf-8")).hexdigest(),
            "n_used": len(ref_flats), "n_skipped_short": n_skipped,
            "truncation_tokens": n, "tokenizer": tokenizer,
            "provenance": manifest.get("provenance", "operator-supplied; not shipped with the kit"),
        }
        if results["reference"]["status"] != "ok":
            warnings.append(results["reference"]["reason"])
    run = {"units_total": total, "units_computed": computed, "units_reused": reused}
    return {"results": results, "run": run, "warnings": warnings, "words": words,
            "comparison_set": comparison_set}


def render_markdown(envelope: dict[str, Any]) -> str:
    lines = [f"# {TOOL_NAME}", ""]
    if not envelope.get("available", True):
        lines += [f"Not available: {envelope.get('reason')} ({envelope.get('reason_category')})", ""]
        return "\n".join(lines)
    res = envelope["results"]
    tok = res["tokens"]
    lines += [f"Scale band: {res['scale_band']} ({res['word_count']} words, "
              f"{tok['token_count']} {tok['tokenizer']} tokens)", "",
              "| Descriptor | Value | Status |", "|---|---|---|"]
    for name, d in iter_descriptors(tok):
        value = d["value"]
        lines.append(f"| {name} | {'n/a' if value is None else value} | {d['status']} |")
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


def _run(args: argparse.Namespace) -> dict[str, Any]:
    def error(reason: str, category: str) -> dict[str, Any]:
        return build_error_output(task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
                                  target_path=args.target, reason=reason, reason_category=category)

    def progress(line: str) -> None:
        print(line, file=sys.stderr, flush=True)

    try:
        out = run_audit(Path(args.target), tokenizer=args.tokenizer,
                        reference_dir=Path(args.reference_dir) if args.reference_dir else None,
                        cache_dir=Path(args.cache_dir) if args.cache_dir else None,
                        resume=args.resume, progress=None if args.quiet else progress)
    except TextTooShort as exc:
        return error(str(exc), "text_too_short")
    except MissingDependency as exc:
        return error(str(exc), "missing_dependency")
    except (OSError, UnicodeDecodeError, AuditError) as exc:
        return error(f"{exc}", "bad_input")
    lic = from_legacy(_claim_license(), task_surface=TASK_SURFACE)
    lic.comparison_set = out["comparison_set"]
    lic.references = ["Nhek, Biancolillo and Defenu, Natural in form, artificial in meaning: "
                      "AI writing at book scale, arXiv 2612.06971 (2026)"]
    return build_output(
        task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
        target_path=args.target, target_words=out["words"], baseline=None,
        results=out["results"], warnings=out["warnings"], claim_license=lic,
        extra={"run": out["run"]}, validate_bounds=True,
    )


def _raise_interrupted(signum: int, _frame: Any) -> None:
    raise Interrupted(signum)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="target .txt file (one long text: a chapter, manuscript or book)")
    ap.add_argument("--lens", choices=LENSES, default="tokens",
                    help="tokens (M1). The semantic lens lands with Spec 84 M2.")
    ap.add_argument("--tokenizer", choices=TOKENIZERS, default="wordpunct-v1",
                    help="wordpunct-v1 (stdlib, default) or cl100k (needs tiktoken; the paper's setup)")
    ap.add_argument("--reference-dir", help="folder of reference .txt texts, each truncated to the "
                    f"target's token count; optional {REFERENCE_MANIFEST} with tokenizer/provenance")
    ap.add_argument("--cache-dir", help="write each finished unit atomically here")
    ap.add_argument("--resume", action="store_true", help="reuse matching units in --cache-dir")
    ap.add_argument("--quiet", action="store_true", help="no per-unit progress lines on stderr")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--markdown-out")
    return ap


def _check_writable(path: str | None) -> str | None:
    """Fail before any work if an output path cannot be written."""
    if not path:
        return None
    parent = Path(path).resolve().parent
    if not parent.is_dir():
        return f"output folder {parent} does not exist"
    if not os.access(parent, os.W_OK):
        return f"output folder {parent} is not writable"
    return None


def _aliasing_problem(args: argparse.Namespace) -> str | None:
    """An output must not be the target, sit in the reference folder, or be the other output."""
    outs = [(flag, Path(p).resolve()) for flag, p in (("--out", args.out),
                                                      ("--markdown-out", args.markdown_out)) if p]
    target = Path(args.target).resolve()
    ref = Path(args.reference_dir).resolve() if args.reference_dir else None
    for flag, p in outs:
        if p == target:
            return f"{flag} names the target file and would overwrite it"
        if ref is not None and p.parent == ref:
            return f"{flag} points into --reference-dir and would add to or overwrite a reference"
    if len(outs) == 2 and outs[0][1] == outs[1][1]:
        return "--out and --markdown-out name the same file"
    return None


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    problem = _aliasing_problem(args)
    for path in (args.out, args.markdown_out):
        problem = problem or _check_writable(path)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2
    if args.reference_dir and not args.cache_dir and not args.quiet:
        print("warning: --reference-dir without --cache-dir; an interrupted run starts over "
              "(add --cache-dir and --resume to keep finished units)", file=sys.stderr)

    old: dict[int, Any] = {}
    if threading.current_thread() is threading.main_thread():
        old = {s: signal.signal(s, _raise_interrupted) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        envelope = _run(args)
    except Interrupted as exc:
        print(f"interrupted by signal {exc.args[0]}; finished units stay in the cache, "
              "the unit in progress was not written", file=sys.stderr)
        return 130
    finally:
        for s, h in old.items():
            signal.signal(s, h if h is not None else signal.SIG_DFL)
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
