#!/usr/bin/env python3
"""check_packaging_migration.py — packaging-migration anchor gate.

Per `specs/svp-packaging-conversion.md` §1 ("Root resolution before
moves"): before a plugin-runtime module moves into `scripts/setec/`,
every `__file__`-relative anchor it (or any other plugin-runtime
module) defines must be either converted to `setec.paths` or listed in
the single exemptions file
(`plugins/setec-voiceprint/packaging_migration_exemptions.yaml`) with
`path`, `symbol`, `reason`, `owner`, `introduced_sha`, and
`removal_phase`.

Scope: this AST-scans plugin-RUNTIME source only — everything under
`plugins/setec-voiceprint/scripts/` EXCEPT `scripts/tests/` (test
files are not runtime anchors; they get their own pytest-bootstrap
codemod) and the exact resolver `scripts/setec/paths.py`, whose own
`__file__` anchor is intrinsic. Other relocated `setec/` modules remain
visible to the migration gate.

`tools/` scripts are a different job (they resolve the REPOSITORY
root, never the plugin root — see the spec's "Tools do not move"
note) and are covered by a separate, narrower check in this same tool:
every `tools/*.py` module-level `REPO_ROOT` assignment must be exactly
`Path(__file__).resolve().parents[1]` (tools/ sits one level under the
repo root; a different depth would silently resolve the wrong
directory).

Exit codes:

    0 — every anchor is exempted (or none found)
    1 — an anchor is missing from the exemptions file, or an
        exemption is malformed/stale
    2 — internal error (this checker does not depend on a merge
        base; that failure mode belongs to gates that diff against
        origin/main, e.g. `check_layering.py --strict`)

Usage:

    python3 tools/check_packaging_migration.py            # gate (CI)
    python3 tools/check_packaging_migration.py --seed      # (re)write
                                                            # the exemptions
                                                            # file from the
                                                            # current tree
    python3 tools/check_packaging_migration.py --json
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "setec-voiceprint"
SCRIPTS_ROOT = PLUGIN_ROOT / "scripts"
TOOLS_ROOT = REPO_ROOT / "tools"
EXEMPTIONS_PATH = PLUGIN_ROOT / "packaging_migration_exemptions.yaml"

sys.path.insert(0, str(REPO_ROOT / "tools"))
from _console import enable_utf8_stdio  # noqa: E402

# Directories under scripts/ that are NOT plugin-runtime anchors for this
# gate's purpose.
_EXCLUDED_DIR_PARTS = {"tests", "__pycache__"}
_RESOLVER_REL_PATH = Path("setec/paths.py")
_KNOWN_DUPLICATE_ANCHORS = {}

# Removal-phase classification, per specs/svp-packaging-conversion.md's
# phase table. Anything not explicitly listed defaults to P4 (whole-surface
# relocation, family by family) — the catch-all for L2 capability-bearing
# modules and their support scripts (oracle/, runners/, test_data/ fixture
# generators). This is a documented default, not a narrative count: the
# `--seed` regeneration always re-derives it from the live tree.
_L0_MODULES = {"output_schema.py", "claim_license.py", "capabilities.py"}
# Required P2/P3 launcher bootstraps: runpy does not supply scripts/ on sys.path.
# These concrete moves are not a general license for new anchors.
_P2_BOOTSTRAP_ANCHORS = {
    ("plugins/setec-voiceprint/scripts/" + name, "_SCRIPT_DIR")
    for name in _L0_MODULES
}
_P3_BOOTSTRAP_ANCHORS = {
    ("plugins/setec-voiceprint/scripts/diveye_signals.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/passage_source_population_commitment.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/passage_lineage_crosswalk.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/passage_tokenizer_v1.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/rank_space_signals.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/stylometry_distance.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/paragraph_parser.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argument_feature_schema.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/narrative_feature_schema.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/cross_doc_consistency_schema.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argument_certainty_calibration_schema.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/narrative_longform_segment.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/storyscope_polarity_contract.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/preprocessing.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/verbatim_cover.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/segmentation_feature_lens.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/agd_move_scan_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argquality_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argument_certainty_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argument_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/cross_doc_consistency_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/fallacy_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/judge_backends.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/narrative_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/position_pair_register_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/warrant_judge.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/atomic_publish.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/embedding_backend.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/embeddings.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/passage_remediation_projection.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/pool_guard.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/shingle_dedup_checkpoint.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/shingle_dedup_io.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/shingle_dedup_validate.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/surprisal_backend.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/windows_descriptor_io.py", "_SCRIPT_DIR"),
}
# Fleet claim #125 (merge 8bfe5ba): four permanent P3 aliases and seven
# existing repo-baseline anchors relocated into core. Exact keys only;
# the ghost-row check still requires every listed anchor to exist.
_P3_RELOCATION_ANCHORS = {
    ("plugins/setec-voiceprint/scripts/argument_register_baselines.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/concreteness.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/register_taxonomy.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/register_typical_baselines.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/setec/core/argument_register_baselines.py", "_REPO_ROOT"),
    ("plugins/setec-voiceprint/scripts/setec/core/argument_register_baselines.py", "_DEFAULT_YAML_PATH"),
    ("plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py", "_REPO_ROOT"),
    ("plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py", "_DEFAULT_YAML_PATH"),
    ("plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py", "path"),
    ("plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py", "data"),
    ("plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py", "baselines"),
}
_L1_MODULES = {"stylometry_distance.py"}
_P4_BOOTSTRAP_ANCHORS = {
    ("plugins/setec-voiceprint/scripts/external_mirror/workflow.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/phrase_overuse_profile.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/meaning_preservation.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/period_lm_contrast.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/image_conjunction.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/apply_owner_corrections.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/normalize_author_registry.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/prepare_author_document_adapter.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/gmail_locator_map.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/reconstructibility_probe_set.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/compose_imessage_review_bursts.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/passage_consumer_authority.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/fetch_brysbaert.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/external_mirror/build_prompts.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/external_mirror/compute_distances.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/_mirror_gate.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/adversarial_fixtures.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/gen_contract_fixtures.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/oracle/setec_to_stylo.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/test_data/acquisition_gmail_fixture/build_fixture.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/test_data/acquisition_imessage_fixture/build_fixture.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/test_data/pdf_inventory_fixture/_make_fixtures.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/oracle/compare.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/evidence_pack.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/explain.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/acquisition_core.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/external_mirror/compose_evidence_pack.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/surprisal_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/controls_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/function_word_grammar_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/draft_history_analysis.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/known_editor_profile.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/before_after_restoration.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/semantic_preservation_check.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/semantic_trajectory_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/voice_validation_harness.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/voice_drift_tracker.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/generate_voice_report.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/adversarial_robustness_card.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/fairness_dialect_guardrails.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/length_bootstrap.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/check_corpus.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/acquire_corpus_template.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/s5_distance.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/voice_distance.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/voice_profile.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/pdf_extract.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/pdf_inventory.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/acquire_manuscript.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/acquire_magazine.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/acquire_epub.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/acquire_blogger_takeout.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/acquire_blog.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/kicker_density.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/prestige_metaphor.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/aesthetic_authority_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/gecscore_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/specdetect_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/structural_shuffle_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/sliding_window_heatmap.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/voice_verifier.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/voice_fingerprint.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/author_corpus_export.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/calibration/pan_replay.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/calibration/shard_runner.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/calibration/calibration_survey.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/replication/train_xgboost.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/variance_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/manuscript_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/register_classifier.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/calibration_drift_monitor.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/phraseological_signature_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/evidentiary_conditions_gate.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/baseline_discovery.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/construction_signature_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/bigram_diff.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/manuscript_bigram_diff.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/confounder_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/agency_abstraction_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/stance_modality_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/idiolect_detector.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/style_vectorizer.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/corpus_novelty_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/cross_doc_novelty_profile.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/distinct_diversity_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/homogeneity_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/originality_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/skeleton_overlap_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/verbatim_mosaic_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/crosslingual_voice_distance.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/dialogue_voice_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/narratorial_distance_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/productive_roughness_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/sound_texture_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/compression_edit_distance_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/cosine_explanation.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/embedding_attribution.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/calibration/paraphrase_ladder.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/calibration/paraphrase_robustness.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/dependency_distance_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/edit_magnitude_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/rewriting_invariance_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/biber_features.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/conformal_gate.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/register_sweep.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/triage_agreement.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/validation_harness.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/setec_run_set.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/surface_disagreement_resolver.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/manifest_validator.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/house_style_decomposition.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/aic_pattern_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argmove_profile.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/nonprose_sweep.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/within_doc_segmentation.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/model_family_attribution.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/lambdag_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/discourse_move_signature.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/watermark_probe.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/function_word_adjacency_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/pov_voice_profile.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/rank_turbulence_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/general_imposters.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/rank_space_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/binoculars_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/binoculars_calibrate.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/fast_detect_curvature.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/tocsin_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/intrinsic_dimension_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/dependency_check.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/mimicry_cosplay_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/document_layout_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/formulaicity_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/reference_ecology_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/cross_doc_argument_consistency.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/position_pair_register.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argquality_dimension_profile.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argument_certainty_calibration.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/agd_move_scan.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/enthymeme_gapflag.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/fallacy_scan.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/warrant_probe.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/punctuation_cadence_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/paragraph_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/repetition_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/manuscript_repetition_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/chapter_distinctiveness_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/narrative_decision_audit.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/narrative_decision_long_form.py", "_SCRIPT_DIR"),
    ("plugins/setec-voiceprint/scripts/argument_decision_audit.py", "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_courtlistener.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_everycrsreport.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_gmail_sent.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_govinfo_chrg.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_govinfo_gaoreports.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_imessage_sent.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_imessage_sent_atomic.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_mirrulations.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_openalex_core.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_pdf_urls.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquire_stackexchange.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquisition_sources/build_opengrants_zenodo_source_list.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/acquisition_sources/build_tanner_source_list.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/near_dup_dedup.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/passage_remediation.py', "_SCRIPT_DIR"),
    ('plugins/setec-voiceprint/scripts/shingle_dedup.py', "_SCRIPT_DIR"),
}
# Exact intrinsic producer-byte anchors authorized by reviewed relocation scopes.
_P4_RELOCATION_ANCHORS = {
    ("plugins/setec-voiceprint/scripts/setec/surfaces/reconstructibility_probe_set.py", "source"),
    ("plugins/setec-voiceprint/scripts/setec/surfaces/reconstructibility_probe_set.py", "relative"),
    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "authority"),
    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "total"),
    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "checkpoint_binding_sha256"),
    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "builder_path"),
    ("plugins/setec-voiceprint/scripts/setec/external_mirror/build_prompts.py", "resolved_tool_path"),
    ("plugins/setec-voiceprint/scripts/setec/external_mirror/build_prompts.py", "manifest"),
    ("plugins/setec-voiceprint/scripts/setec/surfaces/s5_distance.py", "<inline>"),
    ("plugins/setec-voiceprint/scripts/setec/surfaces/author_corpus_export.py", "<inline>"),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/acquire_gmail_sent.py', '<inline>'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'SCRIPT_DIR'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'blob'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'commitment'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'commitment_bytes'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'committed_script'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'payloads'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'receipt'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'repository'),
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'revision'),
}
# setec_run.py is an explicit generated-shim exclusion (spec §2): it keeps a
# dedicated hand-written launcher and is not covered by the four-template
# generator. Its own anchors are grouped with the P2 L0 batch as the nearest
# named milestone; ASSUMPTION flagged in the build report (no phase is
# spelled out for it explicitly in the spec).
_SETEC_RUN = "setec_run.py"


def _phase_for(rel_path: str) -> str:
    name = Path(rel_path).name
    if name in _L0_MODULES or name == _SETEC_RUN:
        return "P2"
    if name in _L1_MODULES:
        return "P3"
    return "P4"


# Hand-reviewed exceptions where the default "P4, will convert to
# setec.paths" disposition would be DISHONEST — the anchor cannot become
# a setec.paths call, ever, for a structural reason named in `reason`.
# `removal_phase: "not-applicable"` says so explicitly instead of
# promising a conversion that will never happen. The argument-baseline pair was
# named directly in build-review P1 finding #5 ("hand-review the two rows
# with impossible removal plans ... give each an honest reason and a real
# disposition").
_MANUAL_DISPOSITIONS: dict[tuple[str, str], dict[str, str]] = {
    ("plugins/setec-voiceprint/scripts/setec/surfaces/author_corpus_export.py", "<inline>"): {"removal_phase": "not-applicable", "reason": 'Actual executing package bytes are the exporter producer revision; stale receipt, smoke, and configuration bindings remain refused.'},
    ("plugins/setec-voiceprint/scripts/rank_space_signals.py", "_SCRIPT_DIR"): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; detached "
            "runpy does not put scripts/ on sys.path, and setec.paths cannot "
            "be imported before setec."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/atomic_publish.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/embedding_backend.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/embeddings.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/passage_remediation_projection.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/pool_guard.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/shingle_dedup_checkpoint.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/shingle_dedup_io.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/shingle_dedup_validate.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/surprisal_backend.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/windows_descriptor_io.py",
        "_SCRIPT_DIR",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility-launcher bootstrap; runpy does "
            "not put scripts/ on sys.path, and setec.paths cannot be imported "
            "before setec. Standing exception, not data-path migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/core/argument_register_baselines.py",
        "_REPO_ROOT",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "_REPO_ROOT = Path(__file__).resolve().parents[5] reaches the "
            "REPOSITORY root specifically to find the shared top-level "
            "baselines/ directory (baselines/argument_register_baselines.yaml), "
            "which lives OUTSIDE plugins/setec-voiceprint/ entirely. "
            "setec.paths.find_plugin_root() resolves only the PLUGIN root by "
            "design and cannot reach a repo-root sibling directory. Not "
            "convertible without relocating baselines/ into the plugin (a "
            "data-ownership decision outside this packaging spec's scope) — "
            "SETEC_BASELINES_DIR is the documented env-var override already "
            "shipped for exactly this case. Standing exception, not migration "
            "debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/core/argument_register_baselines.py",
        "_DEFAULT_YAML_PATH",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Derived from _REPO_ROOT (repo-root baselines/ path) — same "
            "disposition: not convertible to setec.paths, see _REPO_ROOT's "
            "row."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py",
        "_REPO_ROOT",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "_REPO_ROOT = Path(__file__).resolve().parents[5] reaches the "
            "repository root to find baselines/register_typical.yaml, outside "
            "plugins/setec-voiceprint/. setec.paths resolves plugin data and "
            "cannot resolve this repo-root sibling without changing data "
            "ownership. The existing yaml_path override remains available. "
            "Standing repo-YAML exception, not migration debt."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py",
        "_DEFAULT_YAML_PATH",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Derived from _REPO_ROOT for baselines/register_typical.yaml; "
            "same standing repo-YAML disposition as _REPO_ROOT."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py",
        "path",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Selects the caller's yaml_path or _DEFAULT_YAML_PATH; retains "
            "the standing repo-YAML default described by _REPO_ROOT."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py",
        "data",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Parsed YAML loaded through path, retained by the existing anchor "
            "scanner's dependency closure; same standing repo-YAML disposition, "
            "not a separate plugin data location."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/core/register_typical_baselines.py",
        "baselines",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Extracts register_typical_baselines from data, retained by the "
            "existing anchor scanner's dependency closure; same standing "
            "repo-YAML disposition, not a separate plugin data location."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py",
        "revision",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Path(__file__) here is passed to "
            "source_commitment.committed_producer_identity(script=Path(__file__)) "
            "as a SELF-REFERENTIAL provenance stamp — it identifies THIS "
            "script's own file for content-commitment hashing (git revision + "
            "blob OID + committed script bytes), not a stay-put data-path "
            "lookup. setec.paths resolves plugin-relative DATA locations; "
            "swapping this anchor for a setec.paths call would change WHAT "
            "gets hashed (the plugin root's identity instead of this script's), "
            "which is a semantic change this packaging spec explicitly forbids "
            "(no production behavior changes). Standing exception."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py",
        "blob",
    ): {
        "removal_phase": "not-applicable",
        "reason": "Same tuple-unpacking assignment as 'revision' — see that row.",
    },
    (
        "plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py",
        "committed_script",
    ): {
        "removal_phase": "not-applicable",
        "reason": "Same tuple-unpacking assignment as 'revision' — see that row.",
    },
    (
        "plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py",
        "commitment",
    ): {
        "removal_phase": "not-applicable",
        "reason": (
            "Downstream of 'revision'/'blob'/'committed_script' "
            "(source_commitment.build_commitment(producer_revision=revision, "
            "producer_blob_oid=blob, producer_script_bytes=committed_script, ...)) "
            "— part of the same self-referential content-commitment chain "
            "rooted in Path(__file__) as this script's own identity. Same "
            "disposition, see 'revision'."
        ),
    },
    (
        "plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py",
        "commitment_bytes",
    ): {
        "removal_phase": "not-applicable",
        "reason": "Downstream of 'commitment' — same self-referential chain, see 'revision'.",
    },
    (
        "plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py",
        "receipt",
    ): {
        "removal_phase": "not-applicable",
        "reason": "Downstream of 'commitment'/'commitment_bytes' — same self-referential chain, see 'revision'.",
    },
    (
        "plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py",
        "payloads",
    ): {
        "removal_phase": "not-applicable",
        "reason": "Downstream of 'commitment_bytes'/'receipt' — same self-referential chain, see 'revision'.",
    },
    ('plugins/setec-voiceprint/scripts/setec/surfaces/acquire_gmail_sent.py', '<inline>'): {"removal_phase": "not-applicable", "reason": 'Actual executing package bytes are the Gmail extraction identity; stale approval bindings remain refused.'},
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'SCRIPT_DIR'): {"removal_phase": "not-applicable", "reason": 'Actual package directory discovers the Git repository for strict committed-producer identity; dirty or uncommitted package bytes remain refused.'},
    ('plugins/setec-voiceprint/scripts/setec/surfaces/near_dup_dedup.py', 'repository'): {"removal_phase": "not-applicable", "reason": 'Actual package directory discovers the Git repository for strict committed-producer identity; dirty or uncommitted package bytes remain refused.'},
    ("plugins/setec-voiceprint/scripts/setec/surfaces/reconstructibility_probe_set.py", "source"): {
        "removal_phase": "not-applicable",
        "reason": "Actual executing package source is hashed for committed-builder identity; hashing the historical launcher would bind the wrong bytes.",
    },
    ("plugins/setec-voiceprint/scripts/setec/surfaces/reconstructibility_probe_set.py", "relative"): {
        "removal_phase": "not-applicable",
        "reason": "Actual package source path is checked against the Git index for strict producer identity; untracked, dirty or changed source remains refused.",
    },

    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "builder_path"): {
        "removal_phase": "not-applicable",
        "reason": "Actual executing package builder bytes are profile-bound; the historical launcher must not substitute its identity. Checked reads retain missing, symlink, size and stability refusals.",
    },

    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "authority"): {
        "removal_phase": "not-applicable",
        "reason": "Scanner-derived value from the checked executing-builder/profile binding; no additional resource lookup or scripts-root substitution is permitted.",
    },
    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "total"): {
        "removal_phase": "not-applicable",
        "reason": "Scanner-derived value from the checked executing-builder/profile binding; no additional resource lookup or scripts-root substitution is permitted.",
    },
    ("plugins/setec-voiceprint/scripts/setec/surfaces/passage_consumer_authority.py", "checkpoint_binding_sha256"): {
        "removal_phase": "not-applicable",
        "reason": "Scanner-derived value from the checked executing-builder/profile binding; no additional resource lookup or scripts-root substitution is permitted.",
    },

    ("plugins/setec-voiceprint/scripts/setec/external_mirror/build_prompts.py", "resolved_tool_path"): {
        "removal_phase": "not-applicable",
        "reason": "Actual prompt-builder source path or explicit caller override supplies its provenance digest; the historical launcher must not replace default identity.",
    },
    ("plugins/setec-voiceprint/scripts/setec/external_mirror/build_prompts.py", "manifest"): {
        "removal_phase": "not-applicable",
        "reason": "Derived prompt manifest records the actual builder path and digest or explicit override; this is intrinsic provenance, not a data-root lookup.",
    },

}


for _bootstrap_key in _P3_BOOTSTRAP_ANCHORS | _P4_BOOTSTRAP_ANCHORS:
    _MANUAL_DISPOSITIONS.setdefault(_bootstrap_key, {
        "removal_phase": "not-applicable",
        "reason": (
            "Permanent schema-1.x compatibility alias bootstrap; runpy does not "
            "put scripts/ on sys.path, and setec.paths cannot be imported before setec."
        ),
    })


# ---------- anchor discovery ----------------------------------------


@dataclass
class Anchor:
    path: str       # repo-relative posix path
    symbol: str      # assigned name, or "<inline>"
    lineno: int
    expr: str        # unparsed RHS (or enclosing statement for inline)


def _is_excluded(path: Path) -> bool:
    return (
        path == _RESOLVER_REL_PATH
        or any(part in _EXCLUDED_DIR_PARTS for part in path.parts)
    )


def find_runtime_scripts() -> list[Path]:
    out = []
    for p in SCRIPTS_ROOT.rglob("*.py"):
        rel = p.relative_to(SCRIPTS_ROOT)
        if _is_excluded(rel):
            continue
        out.append(p)
    return sorted(out)


def _contains_file_dunder(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id == "__file__":
            return True
    return False


def _is_path_alias_expr(node: ast.AST, anchor_names: set[str]) -> bool:
    """Whether ``node`` derives a path from a visible anchor.

    Enclosing-scope propagation is deliberately narrower than the historical
    same-scope closure: merely passing an anchor to an arbitrary function does
    not make that function's return value a path alias.  This still recognizes
    the path-building forms the migration ratchet owns.
    """
    if isinstance(node, ast.Name):
        return node.id in anchor_names
    if isinstance(node, (ast.Attribute, ast.Subscript)):
        return _is_path_alias_expr(node.value, anchor_names)
    if isinstance(node, ast.BinOp):
        return (
            _is_path_alias_expr(node.left, anchor_names)
            or _is_path_alias_expr(node.right, anchor_names)
        )
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute):
            if _is_path_alias_expr(node.func.value, anchor_names):
                return True
            # Join-style constructors carry the anchor in an ARGUMENT,
            # not the receiver: `os.path.join(root, ...)`,
            # `anything.joinpath(root, ...)`.
            if node.func.attr in ("join", "joinpath"):
                return any(
                    _is_path_alias_expr(arg, anchor_names) for arg in node.args
                )
            return False
        if isinstance(node.func, ast.Name) and node.func.id in ("Path", "str"):
            # `Path(root, ...)` / `str(root / ...)` — a stringified
            # path derived from an anchor is still that anchor's alias.
            return any(_is_path_alias_expr(arg, anchor_names) for arg in node.args)
        return False
    if isinstance(node, ast.JoinedStr):
        # f-string path building: f"{root}/data" derives from `root`.
        return any(
            _is_path_alias_expr(value.value, anchor_names)
            for value in node.values
            if isinstance(value, ast.FormattedValue)
        )
    return False


def _line_range(node: ast.AST) -> range:
    lo = node.lineno
    hi = getattr(node, "end_lineno", None) or lo
    return range(lo, hi + 1)


_SCOPE_BOUNDARY = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _flatten_scope_statements(body: list[ast.stmt]) -> list[ast.stmt]:
    """Every statement reachable from `body` WITHOUT crossing into a
    nested function/class scope — expands `if`/`for`/`while`/`with`/
    `try` (which do NOT introduce a new Python scope) but returns a
    nested `FunctionDef`/`AsyncFunctionDef`/`ClassDef` as a leaf,
    unexpanded (it is a separate scope, handled on its own pass)."""
    out: list[ast.stmt] = []
    for stmt in body:
        out.append(stmt)
        if isinstance(stmt, _SCOPE_BOUNDARY):
            continue
        if isinstance(stmt, ast.If):
            out.extend(_flatten_scope_statements(stmt.body))
            out.extend(_flatten_scope_statements(stmt.orelse))
        elif isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
            out.extend(_flatten_scope_statements(stmt.body))
            out.extend(_flatten_scope_statements(stmt.orelse))
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            out.extend(_flatten_scope_statements(stmt.body))
        elif isinstance(stmt, ast.Try):
            out.extend(_flatten_scope_statements(stmt.body))
            for handler in stmt.handlers:
                out.extend(_flatten_scope_statements(handler.body))
            out.extend(_flatten_scope_statements(stmt.orelse))
            out.extend(_flatten_scope_statements(stmt.finalbody))
    return out


def _assign_targets(stmt: ast.stmt) -> tuple[list[str], ast.AST] | None:
    """`(target_names, value_node)` for a statement that binds one or
    more names to a single RHS expression — `ast.Assign` (including
    chained `a = b = value` and tuple/list-unpacking targets
    `a, b = value`) and `ast.AnnAssign` (`a: Path = value`, skipped
    when it's annotation-only with no `value`). Returns None for
    anything else."""
    if isinstance(stmt, ast.Assign):
        names: list[str] = []
        for tgt in stmt.targets:
            names.extend(_names_in_target(tgt))
        if names:
            return names, stmt.value
        return None
    if isinstance(stmt, ast.AnnAssign):
        if stmt.value is None:
            return None
        names = _names_in_target(stmt.target)
        if names:
            return names, stmt.value
        return None
    return None


def _names_in_target(target: ast.expr) -> list[str]:
    """Every bound name in an assignment target, including tuple/list
    unpacking (`a, (b, c) = value`) — each unpacked name is treated as
    a potential anchor when the shared RHS contains `__file__`; this is
    conservative (a real per-element split isn't attempted) but tuple-
    unpacked `__file__` anchors are not a pattern this codebase uses,
    so the conservative-inclusion cost is theoretical."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        out: list[str] = []
        for elt in target.elts:
            out.extend(_names_in_target(elt))
        return out
    return []


def _scope_anchors(
    stmts: list[ast.stmt], visible_names: set[str],
    broad_visible_names: set[str] | None = None,
    allowed_duplicates: dict[str, tuple[int, ...]] | None = None,
) -> dict[str, ast.stmt]:
    """Anchors found within ONE scope's own flattened statement list.
    `visible_names` are names already known-anchor at an ENCLOSING
    (module) scope — legitimately visible to a function body per
    Python's scoping rules, so a local alias that reads one (`def f():
    here = SCRIPT_DIR / "x"`) is still correctly recognized — WITHOUT
    conflating a same-named but semantically unrelated local in a
    DIFFERENT function (the scope-blindness bug: the previous
    implementation ran this closure over an ast.walk() of the WHOLE
    file, so a coincidental name match between two unrelated local
    variables in two different functions was treated as a derivation
    — the exact defect build-review's "86 of 371 rows are non-anchors
    from function-local name collisions" finding named)."""
    local_assigns = [
        (names, value, stmt)
        for stmt in stmts
        for result in [_assign_targets(stmt)]
        if result is not None
        for names, value in [result]
    ]

    known: dict[str, ast.stmt] = {}
    for names, value, stmt in local_assigns:
        if _contains_file_dunder(value):
            for name in names:
                if name in known and known[name] is not stmt and (
                    allowed_duplicates or {}
                ).get(name) != (known[name].lineno, stmt.lineno):
                    raise ValueError(
                        f"duplicate anchor symbol {name!r} at lines "
                        f"{known[name].lineno} and {stmt.lineno}; remove the "
                        "redundant binding or give it a distinct name"
                    )
                known[name] = stmt

    changed = True
    while changed:
        changed = False
        for names, value, stmt in local_assigns:
            if all(n in known for n in names):
                continue
            loaded = {
                n.id for n in ast.walk(value)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
            }
            if (
                loaded & (known.keys() | (broad_visible_names or set()))
                or _is_path_alias_expr(value, visible_names)
            ):
                for name in names:
                    if name in known and known[name] is not stmt and (
                        allowed_duplicates or {}
                    ).get(name) != (known[name].lineno, stmt.lineno):
                        raise ValueError(
                            f"duplicate anchor symbol {name!r} at lines "
                            f"{known[name].lineno} and {stmt.lineno}; remove "
                            "the redundant binding or give it a distinct name"
                        )
                    known[name] = stmt
                changed = True
    return known


def find_anchors_in_file(path: Path) -> list[Anchor]:
    """Every `__file__`-relative anchor in `path`: a module- or
    function-scope assignment (`Assign` or `AnnAssign`, including
    tuple-unpacking and chained targets) whose RHS contains `__file__`
    (directly, or via a chain of `.parent`/`.parents[...]`/`.with_name`/
    calls), PLUS the closure of "helper alias" assignments derived from
    an already-known anchor symbol (`Y = X.parent`, `Y = X.with_name(...)`,
    etc.) — matching the spec's "chained `with_name`, and helper aliases"
    language. The closure is SCOPE-AWARE: it runs once for the module
    body and once per function/class body, never conflating two
    same-named but unrelated local variables in different functions. A
    `__file__` reference that appears outside any simple assignment
    (used inline in a call/expression) is recorded once at its
    enclosing statement, symbol `"<inline>"`.
    """
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []
    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError:
        return []

    rel = path.relative_to(REPO_ROOT).as_posix()
    allowed_duplicates = {
        symbol: lines
        for (known_path, symbol), lines in _KNOWN_DUPLICATE_ANCHORS.items()
        if known_path == rel
    }

    module_stmts = _flatten_scope_statements(tree.body)
    module_known = _scope_anchors(
        module_stmts, visible_names=set(),
        allowed_duplicates=allowed_duplicates,
    )

    all_known: dict[str, ast.stmt] = dict(module_known)
    covered_nodes: list[ast.stmt] = list(module_known.values())

    def visit_nested_scopes(
        body: list[ast.stmt], visible_names: set[str],
        broad_visible_names: set[str],
    ) -> None:
        scope_stmts = _flatten_scope_statements(body)
        local_known = _scope_anchors(
            scope_stmts, visible_names=visible_names,
            broad_visible_names=broad_visible_names,
            allowed_duplicates=allowed_duplicates,
        )
        for name, stmt in local_known.items():
            if name in all_known and all_known[name] is not stmt and (
                allowed_duplicates.get(name)
                != (all_known[name].lineno, stmt.lineno)
            ):
                raise ValueError(
                    f"{rel}: duplicate anchor symbol {name!r} at lines "
                    f"{all_known[name].lineno} and {stmt.lineno}; one "
                    "(path, symbol) exemption must not cover two bindings"
                )
            all_known[name] = stmt
            covered_nodes.append(stmt)
        nested_visible = visible_names | set(local_known)
        for stmt in scope_stmts:
            if isinstance(stmt, _SCOPE_BOUNDARY):
                visit_nested_scopes(
                    stmt.body, nested_visible, broad_visible_names,
                )

    for stmt in module_stmts:
        if isinstance(stmt, _SCOPE_BOUNDARY):
            visit_nested_scopes(
                stmt.body, set(module_known), set(module_known),
            )

    anchors = [
        Anchor(
            path=rel,
            symbol=name,
            lineno=stmt.lineno,
            expr=ast.unparse(stmt),
        )
        for name, stmt in all_known.items()
    ]

    # Inline (non-assignment) __file__ uses: any Name('__file__') not
    # covered by a line already claimed by a known anchor statement.
    covered_lines: set[int] = set()
    for stmt in covered_nodes:
        covered_lines |= set(_line_range(stmt))

    inline_lines: set[int] = set()
    for sub in ast.walk(tree):
        if (
            isinstance(sub, ast.Name)
            and sub.id == "__file__"
            and getattr(sub, "lineno", None) not in covered_lines
        ):
            inline_lines.add(sub.lineno)

    for lineno in sorted(inline_lines):
        anchors.append(
            Anchor(path=rel, symbol="<inline>", lineno=lineno, expr="__file__")
        )

    return anchors


def find_all_anchors() -> list[Anchor]:
    out: list[Anchor] = []
    for path in find_runtime_scripts():
        out.extend(find_anchors_in_file(path))
    return out


# ---------- tools/ REPO_ROOT depth check -----------------------------


@dataclass
class ToolRootViolation:
    path: str
    detail: str


def check_tools_repo_root() -> list[ToolRootViolation]:
    """Every `tools/*.py` module-level `REPO_ROOT` assignment must be
    exactly `Path(__file__).resolve().parents[1]` — tools/ sits one
    level under the repo root, so any other depth silently resolves the
    wrong directory. Tools are NOT plugin-runtime and must never adopt
    `setec.paths` (that would resolve the plugin root, not the repo
    root) — this check exists to catch exactly that class of mistake."""
    violations: list[ToolRootViolation] = []
    for path in sorted(TOOLS_ROOT.glob("*.py")):
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except (UnicodeDecodeError, SyntaxError):
            continue
        rel = path.relative_to(REPO_ROOT).as_posix()
        # Flattened module scope, not bare tree.body: a conditional
        # module-scope assignment (`if ...: REPO_ROOT = ...`) is still a
        # module-level REPO_ROOT binding and must meet the same shape.
        # Nested function/class scopes stay excluded (separate scopes).
        for node in _flatten_scope_statements(tree.body):
            assigned = _assign_targets(node)
            if assigned is None:
                continue
            names, value = assigned
            if "REPO_ROOT" not in names:
                continue
            expr = ast.unparse(value)
            if names != ["REPO_ROOT"] or expr != "Path(__file__).resolve().parents[1]":
                violations.append(ToolRootViolation(
                    path=rel,
                    detail=(
                        f"REPO_ROOT assignment targets {names!r} with "
                        f"{expr!r} at line {node.lineno}; "
                        f"expected exactly "
                        f"'Path(__file__).resolve().parents[1]' "
                        f"(tools/ is one level under the repo root)"
                    ),
                ))
    return violations


# ---------- exemptions file -------------------------------------------


def _load_yaml():
    try:
        import yaml  # type: ignore
        return yaml
    except ImportError as exc:
        raise ImportError(
            "check_packaging_migration.py requires PyYAML "
            "(`pip install pyyaml`)"
        ) from exc


REQUIRED_EXEMPTION_FIELDS = (
    "path", "symbol", "reason", "owner", "introduced_sha", "removal_phase",
)


def load_exemptions(path: Path | None = None) -> list[dict[str, Any]]:
    # Live global lookup at call time, not a def-time-bound default — so a
    # test that monkeypatches EXEMPTIONS_PATH is honored by a no-arg call.
    if path is None:
        path = EXEMPTIONS_PATH
    if not path.exists():
        return []
    yaml = _load_yaml()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or "exemptions" not in data:
        raise ValueError(
            f"{path}: expected a mapping with a top-level `exemptions` list"
        )
    rows = data["exemptions"]
    if not isinstance(rows, list):
        raise ValueError(f"{path}: `exemptions` must be a list")
    return rows


def _exemption_key(row: dict[str, Any]) -> tuple[str, str]:
    return (row.get("path"), row.get("symbol"))


def validate_exemption_rows(rows: list[dict[str, Any]]) -> list[str]:
    """Shape-check every row: all six required fields present and
    non-empty, plus `removal_phase` in the legal vocabulary."""
    problems: list[str] = []
    # "not-applicable" is a real, honest disposition — a hand-reviewed
    # anchor that structurally CANNOT become a setec.paths call (see
    # _MANUAL_DISPOSITIONS) — never a default; every "not-applicable" row
    # must justify itself in `reason`, and this validator doesn't relax
    # that requirement.
    legal_phases = {"P2", "P3", "P4", "P5", "not-applicable"}
    seen: set[tuple[str, str]] = set()
    for i, row in enumerate(rows):
        where = f"exemptions[{i}]"
        if not isinstance(row, dict):
            problems.append(f"{where}: not a mapping")
            continue
        for f in REQUIRED_EXEMPTION_FIELDS:
            if not row.get(f):
                problems.append(f"{where} ({row.get('path')}): missing/empty `{f}`")
        phase = row.get("removal_phase")
        if phase is not None and phase not in legal_phases:
            problems.append(
                f"{where} ({row.get('path')}): removal_phase {phase!r} not "
                f"in {sorted(legal_phases)}"
            )
        key = _exemption_key(row)
        if key in seen:
            problems.append(f"{where}: duplicate exemption for {key}")
        seen.add(key)
    return problems


# ---------- CLI --------------------------------------------------------


def cmd_seed(args: argparse.Namespace) -> int:
    """(Re)write the exemptions file from the current tree: one row per
    anchor found, `--check`-friendly (every found anchor gets an
    exemption, so a fresh `--seed` always makes the gate pass). This is
    the mechanism the spec's "the single ... exemptions file" is
    maintained by — it is generated from source, never hand-typed, so it
    can never silently go stale relative to a narrative count."""
    yaml = _load_yaml()
    anchors = find_all_anchors()
    base_sha = args.introduced_sha

    # Group by (path, symbol) — the exemption key. A file can carry more
    # than one inline (unassigned) __file__ reference, which all share the
    # synthetic symbol "<inline>"; one exemption row covers all of them
    # (the check matches on (path, symbol), not per-line), so merge their
    # line numbers into one reason string rather than emitting duplicate
    # rows with a colliding key.
    grouped: dict[tuple[str, str], list[Anchor]] = {}
    for a in anchors:
        grouped.setdefault((a.path, a.symbol), []).append(a)

    rows = []
    for (path, symbol), group in grouped.items():
        linenos = ", ".join(str(a.lineno) for a in sorted(
            group, key=lambda a: a.lineno
        ))
        plural = "s" if len(group) > 1 else ""
        override = _MANUAL_DISPOSITIONS.get((path, symbol))
        if override is not None:
            reason = override["reason"]
            removal_phase = override["removal_phase"]
        else:
            reason = (
                f"pending relocation ({_phase_for(path)}); anchor "
                f"`{symbol}` at line{plural} {linenos} not yet converted to "
                f"setec.paths (P1 lands no production moves)"
            )
            removal_phase = _phase_for(path)
        rows.append({
            "path": path,
            "symbol": symbol,
            "reason": reason,
            "owner": "packaging",
            "introduced_sha": base_sha,
            "removal_phase": removal_phase,
        })
    rows.sort(key=lambda r: (r["path"], r["symbol"]))

    # Preserve any OTHER top-level key already committed in this file --
    # e.g. `layer_exemptions:`, owned by tools/check_layering.py, which
    # documents its rows in the SAME file per
    # specs/svp-packaging-conversion.md §4 ("Layer exemptions use the same
    # migration-exemptions file"). A naive overwrite here would silently
    # discard that section on the next `--seed` run of THIS tool.
    extra: dict[str, Any] = {}
    if EXEMPTIONS_PATH.exists():
        try:
            existing = yaml.safe_load(EXEMPTIONS_PATH.read_text(encoding="utf-8")) or {}
        except Exception:
            existing = {}
        if isinstance(existing, dict):
            extra = {
                k: v for k, v in existing.items()
                if k not in ("schema_version", "exemptions")
            }

    doc = {
        "schema_version": 1,
        "exemptions": rows,
        **extra,
    }
    EXEMPTIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with EXEMPTIONS_PATH.open("w", encoding="utf-8") as fh:
        fh.write(
            "# packaging_migration_exemptions.yaml — the single exemptions "
            "file for tools/check_packaging_migration.py\n"
            "#\n"
            "# Per specs/svp-packaging-conversion.md §1: every "
            "__file__-relative anchor in plugin-runtime code under\n"
            "# plugins/setec-voiceprint/scripts/ (excluding scripts/tests/ "
            "and exact scripts/setec/paths.py) is either converted to\n"
            "# setec.paths or listed here with path, symbol, reason, owner, "
            "introduced_sha, and removal_phase.\n"
            "#\n"
            "# Regenerate with: python3 tools/check_packaging_migration.py "
            "--seed --introduced-sha <sha>\n"
            "# Then hand-review the diff before committing — a `--seed` run "
            "makes every CURRENT anchor exempt; it does not\n"
            "# decide whether a NEW anchor introduced by an unrelated PR "
            "should be. Removing a row (as its module's owning\n"
            "# phase lands and converts it to setec.paths) is the ratchet: "
            "exemptions only shrink from here.\n"
        )
        yaml.safe_dump(doc, fh, sort_keys=False, default_flow_style=False)
    print(f"Wrote {len(rows)} exemption row(s) to {EXEMPTIONS_PATH}")
    return 0


class MigrationCheckError(RuntimeError):
    """Internal error (exit 2) — e.g. the merge base is unavailable."""


def _run_git(args: list[str]) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise MigrationCheckError(
            f"git {' '.join(args)} failed (exit {proc.returncode}): "
            f"{proc.stderr.strip()}"
        )
    return proc.stdout


def _merge_base(base_ref: str) -> str:
    try:
        return _run_git(["merge-base", "HEAD", base_ref]).strip()
    except MigrationCheckError as exc:
        raise MigrationCheckError(
            f"could not resolve a merge base against {base_ref!r}: {exc}"
        ) from exc


def _exemptions_file_at(sha: str) -> list[dict[str, Any]] | None:
    """The exemptions file's rows as committed at `sha`, or None if the
    file didn't exist there yet (this PR's own situation — nothing to
    ratchet against)."""
    rel = EXEMPTIONS_PATH.relative_to(REPO_ROOT).as_posix()
    proc = subprocess.run(
        ["git", "show", f"{sha}:{rel}"],
        cwd=REPO_ROOT, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return None
    yaml = _load_yaml()
    doc = yaml.safe_load(proc.stdout) or {}
    rows = doc.get("exemptions")
    return rows if isinstance(rows, list) else []


def check_ghost_rows(
    rows: list[dict[str, Any]], anchors: list[Anchor],
) -> list[str]:
    """`--strict` only: every committed exemption row must correspond to
    a REAL, currently-found anchor. A "ghost" row — one that names a
    path/symbol the scanner doesn't (or no longer) find — is either
    stale cruft from a conversion that forgot to delete its row, or a
    pre-authorization for a change that was never actually made either
    way, not something the file should silently carry forever."""
    anchor_keys = {(a.path, a.symbol) for a in anchors}
    problems = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = _exemption_key(row)
        if key not in anchor_keys:
            problems.append(
                f"{row.get('path')}: symbol {row.get('symbol')!r} has a "
                f"committed exemption row but no matching anchor was found "
                f"— a ghost/expired row. Delete it (the anchor was "
                f"converted or the file/symbol no longer exists) or rerun "
                f"--seed to reconcile."
            )
    return problems


def check_ratchet(base_sha: str) -> list[str]:
    """`--strict` only: exemptions may only SHRINK once committed — the
    same "existing exceptional edges may only disappear; new edges are
    errors" ratchet spec §4 describes for the layering allowlist. A row
    present in the CANDIDATE file but absent from the file as committed
    at the merge base is a new addition; that is only legitimate for a
    brand-new file (this file didn't exist there at all — nothing to
    ratchet against, matching THIS spec's own P1 commit). Once the file
    exists at a merge base, its row set at HEAD must be a SUBSET of the
    merge-base row set, apart from the exact P2/P3/P4 launcher and baseline-family
    relocation anchors. Their existence is still checked by the ghost-row gate."""
    old_rows = _exemptions_file_at(base_sha)
    if old_rows is None:
        return []
    old_keys = {
        (r.get("path"), r.get("symbol")) for r in old_rows if isinstance(r, dict)
    }
    try:
        new_rows = load_exemptions()
    except (ValueError, ImportError):
        return []  # already reported by the caller's own load_exemptions() call
    new_keys = {
        (r.get("path"), r.get("symbol")) for r in new_rows if isinstance(r, dict)
    }
    added = sorted(new_keys - old_keys - _P2_BOOTSTRAP_ANCHORS - _P3_BOOTSTRAP_ANCHORS - _P3_RELOCATION_ANCHORS - _P4_BOOTSTRAP_ANCHORS - _P4_RELOCATION_ANCHORS)
    if not added:
        return []
    return [
        f"{path}: symbol {symbol!r} is a NEW exemption row not present in "
        f"{EXEMPTIONS_PATH.name} at the merge base {base_sha} — exemptions "
        f"only shrink once committed; a genuinely new __file__ anchor in "
        f"new code should be written against setec.paths from the start, "
        f"never added to this file"
        for path, symbol in added
    ]


def cmd_check(args: argparse.Namespace) -> int:
    try:
        anchors = find_all_anchors()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    try:
        rows = load_exemptions()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ImportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    shape_problems = validate_exemption_rows(rows)
    exempted = {_exemption_key(r) for r in rows if isinstance(r, dict)}

    unexempted = [
        a for a in anchors if (a.path, a.symbol) not in exempted
    ]

    tool_violations = check_tools_repo_root()

    strict_problems: list[str] = []
    if args.strict:
        strict_problems.extend(check_ghost_rows(rows, anchors))
        try:
            base_sha = _merge_base(args.base_ref)
        except MigrationCheckError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        strict_problems.extend(check_ratchet(base_sha))

    passed = (
        not shape_problems and not unexempted and not tool_violations
        and not strict_problems
    )

    if args.json:
        print(json.dumps({
            "passed": passed,
            "scanned_anchors": len(anchors),
            "exemption_rows": len(rows),
            "unexempted": [
                {"path": a.path, "symbol": a.symbol, "lineno": a.lineno}
                for a in unexempted
            ],
            "exemption_shape_problems": shape_problems,
            "tool_repo_root_violations": [
                {"path": v.path, "detail": v.detail} for v in tool_violations
            ],
            "strict_problems": strict_problems,
        }, indent=2))
        return 0 if passed else 1

    print(
        f"Scanned {len(anchors)} plugin-runtime anchor(s); "
        f"{len(rows)} exemption row(s) on file."
        + (" (--strict)" if args.strict else "")
    )
    if passed:
        print("Every anchor is exempted; tools/ REPO_ROOT depths check out. ✔")
        return 0

    if unexempted:
        print(f"\n{len(unexempted)} anchor(s) missing from {EXEMPTIONS_PATH}:\n")
        for a in unexempted:
            print(f"  {a.path}:{a.lineno} symbol={a.symbol!r}  ({a.expr})")
    if shape_problems:
        print(f"\n{len(shape_problems)} exemption-file shape problem(s):\n")
        for p in shape_problems:
            print(f"  {p}")
    if tool_violations:
        print(f"\n{len(tool_violations)} tools/ REPO_ROOT depth violation(s):\n")
        for v in tool_violations:
            print(f"  {v.path}: {v.detail}")
    if strict_problems:
        print(f"\n{len(strict_problems)} --strict violation(s):\n")
        for p in strict_problems:
            print(f"  {p}")
    return 1


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(
        description=(
            "Gate every plugin-runtime __file__-relative anchor against "
            "the single packaging_migration_exemptions.yaml file."
        ),
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--seed", action="store_true",
        help="(Re)write the exemptions file from the current tree.",
    )
    parser.add_argument(
        "--introduced-sha", default="unknown",
        help="Base SHA recorded on freshly-seeded rows (--seed only).",
    )
    parser.add_argument(
        "--strict", action="store_true",
        help=(
            "Also reject a ghost/expired exemption row (no matching "
            "current anchor) and enforce the merge-base ratchet "
            "(exemptions may only shrink once committed)."
        ),
    )
    parser.add_argument(
        "--base-ref", default="origin/main",
        help="Ref to compute the merge base against (--strict only).",
    )
    args = parser.parse_args(argv)

    if args.seed:
        return cmd_seed(args)
    return cmd_check(args)


if __name__ == "__main__":
    sys.exit(main())
