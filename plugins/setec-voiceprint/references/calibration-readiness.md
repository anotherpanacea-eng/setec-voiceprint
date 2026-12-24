# Calibration & readiness: building your own runway

This guide answers one question for a user who does **not** have the maintainer's
private baseline corpora: *for each capability in the package, what does it need
to run, what corpus do I have to bring myself, and how far can I trust the output
before I calibrate?*

It complements two README sections you should read alongside it:
[Calibration costs](../../../README.md#calibration-costs) (disk / time / memory /
GPU for re-deriving thresholds) and
[Personal baselines](../../../README.md#personal-baselines) (what a workable
baseline looks like). This document is the per-capability *readiness matrix* plus
the recipe for assembling the corpus the framework deliberately does not ship.

The readiness table below is **generated from `capabilities.d/`** so it cannot
drift from the code; the prose around it is hand-maintained.

## The framework ships methodology, not thresholds

SETEC refuses the single "is this AI" verdict, and it deliberately does **not**
ship anchored thresholds derived from a labeled corpus as framework defaults
(the "Stylometry to the people" posture; see
[Why no verdict](../../../README.md#why-no-verdict) and
`scripts/calibration/PROVENANCE.md`). The load-bearing artifact is the
*methodology* — the signals, the claim-license discipline, the validation
harness — not the numbers. Calibration moves into the user's hands, not a
vendor's.

The practical consequence: out of the box most capabilities give you
**measurements**, and the *trust* you can place in any banding depends on what
comparison corpus you supply. A draft scored against nothing is a curiosity; a
draft scored against the writer's own register-matched prior work is evidence.

The maintainer's private corpora (`ai-prose-baselines-private/`, personal
baselines, impostor pools) are **never** shipped from this repo. What ships is
the tooling and the recipe for building your own.

## Your runway: three inputs you supply

Most of the distance between "installed" and "useful" is corpus, not code. There
are three inputs, in rough order of how often they matter:

1. **A register-matched personal baseline** — the writer's own prior prose in the
   target register. This is the single strongest diagnostic surface SETEC
   supports. A minimum-viable baseline is **3–5 files of 3,000+ words each** in
   the relevant register; more is better, and date-tagged pre-AI work is best for
   smoothing diagnosis. Voice-coherence tools want more (`voice_distance` ≥20K
   words, `idiolect_detector` ≥50K). Assembly walkthrough:
   `scripts/calibration/PROVENANCE_TEMPLATE.md`; per-register compilation notes:
   `baselines/*/README.md`.

2. **An impostor pool** (optional) — plausible *other* writers in the same
   register, for the General Imposters attribution test (`general_imposters.py`).
   Without impostors, a voiceprint over-attributes register and topic to
   identity. Project Gutenberg, PAN authorship corpora, or your own
   register-matched collection all work.

3. **A labeled human/AI corpus** (only if you want calibrated thresholds) — feeds
   `validation_harness.py` to turn provisional bands into FPR/TPR at a stated
   operating point. You can fetch openly-licensed benchmarks
   (`scripts/calibration/fetch_raid.py`, `fetch_mage.py`) or label your own.
   `manifest_validator.py` gates the manifest before any sweep.

You do not need all three to start. The readiness table's "What you supply"
column tells you the minimum per capability.

## Readiness levels

Every capability carries a calibration `status` in the manifest. Here is what
each licenses before you bring your own labeled corpus:

- **Heuristic (uncalibrated)** — shipped, not yet calibrated. Output surfaces
  *candidates*, not scores. Useful for triage; never for a verdict.
- **Empirical (provisional)** — runs immediately, but any banding is
  local-experimentation grade and PROVISIONAL until you calibrate against your
  own corpus. Trust the *measurements*, not the band labels.
- **Literature-anchored** — close to a published condition out of the box; usable
  as evidence. The operating point for *your* corpus is still uncalibrated.
- **Calibrated** — ships with corpus-tested FPR/TPR at a stated operating point.

## Readiness matrix

<!-- BEGIN GENERATED: tools/gen_calibration_readiness.py — do not edit by hand -->

_Generated from `capabilities.d/` (schema 0.4.0) by `tools/gen_calibration_readiness.py`. Do not edit this region by hand._

### Evidence surfaces (run on a draft)

| Capability | Readiness | Runs without your corpus? | What you supply | Packages | Hardware | Length floor |
|---|---|---|---|---|---|---|
| `variance_audit` | Empirical (provisional) | Yes | register-matched personal baseline corpus (optional) | stdlib; opt: spacy, sklearn, sentence_transformers, textstat, nltk, numpy, transformers | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 200 |
| `voice_distance` | Empirical (provisional) | No | register-matched personal baseline corpus (≥20K words) (required) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | 2000 |
| `idiolect_detector` | Empirical (provisional) | No | register-matched personal baseline (or a reference manifest) (≥50K words) (required) | req: scipy; opt: nltk | CPU / stdlib (+ optional spaCy model) | 20000 |
| `aic_pattern_audit` | Heuristic (uncalibrated) | Yes | register-matched personal baseline corpus (optional) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | 400 |
| `binoculars_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: transformers, torch | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 50 |
| `narrative_decision_audit` | Literature-anchored | Yes | pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 2000 |
| `aesthetic_authority_audit` | Heuristic (uncalibrated) | Yes | input (required); optional flags --register, --kicker-baseline, --ic-baseline, --pm-baseline, --t1, --t2, --t3, --word-limit, --no-wordnet, --out (see --help) (optional) | req: spacy; opt: nltk | CPU + spaCy model | — |
| `agd_move_scan` | Heuristic (uncalibrated) | Yes | --judge (required); pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 120 |
| `agency_abstraction_audit` | Heuristic (uncalibrated) | Yes | input (required); register-matched personal baseline corpus (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `argmove_profile` | Empirical (provisional) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `argquality_dimension_profile` | Literature-anchored | Yes | --judge (required); pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 120 |
| `argument_certainty_calibration` | Heuristic (uncalibrated) | Yes | --target (required); pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 50 |
| `argument_decision_audit` | Literature-anchored | Yes | register-matched personal baseline corpus (optional); pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 300 |
| `before_after_restoration` | Heuristic (uncalibrated) | Yes | --packet-json or at least one variance, bigram or voice before/after flag; a comparison needs both halves of a pair, and one half alone lists nothing, without a warning (required); --before-variance-json and --after-variance-json (optional); --before-bigram-json and --after-bigram-json (optional); --before-voice-json and --after-voice-json (optional); --before-idiolect-json and --revised-text (phrase survival, see the limits); --after-idiolect-json and --original-text are accepted but change no verdict, difference or survival result (optional); --packet-json (names the targets; this plugin has no tool that writes one), --diff-only (optional); --out (Markdown), --json-out (JSON) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `biber_features` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: torch, transformers | CPU (+ optional power-ups) | 150 |
| `bigram_diff` | Heuristic (uncalibrated) | Yes | target (required); supply --cluster-dir or --cluster-files (required); optional flags --cluster-mode, --top, --min-count, --smoothing-alpha, --json, --out (see --help) (optional) | req: spacy | CPU + spaCy model | — |
| `binoculars_calibrate` | Operational tooling (calibration N/A) | No | manifest (required); optional flags --scorer, --observer, --scorer-revision, --observer-revision, --surprisal-dtype, --positive-statuses, --negative-statuses, --score-version, --fpr-target, --target-tpr, --max-entries, --max-entries-seed, --out, --out-md, --scores-cache, --resume, --cache-flush-every, --progress-every (see --help) (optional) | req: transformers, torch | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | — |
| `book_scale_coherence_audit` | Heuristic (uncalibrated) | Yes | register-matched personal baseline (or a reference manifest) (optional) | stdlib; opt: tiktoken, sentence_transformers, numpy | CPU / stdlib (+ optional spaCy model) | 750 |
| `chapter_distinctiveness_audit` | Heuristic (uncalibrated) | Yes | manuscript or --chapter-dir (required); optional flags --chapter-pattern, --anchors, --top-per-chapter, --min-count, --min-word-len, --cluster-window, --min-ratio, --include-function-words, --json, --out (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `compression_edit_distance_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 50 |
| `construction_signature_audit` | Heuristic (uncalibrated) | Yes | target (required); register-matched personal baseline corpus (optional) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | — |
| `controls_audit` | Heuristic (uncalibrated) | No | --questioned (required); register-matched personal baseline corpus (required); optional flags --negative-control, --positive-control, --use, --split, --register, --persona, --ai-status, --strip-rules, --strip-aggressive, --strip-masking, --allow-non-prose, --json, --out (see --help) (optional) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | — |
| `corpus_novelty_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 24 |
| `cosine_explanation` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: transformers, numpy | CPU (+ optional power-ups) | 0 |
| `cross_doc_argument_consistency` | Heuristic (uncalibrated) | No | register-matched personal baseline (or a reference manifest) (required); --focal (required); pre-computed judge feature manifest (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | 50 |
| `cross_doc_novelty_profile` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 100 |
| `crosslingual_voice_distance` | Heuristic (uncalibrated) | No | register-matched personal baseline corpus (required); --lang language code shared by target and corpus (provenance) (required); --encoder muar opt-in (default OFF); adds a learned mUAR cosine block BESIDE the parser-free distance (does NOT replace delta, does NOT relax the --lang cross-language refusal). Lazily imports transformers + voice_fingerprint only on this flag. (optional) | stdlib; opt: transformers | CPU / stdlib (+ optional spaCy model) | 500 |
| `dependency_distance_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: spacy | CPU / stdlib (+ optional spaCy model) | 150 |
| `dialogue_voice_audit` | Heuristic (uncalibrated) | Yes | register-matched personal baseline corpus (optional) | req: spacy | CPU + spaCy model | 2000 |
| `discourse_move_signature` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `distinct_diversity_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 15 |
| `document_layout_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `edit_magnitude_audit` | Heuristic (uncalibrated) | Yes | operator-calibrated model (--model PATH) (optional) | req: transformers, torch | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 100 |
| `embedding_attribution` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: transformers, numpy | CPU (+ optional power-ups) | 0 |
| `enthymeme_gapflag` | Literature-anchored | Yes | --target (required) | stdlib | CPU / stdlib (+ optional spaCy model) | 120 |
| `external_mirror_workflow` | Heuristic (uncalibrated) | Yes | subcommand (prepare, status or score) (required); prepare needs the target text file; status and score need the run directory (required); optional flags --runs-root, --run-id, --families, --windows, --context, --continuation, --positioning, --positions, --context-grid, --genre-descriptor (prepare); --json (status); --embedding-alias, --metrics (score) (see each subcommand's --help) (optional) | req: sentence_transformers; opt: sklearn, spacy | CPU (+ optional power-ups) | — |
| `fallacy_scan` | Literature-anchored | Yes | --judge (required); pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 120 |
| `fast_detect_curvature` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: transformers, torch | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 50 |
| `formulaicity_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `function_word_adjacency_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 250 |
| `function_word_grammar_audit` | Heuristic (uncalibrated) | Yes | input (required); register-matched personal baseline corpus (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `gecscore_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: language_tool_python, transformers, torch | CPU / stdlib (+ optional spaCy model) | 50 |
| `general_imposters` | Literature-anchored | No | --manifest labeled corpus (required); --target (required); --candidate-persona (required) | req: scipy | CPU / stdlib (+ optional spaCy model) | — |
| `generate_voice_report` | Heuristic (uncalibrated) | Yes | --voice-profile (required); --author-name (required); --corpus-label (required); optional flags --voice-drift, --idiolect-n1, --idiolect-n2, --idiolect-n3, --comparison-drift, --register, --ai-disclosure, --control-writer-name, --cv-ceiling, --out, --allow-public-output (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `homogeneity_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: numpy | CPU / stdlib (+ optional spaCy model) | 15 |
| `house_style_decomposition` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: torch | CPU / stdlib (+ optional spaCy model) | 300 |
| `intrinsic_dimension_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: transformers, torch, numpy, scipy | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 500 |
| `kicker_density` | Heuristic (uncalibrated) | Yes | input (required); optional flags --word-limit, --baseline, --baseline-source, --force-regex, --out (see --help) (optional) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | — |
| `lambdag_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: spacy | CPU / stdlib (+ optional spaCy model) | 150 |
| `lapd_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: transformers, torch | CPU or MPS with sequential fp32 loading by default, CUDA optional. Smaller pairs require about 1.44 GB (smollm2_360m) or 1.98 GB (qwen25_0_5b) on disk. OLMo-2-1B simultaneous fp32 weights alone require about 11.1 GiB. | — |
| `manuscript_audit` | Empirical (provisional) | Yes | register-matched personal baseline corpus (optional) | stdlib; opt: spacy, sklearn, sentence_transformers, textstat, nltk, numpy | CPU / stdlib (+ optional spaCy model) | 200 |
| `manuscript_bigram_diff` | Heuristic (uncalibrated) | Yes | corpus A (--corpus-a-dir or --corpus-a-files) (required); corpus B (--corpus-b-dir or --corpus-b-files) (required); optional flags --label-a, --label-b, --aggregation, --top, --min-count, --smoothing-alpha, --json, --out (see --help) (optional) | req: spacy | CPU + spaCy model | — |
| `manuscript_repetition_audit` | Heuristic (uncalibrated) | No | manuscript or --chapter-dir (required); register-matched personal baseline corpus (required); optional flags --chapter-pattern, --anchors, --top-dispersed, --top-concentrated, --top-per-chapter, --min-dispersed-chapters, --min-count, --min-word-len, --cluster-window, --min-ratio, --include-function-words, --json, --out (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `meaning_preservation` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: mutual-implication-score, sentence-transformers | CPU (+ optional power-ups) | 5 |
| `mimicry_cosplay_audit` | Heuristic (uncalibrated) | Yes | --target (required) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `model_family_attribution` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | 50 |
| `narrative_decision_long_form` | experimental | Yes | pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 25001 |
| `narratorial_distance_audit` | Heuristic (uncalibrated) | Yes | --verb-lexicon to override the perception/cognition verb set (optional) | req: spacy | CPU + spaCy model | 1500 |
| `originality_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 24 |
| `paragraph_audit` | Heuristic (uncalibrated) | Yes | input (required); register-matched personal baseline corpus (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `period_lm_contrast` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: torch, transformers | GPU with ~30 GB or more (two 13B models in bf16, loaded one at a time, ~26 GB of weights each on disk); model-free with precomputed bpb | 15 |
| `period_ruler` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: torch, transformers, spacy | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 15 |
| `phrase_overuse_profile` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `phraseological_signature_audit` | Heuristic (uncalibrated) | No | target (required); register-matched personal baseline corpus (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `position_pair_register` | Literature-anchored | Yes | pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 300 |
| `pov_voice_profile` | Heuristic (uncalibrated) | No | --manifest labeled corpus (required) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | 3000 |
| `prestige_metaphor` | Heuristic (uncalibrated) | Yes | input (required); optional flags --t1, --t2, --t3, --no-wordnet, --baseline, --baseline-source, --out (see --help) (optional) | req: spacy; opt: nltk | CPU + spaCy model | — |
| `productive_roughness_audit` | Heuristic (uncalibrated) | No | register-matched personal baseline corpus (required) | req: spacy | CPU + spaCy model | 1000 |
| `punctuation_cadence_audit` | Heuristic (uncalibrated) | No | register-matched personal baseline corpus (required) | stdlib | CPU / stdlib (+ optional spaCy model) | 2000 |
| `rank_space_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: transformers, torch | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 50 |
| `rank_turbulence_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 200 |
| `reference_ecology_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `repetition_audit` | Heuristic (uncalibrated) | No | register-matched personal baseline corpus (required) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `rewriting_invariance_audit` | Heuristic (uncalibrated) | Yes | --judge MODEL (operator-supplied LLM model id used to rewrite) (required); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 50 |
| `s5_distance` | Empirical (provisional) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `semantic_preservation_check` | Heuristic (uncalibrated) | Yes | --before (required); --after (required); optional flags --category, --keep-quotes, --ai-status, --json, --out (see --help) (optional) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | — |
| `semantic_trajectory_audit` | Heuristic (uncalibrated) | Yes | source (required); optional flags --model, --revision, --dtype, --device, --window-strategy, --window-size, --baseline, --json, --out, --markdown-out (see --help) (optional) | req: sentence_transformers; opt: numpy | CPU (+ optional power-ups) | — |
| `shard_runner` | Operational tooling (calibration N/A) | No | subcommand (shard, work, aggregate, status, verify, pause-all, terminate-all, kill-all, sweep-stale, resolve-conflict) (required); --run-id; shard also needs --source-manifest (required); optional flags --task (shard defaults to calibration_survey), --base-dir, --shard-size, --shard-count, --stratify, --shuffle-seed, --workers, --time-window, --fpr-target, --no-sync-state (see each subcommand's --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `skeleton_overlap_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 24 |
| `sliding_window_heatmap` | Heuristic (uncalibrated) | Yes | variance_audit windows (raw block or JSON envelope). (required); --in, --out, --json-out, --allow-public-output (see --help). (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `sound_texture_audit` | Heuristic (uncalibrated) | Yes | register-matched personal baseline corpus (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `specdetect_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: transformers, torch; opt: numpy | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 50 |
| `stance_modality_audit` | Heuristic (uncalibrated) | Yes | input (required); register-matched personal baseline corpus (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `structural_shuffle_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | req: transformers, torch | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | 50 |
| `style_vectorizer` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | 500 |
| `surprisal_audit` | Heuristic (uncalibrated) | Yes | input (required); optional flags --model, --revision, --surprisal-dtype, --sliding-window, --window-size, --stride, --top-k, --json, --out (see --help) (optional) | req: transformers, torch | CPU works (slow); GPU recommended; ~0.6–2 GB model weights on disk | — |
| `text_distortion_distance` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `tocsin_audit` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib; opt: transformers, torch, numpy | CPU / stdlib (+ optional spaCy model) | 200 |
| `verbatim_mosaic_audit` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 24 |
| `voice_drift_tracker` | Heuristic (uncalibrated) | No | register-matched personal baseline corpus (required); optional flags --date-pattern, --use, --period-granularity, --period-boundaries, --min-docs-per-period, --top-drifting, --top-stable, --out, --json-out, --feature-cache, --allow-public-output (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `voice_fingerprint` | Empirical (provisional) | Yes | register-matched personal baseline corpus (optional) | req: transformers; opt: sentence_transformers | CPU (+ optional power-ups) | 500 |
| `voice_profile` | Empirical (provisional) | No | register-matched personal baseline corpus (required) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | 2000 |
| `voice_verifier` | Literature-anchored | No | --manifest labeled corpus (required); --query (required); --reference (required); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | — |
| `warrant_probe` | Literature-anchored | Yes | --judge (required); pre-computed judge feature manifest (optional); LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 120 |
| `watermark_probe` | Literature-anchored | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `within_doc_segmentation` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 30 |
| `zero_shot_provenance_read` | Heuristic (uncalibrated) | Yes | LLM API access (key + per-call cost) (required) | stdlib | No local GPU; LLM API access (network + key + per-call cost) | 25 |

### Runway & calibration tooling

| Capability | Readiness | Runs without your corpus? | What you supply | Packages | Hardware | Length floor |
|---|---|---|---|---|---|---|
| `validation_harness` | Empirical (provisional) | No | labeled human/AI corpus + `corpus_manifest.jsonl` (required) | stdlib; opt: sklearn, statsmodels | CPU / stdlib (+ optional spaCy model) | — |
| `manifest_validator` | Empirical (provisional) | No | a `corpus_manifest.jsonl` to validate (required) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `dependency_check` | Heuristic (uncalibrated) | Yes | nothing (introspects your local environment) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | — |
| `acquire_blog` | Operational tooling (calibration N/A) | Yes | url (required); --register (required); supply --impostor-for and --consent-status in the default impostor bucket (enforced after parsing, before any fetch; not needed with --bucket validation) (required); optional flags --substack / --wordpress / --html-archive / --wayback, --archive-pattern, --content-selector, --persona, --author, --register-match, --topic-match, --era, --bucket, --ai-status, --notes-composite, --notes-description, --since/--until, --max-posts, --rate-limit, --user-agent, --dry-run, --output-dir, --emit-manifest, --out, --allow-public-output, --allow-non-prose, --strip-rules, --strip-aggressive (see --help) (optional) | req: requests, feedparser, bs4, lxml; opt: trafilatura | CPU + network | — |
| `acquire_blogger_takeout` | Operational tooling (calibration N/A) | Yes | takeout_path (required); --persona (required); --author (required); --impostor-for (required); --register (required); --consent-status (required); optional flags --since/--until, --min-words, --max-posts, --include-comments, --dry-run, --output-dir, --emit-manifest, --out (see --help) (optional) | req: bs4, lxml | CPU + local I/O | 250 |
| `acquire_courtlistener` | Operational tooling (calibration N/A) | Yes | CourtListener v4 REST API (Token header auth) (required) | req: requests | CPU + network | 3000 |
| `acquire_epub` | Operational tooling (calibration N/A) | No | source (required); --register (required); --consent-status (required); supply --impostor-for (impostor mode) or --persona (identity_baseline mode) (required); optional flags --persona, --impostor-for, --corpus-role, --ai-status, --segment, --min-words, --languages, --since/--until, --max-items, --dry-run, --output-dir, --emit-manifest, --out (see --help) (optional) | req: bs4, lxml | CPU + local I/O | 500 |
| `acquire_everycrsreport` | Operational tooling (calibration N/A) | Yes | EveryCRSReport reports.csv URL (default https://www.everycrsreport.com/reports.csv) (required) | req: bs4, lxml, requests | CPU + network | 1500 |
| `acquire_gmail_sent` | Operational tooling (calibration N/A) | Yes | local Google Takeout mail export (.mbox); selection is From == --own-address AND X-Gmail-Labels carries the --sent-label-token (required) | req: bs4, lxml | CPU + local I/O | 40 |
| `acquire_govinfo_chrg` | Operational tooling (calibration N/A) | Yes | GovInfo published service (collection CHRG) via the api.data.gov API (required) | req: bs4, lxml, requests | CPU + network | 1500 |
| `acquire_imessage_sent` | Operational tooling (calibration N/A) | Yes | local macOS Messages SQLite database (~/Library/Messages/chat.db), read-only; requires Full Disk Access for the invoking process (required) | stdlib | CPU + local I/O | 150 |
| `acquire_magazine` | Operational tooling (calibration N/A) | Yes | --magazine (required); --register (required); --consent-status (required); --impostor-for (required); supply --persona or --persona-from-author (required); optional flags --filter-author, --since/--until, --max-stories, --rate-limit, --dry-run, --output-dir, --emit-manifest, --out (see --help) (optional) | req: requests, bs4, lxml | CPU + network | — |
| `acquire_manuscript` | Operational tooling (calibration N/A) | Yes | source (required); --persona (required); --register (required); optional flags --corpus-role, --use, --ai-status, --consent-status, --era, --impostor-for, --segment, --window-words, --min-words, --dry-run, --output-dir, --emit-manifest, --out (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | 300 |
| `acquire_mirrulations` | Operational tooling (calibration N/A) | Yes | the public Mirrulations AWS Open Data S3 bucket (anonymous access) (required) | req: boto3 | CPU + network | 1000 |
| `acquire_openalex_core` | Operational tooling (calibration N/A) | Yes | OpenAlex works API (keyless) + CORE v3 search API (keyed) (required) | req: requests | CPU + network | 3000 |
| `acquire_pdf_urls` | Operational tooling (calibration N/A) | Yes | a local URL-list file (JSONL objects with a url key, or bare PDF URLs) (required) | req: pypdf, requests | CPU + network | 1500 |
| `acquire_stackexchange` | Operational tooling (calibration N/A) | Yes | local Stack Exchange site data dump containing Posts.xml and Users.xml (required); py7zr is needed only when --dump is a .7z rather than an extracted directory (optional) | stdlib; opt: py7zr | CPU + local I/O | 0 |
| `adversarial_robustness_card` | Heuristic (uncalibrated) | Yes | --base (required); --fixture LABEL:PATH, repeatable, the variance_audit JSON for one altered copy (with none, the card has no comparisons) (optional); --stability-threshold and --fragile-threshold (relative change, default 0.10 and 0.30) (optional); --ai-status (adds caveats to the claim license), --json, --out (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `author_corpus_export` | experimental | No | --source-manifest (required); --register-map (required); --allowed-ai-status (required); --persona (required); --hmac-key (required) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `baseline_discovery` | Operational tooling (calibration N/A) | Yes | optional flags --json, --validate, --max-depth (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `build_opengrants_zenodo_source_list` | Operational tooling (calibration N/A) | Yes | a local weecology/ogrants Git worktree, full commit SHA, and cached or live Zenodo record metadata (required) | req: pyyaml | CPU + local I/O | — |
| `build_tanner_source_list` | Operational tooling (calibration N/A) | Yes | the official Tanner lecture sitemap and its public lecture pages (required) | stdlib | CPU + network | — |
| `calibration_drift_monitor` | Operational tooling (calibration N/A) | Yes | mode (snapshot or check) (required); --benchmark-dir (required); snapshot needs --out; check needs --snapshot (required); optional flags --snapshot-label, --no-tier2, --include-filenames (snapshot); --relative-threshold, --exit-nonzero-on-drift, --json, --out (check) (see --help) (optional) | stdlib; opt: spacy, nltk, scipy | CPU / stdlib (+ optional spaCy model) | — |
| `check_corpus` | Heuristic (uncalibrated) | No | at least one of --path, --dir, --manifest (required); optional flags --filter, --warn-threshold, --fail-threshold, --strip-rules, --strip-aggressive, --show-stripped, --json, --out, --records-cache (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `conformal_gate` | Heuristic (uncalibrated) | No | --calibration nonconformity scores for the reference class (JSON list or newline-delimited) (required); --score the target nonconformity score (required for the gate; optional with --fpr-bound, which can emit a threshold without a target) (required); --calibration-positive nonconformity scores for a positive class (two-class mode) (optional); --fpr-bound q reference-class false-positive ceiling in (0, 1); emits the conformal threshold bounded by q (one-tailed direction only) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `draft_history_analysis` | Heuristic (uncalibrated) | Yes | --versions-json (required); optional flags --tier2 (also runs the spaCy tier-2 audit; the trajectory still reports tier-1 signals only), --json, --out (see --help) (optional) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | — |
| `evidentiary_conditions_gate` | Heuristic (uncalibrated) | Yes | --variance-json, --voice-distance-json, --paragraph-json, --discourse-json, --agency-json, --punctuation-json, --stance-json, --function-grammar-json (optional); --confounder-json, --gi-json (general_imposters) (optional); --target-text (word count) (optional); --has-pre-edit, --has-known-author, --use-case, --json, --out (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `fairness_dialect_guardrails` | Heuristic (uncalibrated) | No | nothing required; supply at least --declare or --target for a useful report (required); optional flags --target, --declare, --baseline-language-backgrounds, --manifest, --declared-use-case, --json, --out (see --help) (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `gmail_author_pipeline` | experimental | Yes | --request (required) | req: datasketch | CPU + local I/O | — |
| `known_editor_profile` | Heuristic (uncalibrated) | Yes | mode (learn or match) (required); learn needs --pairs-json and --out; match needs --before, --after, --profile (required); optional flags --profile-label, --tier2, --include-filenames (learn); --z-threshold, --tier2, --json, --out (match) (see --help) (optional) | stdlib; opt: spacy | CPU / stdlib (+ optional spaCy model) | — |
| `near_dup_dedup` | stable | No | A JSONL acquisition manifest (inline `text` or a resolvable `text_path`/`path` per row). (required); --checkpoint FILE to choose the exact-bound passage-mode checkpoint. (optional); --resume to restore completed passage/document shards and stages from that checkpoint (or the automatic opaque temp checkpoint). (optional) | req: datasketch | CPU + local I/O | — |
| `nonprose_sweep` | Heuristic (uncalibrated) | No | B2 descriptor and referenced UTF-8 documents (required) | stdlib | CPU / stdlib | — |
| `pan_replay` | Empirical (provisional) | No | a `corpus_manifest.jsonl` to validate (required); --classes to restrict obfuscation classes (optional); --signals to restrict reported signals (optional) | stdlib; opt: spacy, sklearn | CPU / stdlib (+ optional spaCy model) | — |
| `paraphrase_ladder` | Empirical (provisional) | No | a `corpus_manifest.jsonl` to validate (required); --signals to restrict reported signals (optional); --build-proxy IN.txt --passes N to regenerate a stdlib-proxy ladder fixture (optional) | stdlib; opt: spacy, sklearn | CPU / stdlib (+ optional spaCy model) | — |
| `paraphrase_robustness` | Empirical (provisional) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `passage_remediation` | Heuristic (uncalibrated) | No | --private-root owner-private root containing every bound member. (required); --descriptor private descriptor for a spec-36 passage inventory and projection receipt. (required) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `pdf_extract` | Operational tooling (calibration N/A) | Yes | --inventory (required); --output-dir (required); optional flags --emit-manifest, --workers, --ocr-language, --ocr-dpi, --skip-ocr, --dry-run, --out (see --help) (optional) | req: pypdf; opt: ocrmypdf | CPU + OCR engine (Tesseract) | — |
| `pdf_inventory` | Operational tooling (calibration N/A) | Yes | --root (required); --output (required); optional flags --include-glob, --exclude-glob, --max-files, --workers, --max-file-bytes, --no-incremental-cache, --refresh-partial (see --help) (optional) | req: pypdf | CPU + OCR engine (Tesseract) | — |
| `register_classifier` | Heuristic (uncalibrated) | No | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | 100 |
| `register_composition_sweep` | Heuristic (uncalibrated) | No | explicitly scoped corpus JSONL, no truth labels (required); committed H1 closeout receipt (in-repo) (required); receipt-bound classifier source (in-repo) (required) | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `setec_run_set` | Heuristic (uncalibrated) | No | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `shingle_dedup` | Heuristic (uncalibrated) | Yes | Mode-specific local inputs: explicit staged-descriptor JSONL for build-index; exact-pinned local index plus a named query document and query id for query-doc; exact-pinned local index for batch-report. (required); --resume for a compatible immutable checkpoint directory (optional) | stdlib | CPU / stdlib (+ optional spaCy model) | 8 |
| `surface_disagreement_resolver` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | — |
| `triage_agreement` | Heuristic (uncalibrated) | Yes | nothing required to run; add a baseline / labeled corpus to calibrate | stdlib | CPU / stdlib (+ optional spaCy model) | — |

**Readiness legend.**
- **Operational tooling (calibration N/A)** — Non-inferential substrate or operator tooling. It may be user-facing, but it does not emit a thresholded claim requiring calibration.
- **Heuristic (uncalibrated)** — Shipped, not yet calibrated. Treat output as candidate-surfacing, not a score.
- **Empirical (provisional)** — Runs immediately, but bands/thresholds are local-experimentation grade — PROVISIONAL until you calibrate against your own labeled corpus.
- **Literature-anchored** — Usable as evidence out of the box (close to a published condition); the operating point for *your* corpus is still uncalibrated.
- **Calibrated** — Ships with corpus-tested FPR/TPR at a stated operating point.

<!-- END GENERATED -->

## Keeping this current

The table above is regenerated from the capabilities manifest:

```bash
# refresh the generated region after editing capabilities.d/
python3 tools/gen_calibration_readiness.py

# CI / pre-commit: fail if the doc is stale (exit 1)
python3 tools/gen_calibration_readiness.py --check
```

Run `--check` in the same CI step as `tools/check_capabilities_drift.py`: the
drift linter keeps the manifest in sync with the source, and this check keeps the
readiness matrix in sync with the manifest. Machine-readable rows are available
via `python3 tools/gen_calibration_readiness.py --json`.

## See also

- [Calibration costs](../../../README.md#calibration-costs) — disk / time / memory / GPU for threshold re-derivation.
- [Personal baselines](../../../README.md#personal-baselines) — what a workable baseline looks like.
- `references/signals-glossary.md` — per-signal calibration status and definitions.
- `scripts/calibration/PROVENANCE.md` — the calibration provenance ledger and the "Stylometry to the people" policy.
- `scripts/calibration/PROVENANCE_TEMPLATE.md` — assembling and labeling a personal baseline.
- Query the same data live: `python3 plugins/setec-voiceprint/scripts/capabilities.py list --available`.
