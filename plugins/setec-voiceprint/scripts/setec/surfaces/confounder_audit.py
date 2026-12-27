#!/usr/bin/env python3
"""confounder_audit.py — Layer D differential diagnosis.

Trustworthiness Tier-1 build, paired-release schedule Release 3.
The most leveraged single addition on the trustworthiness roadmap:
the framework currently detects compression and drift but doesn't
synthesize "compressed *relative to what alternative explanation*."
This module is the formal expression of the framework's "the math
doesn't entitle the verdict" stance — a *differential diagnosis*
output rather than a verdict.

The audit reads the existing surface outputs (variance audit,
voice distance, paragraph audit, discourse move signature) and
runs each observed signal pattern against a confounder signature
matrix that maps each candidate alternative explanation
(professional copyediting, register/genre shift, legal/policy memo
style, translation/ESL cleanup, dictation cleanup, house-style
enforcement, developmental revision, AI smoothing, intentional
voice imitation) to expected directions across the signal set.

Output: a *ranked list of compatible explanations* — none presented
as the answer — plus the per-confounder evidence and the
distinguishing-evidence pattern that most rules in or out each
confounder.

Critical: this is NOT a classifier. It is not trained on labeled
data and does not produce probability estimates. The framework's
foundational claim is that the math doesn't entitle the verdict;
the confounder audit's job is to surface the differential, not
to commit to a single cause. The output's compatibility scores
are descriptive ("how many of the observed signals point in the
direction this explanation predicts") rather than probabilistic.

Inputs (all optional; the audit consumes whichever JSONs are
provided):
  --variance-json      output of variance_audit.py --json
  --voice-distance-json output of voice_distance.py --json
  --paragraph-json     output of paragraph_audit.py --json
  --discourse-json     output of discourse_move_signature.py --json
  --aic-json           output of aic_pattern_audit.py --json

The audit downgrades gracefully — fewer inputs means fewer
distinguishing observations, but the output still names the
missing-evidence problem so the reader knows what's underspecified.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from setec.paths import scripts_dir

SCRIPT_DIR = scripts_dir()

from claim_license import (  # type: ignore
    ClaimLicense,
    with_state_caveats,
)
from output_schema import build_output, unwrap_envelope  # type: ignore
from setec.core.phrase_survival import preservation_phrases, split_by_survival  # type: ignore
from setec.core.script_console import enable_utf8_stdio

TASK_SURFACE = "validation"
TOOL_NAME = "confounder_audit"
SCRIPT_VERSION = "1.0"


# --- Confounder signature matrix -------------------------------
#
# Each confounder is a dict mapping a *signal name* to an expected
# direction. Direction values:
#   "high"  — signal expected ELEVATED relative to typical prose
#   "low"   — signal expected DEPRESSED
#   "any"   — signal can go either way (low diagnostic value)
#   "absent"— signal expected to be near zero / not fire
#
# Signal names refer to:
#   sentence_variance         — variance audit's burstiness / sd
#   mdd_variance              — Tier-2 dependency variance
#   lexical_diversity         — MTLD / MATTR / Yules K
#   pos_bigram_kl             — POS-bigram KL against baseline
#   char_ngram_delta          — voice distance's char n-gram family
#   punctuation_regularity    — punctuation cadence (paragraph audit)
#   idiolect_survival         — idiolect_detector preservation
#   connective_density        — variance audit's connective ratio
#   aic_pattern_density       — Layer B named-pattern density
#   paragraph_regularity      — paragraph audit's compression band
#   discourse_marker_density  — discourse audit's total density
#   marked_move_entropy       — discourse audit's marked-only entropy
#   register_match            — register classifier match strength
#   length_localization       — heatmap heterogeneity (uniform vs hot zones)
#
# The matrix below is empirical-shape, not validated. Values
# encode the framework's design hypotheses about each confounder;
# treat them as cues the maintainer can refine as evidence
# accumulates. This is the right place to *add* signal expectations
# when new audits ship (e.g. when Agency and Abstraction Audit
# lands in Release 4, the agency family folds in here).

CONFOUNDER_MATRIX: dict[str, dict[str, str]] = {
    "professional_copyediting": {
        "sentence_variance": "low",
        "lexical_diversity": "any",
        "pos_bigram_kl": "any",
        "punctuation_regularity": "high",
        "idiolect_survival": "high",
        "connective_density": "any",  # editor may normalize either way
        "paragraph_regularity": "high",
        "discourse_marker_density": "any",
        "marked_move_entropy": "any",
        "length_localization": "uniform",  # editor smooths uniformly
        # Agency family (Release 4): copyediting nudges toward
        # nominalization in some house styles; "any" until the
        # specific house style is known.
        "nominalization_density": "any",
        "agentless_passive_rate": "any",
    },
    "register_genre_shift": {
        "sentence_variance": "any",
        "pos_bigram_kl": "high",
        "char_ngram_delta": "any",
        "register_match": "low",  # the load-bearing signal here
        "discourse_marker_density": "any",
        "idiolect_survival": "high",  # voice survives across genres
        "paragraph_regularity": "any",
        # Agency family: shifts with register (legal/policy genres
        # carry high abstraction; literary genres carry low).
        "nominalization_density": "any",
        "agentless_passive_rate": "any",
    },
    "legal_or_policy_memo_style": {
        "sentence_variance": "any",
        "pos_bigram_kl": "high",
        "punctuation_regularity": "high",
        "connective_density": "high",
        "aic_pattern_density": "high",  # parallel-template patterns
        "paragraph_regularity": "high",
        "discourse_marker_density": "high",
        "marked_move_entropy": "low",  # narrow set of moves
        "register_match": "any",
        # Agency family: characteristic of legal/policy prose.
        "nominalization_density": "high",
        "agentless_passive_rate": "high",
        "generic_institutional_density": "high",
    },
    "translation_or_esl_cleanup": {
        "sentence_variance": "low",
        "lexical_diversity": "low",  # idiom loss
        "pos_bigram_kl": "any",
        "punctuation_regularity": "any",
        "idiolect_survival": "low",
        "discourse_marker_density": "low",
        # Agency family: ESL cleanup tends toward simpler, agent-
        # explicit constructions; nominalization may be lower than
        # native institutional prose.
        "nominalization_density": "low",
        "agentless_passive_rate": "low",
    },
    "dictation_or_transcription_cleanup": {
        "sentence_variance": "low",
        "punctuation_regularity": "high",
        "discourse_marker_density": "low",  # fillers removed
        "idiolect_survival": "any",
        "lexical_diversity": "any",
        "nominalization_density": "any",
        "agentless_passive_rate": "any",
    },
    "house_style_enforcement": {
        "sentence_variance": "any",
        "punctuation_regularity": "high",
        "connective_density": "any",  # template-driven
        "aic_pattern_density": "high",  # template patterns
        "paragraph_regularity": "high",
        "discourse_marker_density": "any",
        "register_match": "high",  # by definition, in-register
        # Agency family: institutional house style normalizes
        # toward generic-institutional vocabulary.
        "generic_institutional_density": "high",
        "nominalization_density": "any",
    },
    "developmental_revision": {
        "sentence_variance": "any",
        "length_localization": "localized",  # localized hot zones
        "idiolect_survival": "high",
        "paragraph_regularity": "any",
        "discourse_marker_density": "any",
        # Developmental revision is targeted, not blanket. Agency
        # family is "any" — depends on the revision intent.
        "nominalization_density": "any",
        "agentless_passive_rate": "any",
    },
    "ai_smoothing": {
        "sentence_variance": "low",
        "mdd_variance": "low",
        "lexical_diversity": "low",
        "pos_bigram_kl": "high",
        "char_ngram_delta": "high",
        "punctuation_regularity": "high",
        "idiolect_survival": "low",
        "connective_density": "high",
        "aic_pattern_density": "high",
        "paragraph_regularity": "high",
        "discourse_marker_density": "high",
        "marked_move_entropy": "low",
        "length_localization": "uniform",
        # Agency family (Release 4 strengthening complement):
        # AI smoothing characteristically replaces concrete actors
        # with nominalized processes and reaches for generic
        # institutional vocabulary. This is where the agency family
        # sharpens differential diagnosis vs. legal/policy memo
        # style — both show high agency-loss, but ai_smoothing
        # also shows low idiolect_survival and high char_ngram_delta
        # while legal/policy shows neither distinctively.
        "nominalization_density": "high",
        "agentless_passive_rate": "high",
        "generic_institutional_density": "high",
        "concrete_detail_density": "low",
    },
    "intentional_voice_imitation": {
        "sentence_variance": "any",
        "idiolect_survival": "high",  # over-preserved
        "char_ngram_delta": "low",
        "discourse_marker_density": "any",
        "marked_move_entropy": "any",
        "register_match": "high",
        "nominalization_density": "any",
        "agentless_passive_rate": "any",
    },
}

CONFOUNDERS = tuple(CONFOUNDER_MATRIX.keys())

# Explanations that a declared authorship state makes impossible. Only
# ``pre_ai_human`` rules anything out: the text predates the tools or its
# author attests that none were used, so AI smoothing cannot be its cause
# whatever the signals look like. Every other
# state leaves the full differential open.
RULED_OUT_BY_AI_STATUS: dict[str, dict[str, str]] = {
    "pre_ai_human": {
        "ai_smoothing": (
            "the target was declared `pre_ai_human` (human prose from before "
            "Nov 2022, or attested by its author as written without AI), so "
            "AI smoothing cannot explain its signals; the declaration is "
            "taken on trust"
        ),
    },
}

# Which input each high-leverage signal is read from, so the
# missing-evidence list can tell "not supplied" from "supplied but
# carries no usable reading".
SIGNAL_SOURCES: dict[str, str] = {
    "pos_bigram_kl": "variance",
    "length_localization": "variance",
    "char_ngram_delta": "voice_distance",
    "register_match": "voice_distance",
    "aic_pattern_density": "aic",
    "discourse_marker_density": "discourse",
    "paragraph_regularity": "paragraph",
    "nominalization_density": "agency",
    "agentless_passive_rate": "agency",
    "generic_institutional_density": "agency",
    "concrete_detail_density": "agency",
    "idiolect_survival": "idiolect",
}


# --- Observation extraction ------------------------------------


def _extract_band_signal(
    band: str | None, *, high_label: str = "Heavily smoothed",
    moderate_label: str = "Moderately smoothed",
) -> str:
    """Convert a band-string output ('Lightly smoothed' / 'Moderately
    smoothed' / 'Heavily smoothed') into a directional signal.
    """
    if band is None:
        return "unknown"
    if band == high_label:
        return "high"
    if band == moderate_label:
        return "high"  # moderate also counts as elevated
    if band.startswith("Lightly"):
        return "low"
    return "unknown"


def _idiolect_survival_rate(
    idiolect: dict[str, Any], target_text: str,
) -> float | None:
    """Compute the fraction of idiolect preservation-list phrases
    that appear in the target text, by the whole-phrase match
    `before_after_restoration.py` also uses.

    Returns ``None`` when the preservation list is empty (no
    signal) or the target text is empty. Returns a float in
    [0, 1] otherwise.
    """
    phrases = preservation_phrases(idiolect.get("preservation_list"))
    if not phrases or not target_text:
        return None
    survived, _ = split_by_survival(phrases, target_text)
    return len(survived) / len(phrases)


def _audit_is_usable(audit: dict[str, Any] | None) -> bool:
    """Reviewer P2 (2026-05-14 retroactive R3 audit): an audit
    dict is usable iff it's not None AND its ``available`` flag
    is not False. Audits that fail (missing dependency, input
    too short, scoring error) emit ``available: False`` with a
    ``reason`` string per the framework's convention.

    Pre-fix, ``extract_observations()`` treated ``if audit:`` as
    "input present" and walked into ``.get(key, 0.0)`` calls
    that silently produced "low" observations from missing
    data — silently promoting confounders without any actual
    evidence. Post-fix, audits with ``available=False`` are
    treated as absent evidence (same as ``None``).

    Missing ``available`` key is treated as True for backwards
    compat with older audit JSONs (R1-R6 era) that don't emit
    the field. Going forward, every audit should emit
    ``available`` explicitly.
    """
    if audit is None:
        return False
    return audit.get("available") is not False


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _aic_densities(aic: dict[str, Any]) -> list[float]:
    """Per-1,000-word density of each named pattern.

    ``aic_pattern_audit`` writes ``patterns.<key>.density_per_1k``. A flat
    ``pattern_densities`` dict is accepted for older hand-built inputs.
    """
    patterns = aic.get("patterns")
    if isinstance(patterns, dict) and patterns:
        values = [
            block.get("density_per_1k")
            for block in patterns.values() if isinstance(block, dict)
        ]
    else:
        values = list((aic.get("pattern_densities") or {}).values())
    return [float(v) for v in values if _is_number(v)]


def _between(what: str, value: float, low: str, high: str) -> str:
    return (
        f"{what} is {value:.4g}, between the cutoffs for a low reading "
        f"({low}) and a high one ({high})"
    )


def extract_observations(
    *,
    variance: dict[str, Any] | None = None,
    voice_distance: dict[str, Any] | None = None,
    paragraph: dict[str, Any] | None = None,
    discourse: dict[str, Any] | None = None,
    aic: dict[str, Any] | None = None,
    agency: dict[str, Any] | None = None,
    idiolect: dict[str, Any] | None = None,
    target_text: str | None = None,
    neutral: dict[str, str] | None = None,
    unreadable: dict[str, str] | None = None,
) -> dict[str, str]:
    """Reduce the input audit JSONs to a flat {signal: direction}
    dict. Direction values: "high" / "low" / "uniform" / "localized" /
    "unknown". Signals not in any input are absent from the output.

    Reviewer P2 (2026-05-14 retroactive R3 audit): every
    audit-input gate now checks ``_audit_is_usable`` (was
    ``if audit:``) so failed audits (``available: False``) are
    skipped instead of contributing defaulted "low" observations
    that silently shifted the confounder ranking. The
    density-keyed observation blocks (discourse marker density,
    agency densities) also now require the specific key to be
    present and numeric — previously a missing key defaulted to
    0.0 and emitted "low" without any evidence.

    ``neutral`` and ``unreadable``, when supplied, are filled in with a
    plain-language note per signal: ``neutral`` for a signal that was read
    but is neither high nor low enough to count, ``unreadable`` for one
    whose input was supplied but gives no usable reading.
    """
    neutral = {} if neutral is None else neutral
    unreadable = {} if unreadable is None else unreadable
    # Accept each producer's schema 1.0 ``--json`` envelope as well as
    # the legacy bare payload; the readers below look at top-level keys
    # (``densities_per_1k``, ``compression``, ...) that the envelope
    # nests under ``results``.
    variance = unwrap_envelope(variance)
    voice_distance = unwrap_envelope(voice_distance)
    paragraph = unwrap_envelope(paragraph)
    discourse = unwrap_envelope(discourse)
    aic = unwrap_envelope(aic)
    agency = unwrap_envelope(agency)
    idiolect = unwrap_envelope(idiolect)
    obs: dict[str, str] = {}

    # Variance audit ----------------------------------------------
    if _audit_is_usable(variance):
        compression = variance.get("compression") or {}
        flagged = set(compression.get("flagged_signals") or [])
        # Sentence-rhythm signals (1.34.2 fix): pre-1.34.2 ANY rhythm
        # flag — including plain `burstiness_B` or `sentence_length_sd`
        # — set BOTH `sentence_variance=low` and `mdd_variance=low`,
        # giving ai_smoothing extra evidence it didn't earn from a
        # signal that didn't fire. Now: sentence-rhythm flags fire
        # `sentence_variance`; only `mdd_sd` itself fires
        # `mdd_variance`. The two are separate observations in the
        # confounder matrix and shouldn't co-trigger off the same
        # surface flag.
        sentence_rhythm = {
            "burstiness_B", "sentence_length_sd", "fkgl_sd",
        }
        if flagged & sentence_rhythm:
            obs["sentence_variance"] = "low"
        if "mdd_sd" in flagged:
            obs["mdd_variance"] = "low"
        lexical = {"mtld", "mattr", "shannon_entropy", "yules_k"}
        if flagged & lexical:
            obs["lexical_diversity"] = "low"
        if "connective_density" in flagged:
            obs["connective_density"] = "high"
        # Signals variance_audit measured and did not flag: read, but only
        # the flagged direction is scored.
        measured = set(compression.get("available_signals") or [])
        for signal, sources in (
            ("sentence_variance", sentence_rhythm),
            ("mdd_variance", {"mdd_sd"}),
            ("lexical_diversity", lexical),
            ("connective_density", {"connective_density"}),
        ):
            if signal not in obs and measured & sources:
                neutral[signal] = (
                    "variance_audit measured this and did not flag it; "
                    "only a flagged reading is scored"
                )
        if {"adjacent_cosine_mean", "adjacent_cosine_sd"} & flagged:
            # over-cohesion is a "high" reading on baseline relative
            # cohesion; map to high.
            pass  # not directly named in matrix yet
        # POS-bigram KL. variance_audit reports its own reading under
        # `compression.pos_bigram_kl`, including whether the text cleared
        # the signal's length floor (`in_band`); follow that. Reports
        # without the block fall back to the raw divergence, which
        # variance_audit writes as `kl_to_baseline` (`kl_divergence` is
        # accepted for older hand-built inputs).
        kl_info = compression.get("pos_bigram_kl") or {}
        pos_div = (
            (variance.get("baseline_divergences") or {}).get("pos_bigrams")
            or {}
        )
        kl = kl_info.get("value")
        if kl is None:
            kl = pos_div.get("kl_to_baseline", pos_div.get("kl_divergence"))
        kl_threshold = kl_info.get("threshold") or 0.15
        if _is_number(kl):
            if kl_info.get("in_band") is False:
                unreadable["pos_bigram_kl"] = (
                    "the target is below the "
                    f"{kl_info.get('length_floor', 500)}-word floor for "
                    "this signal"
                )
            elif kl > kl_threshold:
                obs["pos_bigram_kl"] = "high"
            else:
                neutral["pos_bigram_kl"] = (
                    f"divergence from the baseline is {kl:.3f}, not above "
                    f"the {kl_threshold} cutoff for a high reading; a low "
                    "one is not scored"
                )

        # Window heatmap (when present) tells us about localization
        # — uniform vs. hot-zone-clustered.
        windows = variance.get("windows") or {}
        if windows:
            results = windows.get("results") or []
            n_windows = len(results)
            n_hot = sum(
                1 for r in results
                if (r.get("compression") or {}).get("band")
                in {"Heavily smoothed", "Moderately smoothed"}
            )
            if n_windows >= 4:
                hot_fraction = n_hot / n_windows
                if 0.20 <= hot_fraction <= 0.60:
                    obs["length_localization"] = "localized"
                elif hot_fraction > 0.80:
                    obs["length_localization"] = "uniform"
                else:
                    # Below 0.2 or in 0.6-0.8: neither pattern.
                    neutral["length_localization"] = (
                        f"{hot_fraction:.0%} of windows read as smoothed, "
                        "which is neither localized (20% to 60%) nor "
                        "uniform (above 80%)"
                    )
            else:
                unreadable["length_localization"] = (
                    f"the heatmap has {n_windows} windows and needs 4"
                )

    # Voice distance ---------------------------------------------
    if _audit_is_usable(voice_distance):
        # Char n-gram family Δ: read off families[char_ngrams_*].
        families = voice_distance.get("families") or {}
        char_deltas = [
            float(info.get("burrows_delta") or 0.0)
            for fam, info in families.items()
            if "char_ngram" in fam
        ]
        if char_deltas:
            mean_delta = sum(char_deltas) / len(char_deltas)
            if mean_delta > 1.5:
                obs["char_ngram_delta"] = "high"
            elif mean_delta < 0.8:
                obs["char_ngram_delta"] = "low"
            else:
                neutral["char_ngram_delta"] = _between(
                    "mean character n-gram delta", mean_delta,
                    "below 0.8", "above 1.5",
                )

        # Idiolect survival — voice_distance doesn't compute this
        # directly; surface from a register-match block when present.
        rmatch = voice_distance.get("register_match") or {}
        match_block = rmatch.get("match") or {}
        strength = match_block.get("strength")
        if strength == "strong":
            obs["register_match"] = "high"
        elif strength in {"weak", "mismatch"}:
            obs["register_match"] = "low"
        elif strength == "moderate":
            neutral["register_match"] = (
                "the match is moderate, which counts neither way"
            )
        elif match_block.get("rationale"):
            unreadable["register_match"] = str(match_block["rationale"])

    # Paragraph audit --------------------------------------------
    if _audit_is_usable(paragraph):
        compression = paragraph.get("compression") or {}
        band = compression.get("band")
        para_signal = _extract_band_signal(band)
        if para_signal in {"high", "low"}:
            obs["paragraph_regularity"] = para_signal
        # Punctuation regularity isn't a paragraph_audit signal yet
        # (it lives in voice_profile feature columns); we leave
        # punctuation_regularity unobserved unless the user fills
        # it in elsewhere.

    # Discourse move signature -----------------------------------
    if _audit_is_usable(discourse):
        # Reviewer P2 (2026-05-14): only emit an observation when
        # the density key is present and numeric. Pre-fix, a
        # missing key defaulted to 0.0 (via .get(..., 0.0)) and
        # silently triggered the < 8.0 branch → "low".
        density = discourse.get("total_marker_density_per_1k")
        if isinstance(density, (int, float)):
            if density >= 30.0:
                obs["discourse_marker_density"] = "high"
            elif density < 8.0:
                obs["discourse_marker_density"] = "low"
            else:
                neutral["discourse_marker_density"] = _between(
                    "marker density per 1,000 words", density,
                    "below 8", "30 or more",
                )
        marked_h = discourse.get("marked_only_entropy_bits")
        if isinstance(marked_h, (int, float)):
            if marked_h <= 1.5:
                obs["marked_move_entropy"] = "low"
            elif marked_h >= 2.5:
                obs["marked_move_entropy"] = "high"
            else:
                neutral["marked_move_entropy"] = _between(
                    "marked-move entropy in bits", marked_h,
                    "1.5 or less", "2.5 or more",
                )

    # AIC pattern audit ------------------------------------------
    if _audit_is_usable(aic):
        # Reads the densest named pattern, as surface_disagreement_resolver
        # does.
        densities = _aic_densities(aic)
        if densities:
            max_d = max(densities)
            if max_d >= 1.5:
                obs["aic_pattern_density"] = "high"
            else:
                neutral["aic_pattern_density"] = (
                    f"the densest named pattern is {max_d:.4g} per 1,000 "
                    "words, below the 1.5 cutoff for a high reading; a low "
                    "one is not scored"
                )

    # Idiolect detector (1.34.2): when the user supplies an idiolect
    # JSON output AND the target text, compute idiolect-survival
    # rate as the fraction of preservation-list phrases that appear
    # in the target. High = voice survived; low = voice eroded.
    # Without target_text we have no survival metric and leave the
    # signal unobserved (consistent with the missing-evidence
    # discipline).
    if _audit_is_usable(idiolect) and target_text:
        survival_rate = _idiolect_survival_rate(idiolect, target_text)
        if survival_rate is None:
            unreadable["idiolect_survival"] = "its preservation list is empty"
        else:
            if survival_rate >= 0.6:
                obs["idiolect_survival"] = "high"
            elif survival_rate < 0.3:
                obs["idiolect_survival"] = "low"
            else:
                neutral["idiolect_survival"] = _between(
                    "phrase survival rate", survival_rate,
                    "below 0.3", "0.6 or more",
                )

    # Agency / abstraction audit (Release 4 strengthening complement)
    #
    # Reviewer P2 (2026-05-14): each density observation now
    # requires the specific per-1k key be present AND numeric.
    # Pre-fix, missing keys defaulted to 0.0 and triggered the
    # low-band branch on all four signals — silently emitting
    # four "low" observations from an agency audit that produced
    # no actual evidence. Post-fix, an agency audit with
    # ``available=False`` or with missing density keys emits no
    # observations.
    if _audit_is_usable(agency):
        agency_dens = agency.get("densities_per_1k") or {}
        nominalization = agency_dens.get("nominalization_per_1k")
        if isinstance(nominalization, (int, float)):
            if nominalization >= 30.0:
                obs["nominalization_density"] = "high"
            elif nominalization < 8.0:
                obs["nominalization_density"] = "low"
            else:
                neutral["nominalization_density"] = _between(
                    "nominalizations per 1,000 words", nominalization,
                    "below 8", "30 or more",
                )
        passive = agency_dens.get("agentless_passive_per_1k")
        if isinstance(passive, (int, float)):
            if passive >= 5.0:
                obs["agentless_passive_rate"] = "high"
            elif passive < 1.0:
                obs["agentless_passive_rate"] = "low"
            else:
                neutral["agentless_passive_rate"] = _between(
                    "agentless passives per 1,000 words", passive,
                    "below 1", "5 or more",
                )
        generic = agency_dens.get("generic_institutional_per_1k")
        if isinstance(generic, (int, float)):
            if generic >= 4.0:
                obs["generic_institutional_density"] = "high"
            elif generic < 0.5:
                obs["generic_institutional_density"] = "low"
            else:
                neutral["generic_institutional_density"] = _between(
                    "generic institutional terms per 1,000 words", generic,
                    "below 0.5", "4 or more",
                )
        concrete = agency_dens.get("concrete_detail_per_1k")
        if isinstance(concrete, (int, float)):
            if concrete >= 3.0:
                obs["concrete_detail_density"] = "high"
            elif concrete < 1.5:
                obs["concrete_detail_density"] = "low"
            else:
                neutral["concrete_detail_density"] = _between(
                    "concrete details per 1,000 words", concrete,
                    "below 1.5", "3 or more",
                )

    return obs


# --- Confounder scoring ----------------------------------------


def score_confounders(
    observations: dict[str, str],
) -> list[dict[str, Any]]:
    """For each confounder in the matrix, compute a compatibility
    score and per-signal evidence list. Returns a list of dicts
    sorted by descending compatibility.

    Compatibility = (matches + 0.5 * any_signal_matches) / total
    where:
      - "matches" is the count of observed signals whose direction
        matches the confounder's expectation.
      - "any_signal_matches" counts signals where the confounder
        expects "any" — those add half-credit (the confounder
        doesn't predict the signal but doesn't contradict it
        either).
      - "total" is the count of signals where BOTH the confounder
        has an expectation AND the observation is non-empty.
    """
    results: list[dict[str, Any]] = []
    for name, expectations in CONFOUNDER_MATRIX.items():
        matches = 0
        contradictions = 0
        any_signal = 0
        unobserved = []
        evidence: list[str] = []
        contradiction_evidence: list[str] = []
        for signal, expected in expectations.items():
            obs = observations.get(signal)
            if obs is None:
                unobserved.append(signal)
                continue
            if expected == "any":
                any_signal += 1
                continue
            if obs == expected:
                matches += 1
                evidence.append(f"{signal}={obs} matches expected")
            else:
                contradictions += 1
                contradiction_evidence.append(
                    f"{signal}={obs} contradicts expected {expected}"
                )
        total = matches + contradictions + any_signal
        if total == 0:
            score = 0.0
        else:
            score = (matches + 0.5 * any_signal) / total
        results.append({
            "confounder": name,
            "compatibility_score": round(score, 3),
            "n_matches": matches,
            "n_contradictions": contradictions,
            "n_any": any_signal,
            "n_signals_with_expectation": len(expectations),
            "n_observations_used": total,
            "evidence_for": evidence,
            "evidence_against": contradiction_evidence,
            "unobserved_signals": unobserved,
        })
    results.sort(key=lambda r: -r["compatibility_score"])
    return results


def find_distinguishing_evidence(
    observations: dict[str, str],
    ranked_confounders: list[dict[str, Any]],
) -> list[str]:
    """Find observations that *most distinguish* among the top
    candidates — signals where the top-ranked confounders disagree
    on the expected direction.

    Returns a list of human-readable evidence strings that the
    reader can use to triangulate which top candidate is most
    plausible.
    """
    if len(ranked_confounders) < 2:
        return []
    top_confounders = [
        r["confounder"] for r in ranked_confounders[:4]
    ]
    out: list[str] = []
    for signal, observed_direction in observations.items():
        if observed_direction in {"unknown", "any"}:
            continue
        expectations_per_confounder = {}
        for c in top_confounders:
            exp = CONFOUNDER_MATRIX.get(c, {}).get(signal)
            if exp and exp != "any":
                expectations_per_confounder[c] = exp
        directions = set(expectations_per_confounder.values())
        if len(directions) >= 2:
            # Multiple top candidates make differing predictions for
            # this signal; the observation distinguishes them.
            matches = [
                c for c, e in expectations_per_confounder.items()
                if e == observed_direction
            ]
            against = [
                c for c, e in expectations_per_confounder.items()
                if e != observed_direction
            ]
            if matches and against:
                out.append(
                    f"`{signal}={observed_direction}` favors "
                    f"{', '.join(matches)} over {', '.join(against)}"
                )
    return out


def find_missing_evidence(
    observations: dict[str, str],
    *,
    neutral: dict[str, str] | None = None,
    unreadable: dict[str, str] | None = None,
    supplied: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """Identify high-leverage signals that are *not* observed.
    Surfaces the missing-evidence problem so readers know what
    they could add to sharpen the differential.

    A signal in ``neutral`` was read, so it is not missing. For a signal
    whose input is in ``supplied``, the entry says the report was supplied
    and why it gave no reading, never that it was absent.
    """
    neutral = neutral or {}
    unreadable = unreadable or {}
    important_signals = {
        "pos_bigram_kl": "no baseline supplied or POS-bigram KL not computed",
        "char_ngram_delta": "no voice-distance comparison provided",
        "idiolect_survival": (
            "supply both --idiolect-json (idiolect_detector output) "
            "and --target-text (target file path) so the audit can "
            "compute the preservation-list survival rate"
        ),
        "punctuation_regularity": "no punctuation-cadence audit available (ROADMAP Tier-2 promotion)",
        "register_match": "no register classification or baseline match supplied",
        "aic_pattern_density": "no AIC pattern audit provided",
        "length_localization": "no sliding-window heatmap data supplied",
        "discourse_marker_density": "no discourse_move_signature output provided",
        "paragraph_regularity": "no paragraph_audit output provided",
        # Agency family (Release 4 strengthening complement).
        "nominalization_density": "no agency_abstraction_audit output provided",
        "agentless_passive_rate": "no agency_abstraction_audit output provided",
        "generic_institutional_density": "no agency_abstraction_audit output provided",
        "concrete_detail_density": "no agency_abstraction_audit output provided",
    }
    missing: list[str] = []
    for sig, hint in important_signals.items():
        if sig in observations or sig in neutral:
            continue
        source = SIGNAL_SOURCES.get(sig)
        if sig in unreadable:
            hint = f"{source} report supplied, but {unreadable[sig]}"
        elif source == "variance" and source in supplied:
            # These hints already say what the report was run without.
            hint = f"variance report supplied, but {hint}"
        elif source in supplied and (
            source != "idiolect" or "target_text" in supplied
        ):
            hint = (
                f"{source} report supplied, but it carries no usable "
                "reading for this signal"
            )
        missing.append(f"`{sig}` — {hint}")
    return missing


def analyze_confounders(
    *,
    variance: dict[str, Any] | None = None,
    voice_distance: dict[str, Any] | None = None,
    paragraph: dict[str, Any] | None = None,
    discourse: dict[str, Any] | None = None,
    aic: dict[str, Any] | None = None,
    agency: dict[str, Any] | None = None,
    idiolect: dict[str, Any] | None = None,
    target_text: str | None = None,
    ai_status: str | None = None,
) -> dict[str, Any]:
    """Top-level entry point. Reads input audit JSONs, extracts
    observations, scores confounders, finds distinguishing
    evidence, surfaces missing-evidence list.

    The ``agency`` input (Release 4) is the strengthening complement
    that sharpens the differential diagnosis between AI smoothing
    and legal/policy memo style — both predict the same surface
    pattern on the original 14 signals, but they diverge on the
    agency family when paired with idiolect_survival /
    char_ngram_delta evidence.

    ``ai_status`` is the target's declared authorship state. An
    explanation that state makes impossible is moved out of the ranking
    into ``ruled_out_explanations`` with the reason.
    """
    neutral: dict[str, str] = {}
    unreadable: dict[str, str] = {}
    observations = extract_observations(
        variance=variance,
        voice_distance=voice_distance,
        paragraph=paragraph,
        discourse=discourse,
        aic=aic,
        agency=agency,
        idiolect=idiolect,
        target_text=target_text,
        neutral=neutral,
        unreadable=unreadable,
    )
    scored = score_confounders(observations)
    for row in scored:
        # A signal that was read but not counted is not unobserved.
        row["unobserved_signals"] = [
            s for s in row["unobserved_signals"] if s not in neutral
        ]
    exclusions = RULED_OUT_BY_AI_STATUS.get(ai_status or "", {})
    ranked = [r for r in scored if r["confounder"] not in exclusions]
    ruled_out = [
        {
            "confounder": r["confounder"],
            "reason": exclusions[r["confounder"]],
            "compatibility_score_if_ranked": r["compatibility_score"],
        }
        for r in scored if r["confounder"] in exclusions
    ]
    distinguishing = find_distinguishing_evidence(observations, ranked)
    inputs_used = {
        "variance": variance is not None,
        "voice_distance": voice_distance is not None,
        "paragraph": paragraph is not None,
        "discourse": discourse is not None,
        "aic": aic is not None,
        "agency": agency is not None,
        "idiolect": idiolect is not None,
        "target_text": target_text is not None,
    }
    missing = find_missing_evidence(
        observations, neutral=neutral, unreadable=unreadable,
        supplied={k for k, used in inputs_used.items() if used},
    )
    report: dict[str, Any] = {
        "task_surface": TASK_SURFACE,
        "tool": TOOL_NAME,
        "version": SCRIPT_VERSION,
        "observations": observations,
        "ranked_confounders": ranked,
        "distinguishing_evidence": distinguishing,
        "neutral_readings": neutral,
        "ruled_out_explanations": ruled_out,
        "missing_evidence": missing,
        "n_observations": len(observations),
        "inputs_used": inputs_used,
    }
    if ai_status:
        report["ai_status"] = ai_status
    return report


# --- Markdown rendering ----------------------------------------


def _claim_license(report: dict[str, Any]) -> ClaimLicense:
    ruled_out_caveats = [
        f"`{r['confounder']}` was left out of the ranking: {r['reason']}."
        for r in report.get("ruled_out_explanations", [])
    ]
    lic = ClaimLicense(
        task_surface=TASK_SURFACE,
        licenses=(
            "A *differential diagnosis* of the observed signal "
            "pattern: which alternative explanations (professional "
            "copyediting, register/genre shift, legal/policy memo "
            "style, translation/ESL cleanup, dictation cleanup, "
            "house-style enforcement, developmental revision, AI "
            "smoothing, intentional voice imitation) are compatible "
            "with the evidence, ranked by per-confounder "
            "compatibility score, with per-signal evidence."
        ),
        does_not_license=(
            "A verdict on which explanation is correct. The audit "
            "is not a classifier and does not produce probability "
            "estimates. The compatibility scores are descriptive "
            "(\"how many observed signals point in the direction "
            "this explanation predicts\"), not probabilistic. The "
            "framework's load-bearing claim is that the math "
            "doesn't entitle the verdict; this audit is the formal "
            "expression of that stance — it surfaces the "
            "differential, it does not commit to a cause."
        ),
        comparison_set={
            "n_observations": report.get("n_observations", 0),
            "inputs_used": ", ".join(
                k for k, v in report.get("inputs_used", {}).items()
                if v
            ) or "(none)",
            "n_confounders_ranked": len(
                report.get("ranked_confounders", [])
            ),
        },
        additional_caveats=[
            "The confounder signature matrix is empirical-shape, "
            "not labeled-corpus-validated. Treat per-confounder "
            "expectations as design hypotheses, not as a calibrated "
            "model.",
            "Compatibility scores are insensitive to the *strength* "
            "of evidence — a weak signal pointing in the expected "
            "direction counts the same as a strong one. Reading "
            "compatibility alongside the per-signal evidence list "
            "is essential.",
            "Distinguishing-evidence rules out *among the top "
            "candidates*; explanations the writer hasn't enumerated "
            "(e.g. translation cleanup combined with a register "
            "shift) aren't scored.",
            "Missing-evidence list names what the user could "
            "supply to sharpen the differential. The audit "
            "downgrades gracefully — fewer inputs means fewer "
            "distinguishing observations, but the output still "
            "surfaces the underspecification.",
            *ruled_out_caveats,
        ],
        references=[
            "ROADMAP.md Trustworthiness Tier 1 — Confounder audit / Layer D",
            "1.30.3 CHANGELOG — original framing of the confounder-audit goal",
        ],
    )
    # B.3: append state-routed caveats when the operator supplied
    # --ai-status. No-op when ai_status is absent.
    return with_state_caveats(
        lic, target_ai_status=report.get("ai_status"),
    )


def _claim_license_block(report: dict[str, Any]) -> str:
    return _claim_license(report).render_block().rstrip()


def build_audit_payload(
    report: dict[str, Any],
    *,
    target_path: Any,
) -> dict[str, Any]:
    """Wrap confounder_audit's report in the schema_version 1.0
    envelope per ``internal/SPEC_output_schema_unification.md``.
    """
    results: dict[str, Any] = {}
    for k in (
        "observations", "ranked_confounders",
        "distinguishing_evidence", "neutral_readings",
        "ruled_out_explanations", "missing_evidence",
        "n_observations", "inputs_used",
    ):
        if k in report:
            results[k] = report[k]
    return build_output(
        task_surface=TASK_SURFACE,
        tool=TOOL_NAME,
        version=SCRIPT_VERSION,
        target_path=target_path,
        target_words=0,
        baseline=None,
        results=results,
        claim_license=_claim_license(report),
        ai_status=report.get("ai_status"),
    )


def render_report(report: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Confounder audit (Layer D)",
        "",
        f"**Task surface:** `{TASK_SURFACE}`",
        f"**Tool:** `{TOOL_NAME}` v{SCRIPT_VERSION}",
        f"**Observations used:** {report['n_observations']}",
        "",
    ]
    inputs = [
        k for k, v in report.get("inputs_used", {}).items() if v
    ]
    if inputs:
        lines.append(f"**Inputs:** {', '.join(inputs)}")
    else:
        lines.append("**Inputs:** _(none — audit will be uninformative)_")
    lines.append("")

    lines.append("## Ranked compatible explanations")
    lines.append("")
    lines.append(
        "Each row is an alternative explanation; the score is the "
        "fraction of observed signals consistent with that "
        "explanation. **Multiple high-scoring candidates is the "
        "expected output — the framework refuses to commit to a "
        "single cause.**"
    )
    lines.append("")
    lines.append("| confounder | score | matches | contradictions | any-signals | observations used |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for r in report["ranked_confounders"]:
        lines.append(
            f"| {r['confounder']} | "
            f"{r['compatibility_score']:.2f} | "
            f"{r['n_matches']} | {r['n_contradictions']} | "
            f"{r['n_any']} | {r['n_observations_used']} |"
        )
    lines.append("")

    if report.get("ruled_out_explanations"):
        lines.append("## Ruled out by the declared authorship state")
        lines.append("")
        for r in report["ruled_out_explanations"]:
            lines.append(
                f"- `{r['confounder']}`: {r['reason']}. On the signals "
                f"alone it would have scored "
                f"{r['compatibility_score_if_ranked']:.2f}."
            )
        lines.append("")

    if report.get("distinguishing_evidence"):
        lines.append("## Distinguishing evidence")
        lines.append("")
        lines.append(
            "Observations where the top candidates disagree on "
            "expected direction; reading these tells you which "
            "candidate the data favors."
        )
        lines.append("")
        for e in report["distinguishing_evidence"]:
            lines.append(f"- {e}")
        lines.append("")

    lines.append("## Per-confounder evidence")
    lines.append("")
    for r in report["ranked_confounders"]:
        lines.append(
            f"### {r['confounder']} (score {r['compatibility_score']:.2f})"
        )
        lines.append("")
        if r["evidence_for"]:
            lines.append("**For:**")
            for e in r["evidence_for"]:
                lines.append(f"- {e}")
            lines.append("")
        if r["evidence_against"]:
            lines.append("**Against:**")
            for e in r["evidence_against"]:
                lines.append(f"- {e}")
            lines.append("")
        if r["unobserved_signals"]:
            lines.append(
                "**Unobserved (would sharpen the diagnosis):** "
                + ", ".join(f"`{s}`" for s in r["unobserved_signals"])
            )
            lines.append("")

    if report.get("neutral_readings"):
        lines.append("## Read, but not counted")
        lines.append("")
        lines.append(
            "Signals that were measured and fell in a range that "
            "supports no explanation over another."
        )
        lines.append("")
        for sig, note in report["neutral_readings"].items():
            lines.append(f"- `{sig}`: {note}")
        lines.append("")

    if report.get("missing_evidence"):
        lines.append("## Missing evidence")
        lines.append("")
        lines.append(
            "High-leverage signals that were *not* observed in this "
            "run. Supplying these inputs would sharpen the "
            "differential diagnosis."
        )
        lines.append("")
        for m in report["missing_evidence"]:
            lines.append(f"- {m}")
        lines.append("")

    lines.append(_claim_license_block(report))
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# --- CLI -------------------------------------------------------


def _read_json_or_none(path: str | None) -> dict[str, Any] | None:
    """Load a user-supplied input JSON.

    Distinguishes "user didn't pass this flag" (returns None — OK to
    proceed without this evidence) from "user passed a path that's
    missing or invalid" (raises — a typo shouldn't quietly become
    deliberately-absent evidence). Pre-1.34.2 the function returned
    None on any failure, which made `--agency-json /typo/path.json`
    look like the user intentionally omitted agency evidence.
    """
    if path is None:
        return None
    if not path:
        # Empty string is also user-supplied; treat as a typo.
        raise ValueError(
            "Empty path supplied to a JSON input flag; pass a real "
            "path or omit the flag entirely."
        )
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(
            f"User-supplied JSON input not found: {path}"
        )
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"User-supplied JSON input {path} is not valid JSON: {exc}"
        ) from exc
    except OSError as exc:
        raise OSError(
            f"User-supplied JSON input {path} could not be read: {exc}"
        ) from exc


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="confounder_audit.py",
        description=(
            "Layer D differential diagnosis. Reads existing audit "
            "JSON outputs and ranks compatible alternative "
            "explanations for the observed signal pattern. Output "
            "is the differential, not a verdict."
        ),
    )
    p.add_argument(
        "--variance-json",
        help="Path to variance_audit.py --json output.",
    )
    p.add_argument(
        "--voice-distance-json",
        help="Path to voice_distance.py --json output.",
    )
    p.add_argument(
        "--paragraph-json",
        help="Path to paragraph_audit.py --json output.",
    )
    p.add_argument(
        "--discourse-json",
        help="Path to discourse_move_signature.py --json output.",
    )
    p.add_argument(
        "--aic-json",
        help="Path to aic_pattern_audit.py --json output.",
    )
    p.add_argument(
        "--agency-json",
        help="Path to agency_abstraction_audit.py --json output.",
    )
    p.add_argument(
        "--idiolect-json",
        help=(
            "Path to idiolect_detector.py --json output. Combined "
            "with --target-text, the audit computes the "
            "preservation-list survival rate (fraction of idiolect "
            "phrases that appear in the target). Required to "
            "populate the `idiolect_survival` observation."
        ),
    )
    p.add_argument(
        "--target-text",
        help=(
            "Path to the target text file. Required alongside "
            "--idiolect-json for the preservation-list survival "
            "computation. Without it the idiolect input is read "
            "but no survival metric is computed."
        ),
    )
    p.add_argument("--json", action="store_true", help="Emit JSON.")
    p.add_argument("--out", help="Write output to this path.")
    # B.3 (v1.53.0+): authorship-state routing for the ClaimLicense
    # block. The operator's manifest entry for the target carries
    # an `ai_status` value (pre_ai_human, ai_generated_from_outline,
    # etc.). Surface it to the audit so the rendered license block
    # carries the matching state-specific caveats. Per SPEC §9.2,
    # this is the operational consequence of the B.2 vocabulary —
    # not threshold-shipping, just per-state licensure language.
    p.add_argument(
        "--ai-status",
        default=None,
        help=(
            "Manifest ai_status value for the target text (e.g., "
            "pre_ai_human, ai_generated, ai_generated_from_outline, "
            "ai_assisted, ai_edited, mixed, unknown). When supplied, "
            "the ClaimLicense block gains state-specific caveats per "
            "SPEC_authorship_states.md §9.2, and pre_ai_human takes "
            "ai_smoothing out of the ranking."
        ),
    )
    return p


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    args = build_arg_parser().parse_args(argv)
    try:
        inputs = {
            "variance": _read_json_or_none(args.variance_json),
            "voice_distance": _read_json_or_none(args.voice_distance_json),
            "paragraph": _read_json_or_none(args.paragraph_json),
            "discourse": _read_json_or_none(args.discourse_json),
            "aic": _read_json_or_none(args.aic_json),
            "agency": _read_json_or_none(args.agency_json),
            "idiolect": _read_json_or_none(args.idiolect_json),
        }
    except (FileNotFoundError, ValueError, OSError) as exc:
        sys.stderr.write(f"Input error: {exc}\n")
        return 2
    target_text: str | None = None
    if args.target_text:
        target_path = Path(args.target_text).expanduser()
        if not target_path.is_file():
            sys.stderr.write(
                f"--target-text not found: {args.target_text}\n"
            )
            return 2
        target_text = target_path.read_text(
            encoding="utf-8", errors="ignore",
        )
    if all(v is None for v in inputs.values()):
        sys.stderr.write(
            "No input JSONs supplied. Pass at least one of "
            "--variance-json / --voice-distance-json / "
            "--paragraph-json / --discourse-json / --aic-json / "
            "--agency-json / --idiolect-json.\n"
        )
        return 2
    report = analyze_confounders(
        target_text=target_text, ai_status=args.ai_status, **inputs,
    )
    if args.json:
        # confounder_audit doesn't have a single "target" file
        # (it consumes other audits' JSON outputs); use any of the
        # supplied input paths as a target_path indicator.
        target_path = (
            args.variance_json or args.voice_distance_json
            or args.paragraph_json or args.discourse_json
        )
        payload = build_audit_payload(report, target_path=target_path)
        out = json.dumps(payload, indent=2, default=str)
    else:
        out = render_report(report)
    if args.out:
        Path(args.out).write_text(out, encoding="utf-8")
        sys.stderr.write(f"Wrote report to {args.out}\n")
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
