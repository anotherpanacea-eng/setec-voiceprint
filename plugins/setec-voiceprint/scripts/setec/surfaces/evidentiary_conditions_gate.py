#!/usr/bin/env python3
"""evidentiary_conditions_gate.py — front-door evidentiary posture.

Trustworthiness Tier-1 build, paired-release schedule Release 6.
The framework's surfaces already carry per-output `claim_license`
blocks naming what the result entitles. The 1.30.x roadmap added
the differential-diagnosis layer (`confounder_audit.py`) for
"compatible-with-what" interpretation. What was still missing —
and is the load-bearing addition this module ships — is the
*single front-door label* that answers: **what use is this output
entitled for?**

The gate consumes whichever audit JSONs the user supplies, plus
any direct evidentiary parameters, and emits an **Evidentiary
Posture** label drawn from a fixed five-tier ladder:

  - ``revision_only`` — input too short / baseline too small /
    register mismatched / contamination too high. Safe for the
    writer's own revision. Not safe for any other use.
  - ``exploratory_comparison`` — meaningful inputs but missing
    context. Useful for triangulating against other evidence;
    not on its own a claim.
  - ``internal_triage`` — sufficient evidence to flag work for
    closer review but not to publish or accuse.
  - ``research_grade_validation`` — labeled corpus, well-matched
    baseline, multiple corroborating audits, register match. Can
    support a publication-grade observation.
  - ``forensic_adjacent_nondispositive`` — strongest available
    posture short of forensic. Even at this level the framework
    REFUSES dispositive claims about authorship. Forensic-grade
    use requires human review, due process, and out-of-framework
    corroborating evidence.

The output is **not a numerical confidence score**. The framework
refuses to compress the evidentiary status into a number that can
be misused in disciplinary, accusatory, or legal contexts. The
posture label is qualitative, and the rationale enumerates which
evidence supports the level and which would raise it.

Inputs (all optional; the gate degrades gracefully):
  --variance-json, --voice-distance-json, --paragraph-json,
  --discourse-json, --agency-json, --punctuation-json,
  --stance-json, --function-grammar-json, --confounder-json,
  --gi-json (general imposters)
  --target-text          — target text path; for length / contamination
  --has-pre-edit         — flag declaring the user has the pre-edit version
  --has-known-author     — flag declaring author confirmed
  --use-case             — declared user purpose (used as posture cap)

The gate emits posture + rationale + per-indicator findings.
The rationale is human-readable — short paragraphs, not a
numeric breakdown — so a writer reading the report can see why
their question is or isn't entitled.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from setec.core.script_console import enable_utf8_stdio
from setec.paths import scripts_dir

SCRIPT_DIR = scripts_dir()

from claim_license import ClaimLicense  # type: ignore
from output_schema import build_output, unwrap_envelope  # type: ignore

TASK_SURFACE = "validation"
TOOL_NAME = "evidentiary_conditions_gate"
SCRIPT_VERSION = "1.0"


# --- Posture taxonomy ------------------------------------------

POSTURES: tuple[str, ...] = (
    "revision_only",
    "exploratory_comparison",
    "internal_triage",
    "research_grade_validation",
    "forensic_adjacent_nondispositive",
)

POSTURE_RANK: dict[str, int] = {p: i for i, p in enumerate(POSTURES)}

POSTURE_LABELS: dict[str, str] = {
    "revision_only": (
        "Revision-only — safe for the writer's own diagnostic "
        "revision; not safe for any other use."
    ),
    "exploratory_comparison": (
        "Exploratory comparison — useful for triangulating against "
        "other evidence; not on its own a claim."
    ),
    "internal_triage": (
        "Internal triage — sufficient evidence to flag work for "
        "closer review; not safe to publish or to make "
        "accusations."
    ),
    "research_grade_validation": (
        "Research-grade validation — can support a publication-"
        "grade observation with the comparison context disclosed."
    ),
    "forensic_adjacent_nondispositive": (
        "Forensic-adjacent (still non-dispositive) — strongest "
        "available posture; the framework still refuses "
        "dispositive authorship claims at any level."
    ),
}


# --- Evidence indicators ---------------------------------------


def _envelope_block(audit: dict[str, Any], key: str) -> dict[str, Any]:
    """Return a schema 1.0 envelope metadata block (``target`` or
    ``baseline``) when it is a dict, else ``{}``. Legacy payloads
    that use the same key for something else (a path string) fall
    through to ``{}``."""
    block = audit.get(key)
    return block if isinstance(block, dict) else {}


def _read_target_length(
    target_text: str | None,
    variance: dict[str, Any] | None,
    paragraph: dict[str, Any] | None,
) -> int:
    """Best available estimate of target word count."""
    if target_text:
        return len(target_text.split())
    for src in (variance, paragraph):
        # An unavailable audit's word count (legacy top level or the
        # envelope's target.words) is not evidence of target length.
        if src and src.get("available") is not False:
            n = (
                (src.get("audit") or {}).get("summary", {}).get("n_words")
                or src.get("n_words")
                # schema 1.0 envelope: word count lives in target.words
                or _envelope_block(src, "target").get("words")
            )
            if isinstance(n, int):
                return n
    return 0


def _read_baseline_size(
    *,
    variance: dict[str, Any] | None = None,
    voice_distance: dict[str, Any] | None = None,
    paragraph: dict[str, Any] | None = None,
    discourse: dict[str, Any] | None = None,
    agency: dict[str, Any] | None = None,
    punctuation: dict[str, Any] | None = None,
    stance: dict[str, Any] | None = None,
    function_grammar: dict[str, Any] | None = None,
) -> int:
    """Number of baseline files used in the comparison, if known.

    1.37.1 fix: pre-1.37.1 only voice_distance and paragraph were
    consulted, so a variance-only run with `--baseline-dir` and 25
    baseline files reported `baseline_size: 0` and got capped at
    `exploratory_comparison`. Now reads from every audit shape
    that surfaces a baseline-size count.

    The framework's audit shapes vary:
      - variance_audit: `baseline.n_files`
      - voice_distance: `baseline_summary.n_files`
      - paragraph / discourse / agency / punctuation / stance /
        function_grammar: `baseline_block.n_files`

    Returns the *maximum* count across audits — the best signal
    of how rich the user's actual baseline is.
    """
    # Reviewer P2 (2026-05-14 retroactive R6 audit): every read of
    # baseline metadata MUST honor `available is False`. An audit
    # that failed (dependency missing, input too short, scoring
    # error) can still carry a baseline block from a previous
    # successful run, or from a partial output that the framework
    # wrote before failing. Pre-fix, the gate trusted that
    # baseline metadata as evidence of a real baseline and
    # promoted posture to research_grade_validation against an
    # audit that produced no actual evidence.
    candidates: list[int] = []
    if variance and variance.get("available") is not False:
        baseline = variance.get("baseline") or {}
        n = baseline.get("n_files")
        if isinstance(n, int):
            candidates.append(n)
    if voice_distance and voice_distance.get("available") is not False:
        bs = (
            voice_distance.get("baseline_summary")
            or _envelope_block(voice_distance, "baseline")
        )
        n = bs.get("n_files")
        if isinstance(n, int):
            candidates.append(n)
    for audit in (
        paragraph, discourse, agency, punctuation, stance,
        function_grammar,
    ):
        if not audit:
            continue
        if audit.get("available") is False:
            continue
        block = (
            audit.get("baseline_block")
            or _envelope_block(audit, "baseline")
        )
        n = block.get("n_files")
        if isinstance(n, int):
            candidates.append(n)
    return max(candidates) if candidates else 0


def _read_register_match_strength(
    voice_distance: dict[str, Any] | None,
) -> str | None:
    # Reviewer P2 (2026-05-14 retroactive R6 audit): refuse to
    # read register-match metadata from an unavailable
    # voice_distance payload. A failed voice_distance could carry
    # a stale register_match block from a previous run.
    if not voice_distance:
        return None
    if voice_distance.get("available") is False:
        return None
    rmatch = voice_distance.get("register_match") or {}
    match = rmatch.get("match") or {}
    return match.get("strength")


def _read_strip_ratio(
    variance: dict[str, Any] | None,
) -> float | None:
    # Reviewer P2 (2026-05-14 retroactive R6 audit): same fix
    # shape as _read_register_match_strength. An unavailable
    # variance payload's preprocessing block may be stale.
    if not variance:
        return None
    if variance.get("available") is False:
        return None
    prep = (
        variance.get("preprocessing")
        # schema 1.0 envelope: preprocessing lives in target
        or _envelope_block(variance, "target").get("preprocessing")
        or {}
    )
    if isinstance(prep, dict):
        ratio = prep.get("strip_ratio")
        if isinstance(ratio, (int, float)):
            return float(ratio)
    return None


# Fewest distinct impostor writers the General Imposters method allows.
IMPOSTOR_WRITER_FLOOR = 5


def _read_impostor_pool(
    gi: dict[str, Any] | None,
) -> tuple[int, str]:
    """Size of the impostor pool in *writers*, and what that size rests on.

    general_imposters counts documents in ``n_impostors`` and lists the
    writers in ``impostor_personas``. A refused report gives only their
    number, as ``n_impostor_personas``. The basis is:

    - ``writers``: the report gives its writers or their number. Too few
      writers is a reason to refuse, so this is read even when the report
      is unavailable. It can only lower the posture.
    - ``at_most``: no writer count, but fewer documents than the floor, so
      there cannot be enough writers.
    - ``unknown``: no pool, or no way to tell. The size is 0 and the floor
      is not checked.
    """
    if not gi:
        return 0, "unknown"
    n_personas = gi.get("n_impostor_personas")
    if isinstance(n_personas, int):
        return n_personas, "writers"
    personas = gi.get("impostor_personas")
    if isinstance(personas, list):
        return len({str(p) for p in personas}), "writers"
    n = gi.get("n_impostors")
    if (
        gi.get("available") is not False
        and isinstance(n, int) and 0 < n < IMPOSTOR_WRITER_FLOOR
    ):
        return n, "at_most"
    return 0, "unknown"


def _has_confounder_diagnosis(
    confounder: dict[str, Any] | None,
) -> bool:
    if not confounder:
        return False
    return bool(confounder.get("ranked_confounders"))


# --- Per-surface usability validators (1.37.1 hardening) ---------
#
# Pre-1.37.1 `_count_audit_inputs` counted every non-None dict,
# including JSONs with `available: false` or unrelated content.
# Reviewer reproduced forensic_adjacent posture with five failed
# payloads. Fix: count only audits whose payload matches the
# expected per-surface signature AND which don't explicitly report
# `available: false`.

def _is_usable_paragraph(audit: dict[str, Any] | None) -> bool:
    """Paragraph / discourse / agency / punctuation / stance /
    function_grammar all use the same `available` flag + `compression`
    block convention."""
    if not isinstance(audit, dict):
        return False
    if audit.get("available") is False:
        return False
    return isinstance(audit.get("compression"), dict)


def _is_usable_variance(audit: dict[str, Any] | None) -> bool:
    """variance_audit emits a `compression` block at top level.

    Reviewer P2 (2026-05-14 retroactive R6 audit): a payload
    marked ``available: False`` could still carry a ``compression``
    block from a partial run or a stale snapshot. The structural
    check alone counted it as a usable surface and the gate
    promoted posture to research_grade against an audit that
    produced no actual evidence. Mirror the
    ``_is_usable_paragraph`` shape and refuse explicitly-
    unavailable payloads.
    """
    if not isinstance(audit, dict):
        return False
    if audit.get("available") is False:
        return False
    return isinstance(audit.get("compression"), dict)


def _is_usable_voice_distance(audit: dict[str, Any] | None) -> bool:
    """voice_distance emits `overall` or `families` at top level.

    Reviewer P2 (2026-05-14 retroactive R6 audit): same fix shape
    as ``_is_usable_variance``. An unavailable voice_distance
    payload (e.g., baseline missing, embedding load failed) can
    still have stale ``overall`` / ``families`` blocks from a
    previous run; refuse them explicitly via the available flag.
    """
    if not isinstance(audit, dict):
        return False
    if audit.get("available") is False:
        return False
    return (
        isinstance(audit.get("overall"), dict)
        or isinstance(audit.get("families"), dict)
    )


def _is_usable_confounder(audit: dict[str, Any] | None) -> bool:
    """confounder_audit emits `ranked_confounders`.

    Reviewer P2 (2026-05-14 retroactive R6 audit): parity with
    the other ``_is_usable_*`` helpers — refuse explicitly-
    unavailable payloads even if they carry a structural
    ``ranked_confounders`` field (e.g., from a partial-run
    output written before the audit reported its failure).
    """
    if not isinstance(audit, dict):
        return False
    if audit.get("available") is False:
        return False
    return isinstance(audit.get("ranked_confounders"), list)


def _is_usable_gi(audit: dict[str, Any] | None) -> bool:
    """general_imposters emits a `decision` field.

    Reviewer P2 (2026-05-14 retroactive R6 audit): same fix shape.
    """
    if not isinstance(audit, dict):
        return False
    if audit.get("available") is False:
        return False
    return audit.get("decision") in {
        "consistent_with_candidate",
        "inconsistent_with_candidate",
        "gray_zone_refused",
        "refused",
    }


def _count_audit_surfaces(
    *,
    variance: dict[str, Any] | None,
    voice_distance: dict[str, Any] | None,
    paragraph: dict[str, Any] | None,
    discourse: dict[str, Any] | None,
    agency: dict[str, Any] | None,
    punctuation: dict[str, Any] | None,
    stance: dict[str, Any] | None,
    function_grammar: dict[str, Any] | None,
) -> int:
    """Count audit surfaces that are *usable* (recognized shape +
    not flagged unavailable)."""
    n = 0
    if _is_usable_variance(variance):
        n += 1
    if _is_usable_voice_distance(voice_distance):
        n += 1
    for audit in (
        paragraph, discourse, agency, punctuation, stance,
        function_grammar,
    ):
        if _is_usable_paragraph(audit):
            n += 1
    return n


def _has_usable_confounder_diagnosis(
    confounder: dict[str, Any] | None,
) -> bool:
    """Tighter version of the pre-1.37.1 check — requires the
    confounder dict to actually carry `ranked_confounders`, not
    just be non-None."""
    return _is_usable_confounder(confounder) and bool(
        confounder.get("ranked_confounders")  # type: ignore[union-attr]
    )


# --- Posture decision ------------------------------------------


def _cap_posture(
    current: str, cap: str,
) -> str:
    """Return the lower of `current` and `cap` on the rank ladder."""
    if POSTURE_RANK[cap] < POSTURE_RANK[current]:
        return cap
    return current


def evaluate_evidentiary_posture(
    *,
    target_length: int = 0,
    baseline_size: int = 0,
    register_match_strength: str | None = None,
    strip_ratio: float | None = None,
    impostor_pool_size: int = 0,
    impostor_pool_basis: str | None = None,
    n_audit_surfaces: int = 0,
    has_confounder_diagnosis: bool = False,
    has_pre_edit_version: bool = False,
    has_known_author: bool = False,
    declared_use_case: str | None = None,
) -> dict[str, Any]:
    """Map the indicator vector to an Evidentiary Posture label.

    The decision is rule-based and qualitative. Each rule either
    *caps* the posture at a level (for absent / weak evidence) or
    *promotes* it (for strong evidence). The final posture is the
    minimum across all caps and the highest-met promotion.
    """
    if impostor_pool_basis is None:
        # Direct callers pass a writer count; 0 has always meant "no pool".
        impostor_pool_basis = "writers" if impostor_pool_size else "unknown"

    # Start from the *maximum* posture; rules cap it down.
    posture = "forensic_adjacent_nondispositive"
    findings: list[dict[str, Any]] = []

    # --- Caps (lower the posture) ------------------------------

    if target_length < 200:
        posture = _cap_posture(posture, "revision_only")
        findings.append({
            "indicator": "target_length",
            "value": target_length,
            "effect": "caps at revision_only",
            "reason": (
                f"Target is {target_length} words; below 200 words "
                "the band-call evidence is too noisy for any claim "
                "beyond writer's own revision."
            ),
        })
    elif target_length < 500:
        posture = _cap_posture(posture, "exploratory_comparison")
        findings.append({
            "indicator": "target_length",
            "value": target_length,
            "effect": "caps at exploratory_comparison",
            "reason": (
                f"Target is {target_length} words; sufficient for "
                "exploratory comparison but most signals' length-"
                "floor reliability requires ≥ 500 words."
            ),
        })
    elif target_length < 2000:
        posture = _cap_posture(posture, "research_grade_validation")
        findings.append({
            "indicator": "target_length",
            "value": target_length,
            "effect": "caps at research_grade_validation",
            "reason": (
                f"Target is {target_length} words; substantial "
                "but below the 2,000-word floor commonly required "
                "for forensic-adjacent claims."
            ),
        })

    if baseline_size == 0:
        posture = _cap_posture(posture, "exploratory_comparison")
        findings.append({
            "indicator": "baseline_size",
            "value": 0,
            "effect": "caps at exploratory_comparison",
            "reason": (
                "No baseline supplied. Comparison-context evidence "
                "absent; the framework cannot confirm voice or "
                "register match."
            ),
        })
    elif baseline_size < 5:
        posture = _cap_posture(posture, "internal_triage")
        findings.append({
            "indicator": "baseline_size",
            "value": baseline_size,
            "effect": "caps at internal_triage",
            "reason": (
                f"Baseline has {baseline_size} files; the per-"
                "feature variance estimate is noisy with fewer "
                "than 5 files."
            ),
        })
    elif baseline_size < 20:
        posture = _cap_posture(posture, "research_grade_validation")
        findings.append({
            "indicator": "baseline_size",
            "value": baseline_size,
            "effect": "caps at research_grade_validation",
            "reason": (
                f"Baseline has {baseline_size} files; substantial "
                "but the impostor-pool floor for forensic-adjacent "
                "claims is typically 20+ files plus 5+ impostor "
                "writers."
            ),
        })

    if register_match_strength == "mismatch":
        posture = _cap_posture(posture, "revision_only")
        findings.append({
            "indicator": "register_match",
            "value": "mismatch",
            "effect": "caps at revision_only",
            "reason": (
                "Target register doesn't match baseline. Cross-"
                "register voice distance reads as voice drift "
                "even when the writer is unchanged; reading the "
                "comparison as evidence is unsafe."
            ),
        })
    elif register_match_strength == "weak":
        posture = _cap_posture(posture, "exploratory_comparison")
        findings.append({
            "indicator": "register_match",
            "value": "weak",
            "effect": "caps at exploratory_comparison",
            "reason": (
                "Register match is weak. Comparison context is "
                "underspecified for any claim beyond exploratory."
            ),
        })
    elif register_match_strength not in ("strong", "moderate") and baseline_size > 0:
        # No match was supplied, or the producer could not compute one. The
        # posture ladder makes a register match a condition of research grade,
        # so an unknown match stops below it.
        posture = _cap_posture(posture, "internal_triage")
        findings.append({
            "indicator": "register_match",
            "value": register_match_strength,
            "effect": "caps at internal_triage",
            "reason": (
                "No usable register-match reading. Research-grade posture "
                "requires a confirmed register match between target and "
                "baseline; supply a voice-distance report that carries one."
            ),
        })

    if strip_ratio is not None and strip_ratio > 0.30:
        posture = _cap_posture(posture, "exploratory_comparison")
        findings.append({
            "indicator": "strip_ratio",
            "value": strip_ratio,
            "effect": "caps at exploratory_comparison",
            "reason": (
                f"{strip_ratio:.0%} of the target tokens were "
                "stripped as non-prose. KL / Delta readings on the "
                "remainder are not representative of the writer's "
                "habits at the document level."
            ),
        })

    if (
        impostor_pool_basis != "unknown"
        and impostor_pool_size < IMPOSTOR_WRITER_FLOOR
    ):
        at_most = "at most " if impostor_pool_basis == "at_most" else ""
        noun = "writer" if impostor_pool_size == 1 else "writers"
        posture = _cap_posture(posture, "internal_triage")
        findings.append({
            "indicator": "impostor_pool_size",
            "value": impostor_pool_size,
            "effect": "caps at internal_triage",
            "reason": (
                f"Impostor pool has {at_most}{impostor_pool_size} {noun}; "
                "the General Imposters method's floor is 5 "
                "writers, below which the bootstrap proportion is "
                "noisy."
            ),
        })

    # --- Promotion gates: required for higher postures -----------

    # Research-grade requires a confounder diagnosis OR multiple
    # corroborating audit surfaces (3+).
    if (
        POSTURE_RANK[posture] >= POSTURE_RANK["research_grade_validation"]
        and not has_confounder_diagnosis
        and n_audit_surfaces < 3
    ):
        posture = _cap_posture(posture, "internal_triage")
        findings.append({
            "indicator": "evidence_breadth",
            "value": (
                f"{n_audit_surfaces} surfaces, "
                f"confounder={has_confounder_diagnosis}"
            ),
            "effect": "caps at internal_triage",
            "reason": (
                "Research-grade posture requires either a confounder "
                "audit (Layer D differential diagnosis) OR at least "
                "3 corroborating audit surfaces. Without those the "
                "single-surface call can't be triangulated."
            ),
        })

    # Forensic-adjacent requires a pre-edit version OR known author
    # AND a confounder diagnosis AND ≥ 5 surfaces.
    if (
        POSTURE_RANK[posture] >= POSTURE_RANK["forensic_adjacent_nondispositive"]
        and not (
            (has_pre_edit_version or has_known_author)
            and has_confounder_diagnosis
            and n_audit_surfaces >= 5
        )
    ):
        posture = _cap_posture(posture, "research_grade_validation")
        findings.append({
            "indicator": "forensic_prerequisites",
            "value": (
                f"pre_edit={has_pre_edit_version}, "
                f"known_author={has_known_author}, "
                f"confounder={has_confounder_diagnosis}, "
                f"surfaces={n_audit_surfaces}"
            ),
            "effect": "caps at research_grade_validation",
            "reason": (
                "Forensic-adjacent posture requires (a) a pre-edit "
                "version OR known author, AND (b) a confounder "
                "diagnosis, AND (c) at least 5 corroborating audit "
                "surfaces. Even at this posture the framework "
                "REFUSES dispositive authorship claims; forensic "
                "use requires human review and out-of-framework "
                "corroboration."
            ),
        })

    # User-declared use case caps the posture: a user who declares
    # `revision_only` shouldn't have the gate report something
    # higher even if the evidence supports it.
    if declared_use_case and declared_use_case in POSTURE_RANK:
        posture = _cap_posture(posture, declared_use_case)

    return {
        "posture": posture,
        "posture_label": POSTURE_LABELS[posture],
        "findings": findings,
        "indicators": {
            "target_length": target_length,
            "baseline_size": baseline_size,
            "register_match_strength": register_match_strength,
            "strip_ratio": strip_ratio,
            "impostor_pool_size": impostor_pool_size,
            "impostor_pool_basis": impostor_pool_basis,
            "n_audit_surfaces": n_audit_surfaces,
            "has_confounder_diagnosis": has_confounder_diagnosis,
            "has_pre_edit_version": has_pre_edit_version,
            "has_known_author": has_known_author,
            "declared_use_case": declared_use_case,
        },
    }


# --- Top-level entry point -------------------------------------


def gate(
    *,
    variance: dict[str, Any] | None = None,
    voice_distance: dict[str, Any] | None = None,
    paragraph: dict[str, Any] | None = None,
    discourse: dict[str, Any] | None = None,
    agency: dict[str, Any] | None = None,
    punctuation: dict[str, Any] | None = None,
    stance: dict[str, Any] | None = None,
    function_grammar: dict[str, Any] | None = None,
    confounder: dict[str, Any] | None = None,
    gi: dict[str, Any] | None = None,
    target_text: str | None = None,
    has_pre_edit_version: bool = False,
    has_known_author: bool = False,
    declared_use_case: str | None = None,
) -> dict[str, Any]:
    """Read inputs, evaluate posture, return structured report."""
    # Accept each producer's schema 1.0 ``--json`` envelope as well as
    # the legacy bare payload. The usability checks and readers look
    # at top-level keys (``compression``, ``ranked_confounders``, ...)
    # that the envelope nests under ``results``.
    variance = unwrap_envelope(variance)
    voice_distance = unwrap_envelope(voice_distance)
    paragraph = unwrap_envelope(paragraph)
    discourse = unwrap_envelope(discourse)
    agency = unwrap_envelope(agency)
    punctuation = unwrap_envelope(punctuation)
    stance = unwrap_envelope(stance)
    function_grammar = unwrap_envelope(function_grammar)
    confounder = unwrap_envelope(confounder)
    gi = unwrap_envelope(gi)
    target_length = _read_target_length(target_text, variance, paragraph)
    baseline_size = _read_baseline_size(
        variance=variance,
        voice_distance=voice_distance,
        paragraph=paragraph,
        discourse=discourse,
        agency=agency,
        punctuation=punctuation,
        stance=stance,
        function_grammar=function_grammar,
    )
    register_match_strength = _read_register_match_strength(voice_distance)
    strip_ratio = _read_strip_ratio(variance)
    impostor_pool_size, impostor_pool_basis = _read_impostor_pool(gi)
    # 1.37.1 — only count a confounder diagnosis as available
    # when the JSON has the recognized shape (ranked_confounders).
    has_conf = _has_usable_confounder_diagnosis(confounder)
    # 1.37.1 — count only audit surfaces that are usable (recognized
    # shape, not flagged unavailable). Pre-1.37.1 any non-None
    # dict counted, so 5 failed payloads could promote to
    # forensic_adjacent.
    n_surfaces = _count_audit_surfaces(
        variance=variance,
        voice_distance=voice_distance,
        paragraph=paragraph,
        discourse=discourse,
        agency=agency,
        punctuation=punctuation,
        stance=stance,
        function_grammar=function_grammar,
    )

    posture_result = evaluate_evidentiary_posture(
        target_length=target_length,
        baseline_size=baseline_size,
        register_match_strength=register_match_strength,
        strip_ratio=strip_ratio,
        impostor_pool_size=impostor_pool_size,
        impostor_pool_basis=impostor_pool_basis,
        n_audit_surfaces=n_surfaces,
        has_confounder_diagnosis=has_conf,
        has_pre_edit_version=has_pre_edit_version,
        has_known_author=has_known_author,
        declared_use_case=declared_use_case,
    )

    return {
        "task_surface": TASK_SURFACE,
        "tool": TOOL_NAME,
        "version": SCRIPT_VERSION,
        **posture_result,
        "inputs_used": {
            "variance": variance is not None,
            "voice_distance": voice_distance is not None,
            "paragraph": paragraph is not None,
            "discourse": discourse is not None,
            "agency": agency is not None,
            "punctuation": punctuation is not None,
            "stance": stance is not None,
            "function_grammar": function_grammar is not None,
            "confounder": confounder is not None,
            "gi": gi is not None,
            "target_text": target_text is not None,
        },
    }


# --- Markdown rendering ----------------------------------------


def _claim_license(report: dict[str, Any]) -> ClaimLicense:
    posture = report.get("posture", "unknown")
    return ClaimLicense(
        task_surface=TASK_SURFACE,
        licenses=(
            "An *Evidentiary Posture* label drawn from a fixed "
            "five-tier ladder: revision_only, exploratory_"
            "comparison, internal_triage, research_grade_"
            "validation, forensic_adjacent_nondispositive. The "
            "label answers what use the framework's outputs are "
            "entitled for, given the evidence supplied."
        ),
        does_not_license=(
            "A numerical confidence score. The framework refuses "
            "to compress evidentiary status into a number that "
            "could be used in disciplinary, accusatory, or legal "
            "contexts. The label is qualitative; the rationale "
            "enumerates which evidence supports the level. Even "
            "the highest posture (forensic_adjacent_nondispositive) "
            "REFUSES dispositive authorship claims; forensic-grade "
            "use requires human review, due process, and out-of-"
            "framework corroborating evidence."
        ),
        comparison_set={
            "posture": posture,
            "n_findings": len(report.get("findings", [])),
            "inputs_used": ", ".join(
                k for k, v in report.get("inputs_used", {}).items()
                if v
            ) or "(none)",
        },
        additional_caveats=[
            "Posture rules are heuristic. The thresholds (200 / "
            "500 / 2,000 words; 5 / 20 baseline files; 5 impostor "
            "writers) are calibration-pending; treat the label as "
            "a discipline cue, not a calibrated risk metric.",
            "User-declared use case caps the posture but does not "
            "promote it. A user declaring `forensic_adjacent` can "
            "still receive a `revision_only` label if the evidence "
            "doesn't support the higher level.",
            "The gate degrades gracefully — fewer inputs lower the "
            "posture toward `revision_only` rather than committing "
            "to a higher level on insufficient evidence.",
        ],
    )


def _claim_license_block(report: dict[str, Any]) -> str:
    return _claim_license(report).render_block().rstrip()


def build_audit_payload(
    report: dict[str, Any],
    *,
    target_path: Any,
) -> dict[str, Any]:
    """Wrap evidentiary_conditions_gate report in the schema_version
    1.0 envelope per ``internal/SPEC_output_schema_unification.md``.
    """
    metadata_keys = {"task_surface", "tool", "version"}
    results_payload = {
        k: v for k, v in report.items() if k not in metadata_keys
    }
    return build_output(
        task_surface=TASK_SURFACE,
        tool=TOOL_NAME,
        version=SCRIPT_VERSION,
        target_path=target_path,
        target_words=0,
        baseline=None,
        results=results_payload,
        claim_license=_claim_license(report),
    )


def render_report(report: dict[str, Any]) -> str:
    posture = report.get("posture", "unknown")
    label = report.get("posture_label", "")
    findings = report.get("findings", [])
    inputs = report.get("inputs_used", {})

    lines: list[str] = [
        "# Evidentiary Conditions Gate",
        "",
        f"**Task surface:** `{TASK_SURFACE}`",
        f"**Tool:** `{TOOL_NAME}` v{SCRIPT_VERSION}",
        "",
        f"## Posture: `{posture}`",
        "",
        label,
        "",
    ]

    inputs_list = [k for k, v in inputs.items() if v]
    if inputs_list:
        lines.append(f"**Inputs supplied:** {', '.join(inputs_list)}")
    else:
        lines.append("**Inputs supplied:** _(none — posture is informationless)_")
    lines.append("")

    if findings:
        lines.append("## Findings")
        lines.append("")
        lines.append(
            "Each finding records an indicator that *capped* the "
            "posture below the maximum level. Together they "
            "explain why this run lands at this posture."
        )
        lines.append("")
        for f in findings:
            lines.append(
                f"- **{f['indicator']}** = `{f['value']}` "
                f"({f['effect']}): {f['reason']}"
            )
        lines.append("")
    else:
        lines.append("## Findings")
        lines.append("")
        lines.append(
            "_No caps fired — every indicator either supported the "
            "posture or was unevaluated. (This rarely happens "
            "outside trivial inputs; check that real audits were "
            "supplied.)_"
        )
        lines.append("")

    indicators = report.get("indicators", {})
    lines.append("## Indicator values")
    lines.append("")
    lines.append("| indicator | value |")
    lines.append("|---|---|")
    for k, v in indicators.items():
        lines.append(f"| {k} | `{v}` |")
    lines.append("")

    lines.append(_claim_license_block(report))
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# --- CLI -------------------------------------------------------


def _read_json_or_none(path: str | None) -> dict[str, Any] | None:
    """Load an optional input JSON. Same hardened semantics as
    confounder_audit (1.34.2): None for missing flag, raises for
    user-supplied bad path."""
    if path is None:
        return None
    if not path:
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


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="evidentiary_conditions_gate.py",
        description=(
            "Front-door evidentiary-posture gate. Reads existing "
            "audit JSON outputs and emits a qualitative label "
            "(revision_only / exploratory_comparison / internal_"
            "triage / research_grade_validation / forensic_"
            "adjacent_nondispositive) answering what use the "
            "framework's outputs are entitled for. Not a "
            "numerical confidence score."
        ),
    )
    p.add_argument("--variance-json")
    p.add_argument("--voice-distance-json")
    p.add_argument("--paragraph-json")
    p.add_argument("--discourse-json")
    p.add_argument("--agency-json")
    p.add_argument("--punctuation-json")
    p.add_argument("--stance-json")
    p.add_argument("--function-grammar-json")
    p.add_argument("--confounder-json")
    p.add_argument("--gi-json")
    p.add_argument(
        "--target-text",
        help="Path to target text. Used for length and "
             "contamination-ratio indicators when other inputs "
             "don't supply them.",
    )
    p.add_argument(
        "--has-pre-edit", action="store_true",
        help="Declare that a pre-edit version of the target is "
             "available. Required for forensic_adjacent posture.",
    )
    p.add_argument(
        "--has-known-author", action="store_true",
        help="Declare that the author is known and confirmed. "
             "Alternative to --has-pre-edit for forensic_adjacent.",
    )
    p.add_argument(
        "--use-case",
        choices=POSTURES,
        help="Declared user purpose. Caps the posture (a user "
             "declaring `revision_only` won't get a higher label "
             "even if evidence supports it).",
    )
    p.add_argument("--json", action="store_true")
    p.add_argument("--out")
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
            "agency": _read_json_or_none(args.agency_json),
            "punctuation": _read_json_or_none(args.punctuation_json),
            "stance": _read_json_or_none(args.stance_json),
            "function_grammar": _read_json_or_none(args.function_grammar_json),
            "confounder": _read_json_or_none(args.confounder_json),
            "gi": _read_json_or_none(args.gi_json),
        }
    except (FileNotFoundError, ValueError) as exc:
        sys.stderr.write(f"Input error: {exc}\n")
        return 2

    target_text: str | None = None
    if args.target_text:
        tp = Path(args.target_text).expanduser()
        if not tp.is_file():
            sys.stderr.write(
                f"--target-text not found: {args.target_text}\n"
            )
            return 2
        target_text = tp.read_text(encoding="utf-8", errors="ignore")

    report = gate(
        target_text=target_text,
        has_pre_edit_version=args.has_pre_edit,
        has_known_author=args.has_known_author,
        declared_use_case=args.use_case,
        **inputs,
    )

    if args.json:
        target_path = (
            args.variance_json or args.voice_distance_json
            or args.paragraph_json or args.discourse_json
            or args.confounder_json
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
