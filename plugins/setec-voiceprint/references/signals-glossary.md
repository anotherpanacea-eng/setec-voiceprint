# SETEC Voiceprint: Stylometric Signals Glossary

Terse reference for every analytical measurement SETEC computes on prose. See the generated handbook signal index for the current path inventory.

This document is the framework's authoritative index of names, signal paths, polarity, and calibration status. Long-form pedagogy — worked before/after examples, interpretive guidance, register-specific case studies, the rhetorical-bankruptcy framing for the AIC family — lives in the framework's external primer (in development; see the Glass-Box Stylometry Sequence for the maintained track). Operators wanting more than the metadata block should consult that.

## Reading the entries

Each entry block carries the signal's metadata on a single line:

    `signal.path` · family · polarity · **status** · provenance note

**Polarity arrows.** Read `↓` as lower values, `↑` as higher values, `↔` as either extreme and `—` as no specified direction. Each arrow describes a measured property in the stated comparison. It cannot establish authorship or AI use.

**Status (4-tier + 1, retiered v1.66.0 per `internal/SPEC_calibration_status_retier.md`).**

- **calibrated** — Corpus-tested with reported performance metrics (FPR, TPR, AUC, ROC, or distribution moments). Provenance cites the corpus + version + reported metrics. Per the Stylometry-to-the-people policy, the framework ships no calibrated thresholds as load-bearing defaults; the registry's calibrated count is expected to be 0 until operators run their own calibration locally.
- **literature_anchored** — Based on published metric behavior in peer-reviewed or recognized open-access work. Provenance cites the publication.
- **empirically_oriented** — Based on local experimentation (`voice_profile.py` aggregation, internal fixture testing, the `references/calibration-findings-*.md` track). Provenance cites the local source.
- **heuristic** — Plausible working value awaiting validation. Provenance is `null`. Default for new signals. The §5.4 calibration corpus track in `ROADMAP.md` is the named promotion path: `heuristic` → `calibrated` as corpus data lands.
- **structural_only** — Non-inferential substrate for downstream work and not
  thresholded directly (e.g., `function_word_ratio` feeds Burrows Delta). In the
  capability registry this same status also covers operator tooling such as
  acquisition: it can be user-facing, but it makes no calibration-maturity claim.

**Length floors and dependencies** are noted per entry where they matter.

## Contents

- [Tier 1: Variance signals](#tier-1-variance-signals)
- [Tier 2: Syntactic signals](#tier-2-syntactic-signals)
- [Tier 3: Trajectory signals](#tier-3-trajectory-signals)
- [Tier 4: Surprisal signals](#tier-4-surprisal-signals)
- [AIC-7: Discourse Leak / Assistant-Register Intrusion](#aic-7-discourse-leak)
- [AIC-8: Aesthetic Authority Laundering](#aic-8-aesthetic-authority-laundering)
- [AIC-9: Closure Inflation](#aic-9-closure-inflation)
- [Voice-distance signals](#voice-distance-signals)
- [Voice-drift signals](#voice-drift-signals)
- [House-style decomposition](#house-style-decomposition-signals)
- [POV-voice signals](#pov-voice-signals)
- [Mimicry / cosplay signals](#mimicry-cosplay-signals)
- [Semantic preservation signals](#semantic-preservation-signals)
- [Phraseology signals](#phraseology-signals)
- [Punctuation cadence signals](#punctuation-cadence-signals)
- [Stance / modality signals](#stance-modality-signals)
- [Bigram-KL signals](#bigram-kl-signals)
- [Repetition signals](#repetition-signals)
- [Book-scale token signals](#book-scale-token-signals)
- [Book-scale semantic signals](#book-scale-semantic-signals)
- [Narrative-decision signals](#narrative-decision-signals)
- [Argument-decision signals](#argument-decision-signals)
- [AGD move-scan observations](#agd-move-scan-observations)
- [Signal inventory](#signal-inventory)

---

## Tier 1: Variance signals

Layer A; cheapest signals; no baseline required. Six of nine carry local empirical anchors from the `editlens_v1_findings_2026-05-10` calibration run.

### Sentence-length burstiness (B)

`tier1.sentence_length.burstiness_B` · tier1-variance · ↓ · **empirically_oriented** · editlens_v1_findings_2026-05-10 (da_AUC 0.683, FPR 0.93%, TPR 7.0%)

Normalized sentence-length variance: `B = (SD − mean) / (SD + mean)` over per-sentence word counts. Range `[-1, 1]`. Lower = more uniform sentence lengths. Length floor 200 tokens.

### Sentence-length standard deviation

`tier1.sentence_length.sd` · tier1-variance · ↓ · **empirically_oriented** · editlens_v1_findings_2026-05-10 (da_AUC 0.695)

Population SD of per-sentence word counts. Range `[0, ∞)` words. The variance threshold requires 5,000 words. Heavily register-dependent — the strongest standalone variance signal in the 2026-05-10 EditLens findings, but use the personal-baseline z-score over the raw absolute threshold.

### Moving-average type-token ratio (MATTR)

`tier1.mattr.value` · tier1-variance · ↓ · **literature_anchored** · mattr_literary_fiction_baseline_window_50

Slide a 50-token window, compute type/token in each, average. Range `[0, 1]`. Length floor 300 tokens. Literary-fluent fiction sits 0.70-0.82 at window 50.

### Measure of textual lexical diversity (MTLD)

`tier1.mtld` · tier1-variance · ↓ · **heuristic**

Tokens needed before TTR drops below 0.72; forward/backward-pass average. Range `[0, ∞)` tokens. Length floor 500. Noisy below the floor.

### Yule's K

`tier1.yules_k` · tier1-variance · ↑ · **heuristic**

`K = 10⁴ × (Σcount² − N) / N²` over the word-frequency distribution. Range `[0, ∞)`. Length floor 500 tokens. Sensitive to high-frequency-word outliers.

### Shannon entropy

`tier1.shannon_entropy_bits` · tier1-variance · ↓ · **literature_anchored** · shannon_entropy_native_fiction_literature

Information entropy of word-frequency distribution: `H = −Σ p_i log₂ p_i`. Range `[0, log₂(vocab_size)]` bits. Length floor 2000 tokens. Native English fiction sits 9.5-10.5 in the literature; threshold deliberately set low to spare focused-vocabulary registers.

### Flesch-Kincaid grade-level standard deviation (FKGL SD)

`tier1.fkgl.sd` · tier1-variance · ↓ · **empirically_oriented** · editlens_v1_findings_2026-05-10 (da_AUC 0.635)

Per-sentence FKGL = `0.39 × W + 11.8 × (Sy/W) − 15.59` then SD across sentences. Range `[0, ∞)` grade levels. Length floor 200 tokens. Lower values mean less variation in grade level between sentences.

### Connective density

`tier1.connective_density.per_1000_tokens` · tier1-variance · ↑ · **empirically_oriented** · editlens_v1_findings_2026-05-10 (da_AUC 0.529)

Discourse-marker count (≈50 curated connectives: furthermore, moreover, however, …) per 1000 tokens. Range `[0, ∞)`. Length floor 200 tokens. Academic prose elevates naturally; calibrate against register baseline.

### Function-word ratio

`tier1.function_words.function_word_ratio` · tier1-variance · — · **structural_only**

Proportion of tokens in the curated FUNCTION_WORDS set. Range `[0, 1]`. Not thresholded — feeds Burrows Delta voice-distance computations. Stable across registers within an author (typically 0.45-0.55).

---

## Tier 2: Syntactic signals

Layer A continuation; requires spaCy (`en_core_web_sm` or larger).

### POS-bigram entropy

`tier2.pos_bigrams.entropy_bits` · tier2-syntax · — · **empirically_oriented** · voice_profile_aggregation_v1

Shannon entropy over POS-bigram (e.g., DET-NOUN, ADJ-NOUN) frequency distribution. Range `[0, log₂(unique_bigrams)]` bits. With 17 coarse tags the ceiling is log₂(289), about 8.17 bits. Feeds POS-bigram KL.

### POS-bigram KL divergence

`baseline_divergences.pos_bigrams.kl` · tier2-syntax · ↑ · **literature_anchored** · pos_bigram_kl_distributional_diagnostics

`KL(target ‖ baseline) = Σ p(b) log₂(p(b)/q(b))` with Laplace smoothing. Range `[0, ∞)` bits. Length floor 500 tokens. Higher values mean a larger departure from the baseline distribution of POS bigrams.

### Mean dependency distance SD (MDD SD)

`tier2.mdd.sd` · tier2-syntax · ↓ · **empirically_oriented** · editlens_v1_findings_2026-05-10 (da_AUC 0.585)

Per-sentence mean dependency distance via spaCy parse; then SD across sentences. Range `[0, ∞)` tokens. The variance threshold requires 300 words. Minimum 2 sentences.

### Dependency-distance distribution (adjacent / long-range share)

`dependency_distance_audit:adjacent_share` / `:long_range_share` · syntactic-shape · — · **heuristic**

The *distribution* of dependency distances `d = |i − head.i|` (histogram + adjacent-link share `d=1` + long-range tail `d ≥ 7`); the scalar MDD mean/SD is reused from `mdd_stats` (above). Descriptive, no verdict. Range `[0, 1]` (shares). Length floor 150 tokens. Parser-tier (spaCy `en_core_web_sm`; abstains without it). NOT length-controlled — `mean_sentence_length` co-reported. Spec 24 (arXiv:2211.14620).

### Dependency-distance distribution SHAPE (variance / skew / kurtosis / tail quantiles)

`dependency_distance_audit:shape` · syntactic-shape · — · **heuristic**

The *geometry of the DDD curve* — descriptors of the **pooled per-link** distance distribution, distinct from the histogram and from `mdd_sd`: population `variance`/`sd`, Fisher-Pearson skewness `g1` and excess kurtosis `g2`, and nearest-rank tail quantiles `p50`/`p90`/`p99`/`max`. The shape `sd` is the within-POOL per-link SD — **not** `mdd_sd` (which is the across-SENTENCE SD of per-sentence MDD means). Right-skew (`g1>0`) and heavy tail (`g2>0`) are the expected curve shape. Descriptive, **no verdict, no band** — skew/kurtosis are moments, not a complexity score. `skewness`/`excess_kurtosis` are `null` (not `0.0`) when `sd==0` or `n_links<3`. `variance`/`sd`/`quantiles` range `[0, ∞)`; `skewness`/`excess_kurtosis` signed. M1 stdlib (no numpy/scipy). Parser-tier (inherits spec-24's spaCy gate). Spec 31 (arXiv:2211.14620).
### Named-feature style vector (gram2vec)

`style_vectorizer:vector_flat` (+ optional `baseline_reference.per_dimension[].z` / `.band`) · stylometric-vector · — · **heuristic**

The interpretable (glass-box) document vector: every dimension a human-named stylometric feature (function words, char n-grams 3/4/5, punctuation, paragraph/dialogue, pronoun/modal/negation), reused verbatim from `stylometry_core.extract_features(include_spacy=False)`. **No aggregate scalar** — there is nothing to threshold or rank on (the strongest no-verdict guarantee). Single mode emits the FULL family inventory (all 135 function words, no cap); `--baseline-dir` adds a per-dimension reference distribution + a PROVISIONAL band (mean ± k·sd), held-out disjoint. `z` is signed (`null` when `sd==0`); frequencies/rates `≥ 0`. Length floor 500 words. Stdlib (M1); spaCy POS/dependency families are M2. Spec 30 (arXiv:2406.12131).

---

## Function-word-network signals

The graph-structure read of the function-word transition network (`function_word_adjacency_audit`, spec 32; arXiv:1406.4469). The four band-driving signals below are PROVISIONAL / operator-side structure-concentration cues (`calibration_status.n_calibrated == 0`); the band is suppressed below the `total_transitions` floor (200). M1 stdlib + numpy, no networkx, no model. Polarity arrows mark the structure-concentration direction the cue fires on; **none is a verdict** — they drive a descriptive band only, and there is no derived band score. The raw graph measurements (`results.graph` / `results.centrality` / `results.transition_entropy` / `results.motifs`) are reported as values, not thresholded.

### Low global transition entropy

`function_word_adjacency_audit:band.flagged_signals[low_global_transition_entropy]` · function-word-network · ↓ · **heuristic**

Fires when the Shannon entropy (bits) of the FULL function-word transition matrix (`results.transition_entropy.global_bits`, computed over the whole distribution, not the grammar audit's top-20 view) is below the provisional cut (4.0 bits). Lower = a more concentrated / predictable transition structure. Range `[0, ∞)` bits. Floor: band offered only at `total_transitions >= 200`.

### High PageRank concentration

`function_word_adjacency_audit:band.flagged_signals[high_pagerank_concentration]` · function-word-network · ↑ · **heuristic**

Fires when the Gini concentration of the PageRank centrality vector (`results.centrality.pagerank_gini`) exceeds the provisional cut (0.65). Higher = centrality mass concentrated on a few function-word hubs. PageRank is damped power iteration (damping 0.85, dangling nodes uniform). Range `[0, 1]`.

### Low per-node entropy mean

`function_word_adjacency_audit:band.flagged_signals[low_per_node_entropy_mean]` · function-word-network · ↓ · **heuristic**

Fires when the mean over active nodes of each node's outgoing-transition entropy (`results.transition_entropy.per_node_mean_bits`) is below the provisional cut (1.5 bits). Lower = each function word's successor distribution is more predictable. Range `[0, ∞)` bits.

### Low graph density

`function_word_adjacency_audit:band.flagged_signals[low_graph_density]` · function-word-network · ↓ · **heuristic**

Fires when the directed graph density (`results.graph.density` = realized off-diagonal edges / possible) is below the provisional cut (0.10). Lower = a sparser transition network. Range `[0, 1]`. Confounded by length / function-word-set coverage (`n_active_nodes`, `total_transitions` co-reported); NOT length-controlled.

---

## Tier 3: Trajectory signals

Layer A continuation; requires sentence-transformers (preferred) or TF-IDF fallback.

### Adjacent-sentence cosine, mean

`tier3.adjacent_cosine.mean` · tier3-trajectory · ↓ · **heuristic**

Mean cosine of neighboring sentence vectors. At least two sentences form one pair. The variance audit checks for values below 0.60 only at 200 words or more and with an explicit comparator class. The earlier MAGE study reversed the source labels and cannot support the direction or cutoff. A baseline directory alone does not enable this check.

### Adjacent-sentence cosine, standard deviation

`tier3.adjacent_cosine.sd` · tier3-trajectory · ↓ · **empirically_oriented** · editlens_v1_findings_2026-05-10 (da_AUC 0.681)

SD of neighboring sentence cosines. Lower values mean more uniform transitions. The variance threshold requires 300 words.

### Semantic trajectory cosine series

`semantic_trajectory_audit:window_trajectories[i].cosine_to_next` · tier3-trajectory · ↔ · **heuristic**

Per-window cosine similarities across paragraph-level windows. Range `[-1, 1]` per pair. Diagnostic shape; not thresholded.

### Semantic trajectory slope

`semantic_trajectory_audit:trajectory_analysis.slope` · tier3-trajectory · ↔ · **heuristic**

Linear regression of adjacent-window cosine against window position. Slope ∈ ℝ; `R² ∈ [0, 1]`. Diagnostic, not pass/fail.

---

## Tier 4: Surprisal signals

Per-token surprisal under a causal LM (default TinyLlama). The measurements have a DivEye literature anchor (Basani & Chen, TMLR 2026). The variance thresholds are provisional heuristics. Standalone `surprisal_audit` has no word floor.

**Comparison scope.** The arrows describe smoothing for a particular model and register. The `mage` option retains opposite directions for replay. The earlier MAGE study used reversed class labels, so it cannot validate those directions or the cutoffs. Treat its provenance in older reports as withdrawn.

### Per-token surprisal mean

`tier4.surprisal.mean` · tier4-surprisal · ↓ · **literature_anchored** · diveye_basani_chen_tmlr_2026

Arithmetic mean of `−log₂ P(token_i | prefix)` in bits. The variance threshold requires 300 words.

### Per-token surprisal SD

`tier4.surprisal.sd` · tier4-surprisal · ↓ · **literature_anchored** · diveye_basani_chen_tmlr_2026

Spread of the per-token surprisal series in bits. The variance threshold requires 300 words.

### Per-token surprisal autocorrelation, lag 1

`tier4.surprisal.autocorrelation.lag_1` · tier4-surprisal · ↑ · **literature_anchored** · diveye_basani_chen_tmlr_2026

`ACF(1) = Cov(X_t, X_{t+1}) / Var(X)` over the surprisal series. The variance threshold requires 500 words. Standalone autocorrelation needs at least 30 scored values.

> **DivEye diversity signals (spec 32, M1 — not yet a surface).** `scripts/diveye_signals.py` adds the four DivEye temporal / distribution-shape signals beyond the three above — the delta (1st-order difference) series, the acceleration (2nd-order difference) series, the Shannon entropy of the surprisal histogram, and the lag-1 ACF of the acceleration series — and `aggregate_diveye_signals` assembling the full nine-signal DivEye vector (reusing the F1–F4/F9 surprisal moments). It is a stdlib math helper over an injected surprisal series (`TASK_SURFACE = None`, no `--tier4` surface), not a registered detection surface; the discrimination surface + classifier are the experiment-gated M2 seam. arXiv:2509.18880 (PROVISIONAL on this checkout — see `specs/32-diveye-surprisal-diversity.md`).

---

## AIC-7: Discourse Leak

Named-pattern density from `aic_pattern_audit.py`. Regex-based; cheap. Enable via `variance_audit.py --aic7`.

### Correctio density

`patterns.correctio.density_per_1k` · aic-7-discourse-leak · ↑ · **heuristic**

Density of "not X, but Y" inline + "It is not X. It is Y" frames per 1000 words. Length floor 400. Schnell case-study anchor (15.8/1k for one essayist) is a single-author empirical anchor, not a calibrated band; current threshold 12.0 is conservative below it.

### Triplet density

`patterns.triplet.density_per_1k` · aic-7-discourse-leak · ↑ · **heuristic**

Density of 3- or 4-item comma-and lists ("X, Y, and Z") per 1000 words. Length floor 400.

### Manifesto cadence density

`patterns.manifesto_cadence.density_per_1k` · aic-7-discourse-leak · ↑ · **heuristic**

Density of 3+ consecutive sentences with anaphoric heads per 1000 words. Length floor 400.

### Professional parallel stack density

`patterns.professional_parallel_stack.density_per_1k` · aic-7-discourse-leak · ↑ · **heuristic**

Density of 3+ adjacent paragraphs sharing an "A X may Y" opening clause structure per 1000 words. Length floor 400.

---

## AIC-8: Aesthetic Authority Laundering

Image-conjunction and prestige-metaphor scatter detectors. Enable via `variance_audit.py --aic8`. Requires spaCy + `en_core_web_md` or `_lg` (word vectors) + a locally acquired Brysbaert concreteness CSV; without it, AIC-8 is explicitly unavailable.

### Image conjunction density

`aic_8_9.image_conjunction_density.value` · aic-8-laundering · ↑ · **heuristic**

Abstract-concrete word pairs from dependency parse, filtered by concreteness gap ≥ T1 (default 2.5) AND embedding cosine ≤ T2 (default 0.4). Density per 1000 tokens. Length floor 400. Conventional idioms can pass both filters on Brysbaert data. Calibration is pending.

### Prestige-metaphor scatter

`aic_8_9.prestige_metaphor_density.domain_scatter_entropy` · aic-8-laundering · ↑ · **heuristic**

Normalized Shannon entropy of prestige-domain distribution across detected image conjunctions. Range `[0, 1]`. Length floor 400. Domain classification: hardcoded list of 18 spec-named domains (architecture, grammar, machinery, …) + WordNet hypernym fallback. High entropy + elevated density = metaphor confetti.

---

## AIC-9: Closure Inflation

Kicker-shape paragraph-final detector. Enable via `variance_audit.py --aic9`. Regex with optional spaCy POS check.

### Kicker density

`aic_8_9.kicker_density.value` · aic-9-closure-inflation · ↑ · **heuristic**

Proportion of paragraphs whose final sentence is kicker-shaped: ≤ 15 words, declarative period-final, no digits, no proper nouns. Range `[0, 1]`. Length floor 400 tokens. Spec threshold 0.25 sits above register-typical contemporary essay (~0.08).

---

## Voice-distance signals

Compare a draft against a personal or register-matched baseline. In `voice_distance.py`, replace `<family>` with a feature family such as `function_words`.

### Burrows Delta by feature family

`voice_distance:families.<family>.burrows_delta` · voice-distance · ↑ · **empirically_oriented** · voice_profile_aggregation_v1

Mean absolute z-score across features with positive baseline SD. Match the baseline by topic and register. Below about 20,000 baseline words the comparison becomes less stable and the uncertainty bands widen. For a separate check, `--bootstrap` compares function-word distance with length-matched baseline windows.

### Cosine distance to the baseline centroid

`voice_distance:families.<family>.cosine_distance_to_centroid` · voice-distance · ↑ · **empirically_oriented** · voice_profile_aggregation_v1

`1 − cosine_similarity(draft, centroid)` for the feature family. The centroid averages the baseline vectors before measuring distance. Higher values indicate a greater difference in direction.

### Mean cosine distance to individual baseline documents

`voice_distance:families.<family>.cosine_distance_to_baseline_mean` · voice-distance · ↑ · **empirically_oriented** · voice_profile_aggregation_v1

Mean of the defined cosine distances from the draft to each baseline document in the feature family. This can differ from the distance to the centroid.

### Grammar likelihood-ratio (LambdaG)

`lambdag_audit:lambda_g` / `:lambda_g_per_token` · authorship-verification · ↔ · **heuristic**

Log-likelihood-ratio of a query's POS-sequence grammar under a count-based n-gram LM trained on a **reference-author** corpus vs one trained on a **background** corpus: `lambda_g = logL_ref − logL_bg` (nats; `lambda_g_per_token` length-normalized). `> 0` = grammar more probable under the reference author. The LR sibling of Burrows Delta (same `voice_coherence` surface). Signed real ∈ ℝ; PROVISIONAL 3-level *leaning* band, **no same/different-author verdict**. Corpus-relative (a thin/mismatched background inflates or flips the sign). Reference/background must be **held-out disjoint** (anti-Goodhart). Parser-tier (spaCy `en_core_web_sm`; abstains without it). Length floor 150 words. Spec 32 (arXiv:2403.08462).

---

### LuAR cosine distribution

`authorship_embedding:cosine_distribution` · style-embedding · — · **empirically_oriented** · voice_fingerprint card, provisional, no calibrated cutoff

Single mode summarizes pairs of windows. Two-corpus and n-way modes summarize each window against a candidate centroid. Compare like encoders and windowing only.

### LuAR document comparison

`cosine_explanation:luar_cosine` · embedding-explanation · — · **uncalibrated** · cosine_side_by_side_v1

The cosine between two normalized window centroids accompanies named similarities. Agreement compares sides of a provisional midpoint. It does not apportion the cosine.

## Voice-drift signals

Cross-period stylometric variance from `voice_drift_tracker.py`. Requires date-tagged baseline.

### Voice drift (cross-period CV)

`voice_drift_tracker:drifting_features` · voice-drift · ↑ · **heuristic**

Per-feature coefficient of variation across time periods: `SD(period_means) / mean(period_means)`. Range `[0, ∞)`. High CV = drifting feature.

### Voice stability

`voice_drift_tracker:stable_features` · voice-drift · ↓ · **heuristic**

Inverse of voice drift: features with low cross-period CV. The durable idiolect surface.

---

## House-style decomposition signals

Nested-baseline idiolect-vs-house attribution-of-variation from `house_style_decomposition.py`. Requires a curated baseline ladder with BOTH isolating levels (`different_context` + `different_authors_same_org`) and ≥ 3 distinct authors at the house level. **No verdict, no authorship call, no probability.** Calibration PROVISIONAL; all signals are `heuristic` (margin=0.15 is an operator knob, not a calibrated cut). Within-this-ladder contrasts only — not population-calibrated.

### Per-level Burrows-Delta (per M1 family, per level)

`house_style_decomposition:per_level_family_delta.<level>.<family>` · house-style · — · **heuristic**

Burrows-Delta from the target to each present baseline level, per feature family (`function_words`, `char_ngrams_3/4/5`, `punctuation`, `paragraph_dialogue`, `pronoun_modal_negation`). Smaller delta = target is closer to that level's baseline for that family. Not comparable across different ladder configurations.

### Signed idiolect-vs-house contrast (per M1 family)

`house_style_decomposition:idiolect_house_contrast.<family>` · house-style · — · **heuristic**

`D[different_authors_same_org] − D[different_context]` per family. POSITIVE = idiolect-borne (target tracks its own cross-house idiolect more than the house's other authors). NEGATIVE = house-borne (target tracks the house's other authors more). `|contrast| < margin` → `shared_or_indistinct`. Sign convention fixed: `positive_idiolect_borne`.

### Attribution labels (per M1 family)

`house_style_decomposition:attribution.<family>` · house-style · — · **heuristic**

Descriptive label from the closed vocab `{idiolect_borne, house_borne, shared_or_indistinct}`. NEVER an authorship determination. `shared_or_indistinct` is the designed center. Spec-wave-4 Tier-4a; refs: Burrows (2002) "Delta" (*Computers and the Humanities* 37(3)), `setec-scratch/spec-wave-4/tier4a-house-style-decomposition.md`.

---

## POV-voice signals

Multi-POV cross-character comparison from `pov_voice_profile.py`. Requires manifest with `pov` field.

### POV voice-distance matrix

`pov_voice_profile:pairwise_distances` · pov-voice · ↑ · **heuristic**

Pairwise Burrows Delta + cosine distance between POV characters. Delta units + `[0, 1]`. Requires ≥ 5K words per POV for stable estimates.

### POV voice-collapse verdict

`pov_voice_profile:voice_collapse_verdict` · pov-voice · ↑ · **heuristic**

Sparse list of pairs whose Delta falls strictly below the heuristic threshold. A missing row carries no Boolean finding.

---

## Mimicry / cosplay signals

From `mimicry_cosplay_audit.py`. Joint condition with voice-distance signals.

### Lexical mimicry survival rate

`mimicry_cosplay_audit:lexical_survival.survival_rate` · mimicry · ↑ · **heuristic**

Fraction of distinct baseline signature phrases that survive in the target, at most 1. The default high-survival cutoff is 0.6. Read alongside syntactic Delta.

### Syntactic mimicry (POS-trigram Delta)

`mimicry_cosplay_audit:syntactic_delta.overall` · mimicry · ↑ · **heuristic**

Burrows Delta on POS-trigram relative frequencies. Standardized distance units. High lexical survival + high syntactic Delta = cosplay signature.

---

## Semantic preservation signals

Before/after restoration checks from `semantic_preservation_check.py`. Diagnostic; no polarity.

### Claim inventory preservation

`semantic_preservation_check:preservation.claim_inventory.before_count` (+ `after_count`, `change`) · semantic-preservation · — · **heuristic**

Approximate declarative-sentence count before vs. after. Regex-based proxy for propositional content.

### Named-entity preservation

`semantic_preservation_check:preservation.named_entities.*` · semantic-preservation · — · **heuristic**

Count of proper-noun named entities (PERSON/ORG/GPE) before vs. after. spaCy NER preferred; regex fallback.

### Citation / authority preservation

`semantic_preservation_check:preservation.citations_and_authorities.*` · semantic-preservation · — · **heuristic**

Count of evidential frames ("according to X", "X argues", "Y shows") before vs. after. Regex-based.

---

## Phraseology signals

From `phraseological_signature_audit.py`. Multi-word construction inventory.

### Lexical bundle survival

`phraseological_signature_audit:categories.lexical_bundles` · phraseology · — · **heuristic**

Proportion of baseline 3-/4-gram bundles (`min_count ≥ 2`) reappearing in target. Range `[0, 1]`.

### Slot-frame survival

`phraseological_signature_audit:categories.slot_frames` · phraseology · — · **heuristic**

Hits per writer-characteristic variable-slot frame ("not X but Y", "the X of the Y"). 12 curated frames.

### Idiom survival

`phraseological_signature_audit:categories.idioms` · phraseology · — · **heuristic**

Hits per curated English idiom (~45 entries: "by and large", "on the other hand"). Voice-bearing register markers.

### Stance-frame survival

`phraseological_signature_audit:categories.stance_frames` · phraseology · — · **heuristic**

Hits per evaluative stance frame ("it seems to me", "to be honest"). 7 curated frames.

### Hapax-phrase survival

`phraseological_signature_audit:categories.hapax_phrase_survival` · phraseology · — · **heuristic**

Proportion of one-of-a-kind baseline 3-grams reappearing in target. Range `[0, 1]`. Pair with syntactic-distance for cosplay adjudication.

---

## Punctuation cadence signals

From `punctuation_cadence_audit.py`. Voice-bearing punctuation profile.

### Sentence-final punctuation distribution

`punctuation_cadence_audit:sentence_final_distribution` · punctuation · — · **heuristic**

Shares of sentence-final marks in three categories, `period`, `question` and `exclamation`. Each ranges from 0 to 1. With no matching marks the audit defaults to a period share of 1.

### Punctuation bigrams

`punctuation_cadence_audit:punctuation_bigrams` · punctuation · — · **heuristic**

Up to 20 most common leading pairs. Only the first two characters of each punctuation run count.

### Interruption grammar

`punctuation_cadence_audit:interruption_grammar` · punctuation · — · **heuristic**

Per-1000-word density of parenthetical / em-dash / appositive interruptions. Range `[0, ∞)` per pattern.

### Comma-period share

`punctuation_cadence_audit:comma_period_share` · punctuation · — · **heuristic**

Commas plus periods divided by the sum of commas, periods, semicolons, colons, em dashes, parentheses and ellipses. If that sum is zero the code returns 1.0 by convention.

---

## Stance / modality signals

From `stance_modality_audit.py`. Per-marker densities.

### Deontic modality density

`stance_modality_audit:markers.deontic_modality.density_per_1k` · stance-modality · — · **heuristic**

Frequency of obligation language (must, shall, ought, required) per 1000 words.

### Epistemic modality density

`stance_modality_audit:markers.epistemic_modality.density_per_1k` · stance-modality · — · **heuristic**

Frequency of possibility / uncertainty language (may, might, could) per 1000 words.

### Hedge density

`stance_modality_audit:markers.hedge.density_per_1k` · stance-modality · — · **heuristic**

Frequency of hedge markers (somewhat, sort of, arguably) per 1000 words.

### Booster density

`stance_modality_audit:markers.booster.density_per_1k` · stance-modality · — · **heuristic**

Frequency of assertive intensifiers (clearly, obviously, definitely) per 1000 words.

### Evidential density

`stance_modality_audit:markers.evidential.density_per_1k` · stance-modality · — · **heuristic**

Frequency of source-of-knowledge markers (seems, suggests, shows, indicates) per 1000 words.

### First-person stance density

`stance_modality_audit:markers.first_person_stance.density_per_1k` · stance-modality · — · **heuristic**

Frequency of first-person evaluative frames ("I think", "we argue") per 1000 words.

### Refusal / negation density

`stance_modality_audit:markers.refusal.density_per_1k` · stance-modality · — · **heuristic**

Frequency of careful refusal/limitation phrases ("cannot conclude", "this does not show") per 1000 words.

---

## Bigram-KL signals

From `bigram_diff.py`. Per-bigram decomposition of POS-bigram KL.

### Per-bigram KL contribution

`bigram_diff:top_contributors` · bigram-kl · ↑ · **heuristic**

Per-bigram `p(b) × log₂(p(b)/q(b))` over target vs. baseline. Bits × probability (signed). Top-N reported (default 20).

---

## Repetition signals

From `repetition_audit.py`. Vocabulary over-representation vs. baseline.

### Vocabulary repetition ratio

`repetition_audit:candidates[i].ratio` · repetition · ↑ · **heuristic**

`target_freq / baseline_freq` per candidate word, normalized per 1000 tokens. Range `[0, ∞)`. Filtered to `min_ratio ≥ 1.0`.

### Cluster maximum

`repetition_audit:candidates[i].cluster_max` · repetition · ↑ · **heuristic**

Maximum occurrences of a word in any 300-token sliding window. Diagnostic for concentrated vs. distributed repetition.

---

## Book-scale token signals

From `book_scale_coherence_audit.py` (Spec 85, M1 token lens), after Nhek, Biancolillo and Defenu, *Natural in form, artificial in meaning: AI writing at book scale* (arXiv 2612.06971). Length floor 750 words; the paper's validated range starts at about 75,000 words (100,000 cl100k tokens). Every value is read against same-length references (`--reference-dir`), never alone. The polarity arrows carry the paper's direction of difference (its table S4: one 7B generator at high temperature against Project Gutenberg books, offsets in natural-book IQRs) for orientation only; they are not calibrated here and may move with generator, decoding and editing. The same tool reports more token descriptors (type-token ratio, hapax shares, burstiness, conditional entropies S0 to S4) without a glossary polarity.

### Heaps exponent

`book_scale_coherence_audit:tokens.distribution.heaps_exponent.value` · book-scale-tokens · ↓ · **heuristic**

Slope of log vocabulary against log prefix length over up to 32 prefixes from 1,000 tokens to the end. Lower = vocabulary grows more slowly. The paper's strongest separator (generated books -2.29 IQR). Flagged `short_range` under 10,000 tokens.

### Vocabulary size

`book_scale_coherence_audit:tokens.distribution.vocabulary_size.value` · book-scale-tokens · ↓ · **heuristic**

Distinct tokens in the text. Length-dependent: compare only at matched length. Paper: generated books -1.19 IQR.

### Zipf exponent

`book_scale_coherence_audit:tokens.distribution.zipf_exponent.value` · book-scale-tokens · ↑ · **heuristic**

Negated slope of log frequency on log rank over types seen at least twice. Higher = steeper rank-frequency curve, a narrower working inventory. Paper: generated books +1.29 IQR.

### Median repeat gap (log2)

`book_scale_coherence_audit:tokens.recurrence.median_log2_gap.value` · book-scale-tokens · ↑ · **heuristic**

Median log2 distance from each repeated token to its previous occurrence. Higher = tokens come back after longer, more regular intervals. Paper: generated books +1.66 IQR, and less bursty.

---

## Book-scale semantic signals

From the semantic lens of `book_scale_coherence_audit` (Spec 85, M2), after the same paper; it runs from `book_scale_semantic_lens.py` until `--lens semantic` is wired into the token lens's script. Windows of 2,048, 8,000 and 40,000 characters are embedded as sub-windows of at most 1,024 characters (so the embedder must read at least 512 tokens per input), and each scale is summarized from the windows' cosine matrix in reading order; a scale needs at least 8 windows. Values from different embedders are not comparable, and the default embedder is not the paper's (gte-Qwen2-7B-instruct). As for the token family, read every value against same-length references; the arrows carry the paper's table S4 directions for orientation only. The lens also reports `similarity_to_past`, `local_flow`, the full novelty series and its quartiles, and an exploratory paragraph lens, without a glossary polarity.

### Global similarity

`book_scale_coherence_audit:semantic.scales.<scale>.global_similarity` · book-scale-semantic · ↑ · **heuristic**

Mean cosine between every pair of distinct windows at one scale. Higher = the text keeps returning to the same meaning. Paper: generated books +0.71 to +0.82 IQR at all three scales.

### Novelty at 40,000 characters

`book_scale_coherence_audit:semantic.scales.40000.novelty.mean` · book-scale-semantic · ↓ · **heuristic**

Mean, over every window after the first, of one minus its largest cosine to any earlier window. Lower = later windows reach less new territory. Separates only at this scale (generated books -0.65 IQR; -0.45 at 8,000 characters and -0.02, no separation, at 2,048). High novelty can also mean wandering.

---

## Narrative-decision signals

Discourse-level narrative-decision features from Russell et al. 2026 ("StoryScope", arXiv:2604.03136v4). Distinct from the texture-level AIC families above: these score *what* the story decides to do, not *how* the prose phrases it. Computed via an LLM judge (pluggable backend; default reads pre-computed values from a JSON manifest) over the whole document at once.

**Comparison scope.** The arrows compare group means in Russell et al.’s long-form fiction sample. Features can degrade below about 2,000 words or in nonfiction. Check direction in the target register before interpreting a shift. The comparisons are uncalibrated.

Full surface spec at `references/narrative-decision-audit-spec.md`. Schema at `scripts/narrative_feature_schema.py` (importable; carries paper-reported human / AI group means for every signal). Audit at `scripts/narrative_decision_audit.py`. Polarity check at `scripts/calibration/narrative_polarity_audit.py`.

The 30 features produce 33 signals because three categorical features ("Subplot Integration", "Reference Explicitness", "Dominant Emotional Expression") each contribute two options with opposite directions in the reference sample (paper Table 12). Signal paths follow the form `narrative.<bundle>.<feature_key>[.<option>]`.

### Thematic over-determination (6)

- `narrative.thematic_over_determination.thematic_explicitness_and_moralizing` · narrative-decision · ↑ · **literature_anchored** · Russell et al. 2026 Table 12 (H=3.28, AI=3.94)
- `narrative.thematic_over_determination.moral_philosophical_weighting` · narrative-decision · ↑ · **literature_anchored** · (H=3.26, AI=3.68)
- `narrative.thematic_over_determination.thematic_unity` · narrative-decision · ↑ · **literature_anchored** · (H=4.41, AI=4.74)
- `narrative.thematic_over_determination.narratorial_thematic_commentary.yes` · narrative-decision · ↑ · **literature_anchored** · (H=52%, AI=77%)
- `narrative.thematic_over_determination.dialogue_function.philosophical_debate` · narrative-decision · ↑ · **literature_anchored** · (H=34%, AI=59%)
- `narrative.thematic_over_determination.reference_explicitness.implicit_echoes` · narrative-decision · ↑ · **literature_anchored** · (H=50%, AI=72%)

### Sensory & embodied performativity (6)

- `narrative.sensory_embodied_performativity.dominant_emotional_expression.embodied_metaphors` · narrative-decision · ↑ · **literature_anchored** · (H=38%, AI=81%)
- `narrative.sensory_embodied_performativity.setting_as_psychological_mirror` · narrative-decision · ↑ · **literature_anchored** · (H=3.58, AI=4.07)
- `narrative.sensory_embodied_performativity.environmental_ecological_emphasis` · narrative-decision · ↑ · **literature_anchored** · (H=2.83, AI=3.21)
- `narrative.sensory_embodied_performativity.dominant_sensory_modalities.olfactory` · narrative-decision · ↑ · **literature_anchored** · (H=57%, AI=82%)
- `narrative.sensory_embodied_performativity.sensory_density` · narrative-decision · ↑ · **literature_anchored** · (H=3.66, AI=3.93)
- `narrative.sensory_embodied_performativity.depth_of_interior_access` · narrative-decision · ↑ · **literature_anchored** · (H=3.67, AI=3.93)

### Structural streamlining (8)

- `narrative.structural_streamlining.continuity_of_main_causal_chain` · narrative-decision · ↑ · **literature_anchored** · (H=3.92, AI=4.20)
- `narrative.structural_streamlining.spatial_granularity_level` · narrative-decision · ↑ · **literature_anchored** · (H=2.27, AI=2.53)
- `narrative.structural_streamlining.agency_in_resolution.protagonist_choice` · narrative-decision · ↑ · **literature_anchored** · (H=46%, AI=69%)
- `narrative.structural_streamlining.character_introduction.external_description` · narrative-decision · ↑ · **literature_anchored** · (H=30%, AI=52%)
- `narrative.structural_streamlining.subplot_integration.no_subplots` · narrative-decision · ↑ · **literature_anchored** · (H=57%, AI=79%)
- `narrative.structural_streamlining.mode_of_resolution.resolved_internally` · narrative-decision · ↑ · **literature_anchored** · (H=27%, AI=47%)
- `narrative.structural_streamlining.opening_spatial_grounding` · narrative-decision · ↑ · **literature_anchored** · (H=2.12, AI=2.33)
- `narrative.structural_streamlining.pre_threat_character_investment` · narrative-decision · ↑ · **literature_anchored** · (H=2.76, AI=2.99)

### Intertextual richness (2)

- `narrative.intertextual_richness.intertextual_strategy_types.explicit_named` · narrative-decision · ↓ · **literature_anchored** · (H=47%, AI=24%)
- `narrative.intertextual_richness.reference_explicitness.balanced_mix` · narrative-decision · ↓ · **literature_anchored** · (H=37%, AI=16%)

### Reader engagement (2)

- `narrative.reader_engagement.fourth_wall_permeability` · narrative-decision · ↓ · **literature_anchored** · (H=0.67, AI=0.39; 0–3 ordinal)
- `narrative.reader_engagement.frequency_of_direct_reader_address` · narrative-decision · ↓ · **literature_anchored** · (H=0.28, AI=0.07; 0–2 ordinal)

### Temporal complexity (4)

- `narrative.temporal_complexity.depth_of_recontextualization_after_surprise` · narrative-decision · ↓ · **literature_anchored** · (H=3.28, AI=2.95)
- `narrative.temporal_complexity.degree_of_chronological_discontinuity` · narrative-decision · ↓ · **literature_anchored** · (H=2.40, AI=2.12)
- `narrative.temporal_complexity.nonlinear_framing_for_delayed_disclosure` · narrative-decision · ↓ · **literature_anchored** · (H=1.96, AI=1.68)
- `narrative.temporal_complexity.anachrony_intensity` · narrative-decision · ↓ · **literature_anchored** · (H=2.58, AI=2.31)

### Narrative diversity (5)

- `narrative.narrative_diversity.location_variety_scope` · narrative-decision · ↓ · **literature_anchored** · (H=1.34, AI=1.08; 0–3 ordinal)
- `narrative.narrative_diversity.dialogue_to_narration_proportion` · narrative-decision · ↓ · **literature_anchored** · (H=2.95, AI=2.70)
- `narrative.narrative_diversity.subplot_integration.thematically_parallel` · narrative-decision · ↓ · **literature_anchored** · (H=42%, AI=21%)
- `narrative.narrative_diversity.moral_polarity_toward_protagonist.ambivalent_or_mixed` · narrative-decision · ↓ · **literature_anchored** · (H=59%, AI=38%)
- `narrative.narrative_diversity.dominant_emotional_expression.explicit_labels` · narrative-decision · ↓ · **literature_anchored** · (H=29%, AI=8%)

### Aggregate

- `narrative.aggregate.literature_anchored_score` · narrative-decision · ↓ · **literature_anchored** · mean over all evaluated signals in human-z-units (1.0 = paper's human mean; 0.0 = paper's AI mean). Neither reference mean is a cutoff. The band ships as `uncalibrated`.

---

## Argument-decision signals

Discourse-level argument-decision features from Kim, Chang, Pham & Iyyer 2026 ("Argument Collapse: LLMs Flatten Long-Form Public Debate", arXiv:2606.01736v3, §4.1–4.2 + Tables 26/27). The argument-domain sibling of the narrative-decision signals above: these score how an *argument* is structurally built — paragraph-role transition rates (B1) and discourse-mode mix (B2) — not how the prose phrases it. Computed via a pluggable per-paragraph LLM judge (`argument_judge`; default reads pre-computed labels from a JSON manifest) over the paragraph-role sequence.

**Comparison scope.** The reference means come from op-ed and public-debate writing (NYT *Room for Debate*, about 352 words, and *Boston Review*, about 1,150). Directions may not transfer to research, legal or policy writing. The band is always `uncalibrated`. Arrows indicate direction only and give no threshold, provenance or quality judgment.

Full surface spec at `.argscope-spec/argscope-layer-a-SPEC.md`. Schema at `scripts/argument_feature_schema.py` (importable; carries the paper's human / LLM means). Audit at `scripts/argument_decision_audit.py`. Signal keys are flat (the surface emits them as `results.contributions[].signal_key`).

### B1 — Structural arc (paragraph-role transitions) (3)

- `support_to_proposal_rate` · argument-decision · ↑ · **literature_anchored** · Kim et al. 2026 (H=0.123, AI=0.294; NYT *Room for Debate*) — higher rates indicate more transitions from support to a proposal
- `support_to_support_rate` · argument-decision · ↓ · **literature_anchored** · (H=0.525, AI=0.329; reported-range midpoints) — lower rates indicate fewer consecutive support paragraphs
- `thesis_opening_tendency` · argument-decision · ↑ · **literature_anchored** · frequency of thesis-first openings in the reference comparison. Direction only, with no numeric anchor. Excluded from the aggregate

### B2 — Discourse-mode mix (1)

- `argumentation_share` · argument-decision · ↑ · **literature_anchored** · (H=0.715, AI=0.897) — share of paragraphs in argumentation mode

### B5 — Collapse dynamics (within-document) (2)

Two arc-level (cross-paragraph) collapse-dynamics signals the per-paragraph {role, mode} schema cannot express, derived from an additive judge extension (per-paragraph `guard_strength` + a stable `claim_ref`; per counterclaim/rebuttal `objection_strength`; one document-level `strongest_internal_objection_engaged`). Both are **heuristic**, directional, with **NO numeric anchor** (the paper supports them only qualitatively and there is no measured discrimination) — they are EXCLUDED from the aggregate (`contribution=null`), do not change the verdict band, and return null (never a fabricated False) when the evidence is absent. They describe TEXTURE only and do **not** adjudicate fairness or soundness (that is banister / dialectical-clarity). Provenance is conceptual (the AGD apparatus + the paper's decoy-objection finding [arXiv:2606.01736] + the "Flee the Flaw" fallacy-evasion lineage [arXiv:2406.12402] for discounting-straw-men + dialectical-clarity OB5), not a numeric anchor.

- `disappearing_guard_flag` · argument-decision · ↑ · **heuristic** · directional only, no anchor — a claim guarded (hedged) early then treated as unguarded later (within-document hedging-drift); a downward guard transition for one `claim_ref` across ≥2 paragraphs. AGD "disappearing guard" + the paper's collapse framing
- `discounting_straw_men_flag` · argument-decision · ↑ · **heuristic** · directional only, no anchor — engaging weak objections while leaving the strongest text-internal objection un-engaged (decoy-objection); fires only when a weak counterclaim/rebuttal is labeled AND `strongest_internal_objection_engaged` is False. AGD discounting + the paper's decoy-objection finding (arXiv:2606.01736) + the "Flee the Flaw" fallacy-evasion lineage (arXiv:2406.12402) + dialectical-clarity OB5 (a True flag at most makes a dialectical-clarity run informative; never adjudicated here)

### Aggregate

- `argument.aggregate.literature_anchored_score` · argument-decision · ↓ · **literature_anchored** · mean over the numerically anchored signal contributions in human-z-units (1.0 = paper's human mean; 0.0 = paper's LLM mean). Neither reference mean is a cutoff. The band remains `uncalibrated`. The aggregate excludes directional-only features such as `thesis_opening_tendency`.

---

## Argument-quality dimensions

Theory-based argument-quality dimensions from Lauscher, Ng, Napoles & Tetreault 2020 ("Rhetoric, Logic, and Dialectic: Advancing Theory-based Argument Quality Assessment in Natural Language Processing", arXiv:2006.00843) — the GAQCorpus / Wachsmuth taxonomy. The argument-QUALITY-DIMENSION sibling of the argument-decision signals (structural arc) and the argument-pattern flags (fallacy / warrant moves): these place where the GAQCorpus rating distribution would put an argument on each of three top-tier dimensions — *not* how it is structurally built, and *not* which specific moves it makes. Surface at `scripts/argquality_dimension_profile.py`; judge at `scripts/argquality_judge.py`; spec `specs/30-gaqcorpus-argquality.md`.

**Not signals, not a score — a PROFILE.** Unlike the argument-decision aggregate, there is **no numeric `score` and no aggregate of any kind** here. The surface emits, per dimension, a coarse descriptive `band` (`lower` / `mid` / `higher` / `null`) + paragraph-anchored `evidence_spans` + a `basis` rationale, framed against the `distribution_reference` (a string descriptor of the GAQCorpus terciles). The three dimensions are placed INDEPENDENTLY and never summed (no `overall`, no roll-up). A `band` is a *distributional placement*, not a grade; a `lower` band is frequently appropriate in context; `null` is a first-class "judge declined", never coerced to `lower`. Ships **`uncalibrated`** unconditionally (the GAQCorpus distribution is register-bound — research / legal / policy targets are `distant`). No band is an AI-vs-human tell; the surface refuses provenance and quality. Bands come from a pluggable per-document LLM judge (`argquality_judge`; `mock` is a CI stub, infer nothing from it).

### The three top-tier dimensions (3)

- `dimensions.logic.band` · argument-quality · — · **uncalibrated** · cogency — local relevance, local sufficiency, acceptability of premises (does each step follow and rest on acceptable grounds). Distributional placement against GAQCorpus, not a grade.
- `dimensions.rhetoric.band` · argument-quality · — · **uncalibrated** · effectiveness — arrangement, appropriateness, clarity, credibility, emotional appeal (is the case made effectively for its audience). Distributional placement against GAQCorpus, not a grade.
- `dimensions.dialectic.band` · argument-quality · — · **uncalibrated** · reasonableness — global relevance, global sufficiency, global acceptability, engaging the opposing case (does the whole argument hold up as a reasonable contribution to the debate). The GLOBAL complement to `warrant_probe`'s per-claim rebuttal probe. Distributional placement against GAQCorpus, not a grade.

---

## Document segmentation (1)

Within-document register-discontinuity locator (`within_doc_segmentation`; NEW `document_segmentation` surface, 2026-06-23). Slides a sentence-anchored window over ONE text and reports where the style shifts most — each boundary carries a character offset, an ordinal band, and verbatim excerpts. NEVER an authorship claim. The boundary band is the one "signal" this surface emits; it is **not** a numeric signal in the standard sense (no polarity arrow; no absolute calibration; descriptive only).

- `boundaries[*].band` · document-segmentation · — · **heuristic** · within-document MAD-relative ordinal band (`none / slight_shift / moderate_shift / marked_shift`), plus `unscaled` for the zero-dispersion (zero-MAD) case: a discontinuity is present but the median + k*MAD ladder has collapsed, so its severity is unscalable (neither over- nor under-claimed — never silently promoted to `marked_shift`). No absolute calibrated cut; `calibration_status: provisional`. NOT an authorship/identity signal; a register-shift magnitude only. PAN Multi-Author Writing Style Analysis task lineage (arXiv:2602.09147).

---

## AGD move-scan observations

### Located AGD move observations (`agd_move_scan`)

`agd_move_scan:observations` · argument-moves · — · **heuristic**

- **What it reports:** each performative argument move a pluggable LLM judge identifies — ASSURING / GUARDING / DISCOUNTING (S&F 9e ch. 3) — as a LOCATED observation: family + verbatim span + 0-based paragraph index + surface cue (`null` = cue-free). Identification is functional (at transitions; cues are evidence, never criteria), aligned with the consumer audit's Layer-1 discipline (apodictic AGD Move Audit).
- **What it does NOT report:** any adjudication — or any aggregate of the inventory: the results carry NO counts or tallies (a consumer derives any tally from the observations list itself). All three families are legitimate moves; an observation is a location for the consumer audit (which challenges each move and alone assigns codes — R4A ADR D5), never a finding, code, score, or count-as-quality signal.
- **Calibration:** `heuristic` — no anchor, no threshold, no operating point. Span integrity is mechanical (per-paragraph verbatim containment + span-anchored cues; wrong-locus/hallucinated/unanchored observations dropped with envelope warnings).

## Signal inventory

The offline handbook builds its searchable path inventory directly from these metadata lines. It includes descriptive profiles and observations alongside measurements. A path count is not a count of independent signals or calibrated tests.

## Related references

- `lapd_audit` (`lapd_alignment_discrepancy`) — RAI measures the observed
  base-to-aligned log-likelihood change in nats. LAPD expresses the
  information-weighted change relative to its conditional expectation under
  the base model, in reference standard deviations. Both depend on the model
  pair and are uncalibrated. See [Wu et al. (2026)](https://arxiv.org/abs/2604.16923v2).
- `s5_distance` (`voice-distance`) — the locked six-family S5 measurement used
  by beat-matched parallel rendering: Burrows Delta for character 3/4/5-grams,
  POS trigrams, dependency n-grams, and punctuation, followed by their unweighted
  mean. It operates only on caller-supplied normalized feature entries and echoes
  the target, baseline-manifest, baseline-content-inventory, parser-inventory,
  normalized-feature-inventory, canonical-request, and implementation hashes.
  The two added digests bind the actual feature values that determine S5 instead
  of merely echoing caller-supplied source identifiers. It adds no new per-text signal to this inventory;
  it freezes a no-threshold, no-verdict aggregation of the existing Burrows-Delta
  primitive for a cross-repository contract.
- `nonprose_sweep` (`validation`) — bounded corpus-hygiene screening over a B2
  descriptor: exact VTT structure, speaker-label density, closed-lexicon
  disfluency density, short-line density, and an exact
  authored-residual/transcript word partition. These are fixed operational
  queue indicators, not calibrated prose, authorship, provenance, quality,
  genre, or AI/human signals. The capability therefore adds no per-text signal
  to this inventory and the totals above are unchanged. Method contract:
  `setec-nonprose-method/1`; spec `specs/72-nonprose-sweep.md`.
- `cross_doc_novelty_profile` (`set_level_diversity`) — per-feature cross-document novelty PROFILE: for ONE target vs a reference POOL, reports a mean/SD z-position per named stdlib stylometry feature (the 7 `extract_features(include_spacy=False)` families), plus a per-family |z| distribution summary. M1 model-free, no verdict, no band, no single score. The feature-wise complement to `distinct_diversity_audit` (which gives a cluster-wise partition). Ships no new per-text signal — it re-positions existing stdlib features relative to a pool — so the totals above are unchanged. Clean-room of the GENIE per-feature-vs-population position read (arXiv:2606.12790) combined with the NoveltyBench no-single-scalar posture (arXiv:2504.05228). `calibration_status: provisional`.
- `verbatim_mosaic_audit` (`set_level_diversity`) — a pool-dependent mosaic profile of greedy verbatim span coverage, number of attributed sources, uncovered runs, and style distances at source joins against within-source controls. Uses the original DJ-Search matcher and the shipped within-document feature lens with a fixed sentence splitter and bounded vocabulary. It is descriptive and provisional; no threshold, provenance decision, plagiarism claim, or AI/human verdict. M2 model replay is gated separately by spec 82.
- `cross_doc_argument_consistency` (`argument_consistency`) — the argument-CONTENT sibling of `cross_doc_novelty_profile` (the stylometric sibling): given an author's corpus of argument-shaped pieces (a focal document vs a supplied pool), a DESCRIPTIVE map of where load-bearing commitments are in tension across documents (a claim in A undercut by B, a scope condition dropped, a value premise flipped). The tensions ARE the read — no `consistency_score`, no author verdict, no "winning document". A mechanical no-verdict firewall (`FORBIDDEN_RESULT_KEYS` + recursive `assert_no_verdict()` → `policy_refused`) and a required legitimate-variation filter (five defenses in fixed precedence: retraction → time → scope → audience → genre; defended tensions appear marked `defended_*`). M1 mock-deterministic judge (CI-safe); M2 anthropic (lazy/fail-loud). It adds no new per-text *signal* to this inventory — so the totals above are unchanged. `calibration_status: heuristic` (directional, no numeric anchor).
- `argument_certainty_calibration` (`argument_calibration`) — the PER-CLAIM complement to `stance_modality_audit`'s document-level hedge/booster distribution: for ONE argument-shaped document, a per-claim profile of whether each load-bearing claim's EXPRESSED certainty (hedged ↔ assertive) matches the EVIDENTIAL support it carries, flagging overclaim (asserted hard / thin support) and underclaim (tentative / strong support). The per-claim certainty×support→alignment table IS the read — no "overconfidence score", no verdict that the author is arrogant / sloppy / dishonest. Expressed certainty is a DETERMINISTIC frozen-lexicon substrate (`HEDGE_VOCAB` / `BOOSTER_VOCAB`); claim extraction + per-claim support are one LLM-judge pass; the legitimate-strong-claim filter ships only the two evidence-gated defenses (`defended_stipulated` / `defended_elsewhere`, the latter validated `text[start:end]==quote`). Mechanical no-verdict firewall (certainty-scoped). M1 mock-deterministic (CI-safe); M2 anthropic (lazy/fail-loud). It adds no new per-text *signal* to this inventory — so the totals above are unchanged. `calibration_status: heuristic` (directional, no numeric anchor).
- `references/aic-flags.md` — pattern-resolution layer for the 9 AIC flag families.
- `references/laundering-vocabulary.md` — the four laundering moves (calibration / procedural / audit / aesthetic-authority).
- `references/calibration-findings-2026-05-10.md` — the EditLens v1 empirical anchor for six variance signals.
- `scripts/calibration/PROVENANCE.md` — Stylometry-to-the-people policy statement.
- `internal/SPEC_calibration_status_retier.md` — the v1.66.0 retier spec this glossary reflects.
- `specs/34-model-family-attribution.md` — the `model_family_attribution` surface: a raw, abstention-gated per-family similarity *ranking* over the standardized `variance_audit` named features (burstiness_B / MATTR / MTLD / function-word ratio / mdd). It adds no new per-text *signal* to this inventory — it re-aggregates existing ones into a family-relative, no-verdict advisory ranking — so the totals above are unchanged.
- `scripts/calibration/pan_voight_kampff_benchmark.py` — the **Voight-Kampff benchmark harness** (`pan_voight_kampff_to_manifest.py` + `pan_metrics.py` + the report assembler). It adds **no new signal** to this inventory: it RUNS the existing discrimination detectors (Binoculars first; the model-tier surfaces behind their deps) over the PAN@CLEF Voight-Kampff Subtask-1 dataset (Zenodo 14962653) and REPORTS the official PAN metric suite (`roc_auc`/`brier`/`c@1`/`f1`/`f0.5u`/`pan_mean`, anchored to the Apache-2.0 TIRA evaluator). It **licenses** "detector D achieves PAN-metric M on the PAN VK Subtask-1 labels" as external held-out validation; it **does not license** any per-document verdict, any calibration result, or any threshold/selection feedback (anti-Goodhart: writes only a report, never fits to PAN).
- `embedding_attribution` (`embedding-explanation` family; the HIATUS glass-box layer) — a faithful decomposition of the `authorship_embedding` LUAR cosine into SIGNED contributions from the SAME standardized named features (burstiness_B / MATTR / MTLD / function-word ratio / mdd; Latent-Space Interpretation, [arXiv:2409.07072](https://arxiv.org/abs/2409.07072)) + an interpretable explained/residual split (Residualized Similarity, [arXiv:2510.05362](https://arxiv.org/abs/2510.05362), IARPA HIATUS / the AUTHOR consortium). DESCRIPTIVE only — it explains `voice_fingerprint`, emits no verdict, and the residual is explanation *coverage*, never authenticity. It adds no new per-text *signal* to this inventory — it decomposes the existing LUAR cosine over the existing named features — so the totals above are unchanged. Sibling to `cosine_explanation` (the side-by-side, `specs/27-embedding-explanation.md`).
- External primer (in development; Glass-Box Stylometry Sequence) — long-form pedagogy.
