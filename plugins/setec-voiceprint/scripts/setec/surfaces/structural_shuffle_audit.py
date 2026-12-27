#!/usr/bin/env python3
"""structural_shuffle_audit.py — perplexity shift under sentence/word shuffling.

A Surface-5 discrimination-evidence capability that probes how much a text's
predictability depends on the *ordering* of its parts. Following the
Luminol-AIDetect method (La Cava & Tagarelli, arXiv:2604.25860, 2026 —
**paper confirmed 2026-06-21**: title, authors, and the
shuffle->perplexity->feature method verified against arXiv), it scores three
variants of a window under a single causal LM:

  * ``ppl_orig`` — the text at its natural ordering,
  * ``ppl_sent`` — the same text with its sentences randomly permuted,
  * ``ppl_word`` — the same text with all its words randomly permuted,

and reports 5 scalar features describing the perplexity *jump* under shuffling.
(The paper names the same five operations: sum, difference, ratio, log-ratio
and percent change. Averaging one sentence shuffle with one word shuffle is
ours. The paper makes one shuffled copy, keeps paragraphs in order, shuffles
sentences inside each paragraph, and shuffles words only where a paragraph is a
single sentence. This audit shuffles sentences across the whole passage, then
separately shuffles all its words. The paper's results do not validate that
combined statistic, and SETEC has not tested it.)

The paper's finding: machine text starts from a low perplexity at its natural
ordering, so shuffling raises its perplexity by a larger multiple than it does
for human text. SETEC has not confirmed this on its own corpora. The signal is
a **structural, order-dependence axis**, orthogonal in mechanism to the
natural-ordering probability family (Binoculars cross-perplexity ratio,
Fast-DetectGPT curvature, DivEye surprisal moments), and generator-agnostic by
construction.

Implements ``specs/32-structural-shuffle-perplexity.md`` (M1: model-free
orchestration). The model load is the M2 seam; M1 is CPU-only and CI-testable
against an injected (stub) backend.

Posture (no-verdict / anti-Goodhart)
------------------------------------
Ships ``status: heuristic`` with NO threshold and NO verdict band — it reports
a measurement, never an is_ai/is_human label. The 5 features are descriptive
evidence under one scorer model; any AI-likely / human-likely call needs
operator-supplied thresholds applied downstream. This audit is a COMPARISON /
HEURISTIC signal and must NEVER be the held-out SETEC fitness / validation
target (the anti-Goodhart separation is load-bearing). ``test_separation_guard``
and ``test_orthogonal_to_binoculars`` pin the import boundary.

Sign / direction
----------------
Higher ``ppl_diff`` / ``ppl_ratio`` / ``ppl_log_ratio`` / ``ppl_pct_change`` =
a larger perplexity jump under shuffling. In the paper the larger jump goes
with **machine text** (Section 5.1, Tables 9-12). The three relative features
(``ppl_ratio``, ``ppl_log_ratio``, ``ppl_pct_change``) point that way in most of
its eight domains; ``ppl_diff`` reverses in some of them, and ``ppl_sum`` has no
consistent direction. Releases before this correction described the direction
the wrong way round; the numbers themselves were unaffected. The arithmetic
sign is pinned by ``test_feature_direction_sign`` and the printed reading by
``test_printed_direction_is_machine_text``. The direction is the paper's
result, NOT a verdict, and the score ships uncalibrated.

Prior-art fallback
------------------
The shuffle-perplexity idea is not unique to Luminol. The perturbation-based
detection paradigm is established: DetectGPT (Mitchell et al. 2023,
arXiv:2301.11305) perturbs the *lexical* surface and measures the log-prob
curvature drop; this audit extends the same perturb-and-rescore paradigm to
*order* perturbation. arXiv 2604.25860 is confirmed (La Cava & Tagarelli,
2026); the method also stands on its own as an order-perturbation probe in the
DetectGPT family, and no paper-specific number is asserted in this code (the
paper's headline "up to 17x lower FPR" is its own-benchmark result, not a
SETEC lit-fiction claim).

CLI
---
    python3 plugins/setec-voiceprint/scripts/structural_shuffle_audit.py TARGET \\
        --scorer SCORER [--seed INT] \\
        [--surprisal-dtype auto|fp32|fp16|bf16] [--device DEVICE] \\
        [--json] [--out PATH] [--out-md PATH]

``--scorer`` is REQUIRED and has no default: the planned M2 scorer
(``gpt_neo_2_7b``) is not yet in ``surprisal_backend.MODEL_ALIASES``, so it
would resolve to a bogus HF id and the run would fail rather than audit. Pass a
scorer that resolves on this checkout — an on-rig alias (``gpt2``,
``gpt2_medium``, ``tinyllama``, …) or a full HF id.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import sys
from pathlib import Path
from typing import Any, Protocol

from setec.paths import scripts_dir

SCRIPT_DIR = scripts_dir()

from claim_license import ClaimLicense  # type: ignore
from output_schema import build_output  # type: ignore

SCRIPT_VERSION = "0.1.0"
# NEW sibling Surface-5 task surface. Registered as a drop-in fragment in
# claim_license_surfaces/discrimination_structural_shuffle.txt (the single
# source of truth for VALID_TASK_SURFACES + TASK_SURFACE_LABELS), NOT by
# editing a shared dict — so parallel audit PRs don't collide.
TASK_SURFACE = "discrimination_structural_shuffle"
TOOL_NAME = "structural_shuffle_audit"
SCORE_VERSION = "structural_shuffle_v1"

DEFAULT_SEED = 0
# The M2 scorer per the ROADMAP. NOT yet in surprisal_backend.MODEL_ALIASES —
# it is added at M0/M2 behind the CPU-first verification gate. M1 ships against
# an injected stub backend and never loads a model, so this is a DOCUMENTATION
# label only — it is deliberately NOT wired as the argparse default (Codex
# round-9 P2). Because the alias is absent from MODEL_ALIASES, defaulting the
# CLI to it would have ``resolve_model_arg`` pass it through as a literal HF id,
# so the documented/default command would FAIL backend construction instead of
# producing an audit. ``--scorer`` is therefore required: the operator must
# pass a scorer that actually resolves (an on-rig alias or a full HF id), so we
# never advertise a default command that cannot run.
PLANNED_M2_SCORER = "gpt_neo_2_7b"
# Below this many words the perplexity estimate (and so the shuffle delta) is
# too noisy to be stable; mirrors the surprisal-tier length floor.
MIN_STABLE_WORDS = 50


DEFAULT_LICENSES = (
    "Reports the perplexity shift of the target text under sentence-level and "
    "word-level shuffling, scored by a single causal LM (scorer model M): the "
    "original perplexity (ppl_orig), the sentence-shuffled and word-shuffled "
    "perplexities (ppl_sent, ppl_word), and 5 derived features describing the "
    "jump (ppl_sum, ppl_diff, ppl_ratio, ppl_log_ratio, ppl_pct_change). A "
    "larger relative jump (ppl_ratio, ppl_log_ratio, ppl_pct_change) is a "
    "candidate (heuristic) signal for machine-generated text, by analogy with "
    "a published result. La Cava & Tagarelli report a larger jump for machine "
    "text than for human text in most of their eight domains, where ppl_diff "
    "reverses in some domains and ppl_sum has no consistent direction. They "
    "used a different statistic: one shuffled copy, with sentences shuffled "
    "inside each paragraph. This audit averages a passage-wide sentence "
    "shuffle and a passage-wide word shuffle, and that adaptation is "
    "unvalidated. This is a structural, "
    "order-dependence measurement under model M; it is a value, "
    "NOT a verdict. The probe is mechanically orthogonal to Binoculars' "
    "cross-perplexity ratio, Fast-DetectGPT's curvature, and DivEye surprisal "
    "moments (those score the natural ordering; this scores permuted variants)."
)

DEFAULT_DOES_NOT_LICENSE = (
    "Does not license a binary AI/human authorship verdict. The shuffle delta "
    "is one heuristic measurement under one model; operator judgment remains "
    "the load-bearing decision step. Ships WITHOUT a framework-calibrated "
    "threshold by default: there is no shipped operating point, so the audit "
    "reports the features only and emits no verdict band. Any AI-likely / "
    "human-likely label requires operator-supplied thresholds calibrated for "
    "this model, corpus, and register, applied downstream. Register caveat: "
    "the paper reports up to 17x lower FPR than prior methods on its own "
    "benchmark (8 domains / 11 adversarial attacks / 18 languages) — a "
    "relative claim on its data, not a SETEC result; literary-fiction (high "
    "human burstiness, long deliberate sentences) calibration is an EMPIRICAL "
    "question, not assumed — no paper FPR figure is carried as fact. "
    "ESL / non-native-English failure mode: the relative features divide by the "
    "original perplexity, so plain, predictable prose may show a large relative "
    "jump and FALSELY resemble the AI profile. Neither the paper nor SETEC has "
    "tested this, so do not apply this signal to ESL / non-native authorship "
    "judgements. Does not control for memorization "
    "(text in the model's training set biases the perplexities). Does not "
    "substitute for Binoculars, Fast-DetectGPT, DivEye, stylometric, or "
    "embedding audits — it complements them as an additional orthogonal axis."
)


from setec.core.textprims import _WORD_RE
from setec.core.hermetic import stub_active
from setec.core.script_console import enable_utf8_stdio
# Sentence boundary for split_sentences (stdlib only): split after a
# sentence-final punctuation mark followed by whitespace.
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


from setec.core.textprims import count_words_alpha_lower as count_words


# =====================================================================
# Sentence splitting + shuffles (pure Python — no model, no torch)
# =====================================================================


def split_sentences(text: str) -> list[str]:
    """Split ``text`` into sentences after sentence-final punctuation.

    Returns a list of non-empty, stripped sentence strings. It is stdlib-only
    on purpose: an earlier optional spaCy sentencizer branch gave different
    sentences on hosts where spaCy happened to be importable, so the audit's
    output depended on the host.
    """
    stripped = text.strip()
    if not stripped:
        return []
    parts = _SENT_SPLIT_RE.split(stripped)
    return [p.strip() for p in parts if p.strip()]


def shuffle_sentences(sentences: list[str], seed: int) -> tuple[str, bool]:
    """Return ``(shuffled_text, order_changed)``: the sentences permuted (seeded).

    Deterministic for a given ``seed``. Joining is by a single space; the
    permutation preserves every sentence verbatim (no words added or dropped),
    which ``test_shuffle_sentences_same_words`` pins.

    Identity-permutation guard (Codex round-9 P2): a single seeded shuffle of a
    short list can land on the identity (e.g. two sentences under seed 0), so
    ``ppl_sent`` would silently re-score the original ordering and dilute the
    reported shuffle jump. When more than one sentence is present we therefore
    deterministically re-roll (incrementing the seed) until the *string* order
    actually changes, so ``ppl_sent`` always measures a real sentence-order
    perturbation. ``order_changed`` is ``False`` only when no perturbation is
    possible — a single (or zero) sentence, or every sentence textually
    identical so that every permutation reproduces the original join. The
    caller surfaces that as a caveat rather than reporting a phantom jump.
    """
    base = " ".join(sentences)
    if len(sentences) < 2:
        return base, False
    # All sentences identical (or otherwise collapse to the same join under
    # every permutation): no order change is observable. Bail with a flag so
    # the caller can caveat instead of silently scoring the original twice.
    if len(set(sentences)) < 2:
        return base, False
    # Re-roll deterministically until the joined order differs from the
    # original. Bounded by len(sentences) + a small constant: for any list with
    # >= 2 distinct elements a non-identity permutation exists, and consecutive
    # seeds explore distinct permutations, so this terminates quickly.
    max_rerolls = len(sentences) + 16
    for offset in range(max_rerolls):
        order = list(sentences)
        random.Random(seed + offset).shuffle(order)
        candidate = " ".join(order)
        if candidate != base:
            return candidate, True
    # Defensive fallback (should be unreachable for >= 2 distinct sentences):
    # rotate by one, which is guaranteed non-identity for distinct elements.
    rotated = sentences[1:] + sentences[:1]
    candidate = " ".join(rotated)
    return candidate, candidate != base


def shuffle_words(text: str, seed: int) -> tuple[str, bool]:
    """Return ``(shuffled_text, order_changed)``: every whitespace token
    permuted across the whole passage (seeded).

    Scope (REVIEW Rec-1 / Open Question #4 resolved): this is a SINGLE
    passage-level permutation of every whitespace token — words DO cross
    sentence boundaries. This is the maximal-destruction word-order probe; it
    is distinct from a per-sentence-independent shuffle (which would keep
    sentence membership intact). The passage-level choice is recorded here so
    the scope is explicit rather than inferred. Deterministic for a given
    ``seed``; preserves the exact token multiset.

    Identity-permutation guard (sibling of ``shuffle_sentences``, Codex round-9
    P2): a single seeded shuffle of a short/degenerate token list can land on
    the identity (e.g. a 1-token passage, an all-identical-token passage, or a
    permutation that happens to reproduce the original join), so ``ppl_word``
    would silently re-score the original ordering and dilute the reported
    word-shuffle jump. When more than one distinct token is present we therefore
    deterministically re-roll (incrementing the seed) until the *string* order
    actually changes, so ``ppl_word`` always measures a real word-order
    perturbation. ``order_changed`` is ``False`` only when no perturbation is
    possible — fewer than 2 tokens, or every token textually identical so that
    every permutation reproduces the original join. The caller surfaces that as
    a caveat rather than reporting a phantom jump.
    """
    tokens = text.split()
    base = " ".join(tokens)
    if len(tokens) < 2:
        return base, False
    # All tokens identical (or otherwise collapse to the same join under every
    # permutation): no order change is observable. Bail with a flag so the
    # caller can caveat instead of silently scoring the original twice.
    if len(set(tokens)) < 2:
        return base, False
    # Re-roll deterministically until the joined order differs from the
    # original. Bounded by len(tokens) + a small constant: for any list with
    # >= 2 distinct elements a non-identity permutation exists, and consecutive
    # seeds explore distinct permutations, so this terminates quickly.
    max_rerolls = len(tokens) + 16
    for offset in range(max_rerolls):
        order = list(tokens)
        random.Random(seed + offset).shuffle(order)
        candidate = " ".join(order)
        if candidate != base:
            return candidate, True
    # Defensive fallback (should be unreachable for >= 2 distinct tokens):
    # rotate by one, which is guaranteed non-identity for distinct elements.
    rotated = tokens[1:] + tokens[:1]
    candidate = " ".join(rotated)
    return candidate, candidate != base


# =====================================================================
# Feature extraction (pure arithmetic — the 5 Luminol features)
# =====================================================================


def extract_shuffle_features(
    ppl_orig: float, ppl_sent: float, ppl_word: float,
) -> dict[str, float]:
    """Compute the 5 shuffle-perplexity features from the perplexity triple.

        ppl_sum        = ppl_sent + ppl_word
        ppl_diff       = (ppl_sent + ppl_word) / 2 - ppl_orig      # signed
        ppl_ratio      = ((ppl_sent + ppl_word) / 2) / ppl_orig
        ppl_log_ratio  = log(ppl_ratio)
        ppl_pct_change = (ppl_ratio - 1) * 100

    Direction: higher ppl_diff / ppl_ratio / ppl_log_ratio / ppl_pct_change =
    a larger jump under shuffling, which the paper finds in machine text more
    than in human text (see "Sign / direction" above for the exceptions). NOT a
    verdict — the score ships uncalibrated.

    Math/bounds guards:
      * ppl_orig <= 0 (rank-0 / empty / degenerate input → perplexity floors at
        ~1.0 for a real model, but a stub or empty input can pass 0) makes the
        ratio undefined: ppl_ratio / ppl_log_ratio / ppl_pct_change are set to
        None rather than dividing by zero or taking log(<=0). ppl_diff and
        ppl_sum stay defined (they need no division).
      * ppl_ratio <= 0 (only possible if a shuffled perplexity is 0, i.e. a
        degenerate average) makes the log undefined → ppl_log_ratio is None.
    """
    avg_shuffled = (ppl_sent + ppl_word) / 2.0
    features: dict[str, Any] = {
        "ppl_sum": ppl_sent + ppl_word,
        "ppl_diff": avg_shuffled - ppl_orig,
    }
    if ppl_orig > 0.0:
        ratio = avg_shuffled / ppl_orig
        features["ppl_ratio"] = ratio
        features["ppl_log_ratio"] = math.log(ratio) if ratio > 0.0 else None
        features["ppl_pct_change"] = (ratio - 1.0) * 100.0
    else:
        # ppl_orig is non-positive: the relative-lift features are undefined.
        # Surface None (an honest "not computable"), never a fabricated 0.0 or
        # 1.0 that would read as "no lift".
        features["ppl_ratio"] = None
        features["ppl_log_ratio"] = None
        features["ppl_pct_change"] = None
    return features


# =====================================================================
# Backend protocol + perplexity helper
# =====================================================================


class _ScorerBackend(Protocol):
    """The audit-facing surface of the scorer. The real
    ``surprisal_backend.SurprisalBackend`` satisfies it; tests inject a stub.
    """

    model_id: str

    def score_text(self, text: str) -> list[float]:  # bits per token
        ...


def perplexity_from_backend(backend: _ScorerBackend, text: str) -> float:
    """Perplexity of ``text`` under ``backend``.

    ``SurprisalBackend.score_text`` returns per-token surprisal in BITS
    (length len(tokens) - 1). Perplexity = 2 ** mean_bits = exp(mean_nats).
    An empty / single-token text yields an empty series → perplexity 0.0
    (the feature extractor's rank-0 guard then sets the ratio features to
    None). This is the ONLY function that touches the model; tests bypass it
    by injecting perplexities directly into ``score_window``.
    """
    series = backend.score_text(text)
    # SurprisalBackend.score_text may return a (series, top_k) tuple when
    # return_top_k > 0; we never pass that, so series is the bits list.
    if not series:
        return 0.0
    mean_bits = sum(series) / len(series)
    return 2.0 ** mean_bits


# =====================================================================
# Score orchestrator (the model-free M1 core)
# =====================================================================


def score_window(
    text: str,
    *,
    backend: _ScorerBackend | None = None,
    seed: int = DEFAULT_SEED,
    injected_perplexities: tuple[float, float, float] | None = None,
) -> dict[str, Any]:
    """Run the full shuffle + feature pipeline over one window.

    Two modes, both model-free at THIS layer:

      * ``injected_perplexities=(ppl_orig, ppl_sent, ppl_word)`` — the CI /
        stub path: features are computed from the injected triple; no backend
        is touched. The shuffles still run (so the shuffle functions are
        exercised), but their perplexities are supplied rather than scored.
      * ``backend`` real (or a stub exposing ``score_text``) — scores the
        original + the two shuffled variants via ``perplexity_from_backend``.

    Returns a dict carrying the perplexity triple, the seed, the model id,
    the score version, the 5 features, and any caveats. No threshold / band.
    """
    caveats: list[str] = []
    n_words = count_words(text)
    if n_words < MIN_STABLE_WORDS:
        caveats.append("target_too_short_for_stable_estimate")

    sentences = split_sentences(text)
    if len(sentences) < 2:
        # A single (or zero) sentence cannot be sentence-shuffled into a
        # different order; the sentence-shuffle degenerates to the original.
        # Surface it — the sentence-level features carry no information here.
        caveats.append("single_sentence_no_sentence_shuffle")
    sent_shuffled, sent_order_changed = shuffle_sentences(sentences, seed)
    if len(sentences) >= 2 and not sent_order_changed:
        # >= 2 sentences but no order change was possible (every sentence is
        # textually identical), so ppl_sent re-scores the original ordering.
        # Surface it rather than reporting a phantom sentence-shuffle jump.
        caveats.append("sentence_shuffle_no_distinct_order")
    word_shuffled, word_order_changed = shuffle_words(text, seed)
    n_tokens = len(text.split())
    if n_tokens < 2:
        # Fewer than 2 whitespace tokens cannot be word-shuffled into a
        # different order; the word-shuffle degenerates to the original. Surface
        # it — the word-level features carry no information here.
        caveats.append("single_token_no_word_shuffle")
    elif not word_order_changed:
        # >= 2 tokens but no order change was possible (every token is textually
        # identical), so ppl_word re-scores the original ordering. Surface it
        # rather than reporting a phantom word-shuffle jump — the sibling of
        # sentence_shuffle_no_distinct_order on the word side.
        caveats.append("word_shuffle_no_distinct_order")

    if injected_perplexities is not None:
        ppl_orig, ppl_sent, ppl_word = injected_perplexities
        model_id = backend.model_id if backend is not None else None
    else:
        if backend is None:
            raise ValueError(
                "score_window needs either a backend or injected_perplexities"
            )
        ppl_orig = perplexity_from_backend(backend, text)
        ppl_sent = perplexity_from_backend(backend, sent_shuffled)
        ppl_word = perplexity_from_backend(backend, word_shuffled)
        model_id = backend.model_id

    if ppl_orig <= 0.0:
        caveats.append("ppl_orig_degenerate_relative_features_unavailable")

    features = extract_shuffle_features(ppl_orig, ppl_sent, ppl_word)

    return {
        "model_id": model_id,
        "seed": seed,
        "ppl_orig": ppl_orig,
        "ppl_sent": ppl_sent,
        "ppl_word": ppl_word,
        "features": features,
        "score_version": SCORE_VERSION,
        "n_words": n_words,
        "n_sentences": len(sentences),
        "caveats": caveats,
    }


def audit(
    target_text: str,
    *,
    backend: _ScorerBackend | None = None,
    seed: int = DEFAULT_SEED,
    injected_perplexities: tuple[float, float, float] | None = None,
) -> dict[str, Any]:
    """Run the audit and return the ``results`` dict (pre-envelope).

    ``injected_perplexities`` is the stub/test injection point so no model
    loads in CI. Production callers pass a real ``backend`` and no injection.
    """
    results = score_window(
        target_text,
        backend=backend,
        seed=seed,
        injected_perplexities=injected_perplexities,
    )
    # The uncalibrated posture is surfaced explicitly so a consumer knows the
    # absence of a band is intentional, not a bug.
    results["caveats"].append("no_calibrated_thresholds_supplied")
    return results


def compose_envelope(
    *,
    target_path: Path | None,
    target_words: int,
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
            "scoring_model": results.get("model_id"),
            "score_version": results.get("score_version"),
            "seed": results.get("seed"),
            "threshold": None,
        },
        additional_caveats=caveats,
        references=[
            "Luminol-AIDetect (La Cava & Tagarelli), arXiv:2604.25860 (2026) "
            "[paper confirmed 2026-06-21; lit-fiction calibration is the M2 "
            "empirical question]",
            "Mitchell et al. 2023, 'DetectGPT: Zero-Shot Machine-Generated "
            "Text Detection using Probability Curvature' (arXiv:2301.11305) "
            "— the perturbation-based detection paradigm this order-shuffle "
            "probe extends.",
        ],
    )

    return build_output(
        task_surface=TASK_SURFACE,
        tool=TOOL_NAME,
        version=SCRIPT_VERSION,
        target_path=target_path,
        target_words=target_words,
        baseline=None,
        results=results,
        claim_license=license_block,
        available=True,
        warnings=caveats,
    )


def render_markdown(envelope: dict[str, Any]) -> str:
    results = envelope["results"]
    target = envelope["target"]
    feats = results.get("features", {})

    def _fmt(v: Any) -> str:
        return f"{v:.4f}" if isinstance(v, (int, float)) else "(unavailable)"

    lines: list[str] = []
    lines.append("# Structural-Shuffle Perplexity Audit")
    lines.append("")
    lines.append(
        f"- **Target:** `{target.get('path')}` ({target.get('words')} words)"
    )
    lines.append(f"- **Scoring model:** `{results.get('model_id')}`")
    lines.append(f"- **Score version:** `{results.get('score_version')}`")
    lines.append(f"- **Seed:** {results.get('seed')}")
    lines.append("")

    lines.append("## Perplexities")
    lines.append("")
    lines.append(f"- **ppl_orig:** {_fmt(results.get('ppl_orig'))}")
    lines.append(f"- **ppl_sent (sentence-shuffled):** {_fmt(results.get('ppl_sent'))}")
    lines.append(f"- **ppl_word (word-shuffled):** {_fmt(results.get('ppl_word'))}")
    lines.append("")

    lines.append("## Shuffle features")
    lines.append("")
    for key in ("ppl_sum", "ppl_diff", "ppl_ratio", "ppl_log_ratio", "ppl_pct_change"):
        lines.append(f"- **{key}:** {_fmt(feats.get(key))}")
    lines.append("")
    lines.append(
        "Higher ppl_diff / ppl_ratio / ppl_log_ratio / ppl_pct_change = a "
        "larger perplexity jump under shuffling. The source paper reports a "
        "larger relative jump for machine text than for human text in most of "
        "its domains; ppl_diff reverses in some domains, and ppl_sum has no "
        "consistent direction. The paper shuffled sentences inside each "
        "paragraph. This audit averages a passage-wide sentence shuffle and a "
        "passage-wide word shuffle, and that adaptation is unvalidated. "
        "**Not a verdict.**"
    )
    lines.append("**Verdict band:** none — ships uncalibrated, no threshold.")
    lines.append("")

    caveats = results.get("caveats") or []
    lines.append("## Caveats")
    lines.append("")
    if caveats:
        for c in caveats:
            lines.append(f"- {c}")
    else:
        lines.append("(none surfaced)")
    lines.append("")

    lines.append("## Claim license")
    lines.append("")
    lines.append(envelope["claim_license_rendered"].rstrip())
    lines.append("")

    lines.append("## Provenance")
    lines.append("")
    lines.append(f"- **Tool:** `{TOOL_NAME}` v{SCRIPT_VERSION}")
    lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(
        description=(
            "Structural-shuffle perplexity audit — perplexity shift under "
            "sentence/word shuffling (Surface-5 discrimination evidence)."
        )
    )
    parser.add_argument("target", help="Path to target text file (UTF-8).")
    parser.add_argument(
        "--scorer", required=True,
        help=(
            "REQUIRED scorer model alias or HF id (no default). The planned "
            f"M2 scorer {PLANNED_M2_SCORER!r} is NOT yet in MODEL_ALIASES (it "
            "lands behind the CPU-first verification gate), so it would "
            "resolve to a bogus HF id and FAIL rather than audit — hence no "
            "default is advertised. Pass a scorer that resolves on this "
            "checkout: an on-rig alias (e.g. gpt2_medium, tinyllama) or a "
            "full HF id (e.g. EleutherAI/gpt-neo-2.7B)."
        ),
    )
    parser.add_argument(
        "--seed", type=int, default=DEFAULT_SEED,
        help=f"Seed for the (deterministic) shuffles (default {DEFAULT_SEED}).",
    )
    parser.add_argument(
        "--surprisal-dtype",
        choices=("auto", "fp32", "fp16", "bf16"),
        default="auto",
        help="Precision for the model load (default auto; bf16 on ROCm).",
    )
    parser.add_argument(
        "--device", default=None,
        help="Explicit torch device (cuda / cuda:1 / cpu). Default: auto.",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="Print the JSON envelope to stdout instead of writing files.",
    )
    parser.add_argument(
        "--out", default=None,
        help="Evidence pack JSON path (default <target>.structural_shuffle.json).",
    )
    parser.add_argument(
        "--out-md", default=None,
        help="Evidence pack markdown path (default <target>.structural_shuffle.md).",
    )
    parser.add_argument("--licenses", default=DEFAULT_LICENSES)
    parser.add_argument("--does-not-license", default=DEFAULT_DOES_NOT_LICENSE)
    args = parser.parse_args(argv)

    target_path = Path(args.target)
    if not target_path.exists():
        print(f"error: target file not found at {target_path}", file=sys.stderr)
        return 1

    try:
        target_text = target_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        print(f"error: target not valid UTF-8: {exc}", file=sys.stderr)
        return 1

    target_words = count_words(target_text)

    # Guard the scorer arg BEFORE the heavy-dependency (torch) check (Codex
    # round-10 P2). The round-9 fix placed this validation AFTER the torch
    # gate, so on the model-free CI path (torch absent) the gate short-circuits
    # to rc=2 and a bad scorer is misdiagnosed as a missing dependency instead
    # of getting the rc=3 invalid/unlanded-scorer refusal. The validation only
    # needs MODEL_ALIASES + resolve_model_arg, both of which are torch-free
    # (surprisal_backend imports torch lazily, never at module load), so it is
    # fully reachable without torch installed. A bare token that is neither a
    # known MODEL_ALIASES key nor a plausible HF id (which always contains a
    # '/') would otherwise be passed through verbatim and fail with a confusing
    # weight-download error deep in the backend. The planned-but-unlanded M2
    # alias gpt_neo_2_7b is exactly this case, so we name it explicitly and
    # fail loudly rather than claim an audit can run.
    try:
        from surprisal_backend import (  # type: ignore
            MODEL_ALIASES,
            resolve_model_arg,
        )
    except ImportError as exc:  # pragma: no cover - exercised only on broken env
        print(f"error: surprisal backend unavailable: {exc}", file=sys.stderr)
        return 2

    resolved_scorer = resolve_model_arg(args.scorer)
    if resolved_scorer not in MODEL_ALIASES and "/" not in resolved_scorer:
        hint = (
            "the planned M2 scorer is not yet registered; pass a full HF id "
            "(e.g. EleutherAI/gpt-neo-2.7B)"
            if resolved_scorer == PLANNED_M2_SCORER
            else "pass a known alias or a full 'org/model' HF id"
        )
        print(
            f"error: scorer {args.scorer!r} does not resolve — it is not a "
            f"known MODEL_ALIASES key and does not look like a HuggingFace id "
            f"('org/model'). Known aliases: {', '.join(sorted(MODEL_ALIASES))}. "
            f"{hint}.",
            file=sys.stderr,
        )
        return 3

    # Under setec_hermetic_backend=stub, refuse before the torch probe below, on
    # the existing backend-construction error line and exit code.
    if stub_active():
        from surprisal_backend import HERMETIC_REFUSAL  # type: ignore
        print(
            f"error: backend construction failed ({args.scorer}): "
            f"{HERMETIC_REFUSAL}",
            file=sys.stderr,
        )
        return 3

    # Fail cleanly when torch (the surprisal tier) is absent — a
    # dependency_check-style install hint, no traceback. We probe before
    # constructing the backend so the message names the missing tier. M1 is
    # model-free but the CLI scoring path is the M2 model seam, so the real
    # run needs the surprisal tier; tests inject perplexities and never hit
    # this path. (Mirrors fast_detect_curvature.) This runs AFTER the
    # torch-free scorer validation above so an invalid/unlanded scorer is
    # refused (rc=3) before a legitimately-missing torch is reported (rc=2),
    # which keeps the model-free CI path green.
    try:
        import torch  # type: ignore  # noqa: F401
    except ImportError:
        print(
            "error: structural-shuffle scoring needs the surprisal tier "
            "(transformers + torch), which is not installed.\n"
            "  Install with: pip install -r requirements-surprisal.txt\n"
            "  (opt-in Tier-4 / surprisal dependency layer; see "
            "scripts/calibration/RUNBOOK_tier4_install.md for the wheel "
            "decision tree and a smoke test).",
            file=sys.stderr,
        )
        return 2

    # Defer the heavy backend import until after the torch gate so the install
    # hint fires cleanly rather than surfacing a deep ImportError. (MODEL_ALIASES
    # + resolve_model_arg were already imported above for the torch-free
    # scorer validation; SurprisalBackend itself touches torch on construction.)
    try:
        from surprisal_backend import (  # type: ignore
            SurprisalBackend,
            SurprisalBackendError,
        )
    except ImportError as exc:  # pragma: no cover - exercised only on broken env
        print(f"error: surprisal backend unavailable: {exc}", file=sys.stderr)
        return 2

    try:
        backend = SurprisalBackend(
            model_id=resolved_scorer,
            dtype=args.surprisal_dtype,
            device=args.device,
        )
    except SurprisalBackendError as exc:
        print(
            f"error: backend construction failed ({args.scorer}): {exc}",
            file=sys.stderr,
        )
        return 3

    try:
        results = audit(target_text, backend=backend, seed=args.seed)
    except SurprisalBackendError as exc:
        print(f"error: scoring failed ({args.scorer}): {exc}", file=sys.stderr)
        return 3

    envelope = compose_envelope(
        target_path=target_path,
        target_words=target_words,
        results=results,
        licenses_text=args.licenses,
        does_not_license_text=args.does_not_license,
    )

    if args.json:
        print(json.dumps(envelope, indent=2, default=str))
        return 0

    markdown = render_markdown(envelope)
    out_json = (
        Path(args.out)
        if args.out
        else target_path.with_suffix(target_path.suffix + ".structural_shuffle.json")
    )
    out_md = (
        Path(args.out_md)
        if args.out_md
        else target_path.with_suffix(target_path.suffix + ".structural_shuffle.md")
    )
    out_json.write_text(
        json.dumps(envelope, indent=2, default=str), encoding="utf-8",
    )
    out_md.write_text(markdown, encoding="utf-8")
    print(f"Wrote {out_json} + {out_md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
