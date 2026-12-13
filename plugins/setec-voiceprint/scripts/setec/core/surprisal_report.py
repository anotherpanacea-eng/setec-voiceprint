"""Pure surprisal report fields for the audit and the R5 fixture generator."""

from __future__ import annotations

from typing import Any

from setec.contract.claim_license import ClaimLicense


# --------------- Provisional banding ------------------------
#
# Per SPEC §3.5: ship PROVISIONAL bands as illustrative-only so the
# operator gets immediate orientation, but the ClaimLicense block
# names `calibration_anchor: user-baseline-required` explicitly so
# the band call is never read as load-bearing. The numbers below
# come from the fixture-derived heuristics in the companion
# Phase C.5 plan (not yet run on the AMD desktop); they are
# documented here as PROVISIONAL and the CLI's banding output
# carries `provisional=True`.
#
# An anchored calibration replaces these with values from the
# operator's own corpus calibration; the framework's posture is
# that thresholds are user-specific and the bands here exist only
# to give the operator a first reading.

PROVISIONAL_BAND_THRESHOLDS: dict[str, dict[str, float]] = {
    "mean_surprisal_bits": {
        # AI < human: low mean = highly predictable prose.
        "flat_below": 3.5,
        "typical_above": 5.0,
    },
    "sd_surprisal_bits": {
        # AI < human: low SD = uniform surprise.
        "flat_below": 1.5,
        "typical_above": 2.5,
    },
    "acf_lag1": {
        # AI > human: high ACF = smooth local predictability.
        "smoothed_above": 0.30,
        "typical_below": 0.10,
    },
}


def provisional_band(stats: dict[str, Any]) -> dict[str, Any]:
    """Return the PROVISIONAL band call + an explicit
    provisional=True marker. The caller must surface the marker
    prominently in the rendered output."""
    band = "indeterminate"
    flags: list[str] = []
    mean_bits = stats.get("mean_surprisal_bits")
    sd_bits = stats.get("sd_surprisal_bits")
    acf1 = stats.get("autocorrelation", {}).get("lag_1")
    mt = PROVISIONAL_BAND_THRESHOLDS["mean_surprisal_bits"]
    st = PROVISIONAL_BAND_THRESHOLDS["sd_surprisal_bits"]
    at = PROVISIONAL_BAND_THRESHOLDS["acf_lag1"]
    flat_signals = 0
    typical_signals = 0
    if isinstance(mean_bits, (int, float)):
        if mean_bits < mt["flat_below"]:
            flat_signals += 1
            flags.append("mean_surprisal_low")
        elif mean_bits > mt["typical_above"]:
            typical_signals += 1
    if isinstance(sd_bits, (int, float)):
        if sd_bits < st["flat_below"]:
            flat_signals += 1
            flags.append("sd_surprisal_low")
        elif sd_bits > st["typical_above"]:
            typical_signals += 1
    if isinstance(acf1, (int, float)):
        if acf1 > at["smoothed_above"]:
            flat_signals += 1
            flags.append("acf_lag1_high")
        elif acf1 < at["typical_below"]:
            typical_signals += 1
    # Two or more signals pointing the same way wins; otherwise
    # indeterminate.
    if flat_signals >= 2:
        band = "smoothed"
    elif typical_signals >= 2:
        band = "typical"
    return {
        "band": band,
        "flags": flags,
        "provisional": True,
        "calibration_anchor": "user-baseline-required",
        "thresholds_used": PROVISIONAL_BAND_THRESHOLDS,
    }


def claim_license(audit: dict[str, Any], *, task_surface: str) -> ClaimLicense:
    """Build the ClaimLicense. PROVISIONAL bands are named
    explicitly via ``calibration_anchor: user-baseline-required``."""
    band = audit.get("band", {})
    return ClaimLicense(
        task_surface=task_surface,
        licenses=(
            "Per-token surprisal series of the input against a "
            "causal language model, summarised as mean / SD / "
            "autocorrelation / skew / kurtosis / top-k surprising "
            "tokens. Surfaces *predictability uniformity*: how "
            "evenly the LM's surprise is distributed across the "
            "draft."
        ),
        does_not_license=(
            "An AI-provenance verdict. Predictability uniformity "
            "is one signal among many; AI-edited prose, "
            "institutional-voice prose, and formulaic genres all "
            "produce comparable patterns. The audit does NOT "
            "license a claim that a draft is AI-generated based "
            "on surprisal stats alone."
        ),
        comparison_set={
            "model": audit.get("backend", {}).get("id"),
            "revision": audit.get("backend", {}).get("revision"),
            "n_tokens_scored": audit.get("n_tokens_scored"),
            "series_length": audit.get("series_length"),
            "band": band.get("band"),
        },
        additional_caveats=[
            "Bands are PROVISIONAL: thresholds are fixture-derived "
            "heuristics, not anchored to any labeled corpus. "
            "calibration_anchor: user-baseline-required. Users "
            "wanting load-bearing thresholds run the §6.4 fixture "
            "suite against their own baseline.",
            "Surprisal values depend on tokenizer choice and model "
            "checkpoint. Comparisons across runs require the same "
            "model + revision; the backend identifier block records "
            "both for reproducibility.",
            "The model's training data may have been contaminated "
            "by AI-generated web content (especially modern LMs). "
            "Older / smaller candidates (gpt2, tinyllama) are "
            "less likely to be contaminated; the operator chooses "
            "the trade-off via --model.",
        ],
    )


_RESULTS_KEYS = (
    "n_tokens_scored", "series_length", "summary",
    "top_k_tokens", "sliding_window", "band", "backend",
)


def output_fields(audit: dict[str, Any], *, task_surface: str) -> dict[str, Any]:
    """Select the report fields shared by the CLI and the model-free R5 fixture."""
    available = bool(audit.get("available", True))
    target_words = int(audit.get("n_words", 0) or 0)
    target_extra: dict[str, Any] = {}
    if "preprocessing" in audit:
        target_extra["preprocessing"] = audit["preprocessing"]

    results: dict[str, Any] = {}
    if available:
        for k in _RESULTS_KEYS:
            if k in audit:
                results[k] = audit[k]

    warnings: list[str] = []
    if not available and "reason" in audit:
        warnings.append(audit["reason"])

    return dict(
        task_surface=task_surface,
        target_words=target_words,
        baseline=None,
        results=results,
        claim_license=claim_license(audit, task_surface=task_surface) if available else None,
        available=available,
        warnings=warnings,
        target_extra=target_extra or None,
    )
