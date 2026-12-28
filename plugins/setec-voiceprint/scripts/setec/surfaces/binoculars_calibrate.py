"""Binoculars threshold calibration.

Runs binoculars_audit against a labelled manifest, derives empirical
threshold-low / threshold-high values via ROC analysis, emits a
calibration report. Output thresholds are operator-side; the framework
default (DEFAULT_THRESHOLD_LOW / DEFAULT_THRESHOLD_HIGH = None) is
unchanged. The script is a means of operator calibration discipline,
not a path to framework-default thresholds.

Implements SPEC_binoculars_threshold_calibration.md v0.1.

CLI:
    python3 binoculars_calibrate.py MANIFEST.jsonl \\
        --scorer ALIAS_OR_HF_ID --observer ALIAS_OR_HF_ID \\
        [--positive-statuses CSV] [--negative-statuses CSV] \\
        [--score-version {auto, v1, v2}] \\
        [--fpr-target FLOAT] [--target-tpr FLOAT] \\
        [--max-entries INT] [--max-entries-seed INT] \\
        [--out PATH] [--out-md PATH] \\
        [--surprisal-dtype auto|fp32|fp16|bf16] \\
        [--scores-cache PATH [--resume] [--cache-flush-every INT]] \\
        [--progress-every INT]

Long runs (AGENTS.md "Long-running surfaces"): progress is always logged
to stderr. With ``--scores-cache`` each scored entry is checkpointed
atomically, so a killed or hung run continues with ``--resume`` and
re-scores only the entries it had not finished.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import random
import shlex
import sys
import time
from collections import Counter
from collections.abc import Collection
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from claim_license import ClaimLicense  # type: ignore
from output_schema import build_output  # type: ignore
from setec.core.manifest_core import ManifestParseError, decode_manifest_bytes, parse_manifest_row
from surprisal_backend import VALID_DTYPES  # type: ignore

import binoculars_audit as bin_audit  # type: ignore
from setec.core.script_console import enable_utf8_stdio


SCRIPT_VERSION = "0.1.0"
TASK_SURFACE = "calibration"
TOOL_NAME = "binoculars_calibrate"

DEFAULT_POSITIVE_STATUSES = ("ai_generated",)
DEFAULT_NEGATIVE_STATUSES = ("pre_ai_human", "human")
DEFAULT_FPR_TARGET = 0.01
DEFAULT_TARGET_TPR = 0.5
DEFAULT_CACHE_FLUSH_EVERY = 1
DEFAULT_PROGRESS_EVERY = 10
MIN_SAMPLE_SIZE = 30
MIN_AUC = 0.6


DEFAULT_LICENSES = (
    "Reports empirical threshold-low / threshold-high values derived "
    "by running Binoculars against the operator's labelled manifest. "
    "Threshold-low is set to achieve the operator's chosen FPR target "
    "on the negative class; threshold-high is set to achieve the "
    "operator's chosen TPR target on the positive class. The output is "
    "operator-side calibration data — the framework's Binoculars "
    "defaults remain None and the operator commits these thresholds "
    "to their own subsequent ``binoculars_audit.py`` invocations."
)

DEFAULT_DOES_NOT_LICENSE = (
    "Does not license framework-default thresholds for any operator's "
    "use case beyond the calibration corpus. The derived thresholds "
    "are operator-side and corpus-specific; transferring them to a "
    "different model pair, corpus, or register requires re-calibration. "
    "Does not license a binary AI/human verdict — even with calibrated "
    "thresholds, the verdict band is one signal in one model pair's "
    "perplexity ratio (v1) or cross-perplexity (v2). Does not control "
    "for memorization (if calibration corpus entries are in either "
    "model's training set, the score distributions will be biased). "
    "Single-corpus calibration does not validate transferability; "
    "cross-corpus validation is operator-side discipline. Bootstrap "
    "confidence intervals on AUC / thresholds are deferred; v1 ships "
    "point estimates only."
)


# ============================================================
# Pure helpers (testable without LLM loads)
# ============================================================


def _distributions(scores: list[float]) -> dict[str, float | None]:
    """Compute summary stats for a list of scores."""
    if not scores:
        return {"n": 0, "mean": None, "median": None, "std": None,
                "p05": None, "p25": None, "p50": None, "p75": None, "p95": None,
                "min": None, "max": None}
    s = sorted(scores)
    n = len(s)
    mean = sum(s) / n
    variance = sum((x - mean) ** 2 for x in s) / n if n > 1 else 0.0
    std = variance ** 0.5

    def _pctile(p: float) -> float:
        if n == 1:
            return s[0]
        k = (n - 1) * p
        f = int(k)
        c = min(f + 1, n - 1)
        return s[f] + (s[c] - s[f]) * (k - f)

    return {
        "n": n,
        "mean": mean,
        "median": _pctile(0.5),
        "std": std,
        "p05": _pctile(0.05),
        "p25": _pctile(0.25),
        "p50": _pctile(0.50),
        "p75": _pctile(0.75),
        "p95": _pctile(0.95),
        "min": s[0],
        "max": s[-1],
    }


def _compute_auc(scores_with_labels: list[tuple[float, int]]) -> float | None:
    """Rank-based AUC for the negative-class direction.

    Convention: lower scores mean positive (AI-likely). AUC computed
    as: probability that a random positive has a LOWER score than a
    random negative. This matches the Hans et al. 2024 convention.

    Returns None when the input has fewer than 2 entries of either
    label (AUC is undefined)."""
    pos = [s for s, lab in scores_with_labels if lab == 1]
    neg = [s for s, lab in scores_with_labels if lab == 0]
    if len(pos) == 0 or len(neg) == 0:
        return None
    # Wilcoxon-Mann-Whitney U statistic divided by n_pos * n_neg.
    # Count pairs (p, n) where p < n; ties contribute 0.5.
    pair_score = 0.0
    for p in pos:
        for n in neg:
            if p < n:
                pair_score += 1.0
            elif p == n:
                pair_score += 0.5
    return pair_score / (len(pos) * len(neg))


def _derive_thresholds(
    scores_with_labels: list[tuple[float, int]],
    *,
    fpr_target: float = DEFAULT_FPR_TARGET,
    target_tpr: float = DEFAULT_TARGET_TPR,
) -> dict[str, Any]:
    """Derive threshold-low / threshold-high from labelled scores.

    Convention: scores below threshold-low are flagged ai_likely;
    above threshold-high are flagged human_likely; between are
    indeterminate.

    threshold-low is set as the FPR-target percentile of the negative
    class — the score below which only ``fpr_target`` fraction of
    negatives fall. (Equivalently: the score below which we'd flag
    only ``fpr_target`` of negatives as AI.)

    threshold-high is set as the score above which the cumulative
    positive-class TPR drops below ``target_tpr`` — i.e., the score
    above which only ``1 - target_tpr`` fraction of positives sit.
    (Equivalently: the score above which calling 'human_likely'
    catches ``1 - target_tpr`` of the positives as false negatives.)

    Returns dict with derived thresholds + diagnostic metrics.
    """
    pos = sorted(s for s, lab in scores_with_labels if lab == 1)
    neg = sorted(s for s, lab in scores_with_labels if lab == 0)

    if not pos or not neg:
        return {
            "low": None,
            "high": None,
            "fpr_target": fpr_target,
            "target_tpr": target_tpr,
            "tpr_at_low": None,
            "fpr_at_low": None,
            "negatives_above_high": None,
            "fpr_at_high": None,
            "indeterminate_rate": None,
        }

    # threshold-low: fpr_target percentile of negatives.
    # Negatives sorted ascending; the value below which only fpr_target
    # fraction sit is the fpr_target percentile of the negative class.
    k_low = max(0, min(len(neg) - 1, int(len(neg) * fpr_target)))
    threshold_low = neg[k_low]

    # threshold-high: target_tpr percentile of positives.
    # Positives sorted ascending; we want the score above which only
    # (1 - target_tpr) of positives sit, which is the target_tpr
    # percentile of the positive class.
    k_high = max(0, min(len(pos) - 1, int(len(pos) * target_tpr)))
    threshold_high = pos[k_high]

    # If threshold_low >= threshold_high (overlapping distributions),
    # the indeterminate band has degenerated. Clamp them so high >= low
    # but flag in the caller.
    # (We don't clamp here — let the caller surface the gate failure
    # via the indeterminate_rate metric.)

    # Diagnostic metrics. Scores below threshold_low read as AI, so the
    # false-positive rate is the share of negatives below it. Negatives above
    # threshold_high read as human_likely, which is correct.
    tpr_at_low = sum(1 for p in pos if p < threshold_low) / len(pos)
    fpr_at_low = sum(1 for n in neg if n < threshold_low) / len(neg)
    negatives_above_high = sum(1 for n in neg if n > threshold_high) / len(neg)

    # Indeterminate rate: fraction of ALL labelled entries between
    # threshold_low and threshold_high.
    all_scores = pos + neg
    if threshold_low <= threshold_high:
        in_between = sum(
            1 for s in all_scores
            if threshold_low <= s <= threshold_high
        )
    else:
        in_between = 0
    indeterminate_rate = in_between / len(all_scores) if all_scores else 0.0

    return {
        "low": threshold_low,
        "high": threshold_high,
        "fpr_target": fpr_target,
        "target_tpr": target_tpr,
        "tpr_at_low": tpr_at_low,
        "fpr_at_low": fpr_at_low,
        "negatives_above_high": negatives_above_high,
        # Old name of negatives_above_high, kept for readers of earlier
        # reports. It is not a false-positive rate.
        "fpr_at_high": negatives_above_high,
        "indeterminate_rate": indeterminate_rate,
    }


def _evaluate_gates(
    *,
    pos_count: int,
    neg_count: int,
    auc: float | None,
    pos_mean: float | None,
    neg_mean: float | None,
) -> dict[str, bool]:
    """Compute the discipline-gate verdicts."""
    polarity_correct = (
        pos_mean is not None
        and neg_mean is not None
        and pos_mean < neg_mean
    )
    return {
        "polarity_correct": bool(polarity_correct),
        "sufficient_positives": pos_count >= MIN_SAMPLE_SIZE,
        "sufficient_negatives": neg_count >= MIN_SAMPLE_SIZE,
        "auc_sufficient": auc is not None and auc >= MIN_AUC,
    }


def _build_caveats(
    *,
    gates: dict[str, bool],
    pos_count: int,
    neg_count: int,
    auc: float | None,
    derived: dict[str, Any],
) -> list[str]:
    caveats: list[str] = []
    if not gates["polarity_correct"]:
        caveats.append(
            "polarity_inverted: positives (AI) should have LOWER scores "
            "than negatives (human); empirical distribution is reversed"
        )
    if not gates["sufficient_positives"]:
        caveats.append(
            f"insufficient_positives: n={pos_count} < {MIN_SAMPLE_SIZE} "
            f"(thresholds derived from this many positives are too noisy "
            f"to be defensible)"
        )
    if not gates["sufficient_negatives"]:
        caveats.append(
            f"insufficient_negatives: n={neg_count} < {MIN_SAMPLE_SIZE}"
        )
    if not gates["auc_sufficient"]:
        caveats.append(
            f"low_auc: {auc:.3f} < {MIN_AUC} (score discrimination too "
            f"weak; thresholds are provisional)"
            if auc is not None
            else "low_auc: AUC undefined"
        )
    if (derived.get("low") is not None and derived.get("high") is not None
            and derived["low"] >= derived["high"]):
        caveats.append(
            f"degenerate_thresholds: threshold_low ({derived['low']:.4f}) "
            f">= threshold_high ({derived['high']:.4f}); distributions "
            f"overlap too much for a meaningful indeterminate band"
        )
    return caveats


# ============================================================
# Manifest loading + scoring
# ============================================================


def _check_mage_label(
    entry: dict[str, Any], line: str, lineno: int,
    positive: Collection[str], negative: Collection[str],
) -> None:
    """Check explicit upstream evidence, including the operator's own class map."""
    source = entry.get("source")
    notes = entry.get("notes")
    if not (isinstance(source, str) and source.strip().lower() == "mage"
            and isinstance(notes, dict) and "label" in notes):
        return

    # https://github.com/yafuly/MAGE/blob/6d11f851184b9f04166f952ddc1f47727f36710f/README.md
    label = notes["label"]
    if isinstance(label, str):
        digit = label.strip()
        label = int(digit) if digit in ("0", "1") else None
    elif isinstance(label, float):
        # The strict parser has already ruled out duplicate keys. Recheck a
        # floating-point label exactly, since e.g. 1e-400 rounds to 0.0.
        try:
            label = json.loads(line, parse_float=Decimal)["notes"]["label"]
        except InvalidOperation:
            label = None
    guidance = "Check the source and rebuild the manifest with 0 for machine and 1 for human."
    if type(label) not in (int, Decimal) or label not in (0, 1):
        raise ValueError(f"manifest line {lineno}: invalid MAGE label. {guidance}")

    status = entry.get("ai_status")
    # Check both sets independently. A status in both cannot be consistent
    # with either source label, even though the scorer checks positives first.
    machine = status in ("ai_generated", "ai_generated_from_outline", "ai_edited") or status in positive
    human = status in ("pre_ai_human", "human") or status in negative
    if (label == 1 and machine) or (label == 0 and human):
        raise ValueError(
            f"manifest line {lineno}: MAGE label conflicts with ai_status or its class. {guidance}"
        )


def _load_manifest(
    manifest_path: Path | bytes, *,
    positive_statuses: Collection[str] = DEFAULT_POSITIVE_STATUSES,
    negative_statuses: Collection[str] = DEFAULT_NEGATIVE_STATUSES,
) -> list[dict[str, Any]]:
    """Read a JSONL path or its exact checkpoint snapshot, checking every row."""
    data = manifest_path if isinstance(manifest_path, bytes) else manifest_path.read_bytes()
    entries: list[dict[str, Any]] = []
    # bytes.splitlines handles CR, CRLF and LF like the original text reader.
    # Split one LF-delimited chunk at a time to avoid a second full row list.
    rows = (row for chunk in io.BytesIO(data) for row in chunk.splitlines())
    for lineno, raw in enumerate(rows, 1):
        try:
            line = decode_manifest_bytes(raw).strip()
            if not line:
                continue
            entry = parse_manifest_row(line)
        except ManifestParseError:
            raise ValueError(f"manifest line {lineno}: malformed JSON or invalid UTF-8") from None
        if not isinstance(entry, dict):
            raise ValueError(f"manifest line {lineno}: expected a JSON object")
        if isinstance(entry.get("ai_status"), (dict, list)):
            raise ValueError(f"manifest line {lineno}: invalid ai_status")
        _check_mage_label(entry, line, lineno, positive_statuses, negative_statuses)
        entries.append(entry)
    return entries


def _label_for_status(
    status: str | None,
    positive: set[str], negative: set[str],
) -> int | None:
    if status in positive:
        return 1
    if status in negative:
        return 0
    return None


# ============================================================
# Scores checkpoint (belt / suspenders / buttons)
# ============================================================
#
# Each manifest entry costs two causal-LM passes, so a calibration run over
# a realistic manifest is a long-running surface. Following the
# check_corpus records cache and the calibration_survey survey cache: an
# opt-in JSON checkpoint is written atomically (tmp + os.replace) after
# every ``cache_flush_every`` scored entries, with status in_progress and
# then complete. ``--resume`` reuses it only when its compatibility meta
# matches this run exactly (manifest bytes, model pair, score version,
# label sets, subsample) and only for entries whose text is byte-identical
# to when it was scored. FPR / TPR targets are not part of the meta: they
# act on the finished score list, so a resumed run may change them.

class ScoresCacheError(ValueError):
    """A --scores-cache could not be used as asked (refused, not ignored)."""


_SCORES_CACHE_TOOL = TOOL_NAME
_SCORES_CACHE_VERSION = "1.0"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _backend_identity(backend: Any) -> dict[str, Any]:
    """Stable identity of a scorer / observer for the cache meta. The
    loaded dtype is excluded because backends resolve it lazily."""
    block = (
        backend.identifier_block()
        if hasattr(backend, "identifier_block") else {}
    ) or {}
    return {
        "id": block.get("id", getattr(backend, "model_id", None)),
        "revision": block.get("revision", getattr(backend, "revision", None)),
        "alias": block.get("alias"),
        "dtype_requested": block.get(
            "dtype_requested", getattr(backend, "dtype", None)
        ),
    }


def _scores_cache_meta(
    *, manifest_sha256: str, scorer, observer, score_version: str,
    positive_statuses: set[str], negative_statuses: set[str],
    max_entries: int | None, max_entries_seed: int,
) -> dict[str, Any]:
    return {
        "tool": _SCORES_CACHE_TOOL,
        "cache_version": _SCORES_CACHE_VERSION,
        "script_version": SCRIPT_VERSION,
        "manifest_sha256": manifest_sha256,
        "scorer": _backend_identity(scorer),
        "observer": _backend_identity(observer),
        "score_version": score_version,
        "positive_statuses": sorted(positive_statuses),
        "negative_statuses": sorted(negative_statuses),
        "max_entries": max_entries,
        "max_entries_seed": max_entries_seed,
    }


def _save_scores_cache(
    path: Path, scored: dict[str, dict[str, Any]], *, status: str,
    meta: dict[str, Any],
) -> None:
    """Atomic write so a crash mid-write cannot corrupt the checkpoint."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = {"status": status, "meta": meta, "scored": scored}
    tmp.write_text(json.dumps(payload, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _load_scores_cache(
    path: Path, *, expected_meta: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Return ``{entry_key: scored}`` from a compatible checkpoint. A
    missing file means nothing was flushed yet (start from the top); an
    unreadable or incompatible one is refused so a resume never silently
    re-scores from scratch or mixes runs."""
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ScoresCacheError(
            f"--scores-cache {path} is unreadable ({exc}); remove it or "
            f"pass a fresh path to start over."
        ) from exc
    if not isinstance(payload, dict) or payload.get("meta") != expected_meta:
        raise ScoresCacheError(
            f"--scores-cache {path} was written for a different run "
            f"(manifest, model pair, score version, label sets or "
            f"subsample differ); remove it or pass a fresh path."
        )
    scored = payload.get("scored")
    if not isinstance(scored, dict) or not all(
        isinstance(rec, dict) and isinstance(rec.get("content_sha256"), str)
        for rec in scored.values()
    ):
        # Fail closed: a damaged checkpoint must not turn --resume into a
        # silent full re-score of work the operator believes is saved.
        raise ScoresCacheError(
            f"--scores-cache {path} is damaged (missing or malformed "
            f"scored entries); remove it or pass a fresh path to start over."
        )
    return scored


def _resolve_use_xppl(score_version: str) -> bool | None:
    if score_version == "auto":
        return None
    if score_version == "v2":
        return True
    return False


def calibrate(
    *,
    manifest_path: Path,
    scorer,
    observer,
    positive_statuses: set[str],
    negative_statuses: set[str],
    score_version: str = "auto",
    fpr_target: float = DEFAULT_FPR_TARGET,
    target_tpr: float = DEFAULT_TARGET_TPR,
    max_entries: int | None = None,
    max_entries_seed: int = 42,
    audit_fn=None,
    scores_cache: Path | None = None,
    resume: bool = False,
    cache_flush_every: int = DEFAULT_CACHE_FLUSH_EVERY,
    progress_every: int = DEFAULT_PROGRESS_EVERY,
    log=None,
) -> dict[str, Any]:
    """Run calibration end-to-end. Returns the results dict for
    composition into the build_output() envelope.

    ``audit_fn`` is a test injection point: ``audit_fn(text, scorer,
    observer, score_version) -> {"perplexity_ratio": float | None,
    "score_version": str}``. Production callers pass None and the
    function calls binoculars_audit.audit() directly.

    Raises ValueError for impossible target values (per PR #115
    review fix): ``fpr_target`` and ``target_tpr`` must lie in
    [0, 1], and the positive / negative status sets must be
    non-empty. The script is publishing calibration data — accepting
    e.g. ``fpr_target=2.0`` and recording it as if it were an
    operator choice would make the resulting thresholds
    methodologically indefensible.

    Long-running behavior: progress goes to ``log`` (default stderr)
    every ``progress_every`` entries. With ``scores_cache`` each scored
    entry is checkpointed (flushed every ``cache_flush_every`` scores);
    ``resume=True`` reuses a compatible checkpoint and scores only the
    remaining entries. Without ``resume`` an existing checkpoint is
    refused rather than overwritten, so finished work is never discarded
    by accident.
    """
    if log is None:
        log = sys.stderr
    if resume and scores_cache is None:
        raise ScoresCacheError("--resume needs --scores-cache PATH")
    if not (0.0 <= fpr_target <= 1.0):
        raise ValueError(
            f"fpr_target must be in [0, 1]; got {fpr_target}. "
            f"This is a false-positive rate; values outside [0, 1] "
            f"have no meaning as a rate."
        )
    if not (0.0 <= target_tpr <= 1.0):
        raise ValueError(
            f"target_tpr must be in [0, 1]; got {target_tpr}. "
            f"This is a true-positive rate; values outside [0, 1] "
            f"have no meaning as a rate."
        )
    if not positive_statuses:
        raise ValueError(
            "positive_statuses must be non-empty (no labels means "
            "no positive class to calibrate against)."
        )
    if not negative_statuses:
        raise ValueError(
            "negative_statuses must be non-empty (no labels means "
            "no negative class for the FPR-target computation)."
        )

    manifest_bytes = manifest_path.read_bytes()
    entries = _load_manifest(
        manifest_bytes, positive_statuses=positive_statuses, negative_statuses=negative_statuses,
    )
    manifest_sha256 = _sha256_bytes(manifest_bytes)
    del manifest_bytes

    if max_entries is not None and len(entries) > max_entries:
        rng = random.Random(max_entries_seed)
        rng.shuffle(entries)
        entries = entries[:max_entries]

    use_xppl = _resolve_use_xppl(score_version)

    cache_path = Path(scores_cache) if scores_cache is not None else None
    cache_meta: dict[str, Any] | None = None
    cached: dict[str, dict[str, Any]] = {}
    if cache_path is not None:
        cache_meta = _scores_cache_meta(
            manifest_sha256=manifest_sha256,
            scorer=scorer, observer=observer, score_version=score_version,
            positive_statuses=positive_statuses,
            negative_statuses=negative_statuses,
            max_entries=max_entries, max_entries_seed=max_entries_seed,
        )
        if resume:
            cached = _load_scores_cache(cache_path, expected_meta=cache_meta)
            log.write(
                f"{TOOL_NAME}: resuming from {cache_path} "
                f"({len(cached)} entries already scored)\n"
            )
        elif cache_path.exists():
            raise ScoresCacheError(
                f"--scores-cache {cache_path} already exists; pass --resume "
                f"to continue that run, or remove it to start over."
            )
    scored_now: dict[str, dict[str, Any]] = {}
    flush_every = max(1, int(cache_flush_every))
    report_every = max(1, int(progress_every))
    since_flush = 0
    n_total = len(entries)
    n_reused = 0
    n_new = 0
    t0 = time.monotonic()

    def _progress(done: int) -> None:
        elapsed = time.monotonic() - t0
        rate = n_new / elapsed if elapsed > 0 and n_new else 0.0
        remaining = n_total - done
        eta = f", eta {remaining / rate:.0f}s" if rate > 0 else ""
        log.write(
            f"{TOOL_NAME}: {done}/{n_total} entries "
            f"({n_new} scored, {n_reused} resumed{eta})\n"
        )
    scores_with_labels: list[tuple[float, int]] = []
    per_entry: list[dict[str, Any]] = []
    n_skipped_unlabelled = 0
    n_skipped_missing_path = 0
    n_skipped_score_failed = 0

    for idx, entry in enumerate(entries):
        if idx and idx % report_every == 0:
            _progress(idx)
        label = _label_for_status(
            entry.get("ai_status"), positive_statuses, negative_statuses,
        )
        if label is None:
            n_skipped_unlabelled += 1
            continue
        path_str = entry.get("path") or entry.get("_resolved_path")
        if not path_str:
            n_skipped_missing_path += 1
            continue
        path = Path(path_str)
        if not path.is_absolute():
            # Resolve relative to the manifest directory (standard
            # framework convention from validation_harness).
            path = manifest_path.parent / path
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            n_skipped_missing_path += 1
            continue

        # Position in the (subsampled) entry list plus path: stable across
        # a resume because the manifest bytes and subsample are in the meta.
        key = f"{idx}:{path}"
        content_sha256 = _sha256_bytes(text.encode("utf-8"))
        hit = cached.get(key)
        if isinstance(hit, dict) and hit.get("content_sha256") == content_sha256:
            ratio = hit.get("perplexity_ratio")
            sv = hit.get("score_version")
            scored_now[key] = hit
            n_reused += 1
        else:
            if audit_fn is None:
                audit_result = bin_audit.audit(
                    text, scorer=scorer, observer=observer,
                    use_cross_perplexity=use_xppl,
                )
            else:
                audit_result = audit_fn(
                    text, scorer, observer, score_version,
                )
            ratio = audit_result.get("perplexity_ratio")
            sv = audit_result.get("score_version")
            n_new += 1
            if cache_path is not None:
                scored_now[key] = {
                    "content_sha256": content_sha256,
                    "perplexity_ratio": ratio,
                    "score_version": sv,
                }
                since_flush += 1
                if since_flush >= flush_every:
                    # Carry forward checkpoint records not yet revisited in
                    # this pass, so an interrupted resume never loses them.
                    _save_scores_cache(
                        cache_path, {**cached, **scored_now},
                        status="in_progress", meta=cache_meta,
                    )
                    since_flush = 0

        if ratio is None:
            n_skipped_score_failed += 1
            continue
        if resolved_score_version is None and sv is not None:
            resolved_score_version = sv
        scores_with_labels.append((float(ratio), label))
        per_entry.append({
            "path": str(path),
            "label": label,
            "score": float(ratio),
            "score_version": sv,
        })

    _progress(n_total)
    if cache_path is not None:
        _save_scores_cache(
            cache_path, scored_now, status="complete", meta=cache_meta,
        )

    pos_scores = [s for s, lab in scores_with_labels if lab == 1]
    neg_scores = [s for s, lab in scores_with_labels if lab == 0]

    pos_dist = _distributions(pos_scores)
    neg_dist = _distributions(neg_scores)
    auc = _compute_auc(scores_with_labels)
    derived = _derive_thresholds(
        scores_with_labels,
        fpr_target=fpr_target,
        target_tpr=target_tpr,
    )
    gates = _evaluate_gates(
        pos_count=len(pos_scores),
        neg_count=len(neg_scores),
        auc=auc,
        pos_mean=pos_dist.get("mean"),
        neg_mean=neg_dist.get("mean"),
    )
    caveats = _build_caveats(
        gates=gates,
        pos_count=len(pos_scores),
        neg_count=len(neg_scores),
        auc=auc,
        derived=derived,
    )
    if n_skipped_unlabelled:
        caveats.append(f"skipped_unlabelled_entries:{n_skipped_unlabelled}")
    if n_skipped_missing_path:
        caveats.append(f"skipped_missing_path:{n_skipped_missing_path}")
    if n_skipped_score_failed:
        caveats.append(f"skipped_score_failed:{n_skipped_score_failed}")
    # Only the scores that were kept say which version this is.
    versions = Counter(str(e["score_version"]) for e in per_entry)
    resolved_score_version = per_entry[0]["score_version"] if per_entry else None
    if len(versions) > 1:
        resolved_score_version = "mixed"
        counts = ", ".join(f"{v} x{n}" for v, n in sorted(versions.items()))
        caveats.append(
            f"mixed_score_versions: {counts}. The versions are on different "
            "scales, so the thresholds and AUC computed over all of them are "
            "not usable"
        )

    return {
        "scorer": {
            "model_id": getattr(scorer, "model_id", None),
            "identifier_block": (
                scorer.identifier_block()
                if hasattr(scorer, "identifier_block") else None
            ),
        },
        "observer": {
            "model_id": getattr(observer, "model_id", None),
            "identifier_block": (
                observer.identifier_block()
                if hasattr(observer, "identifier_block") else None
            ),
        },
        "score_version": resolved_score_version,
        "n_entries_scored": len(scores_with_labels),
        "n_positives": len(pos_scores),
        "n_negatives": len(neg_scores),
        "positive_statuses": sorted(positive_statuses),
        "negative_statuses": sorted(negative_statuses),
        "distributions": {
            "positive": pos_dist,
            "negative": neg_dist,
        },
        "auc": auc,
        "derived_thresholds": derived,
        "gates": gates,
        "per_entry_scores": per_entry,
        "caveats": caveats,
    }


# ============================================================
# Envelope + markdown
# ============================================================


def compose_envelope(
    *,
    manifest_path: Path,
    results: dict[str, Any],
    licenses_text: str = DEFAULT_LICENSES,
    does_not_license_text: str = DEFAULT_DOES_NOT_LICENSE,
) -> dict[str, Any]:
    caveats = list(results.get("caveats", []))

    license_block = ClaimLicense(
        task_surface=TASK_SURFACE,
        licenses=licenses_text,
        does_not_license=does_not_license_text,
        comparison_set={
            "scorer_model": (results.get("scorer") or {}).get("model_id"),
            "observer_model": (results.get("observer") or {}).get("model_id"),
            "score_version": results.get("score_version"),
            "n_positives": results.get("n_positives"),
            "n_negatives": results.get("n_negatives"),
            "fpr_target": results.get("derived_thresholds", {}).get("fpr_target"),
            "target_tpr": results.get("derived_thresholds", {}).get("target_tpr"),
        },
        additional_caveats=caveats,
        references=[
            "Hans et al. 2024, 'Spotting LLMs With Binoculars: Zero-Shot Detection of Machine-Generated Text'",
        ],
    )

    n_total = results.get("n_entries_scored", 0)
    return build_output(
        task_surface=TASK_SURFACE,
        tool=TOOL_NAME,
        version=SCRIPT_VERSION,
        target_path=manifest_path,
        target_words=n_total,  # use n_entries as the count for this calibration surface
        baseline=None,
        results=results,
        claim_license=license_block,
        available=n_total > 0,
        warnings=caveats,
    )


def _replay_options(results: dict[str, Any]) -> list[str]:
    """Recover the CLI settings for the scores that actually set the cutoffs."""
    version = results.get("score_version")
    if version == "mixed":
        raise ValueError("texts scored with different score versions")
    if version == bin_audit.SCORE_VERSION_V1:
        mode = "v1"
    elif version == bin_audit.SCORE_VERSION_V2:
        mode = "v2"
    else:
        raise ValueError("unknown score version")
    rows = results.get("per_entry_scores") or []
    if not rows or len(rows) != results.get("n_entries_scored") or any(
        row.get("score_version") != version for row in rows
    ):
        raise ValueError("missing or inconsistent score versions")

    options = []
    dtype = None
    for role in ("scorer", "observer"):
        model = results.get(role) or {}
        identity = model.get("identifier_block") or {}
        model_id = model.get("model_id")
        if not model_id or model_id != identity.get("id") or "revision" not in identity:
            raise ValueError(f"incomplete or inconsistent {role} identity")
        for flag, value in ((role, model_id), (f"{role}-revision", identity["revision"])):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip() or not value.isprintable() or "```" in value:
                raise ValueError(f"cannot render --{flag} safely")
            options.append(f"--{flag}={value}")
        requested = identity.get("dtype_requested")
        if requested not in VALID_DTYPES or (
            dtype is not None and requested != dtype
        ):
            raise ValueError("missing or inconsistent requested precision")
        dtype = requested
    return [*options, f"--surprisal-dtype={dtype}", f"--score-version={mode}"]


def render_markdown(envelope: dict[str, Any]) -> str:
    results = envelope["results"]

    lines: list[str] = []
    lines.append("# Binoculars Threshold Calibration")
    lines.append("")
    lines.append(f"- **Manifest:** `{envelope['target'].get('path')}`")
    lines.append(f"- **Scorer:** `{(results['scorer'] or {}).get('model_id')}`")
    lines.append(f"- **Observer:** `{(results['observer'] or {}).get('model_id')}`")
    lines.append(f"- **Score version:** `{results.get('score_version')}`")
    lines.append(f"- **N entries scored:** {results.get('n_entries_scored')}  (positives: {results.get('n_positives')}, negatives: {results.get('n_negatives')})")
    auc = results.get("auc")
    lines.append(f"- **AUC:** {f'{auc:.3f}' if auc is not None else '(undefined)'}")
    lines.append("")

    # Distributions table.
    lines.append("## Score distributions")
    lines.append("")
    lines.append("| Class | N | Mean | Median | Std | P05 | P95 |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for class_name, key in (("Positive (AI)", "positive"), ("Negative (human)", "negative")):
        d = results.get("distributions", {}).get(key, {})
        if d.get("n", 0) == 0:
            lines.append(f"| {class_name} | 0 | — | — | — | — | — |")
        else:
            lines.append(
                f"| {class_name} | {d['n']} | "
                f"{d['mean']:.4f} | {d['median']:.4f} | {d['std']:.4f} | "
                f"{d['p05']:.4f} | {d['p95']:.4f} |"
            )
    lines.append("")

    # Recommended thresholds.
    derived = results.get("derived_thresholds", {}) or {}
    lines.append("## Derived thresholds")
    lines.append("")
    lines.append(f"- **FPR target (operator-chosen):** {derived.get('fpr_target')}")
    lines.append(f"- **Target TPR (operator-chosen):** {derived.get('target_tpr')}")
    low = derived.get("low")
    high = derived.get("high")
    lines.append(f"- **Threshold-low** (score below → ai_likely): {low if low is not None else '(unavailable)'}")
    lines.append(f"- **Threshold-high** (score above → human_likely): {high if high is not None else '(unavailable)'}")
    tpr = derived.get("tpr_at_low")
    fpr = derived.get("fpr_at_low")
    above = derived.get("negatives_above_high")
    ind = derived.get("indeterminate_rate")
    lines.append(f"- **TPR at threshold-low:** {f'{tpr:.3f}' if tpr is not None else '(unavailable)'}")
    lines.append(f"- **FPR at threshold-low:** {f'{fpr:.3f}' if fpr is not None else '(unavailable)'}")
    lines.append(f"- **Negatives above threshold-high** (read as human_likely): {f'{above:.3f}' if above is not None else '(unavailable)'}")
    lines.append(f"- **Indeterminate rate:** {f'{ind:.3f}' if ind is not None else '(unavailable)'}")
    lines.append("")
    # Per PR #115 review fix: only render the copy-pasteable
    # replay snippet when ALL discipline gates pass AND the
    # thresholds are non-degenerate (low < high). Provisional
    # thresholds get an inspection-only block with explicit refusal
    # language so the markdown can't be skimmed and used as a
    # recommendation when the gates said the calibration isn't
    # defensible.
    gates = results.get("gates") or {}
    required = {"polarity_correct", "sufficient_positives", "sufficient_negatives", "auc_sufficient"}
    # _evaluate_gates emits Python bools. Treat missing or mistyped evidence as a failed gate.
    reasons = sorted(name for name in required.union(gates) if gates.get(name) is not True)
    if low is not None and high is not None:
        if not (math.isfinite(low) and math.isfinite(high) and low < high):
            reasons.append("degenerate threshold layout (need finite low < high)")
        try:
            options = _replay_options(results)
        except ValueError as exc:
            reasons.append(str(exc))
        if not reasons:
            lines.append("**To use these thresholds in subsequent audits:**")
            lines.append("")
            lines.append(
                "Run in a POSIX shell. Unpinned models and automatic precision "
                "still depend on the environment."
            )
            lines.append("")
            lines.append("```")
            # '--name=value' also preserves values that begin with a dash.
            parts = [*options, f"--threshold-low={low}", f"--threshold-high={high}"]
            lines.append(" \\\n    ".join([
                "python3 binoculars_audit.py TARGET.txt", *map(shlex.quote, parts),
            ]))
            lines.append("```")
        else:
            lines.append("**Thresholds — INSPECTION ONLY (do not use):**")
            lines.append("")
            lines.append("Replay withheld because of " + ", ".join(reasons) + ".")
            lines.append("")
            lines.append("```text")
            lines.append(f"# threshold-low  = {low}")
            lines.append(f"# threshold-high = {high}")
            lines.append("# DO NOT pass these to binoculars_audit.py.")
            lines.append("```")
        lines.append("")

    # Gate verdicts.
    lines.append("## Discipline gates")
    lines.append("")
    for name, ok in gates.items():
        marker = "✓" if ok else "✗"
        lines.append(f"- {marker} **{name}:** {ok}")
    lines.append("")

    # Caveats.
    caveats = results.get("caveats", [])
    lines.append("## Caveats")
    lines.append("")
    if caveats:
        for c in caveats:
            lines.append(f"- {c}")
    else:
        lines.append("(none surfaced)")
    lines.append("")

    # Claim license.
    lines.append("## Claim license")
    lines.append("")
    lines.append(envelope["claim_license_rendered"].rstrip())
    lines.append("")

    return "\n".join(lines)


# ============================================================
# CLI
# ============================================================


def _parse_csv(s: str) -> set[str]:
    return {x.strip() for x in s.split(",") if x.strip()}


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Binoculars threshold calibration against a labelled manifest."
    )
    parser.add_argument("manifest", help="Path to JSONL manifest with ai_status labels.")
    parser.add_argument("--scorer", default=bin_audit.DEFAULT_SCORER)
    parser.add_argument("--observer", default=bin_audit.DEFAULT_OBSERVER)
    parser.add_argument("--scorer-revision", default=None)
    parser.add_argument("--observer-revision", default=None)
    parser.add_argument("--surprisal-dtype", choices=VALID_DTYPES, default="auto")
    parser.add_argument("--positive-statuses", default=",".join(DEFAULT_POSITIVE_STATUSES))
    parser.add_argument("--negative-statuses", default=",".join(DEFAULT_NEGATIVE_STATUSES))
    parser.add_argument("--score-version", choices=("auto", "v1", "v2"), default="auto")
    parser.add_argument("--fpr-target", type=float, default=DEFAULT_FPR_TARGET)
    parser.add_argument("--target-tpr", type=float, default=DEFAULT_TARGET_TPR)
    parser.add_argument("--max-entries", type=int, default=None)
    parser.add_argument("--max-entries-seed", type=int, default=42)
    parser.add_argument("--out", default=None)
    parser.add_argument("--out-md", default=None)
    parser.add_argument(
        "--scores-cache", default=None,
        help=(
            "Checkpoint path. Each scored entry is written here atomically "
            "so a killed or hung run can continue with --resume. Recommended "
            "for any manifest that takes more than a few minutes."
        ),
    )
    parser.add_argument(
        "--resume", action="store_true",
        help=(
            "Continue the run recorded in --scores-cache, re-scoring only "
            "unfinished entries. Refused if the checkpoint was written for a "
            "different manifest, model pair, score version, label sets or "
            "subsample. With no checkpoint yet, the run starts from the "
            "first entry, so one command both starts and continues a run."
        ),
    )
    parser.add_argument(
        "--cache-flush-every", type=int, default=DEFAULT_CACHE_FLUSH_EVERY,
        help="Write --scores-cache every N scored entries (default 1).",
    )
    parser.add_argument(
        "--progress-every", type=int, default=DEFAULT_PROGRESS_EVERY,
        help="Log progress to stderr every N entries (default 10).",
    )
    args = parser.parse_args(argv)
    if args.resume and not args.scores_cache:
        parser.error("--resume needs --scores-cache PATH")

    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        print(f"error: manifest not found at {manifest_path}", file=sys.stderr)
        return 1

    try:
        scorer = bin_audit.SurprisalBackend(
            model_id=args.scorer,
            revision=args.scorer_revision,
            dtype=args.surprisal_dtype,
        )
    except bin_audit.SurprisalBackendError as exc:
        print(f"error: scorer backend construction failed ({args.scorer}): {exc}", file=sys.stderr)
        return 3
    try:
        observer = bin_audit.SurprisalBackend(
            model_id=args.observer,
            revision=args.observer_revision,
            dtype=args.surprisal_dtype,
        )
    except bin_audit.SurprisalBackendError as exc:
        print(f"error: observer backend construction failed ({args.observer}): {exc}", file=sys.stderr)
        return 3

    try:
        results = calibrate(
            manifest_path=manifest_path,
            scorer=scorer,
            observer=observer,
            positive_statuses=_parse_csv(args.positive_statuses),
            negative_statuses=_parse_csv(args.negative_statuses),
            score_version=args.score_version,
            fpr_target=args.fpr_target,
            target_tpr=args.target_tpr,
            max_entries=args.max_entries,
            max_entries_seed=args.max_entries_seed,
            scores_cache=Path(args.scores_cache) if args.scores_cache else None,
            resume=args.resume,
            cache_flush_every=args.cache_flush_every,
            progress_every=args.progress_every,
        )
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except bin_audit.SurprisalBackendError as exc:
        print(f"error: scoring failed: {exc}", file=sys.stderr)
        return 3

    envelope = compose_envelope(
        manifest_path=manifest_path,
        results=results,
    )
    markdown = render_markdown(envelope)

    out_json = Path(args.out) if args.out else manifest_path.with_suffix(manifest_path.suffix + ".binoculars_calibration.json")
    out_md = Path(args.out_md) if args.out_md else manifest_path.with_suffix(manifest_path.suffix + ".binoculars_calibration.md")
    out_json.write_text(json.dumps(envelope, indent=2, default=str), encoding="utf-8")
    out_md.write_text(markdown, encoding="utf-8")
    print(f"Wrote {out_json} + {out_md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
