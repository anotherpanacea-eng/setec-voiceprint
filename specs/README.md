# `specs/` — capability specs & contracts

Committed specifications for capabilities being built into SETEC. Each spec is the
**contract a builder (local or the GPU box) implements against**: task surface, JSON
envelope, CLI, capabilities-manifest entry, test cases, calibration posture, and the
upstream license decision. Reviewers pin to the spec; the docs-freshness gate keeps
the shipped capability and its docs in sync afterward.

Why committed (not gitignored like `internal/SPEC_*.md`): the "kit" is meant to be
buildable by anyone, and the remote build loop needs a single, reviewable source of
truth for each contract.

## Index

> **Reconciled 2026-07-02** (rows 03–05 and 69–82 re-checked 2026-10-20 against `capabilities.d/` and merged PRs) against `capabilities.d/` + the fleet inventory (the docs had drifted — the shortlist build loop shipped faster than this index updated). Statuses below are oracle-verified. Specs **22–35** were not indexed here; see [§ Specs 22–35](#specs-2235--arxiv-shortlist-wave). Tier annotations mark cloud-buildability: **Tier 1/2 (stdlib/spaCy) → cloud** (CI installs spaCy + runs the suite); **torch/embeddings/surprisal/judge → local box** (`skipif` in CI).

| File | What |
|---|---|
| [`00-stylometry-kit-research-brief.md`](00-stylometry-kit-research-brief.md) | Frontier survey (RoBERTa / embeddings / EditLens / zero-shot / PAN / ESL / watermark); ranked shortlist; license-verification TODO. |
| [`01-stylometry-kit-build-plan.md`](01-stylometry-kit-build-plan.md) | The spec→build→review→merge loop, sequencing, cross-cutting constraints. |
| [`02-voice-fingerprint-embedding.md`](02-voice-fingerprint-embedding.md) | **Shipped** (`voice_fingerprint`, surface `authorship_embedding`). Same-author style-embedding verification (LUAR + Wegmann). torch/embeddings → local tier. |
| [`03-fast-detectgpt-curvature.md`](03-fast-detectgpt-curvature.md) | **Shipped** (`fast_detect_curvature`). Conditional-probability curvature detector (Surface 5 add). |
| [`04-pan-obfuscation-replay-harness.md`](04-pan-obfuscation-replay-harness.md) | **Shipped** (`pan_replay`). Replay SETEC signals against PAN obfuscation fixtures. |
| [`05-esl-fairness-slice.md`](05-esl-fairness-slice.md) | **Shipped** inside `validation_harness` (per-`language_status` slice; no standalone capability). ESL/L2 + translated-text fairness slice in the validation harness. |
| [`06-voice-matching-companion.md`](06-voice-matching-companion.md) | **Draft.** The generative inverse — a companion project that writes in an authorized author's voice using SETEC as a held-out fitness function. Defines SETEC's side of the contract; built in a separate repo (TBD). |
| [`07-document-layout-audit.md`](07-document-layout-audit.md) | **Built** (this round). Non-voice document structure / layout profile on a new `document_layout` surface — descriptive only, refuses voice/AI inference. |
| [`08-reference-ecology-audit.md`](08-reference-ecology-audit.md) | **Built** (this round). Non-voice reference-ecology profile (citation/quote/attribution/link-domain breadth) on a new `reference_ecology` surface — descriptive, refuses voice/AI, flags topic-leakage. (07 = document-layout, in PR #148.) |
| [`09-formulaicity-audit.md`](09-formulaicity-audit.md) | **Built** (this round). Non-voice phraseological-texture profile (stock-phrase density) on a new `formulaicity` surface — descriptive, explicitly NOT an AI signal or quality judgment. (07 = doc-layout #148, 08 = reference-ecology #149.) |
| [`10-productive-roughness-audit.md`](10-productive-roughness-audit.md) | **Shipped** (`productive_roughness_audit`). Strictly baseline-relative roughness profile (fragments, sentence-initial conjunctions, contractions). spaCy (Tier 2 → cloud). |
| [`11-dialogue-voice-audit.md`](11-dialogue-voice-audit.md) | **Shipped** (`dialogue_voice_audit`). Per-character dialogue-voice profiling + cross-character divergence. spaCy (Tier 2 → cloud). |
| [`12-narratorial-distance-audit.md`](12-narratorial-distance-audit.md) | **Shipped** (`narratorial_distance_audit`). Narratorial-distance / free-indirect-discourse profile + trajectory. spaCy (Tier 2 → cloud). |
| [`13-editlens-edit-magnitude.md`](13-editlens-edit-magnitude.md) | **Shipped** (`edit_magnitude_audit`). Clean-room edit-magnitude regressor; same-corpus calibrated estimate, never absolute "% AI." torch + corpus → local tier. |
| [`14-intrinsic-dimension-phd.md`](14-intrinsic-dimension-phd.md) | **Shipped** (`intrinsic_dimension_audit`). PHD intrinsic-dimension discrimination signal — orthogonal topological axis. embeddings + TDA → local tier. |
| [`15-raidar-rewriting-invariance.md`](15-raidar-rewriting-invariance.md) | **Shipped** (`rewriting_invariance_audit`). Rewriting-invariance discrimination signal; reuses the LLM-judge plumbing (judge/API → local). |
| [`16-explain-mode.md`](16-explain-mode.md) | **Shipped** in v1.111.0 (`explain.py`; see the [release entry](../CHANGELOG.md#11110---2026-06-07)). Plain-language renderer over a single envelope; invents nothing. |
| [`17-sound-texture-audit.md`](17-sound-texture-audit.md) | **Built** (capability-whitespace group W2). Descriptive sound-texture profile (alliteration/assonance/consonance + consonant-class) via an orthographic-onset proxy; new `sound_texture` surface; non-verdict. stdlib. |
| [`18-triage-agreement.md`](18-triage-agreement.md) | **Built** (group W3). Framework-vs-human triage agreement (confusion, percent agreement, Cohen's κ, PABAK, bootstrap CI) on `validation`; measures concordance, not ground truth. stdlib. |
| [`19-crosslingual-voice-distance.md`](19-crosslingual-voice-distance.md) | **Built** (group W5). Language-agnostic, parser-free voice distance (char n-grams, punctuation, length distributions, script stats) on `voice_coherence`; language-agnostic not language-aware. stdlib. |
| [`20-conformal-abstention-gate.md`](20-conformal-abstention-gate.md) | **Built** (group W7). Split-conformal p-value + prediction set over operator calibration scores on `validation`; distribution-free finite-sample abstention. stdlib. |
| [`21-attribution-refusal-lab.md`](21-attribution-refusal-lab.md) | **Spec (research; build-gated).** Refusal-curve lab on the `validation` surface for the no-verdict-about-the-person cluster (open-set attribution / demographic profiling / identity linkage). Dispatchable contract: harness entrypoint, lab-manifest schema, aggregate-only output, claim license, + three go/no-go gates (consent / redaction / foil-strength) and a testable E3 non-leak rule. Build deferred behind the strong-foil decision; reports strength-of-evidence only, never an identity. |
| [`69-manifest-conflict-copy-tripwire.md`](69-manifest-conflict-copy-tripwire.md) | **Built** (PR #335, merged 2026-07-21). Opt-in, fail-closed sync-conflict preflight for `manifest_validator`; deterministic relative listings, no link following, native-Windows regression lane. |
| [`72-nonprose-sweep.md`](72-nonprose-sweep.md) | **Built** (`nonprose_sweep`, PR #341, merged 2026-07-22). Bounded stdlib transcript/non-prose staging screen on `validation`: fixed VTT, speaker-label, disfluency, and short-line thresholds plus an exact authored-residual/transcript word split; operational and uncalibrated, never a disposition or authorship verdict. |
| [`73-register-composition-sweep.md`](73-register-composition-sweep.md) | **Built** — H2 landed 2026-07-26 via PR #361 (merge `48f1a13`) as the `register_composition_sweep` capability. Aggregate register-family count inventory for a corpus-hygiene hand-check only; never a calibrated/reportable distribution or explanation of multimodality. Specs 37 and 76 are landed, and the strict closeout gate validated the exact PR #352 landed-main push attempt plus immutable review/artifact history. The closeout landed in `c6d7cbc`, and its receipt's raw SHA-256 is now pinned as the implementation constant `H1_RECEIPT_SHA256`. Free-text `source`, per-document `source_id`, and optional categorical `source_family` are omitted from the closed projection and every H2 identity; source-family analysis remains a separate reviewed follow-on. stdlib. |
| [`74-passage-remediation-package.md`](74-passage-remediation-package.md) | **Increment 1 built** (PR #350, merged 2026-07-27). Deterministic ingestion of private C1 passage inventories and the Stage-A-only masking, loss-exclusion, and pairing-exclusion decision core. |
| [`75-reconstructibility-targeted-probe-set.md`](75-reconstructibility-targeted-probe-set.md) | **M1 built** (PR #359, merged 2026-07-25). Private, stdlib/model-free training-side builder that precommits exact-text memorization probes from the high document-level leave-one-out DJ-Search coverage tail. Emits a hash-bound no-prose receipt; mutating M1 publication is Darwin-only behind descriptor-based mode/ACL checks, with Linux, native Windows, and other hosts failing closed before private input access or disk mutation. M1 consumes no model/generation, invokes or licenses no trainer, and emits no trainer-native activation artifact. |
| [`76-register-classifier-refusal-reasons.md`](76-register-classifier-refusal-reasons.md) | **H1 built and merged 2026-07-24.** H1-only additive structured refusal taxonomy for `classify_register`, so the H2 register-composition sweep can consume short/all-weak/tie outcomes without parsing warnings or reimplementing classifier rules. |
| [`81-draft-first-integration-trains.md`](81-draft-first-integration-trains.md) | **Adopted** (PR #423, merged 2026-09-03). Repository delivery policy: independently cleared draft constituents, one fresh exact-head train, one complete hosted run, and a ruleset-independent exact-base landing. |
| [`82-verbatim-mosaic-audit.md`](82-verbatim-mosaic-audit.md) | **M1 built** (PR #480, merged 2026-09-24); **M2 gated.** Descriptive verbatim-mosaic profile on `set_level_diversity` (source multiplicity and junction style distance against a named pool, extending the DJ-Search `originality_audit`). The local replay of shipped signals on public-domain Frankentext-style mosaics (arXiv 2505.18128) remains M2. No verdict; stdlib M1. |
| [`84-lapd-alignment-imprint-audit.md`](84-lapd-alignment-imprint-audit.md) | **M1 built locally.** `lapd_audit` measures uncalibrated base-to-aligned likelihood changes. M2 weight and hardware checks remain gated. |
| [`85-book-scale-coherence-audit.md`](85-book-scale-coherence-audit.md) | **M1 and M2 built** (train PR #906, merged 2026-12-17; M3 gated; `--lens semantic` wiring pending). Report-only manuscript-scale diagnostics adapted from arXiv 2612.06971: vocabulary growth, token recurrence and plug-in predictability (M1, stdlib) and semantic self-similarity and novelty over character windows (M2, embeddings), with stated length floors that refuse passage-length text and an operator-supplied matched-length reference. No classifier, no verdict; descriptive only, downstream use outside the claim license. |
| [`argscope-calibration.md`](argscope-calibration.md) | **Draft** (2026-12-16). Calibration authority for the ArgScope argument measures: label calibration first (two-family inter-labeler agreement, agreement with adjudication, confusion, measure sensitivity, a blind audit sample of agreed units, pre-registered pass thresholds), then the C0 to C3 register ladder. Replaces the never-committed `.argscope-spec/argscope-calibration-SPEC.md`, keeping its section numbers. Docs only. |
| [`cam-06-argument-pilot-protocol.md`](cam-06-argument-pilot-protocol.md) | **Draft** (2026-12-21; revised 2026-12-22 and 2026-12-26 after cross-vendor reviews). Study protocol for the CAM-06 argument-labeling pilot (rung P of `argscope-calibration.md`): roles, admission, cleaning and segmentation, rubric hard-case rules, two-family labeling with context-fit and failure-evidence rules, instrument-fit trial, freeze order, seeded audit sample, adjudication rule, two-stage label QC with an applicability decision table, custody of outputs, prerequisites to build, and what the two remaining owner decisions need. Protocol only; runs and builds nothing. |
| [`cam-06-argument-pilot-producers.md`](cam-06-argument-pilot-producers.md) | **Built** (filed 2026-12-22 with its implementation). `setec.core.argument_pilot_producers`: writes every record the argument descriptive-report builder reads, renders the labeling prompt, checks context fit and parses labeler replies strictly. A run with no reply is bound as a typed failure record. Library only; calls no model and measures nothing. |
| [`cam-06-label-qc-comparison.md`](cam-06-label-qc-comparison.md) | **Built** (filed 2026-12-22 with its implementation). `setec.core.argument_label_qc`: draws the seeded blind-audit sample and compares the two labelers, the adjudication and the audit reader in two stages, around the applicability decision. `tools/cam06_pilot_demo.py` runs the repository's pilot components on made-up documents; the operator's private steps are not in it. Describes labels; no accuracy figure, no pass or fail. |
| `_TEMPLATE.md` | Copy this to start a new spec. |

The research-grade specs once listed here as future work — EditLens edit-magnitude (13),
intrinsic-dimension/PHD (14), Raidar rewriting-invariance (15) — have all **shipped** (see
the flipped statuses above); their model/corpus tiers run on the local box.

## Specs 22–35 — arXiv-shortlist wave

Built by the autonomous shortlist loop and **not** in the index above. Status verified
2026-07-02 against `capabilities.d/` + the fleet inventory. Spec numbers repeat (a number
is a wave group, not a unique id).

**Shipped:** 22 set-level-diversity (`set_level_diversity`) · 23 rank-turbulence-delta
(`rank_turbulence_audit`) · 24 dependency-distance (`dependency_distance_audit`) ·
26 fallacy-warrant-scan (`fallacy_scan`) · 27 embedding-explanation (`cosine_explanation`) ·
28 cross-doc-originality (`cross_doc_novelty_profile`) · 29 watermark-probe (`watermark_probe`;
cut recommended) · 30 gaqcorpus-argquality (`argquality_dimension_profile`) · 30 gram2vec ·
30 homogeneity-audit (`homogeneity_audit`) · 30 specdetect-lastde (`specdetect_audit`) ·
31 dependency-distance-distribution (M1, folded into `dependency_distance_audit`) ·
31 tocsin-token-cohesiveness (`tocsin_audit`) · 32 deepa2-enthymeme (`enthymeme_gapflag`) ·
32 function-word-adjacency (`function_word_adjacency_audit`) · 32 gec-linguistic-error
(`gecscore_audit`) · 32 lambdag (`lambdag_audit`) · 32 rank-space-detectllm (`rank_space_audit`) ·
32 structural-shuffle-perplexity (`structural_shuffle_audit`) · 33 distinct-diversity
(`distinct_diversity_audit`) · 33 paraphrase-robustness (`paraphrase_robustness`) ·
34 model-family-attribution (`model_family_attribution`).

**Also shipped** (verified on `main` 2026-07-02 — these were *wrongly* listed as open in an
earlier draft of this note; their feature branches were deleted on merge, and stale **local**
branch copies fooled a branch-existence check — use `gh pr` / merged-artifact-on-`main`, never
local branches, as the open-signal):
- 16 raid-dipper-robustness — RAID transforms + `paraphrase_ladder` (PR #240)
- 25 tdetect-tail-normalization — T-Detect normalization on `fast_detect_curvature` (PR #228). **Note:** review deliberately **removed `p_value_t`** as statistically unsupported.
- 28 eval-discipline-bundle — all 5 sub-items (PR #242)
- 28 styledistance-encoder-upgrade — encoder seam behind `voice_fingerprint` / `crosslingual_voice_distance` (`test_styledistance_encoder_upgrade.py`); the real encoder is the optional local tier
- 31 llm-verifier-authorship — `voice_verifier` surface (`0f00399`)
- 32 diveye-surprisal-diversity — `diveye_signals.py` (PR #258)
- 35 host-delegated-judge — `agent_host` provider, `argument_judge` / `narrative_judge` wired (`da47454`); follow-on rolled `agent_host` into `argquality` / `fallacy` / `warrant` + closed the `voice_verifier.py` `--judge` CLI gap (PR #293, #295)

**Genuinely open:**

| Item | State | Cloud verdict |
|---|---|---|
| 21 attribution-refusal-lab | build-gated on the strong-foil decision | ✅ M1 cloud (Tier 2), gated |
| **Spec 25 tail coordinate** *(open thread)* | spec reconciled to the shipped `curvature_t` (PR #294); `p_value_t` removed as unsupported — **do not re-add**. Still open: `curvature_t` is a constant rescale of `curvature_score` (discrimination-inert), so whether to expose T-Detect's tail comparison as a renamed non-probability heuristic coordinate | maintainer design call |

**Built:** 71 deterministic shingle-dedup library (`shingle_dedup`; PR #339, merged 2026-07-22) on the
existing `voice_coherence_acquisition` surface. It is a stdlib, CPU-only staging
utility for exact 8-token overlap measurement, not a new inference surface. Its
0.35/0.60 containment tiers are operationally uncalibrated review-queue labels;
it neither calls a pair a duplicate nor makes an authorship, provenance, quality,
or AI/human claim. See [`71-shingle-dedup-library.md`](71-shingle-dedup-library.md).

## Lifecycle of a spec

1. **Draft** — fill `_TEMPLATE.md`; resolve the license gate from the research brief.
2. **Ready** — contract section complete enough to dispatch; listed "ready" in the plan.
3. **In build** — a feature branch implements against the contract.
4. **Shipped** — merged; `capabilities.d/<id>.yaml` fragment added; readiness matrix regenerates;
   CHANGELOG line written; spec's "status" updated to point at the shipped script.
5. **Calibrated** (optional) — labeled-corpus calibration + PROVENANCE entry promotes
   the capability's manifest `status` from `heuristic`/`empirically_oriented`.
