# 32 — Structural-Shuffle Perplexity Axis (Luminol-AIDetect)

> A new SETEC detection-evidence capability: **perplexity shift under sentence/word shuffling**
> (Luminol-AIDetect, arXiv:2604.25860), measuring the degree to which a text's coherence
> depends on word order — a structural, generator-agnostic
> axis orthogonal to Binoculars cross-perplexity and DivEye surprisal moments.

- **Status:** M1 built (2026-06-21). arXiv 2604.25860 was confirmed 2026-06-21, and its
  reported direction was checked 2026-12-23; its error rates remain its own benchmark results. M1
  (orchestration) is model-free, CI-testable immediately, and lands independently of the M0 paper-confirmation gate.
- **Capability key:** `structural_shuffle_audit`
- **Task surface:** `discrimination_structural_shuffle` (new surface; registered via a drop-in
  fragment in `claim_license_surfaces/`, which is the single source of truth for
  `output_schema.VALID_TASK_SURFACES` and `claim_license.TASK_SURFACE_LABELS`).
- **Roadmap rank:** #3 of 15 (detection-roadmap-2026).
- **Anti-Goodhart posture:** heuristic / comparison-baseline. NEVER the held-out fitness signal.
  status = `heuristic` in capabilities.
- **Tier:** near-term (GPU, medium effort). M1 is CPU-only / model-free.
- **GPU required:** optional for development; needed for GPT-Neo-2.7B at useful speed (M2 only).

> **Code-Mac adaptation note.** This spec was authored against the Code-PC rig
> (Windows ROCm, RX 7900 XT). On the macOS checkout the rig-specific paths,
> `py -3.12` interpreter, `HIP_VISIBLE_DEVICES`, ROCm/bf16, and Windows-Scheduled-Task / HWiNFO64
> thermal notes are **M2 concerns on the PC rig** and do not bind the M1 build, which is pure
> Python + stdlib and runs anywhere. Corpus and run paths are
> the PC experiment's and live outside this repo; the M1 deliverable is the model-free orchestration script and its tests.

- **Upstream / prior art:** Luminol-AIDetect (arXiv:2604.25860, 2026; confirmed 2026-06-21).
  Method: compare the perplexity of the original text with that of one shuffled copy, which keeps
  paragraphs in order, shuffles sentences inside each paragraph, and shuffles words only where a
  paragraph is a single sentence. SETEC instead averages a passage-wide sentence shuffle and a
  passage-wide word shuffle. **That adaptation is unvalidated.** **Corrected 2026-12-23:** the paper reports a
  *larger* perplexity jump for AI text, driven by its low perplexity at the natural ordering; this
  spec first recorded the reverse. The preprint's error rates come from three separate experiments: a mean FPR of 0.001
  across the eight RAID domains (E1); FNR only under 11 adversarial attacks, which alter machine text
  and so leave FPR unchanged (E2); and a mean FPR of 0.000 across 18 languages on MULTITuDE (E3).
  They are on academic-news/general benchmarks, **not literary fiction** — lit-horror calibration is an open
  empirical question and a primary goal of the SETEC experiment. These figures are **leads, not
  targets**: none is asserted as fact in code, the claim license, or the changelog.
- **Prior-art fallback (REVIEW R2 / V1).** The shuffle-perplexity idea is **not unique to Luminol**.
  The perturbation-based detection paradigm is established: DetectGPT (Mitchell et al. 2023,
  arXiv:2301.11305) perturbs the *lexical* surface and measures the log-prob curvature drop; this
  capability extends the same perturb-and-rescore paradigm to *order* perturbation (sentence and
  word permutation) rather than lexical perturbation. If arXiv 2604.25860 turns out not to exist
  or to differ substantially, the method ships as an **independent reimplementation of an
  order-perturbation probe in the DetectGPT perturbation family**, cited as such — the M1 code does
  not depend on any paper-specific number.

---

## Motivation

SETEC's current model-based detection axes (`binoculars_audit` cross-perplexity ratio,
`fast_detect_curvature` conditional curvature, `surprisal_audit` per-token moments) all measure
*how predictable a text's tokens are under an LLM at the natural ordering*. A sophisticated
humanizer that forces the text into higher-perplexity regions defeats them; Binoculars loses
accuracy under synonym substitution.

What none of them ask: **does this text's structure depend on the ordering of its parts?** AI
prose starts from a low perplexity at its natural ordering, so permuting its sentences or words
raises perplexity by a larger multiple than it does for human prose (paper Section 5.1, Tables
9-12). This is a **structural, order-dependence axis**: orthogonal in mechanism to the ratio/curvature/surprisal family
(perturbation probe, not prediction at the natural ordering), generator-agnostic by construction,
and robust by hypothesis to the synonym/paraphrase attack that hurts Binoculars (word-level
substitution does not change order-dependence structure).

---

## De-duplication and reuse statement

**Genuinely new capability** (confirmed against the live Code-Mac repo). No existing SETEC script,
surface, capability entry, or fleet spec covers perplexity-under-shuffling as a detection axis:

- `binoculars_audit.py` — cross-perplexity ratio between two models at the natural ordering. No
  shuffling.
- `fast_detect_curvature.py` (spec 03) — curvature of a single model's conditional log-prob surface
  at the natural ordering. No shuffling.
- `surprisal_audit.py` — per-token surprisal moments (mean / sd / lag-k ACF) at the natural
  ordering. No shuffling.
- `variance_audit.py` (glass-box) — surface burstiness / variance. No model, no shuffling.
- All `shuffle` hits in the codebase are data-partitioning RNG (shard_runner, calibration,
  sharding) or a watermark-partition PRF — mechanically unrelated.

The shuffle (sentence + word) and 5-feature extraction is new Python that runs CPU-only and reuses
the existing `surprisal_backend.SurprisalBackend` forward-pass API for the M2 model path.

**tocsin / specdetect-lastde note (REVIEW Rec-3).** Both seams (if ever built) call
`SurprisalBackend.score_text` at the natural ordering; the `score_window` orchestrator must not
cache model state between calls in a way that would interact with those callers. The current
orchestrator holds no cross-call state.

---

## Method

### Inputs and outputs

- **Input:** a prose text window (UTF-8 string; length floor ~50 words for stable perplexity).
- **Scorer model (M2 only):** a single causal LM (GPT-Neo-2.7B, HF id `EleutherAI/gpt-neo-2.7B`),
  loaded via `surprisal_backend.SurprisalBackend`. Fallback `gpt2_medium` (on-rig). **GPT-Neo-2.7B
  is added to `MODEL_ALIASES` only at M0/M2, gated behind CPU-first verification — NOT in this M1
  build.** M1 ships against an injected (stub) backend.
- **Output:** 5 scalar features per window, the raw perplexity triple (orig, sentence-shuffled,
  word-shuffled), the seed, and the score version, wrapped in `output_schema.build_output()`.

### Three forward passes (REVIEW R1 — expands the ROADMAP's two-pass framing)

The DOSSIER ROADMAP describes the experiment as "two forward passes per window (original +
shuffled)." **This spec implements three passes:** `ppl_orig` (natural ordering), `ppl_sent`
(sentence-shuffled), `ppl_word` (word-shuffled). Justification: sentence-order dependence and
local word-order dependence are **distinct structural probes**, and using both lets the feature set
decompose inter-sentence coherence from within-passage word coherence. The cost note ("3 forward
passes per window") and thermal math (3 × 212 = 636 passes on the PC rig) account for this. M1 is
unaffected (no model loads); the expansion is documented here per R1.

### Algorithm (clean-room; no vendored code)

1. **`ppl_orig`** — perplexity of the input under the scorer. `SurprisalBackend.score_text` returns
   per-token surprisal in **bits**; mean-bits → perplexity via `2 ** mean_bits`
   (`= exp(mean_nats)`). The M1 orchestrator accepts injected perplexity directly so no model is
   needed in CI.
2. **Shuffle variants** (seeded, default `--seed 0`, reported in output):
   - `sent_shuffled`: split on sentence boundaries with the stdlib regex
     `(?<=[.!?])\s+` on every host, permute the sentences, rejoin.
   - `word_shuffled`: a single **passage-level** permutation of all whitespace-split tokens
     (REVIEW Rec-1 / Open Question #4 resolved: passage-level, not per-sentence — recorded in the
     `shuffle_words` docstring). Rejoin.
3. **`ppl_sent`, `ppl_word`** — perplexity of each shuffled variant under the same scorer.
4. **5 features** (REVIEW verified the arithmetic by hand):
   ```
   ppl_sum        = ppl_sent + ppl_word                       # total shuffled perplexity mass
   ppl_diff       = (ppl_sent + ppl_word) / 2 - ppl_orig      # average delta (signed)
   ppl_ratio      = ((ppl_sent + ppl_word) / 2) / ppl_orig    # relative lift
   ppl_log_ratio  = log(ppl_ratio)                            # log-scale lift
   ppl_pct_change = (ppl_ratio - 1) * 100                     # %-change (human-readable)
   ```
   **Sign / direction (pinned in a test).** Higher `ppl_diff` / `ppl_ratio` / `ppl_log_ratio` /
   `ppl_pct_change` = a larger jump under shuffling, which the paper finds in **machine text** more
   than in human text. The relative features hold that direction in most of its eight domains; `ppl_diff` reverses
   in some, and `ppl_sum` has no consistent direction. The arithmetic sign is pinned by
   `test_feature_direction_sign` and the printed reading by `test_printed_direction_is_machine_text`.
   The direction is the paper's result: it is **not** a verdict, it ships **uncalibrated**, and SETEC
   has not confirmed it on its own corpora.

   **`ppl_sum` (REVIEW Rec-2 / S3).** Retained as a raw diagnostic mass, not as an independent
   discriminator. Confirm at M0 whether the paper's Table 1 names it; if not, it stays a diagnostic
   raw value rather than a claimed discriminative feature. M1 emits it; no number is asserted.
5. **Emit** — feature dict + `ppl_orig`, `ppl_sent`, `ppl_word`, `model_id`, `seed`, `score_version`
   (`"structural_shuffle_v1"`), wrapped in `build_output()` with the `ClaimLicense` block. No
   threshold, no verdict band, and no carried band value; the uncalibrated posture is surfaced via
   the `no_calibrated_thresholds_supplied` caveat.

---

## Milestones

### M0 — paper confirmation + alias (NOT in this build)

Confirm arXiv 2604.25860 exists; verify the scorer model, the exact 5-feature names, and the
benchmark FPR/AUC claim. Add `gpt_neo_2_7b` to `MODEL_ALIASES`. Register surface. **If the paper
does not exist, ship as an independent reimplementation in the DetectGPT perturbation family
(R2).** M0 is a hard gate before M2; **it does not gate M1.**

### M1 — model-free orchestration (THIS BUILD; CI-testable)

`plugins/setec-voiceprint/scripts/structural_shuffle_audit.py`:

1. `split_sentences(text) -> list[str]` — stdlib regex on every host. Stdlib-testable.
2. `shuffle_sentences(sentences, seed) -> str` and `shuffle_words(text, seed) -> str` — pure Python.
3. `extract_shuffle_features(ppl_orig, ppl_sent, ppl_word) -> dict[str, float]` — pure arithmetic.
4. `score_window(text, backend, seed) -> dict` — injected (stub) backend computes features from
   injected perplexities; a real backend calls `score_text`.
5. `audit(...)` + `compose_envelope(...)` — `build_output()` + `ClaimLicense`. No threshold, no band.
6. CLI — `structural_shuffle_audit.py TARGET [--scorer gpt_neo_2_7b] [--seed INT]
   [--surprisal-dtype auto|fp32|bf16] [--json] [--out PATH] [--out-md PATH]`.

**Anti-Goodhart guard (structural).** `structural_shuffle_audit.py` imports nothing from
`{fitness, setec_signals, loop, qlora, reviser, cosplay, splits, provenance}`; a static test pins
this. It also imports nothing from `binoculars_audit` and leaks no Binoculars/cross-perplexity key.

### M2 — real model + corpus (gated on M0 + CPU-first verify; NOT in this build)

GPT-Neo-2.7B load, lit-horror corpus scoring, the 7-statistic SETEC experiment. PC-rig thermal /
Scheduled-Task / bf16 / HF-cache notes apply (REVIEW R3: on the PC rig, verify GPT-Neo-2.7B cache
integrity in the local Hugging Face cache before the CPU-first test; apply the snapshot-repair recipe if a symlink
is broken). On Code-Mac, the model would load via the standard HF cache. M2 is `skipif`-gated.

---

## Contract (testable interface)

- **task_surface:** `discrimination_structural_shuffle`
- **CLI:** as above.
- **JSON envelope** (`output_schema.build_output()`):
  - `results.model_id` — scorer id (None under a stub backend with no id).
  - `results.seed` — integer shuffle seed.
  - `results.ppl_orig`, `results.ppl_sent`, `results.ppl_word` — raw perplexities (≥ 0).
  - `results.features` — `{ppl_sum, ppl_diff, ppl_ratio, ppl_log_ratio, ppl_pct_change}`.
  - `results.score_version` — `"structural_shuffle_v1"`.
  - No `verdict_band` and no carried band value absent operator thresholds; the uncalibrated posture is surfaced via the `no_calibrated_thresholds_supplied` caveat (the envelope carries no `band`/`verdict_band`/`verdict` key — pinned by `test_no_default_verdict_band`).
- **Claim license:**
  - Licenses: "perplexity shift under sentence and word shuffling under scorer model M; a
    larger relative jump is a candidate (heuristic) signal for machine-generated text.
    A measurement, not a verdict."
  - Does NOT license: a binary AI/human verdict; accuracy on non-academic registers (literary-
    fiction calibration is empirical, not assumed); **accuracy for ESL / non-native-English human
    writers** (plain, predictable prose has a low original perplexity, so its relative jump may be
    large and mimic the AI profile — an untested false-positive failure mode); the paper's own 0.001
    FPR (never carried as fact).
- **capabilities entry:** id `structural_shuffle_audit`, surface
  `discrimination_structural_shuffle`, `status: heuristic` (on-corpus
  calibration pending — DO NOT promote to `literature_anchored` on the paper's figures alone),
  `handoff: experimental`, `compute.tier: surprisal`,
  `compute.length_floor_words: 50`, deps `[transformers, torch]`; no spaCy model dependency.

---

## Test contract (`tests/test_structural_shuffle.py`) — all torch-free (stub backend)

1. `test_split_sentences` — 3-sentence fixture → 3 items (stdlib regex, independent of spaCy availability).
2. `test_shuffle_sentences_deterministic` — same seed same order; different seed differs (≥3 sents).
3. `test_shuffle_words_deterministic` — same seed same word order; different seed differs.
4. `test_shuffle_sentences_same_words` / `test_shuffle_words_same_words` — same multiset of words.
5. `test_feature_extraction_arithmetic` — `(2.0, 3.0, 4.0)` → `ppl_diff=1.5`, `ppl_ratio=1.75`,
   `ppl_log_ratio=log(1.75)`, `ppl_pct_change=75.0`, `ppl_sum=7.0` (6 d.p.).
6. `test_feature_direction_sign` — a larger shuffled perplexity yields strictly larger `ppl_diff` /
   `ppl_ratio` / `ppl_log_ratio` / `ppl_pct_change` (pins the arithmetic sign; guards the
   family's silent-inversion failure mode).
7. `test_envelope_shape` — `task_surface`, `tool`, `results.features`, `results.ppl_orig`,
   `results.model_id`, `results.seed`.
8. `test_no_default_verdict_band` — no `band` / `verdict_band` key carried at all (no `"uncalibrated"` value either); no shipped threshold.
9. `test_no_verdict_keys` — recursive key walk finds no `is_ai` / `is_human` / `verdict` / `score` /
   `selection` / etc.
10. `test_claim_license_refuses_verdict` — `does_not_license` contains "verdict".
11. `test_claim_license_esl_failure_mode` — `does_not_license` contains "ESL" / "non-native".
12. `test_missing_torch_graceful` — torch absent → clean install hint (mirrors curvature).
13. `test_capabilities_entry_present` — drift linter green; manifest carries the entry.
14. `test_separation_guard` — imports nothing from the separation set.
15. `test_orthogonal_to_binoculars` — no `binoculars_score` / `cross_perplexity` /
    `perplexity_ratio` key; imports nothing from `binoculars_audit`.
16. Edge cases — empty input, single sentence (degenerate shuffle), tie / saturated perplexity,
    `ppl_orig == 0` (rank-0 → ratio guard).

---

## Calibration posture

Ships `status: heuristic`. The paper's near-zero FPR (0.001 on RAID) is its own benchmark result
for its own statistic, not SETEC's; on lit-horror the error rate is an empirical question answered by the SETEC experiment (M2). The claim license
carries the **SETEC-measured** FPR (once M2 runs), the ESL failure mode, and the unvalidated
status of the SETEC adaptation — never the paper's 0.001 figure. If lit-horror standalone AUC < 0.65, the capability is
marked `calibration_pending` rather than shipped as a default.

---

## Out of scope / non-goals

- No verdict; ships uncalibrated. Operators supply thresholds downstream.
- Not a replacement for Binoculars / Fast-DetectGPT — an additional orthogonal feature column.
- No multi-language shuffling (English lit-horror only).
- No vendored Luminol code; clean-room reimplementation.
- No training / fine-tuning; a zero-shot perturbation probe.
- **NEVER the held-out SETEC fitness / validation signal.** The anti-Goodhart posture is
  load-bearing.

---

*Spec authored 2026-06-20 against the detection-roadmap-2026 ROADMAP (Code-PC) by the upstream
author; copied into the Code-Mac `specs/` tree as #32 on 2026-06-21 with the REVIEW_shuffle
GO-with-changes folded (R1 three-pass justification, R2 DetectGPT prior-art fallback, R3 PC-rig
HF-cache note, Rec-1 passage-level word-shuffle, Rec-2 ppl_sum-as-diagnostic, Rec-3 tocsin note) and
all `D:\` rig paths marked as M2/PC concerns. arXiv 2604.25860 was confirmed 2026-06-21; the
rest of M0 is a hard gate before M2. M1 (this build) is model-free and independent of that gate.*
