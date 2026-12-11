# Surprisal, voice distance and baseline comparison

> Adapted from the maintainer's signals primer, with every number checked against the shipped code or glossary at commit 029bc444. No value on this page is an AI or authorship verdict.

Earlier concept pages cover measurements that read one document on its own. This page covers two kinds of measurement that need something more:

- **Tier 4 surprisal**, which runs a small language model alongside the text.
- **Baseline comparison**, which sets a draft beside a corpus of the writer's own archived prose: voice distance, voice drift, POV-voice, and mimicry.

Polarity arrows in the metadata lines mean "the direction the framework associates with smoothing" (or, for distance signals, "higher means more divergent"). They are orientation, not a finding about who or what wrote the text. For a worked run on real text with real numbers, see [the `surprisal_audit` entry](../entries/surprisal_audit.md).

---

## Tier 4: Surprisal signals

Tiers 1 through 3 read the document. Tier 4 needs a co-reader. A small causal language model runs alongside the document analysis, and the signals describe what that model "expects" at each position in the text.

A causal language model is a neural network trained to predict the next token from the tokens before it. "Causal" means it reads left to right and cannot see what comes after the current position. The framework's default Tier 4 backend is TinyLlama (the checkpoint id in the code is `TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T`). It is small enough to run on consumer hardware and large enough to give useful per-token predictions on English prose.

**Per-token surprisal** is what the model reports as it reads. At each position, the model assigns a probability to every token in its vocabulary. Surprisal is the negative log of the probability it gave to the token that actually appeared: `-log2(P(token | context))`. A token the model found very likely has surprisal near zero bits. A token the model found very unlikely has high surprisal. The unit is bits because the logarithm is base 2.

What this measures is **predictability to one specific model**. Text that follows common phrasing and common constructions looks predictable to the model. Text with rare vocabulary, unusual syntax, or content the model saw little of looks surprising. A document can score either way for many reasons: register, topic, a famous passage the model may have seen in training, or the writer's own habits. The numbers describe the text's relationship to the model, and nothing more.

Tier 4 is opt-in (`--tier4`) because it loads a neural model and costs far more compute than Tiers 1 through 3. Absolute surprisal values depend heavily on which model is the backend, so the shipped thresholds below are provisional whichever backend runs.

Three Tier 4 signals describe the per-token series:

- the **mean** (average predictability),
- the **standard deviation** (whether surprise is uniform or scattered),
- the **lag-1 autocorrelation** (whether surprise levels persist from one token to the next).

Each is interpretable alone. The joint pattern is the more useful read.

### Shipped provisional thresholds

Two places in the code hold thresholds for these signals, and they are provisional in both.

The standalone `surprisal_audit` band (`surfaces/surprisal_audit.py`, `PROVISIONAL_BAND_THRESHOLDS`):

| Signal | "Flat" side | "Typical" side |
|---|---|---|
| mean surprisal (bits) | below 3.5 (`flat_below`) | above 5.0 (`typical_above`) |
| surprisal SD (bits) | below 1.5 (`flat_below`) | above 2.5 (`typical_above`) |
| lag-1 autocorrelation | above 0.30 (`smoothed_above`) | below 0.10 (`typical_below`) |

The band is `smoothed` when at least two signals fall on the flat side, `typical` when at least two fall on the typical side, and `indeterminate` otherwise. The output carries a `provisional=true` marker.

The `variance_audit` integration (`core/compression_thresholds.py`, `COMPRESSION_HEURISTICS`) uses `surprisal_mean` 3.5, `surprisal_sd` 1.5, and `surprisal_acf_lag1` 0.30, with registry length floors of 300, 300 and 500 words (the band integrator checks `n_words`). Its status is `empirically_oriented` with provenance `mage_5k_polarity_audit_2026-05-18`, while the glossary lists the three signals as `literature_anchored` to DivEye. Both labels appear in the repo. The glossary entries below are quoted as the glossary states them.

**Comparator direction caveat.** The default direction for these signals is the smoothing direction (mean low, SD low, ACF high). The code comments record that on the MAGE 5K benchmark the opposite held: machine-generated texts ran higher in surprisal mean and SD and lower in lag-1 ACF than the curated human comparator. That reading is kept as a per-comparator override (`direction_by_comparator`, key `mage`), applied only when a caller names that comparator. For `surprisal_sd` the RAID comparator keeps the smoothing direction. The practical lesson is that the direction of a surprisal signal depends on what it is compared against. This is why the framework asks for a baseline of the user's own comparable writing before reading these numbers.

### Per-token surprisal mean

**Signal path**: `tier4.surprisal.mean` · **Family**: tier4-surprisal · **Polarity**: ↓ · **Status**: `literature_anchored` · **Provenance**: `diveye_basani_chen_tmlr_2026` (DivEye, Basani & Chen, TMLR 2026). Length floor 300 (glossary).

The mean is the simplest Tier 4 measurement: compute surprisal at each token position and average. The result is the document's typical per-token surprisal under the chosen backend, in bits per token.

A low mean says the backend found the text easy to predict. A high mean says the backend found it harder. The glossary's polarity arrow (↓) records the direction the framework associates with smoothing: text sitting near the model's most likely continuations has a lower mean.

**How to read it.** Base-rate surprisal varies sharply by register, topic and language complexity. A technical document on a niche subject can score high simply because the backend saw little of that subject. A well-known passage can score low because the model has seen it. So read the mean as a shift from the same writer's own baseline, scored with the same model and revision, before reading it as an absolute.

**Caveats.** The value depends on the backend model. The thresholds above are provisional. The `surprisal_audit` entry shows a real case where a famous sentence scores low on mean for reasons the run cannot separate.

### Per-token surprisal standard deviation

**Signal path**: `tier4.surprisal.sd` · **Family**: tier4-surprisal · **Polarity**: ↓ · **Status**: `literature_anchored` · **Provenance**: `diveye_basani_chen_tmlr_2026`. Length floor 300 (glossary). The glossary calls it the most sensitive of the three Tier 4 signals per DivEye.

The mean says how predictable the tokens are on average. The standard deviation says whether predictability varies. Text where every token is moderately predictable has a low SD. Text with predictable stretches broken by sharp surprises (a striking adjective, an unusual construction, an unexpected name) has a higher SD.

Compute the surprisal series as for the mean, then take the sample standard deviation (Bessel-corrected). The result describes how scattered the surprises are.

**How to read it.** Read SD together with the mean. Low mean and low SD together is the pattern the framework associates with smoothing: predictable on average and predictable in detail. High mean and high SD together is the pattern associated with unsmoothed, varied prose. Mixed patterns (low mean with moderate SD, high mean with low SD) are simply mixed. They are a prompt to look at the text, for example with the sliding-window mode in `surprisal_audit`, and they do not point to a particular cause.

**Caveats.** The same backend dependence and provisional status as the mean. SD is also sensitive to a few extreme tokens, such as a rare proper noun, so a single outlier can move it.

### Per-token surprisal autocorrelation, lag 1

**Signal path**: `tier4.surprisal.autocorrelation.lag_1` · **Family**: tier4-surprisal · **Polarity**: ↑ · **Status**: `literature_anchored` · **Provenance**: `diveye_basani_chen_tmlr_2026`. Glossary length floor 500 tokens; the registry floor is 500 words. The code additionally needs a series of at least 30 values (`MIN_SERIES_FOR_ACF`).

The third signal reads the arrangement of surprises rather than their size. Do high-surprisal tokens tend to follow high-surprisal tokens, and low follow low? Or do high and low values alternate with no local pattern?

Lag-1 autocorrelation answers that. In the glossary's formula, `ACF(1) = Cov(X_t, X_{t+1}) / Var(X)` over the per-token surprisal series, with range `[-1, 1]`. A positive value means surprisal levels persist from one token to the next, so predictable tokens come in runs. A value near zero means little linear association between adjacent values. The glossary's polarity arrow (↑) records the direction the framework associates with smoothing: longer streaks of predictability.

**How to read it.** SD measures spread and ACF(1) measures lagged association, so they are different aspects of the series. Read them side by side: a low SD with a high ACF(1) means the values vary little and the variation that exists is persistent, and a high SD with a low ACF(1) means the values vary widely with little persistence from one token to the next. Neither combination says how often large surprises occur, and an ACF(1) near zero does not rule out other local structure (for example periodic patterns at longer lags, which the audit reports separately at lags 2, 3, 5 and 10).

**Caveats.** The lag estimate is `null` when the series has fewer than 30 values, when the lag is not shorter than the series, or when the series is constant (zero variance). The summary also carries a `series_too_short_for_acf` boolean (true below 30 values), as in the worked example. The code comment mentions a `degenerate` flag, but the implementation does not emit one. Different backends give different absolute ACF values, so a comparison against your own baseline is more informative than any single cutoff.

---

## Voice-distance signals

Tiers 1 through 4 read the document on its own. The signals from here on read it against a baseline: a corpus of the writer's archived prose, or register-matched prose standing in when no personal baseline exists. The question changes from "what does this document look like?" to "what does this document look like next to what this writer usually produces?"

This mode draws on the oldest tradition in stylometry. Mosteller and Wallace's study of the disputed *Federalist Papers* used the relative frequencies of common function words to weigh the authorship of the contested essays. The insight, refined since, underlies the voice-distance, voice-drift, POV-voice and mimicry signals below. Two writers can handle the same topic, in the same genre, with similar competence, and still differ measurably in how often they use "the", "of", "while", "that" or "which". Readers rarely notice these differences, and they tend to persist across a writer's work.

A voice-distance score quantifies the gap between a draft and a baseline. A small gap means the draft uses function words (and other style features) the way the baseline does. A large gap means the draft has shifted. The cause could be a deliberate register change, a topic-driven vocabulary shift, a different author, or a different process. The score cannot tell these apart. It is evidence about distance, and the explanation is a judgment.

The voice-distance section ships two signals. Burrows Delta is the main one. Per-feature cosine distance is its complement. They respond to different kinds of change, so they read best together.

**Baseline size.** The glossary requires a baseline of at least 20K words for Burrows Delta, topic-and-register-matched for tight bounds. Below that, within-baseline variance can swamp the signal. The `voice_profile.py` pipeline aggregates a writer's archived prose into the baseline distributions these signals read against.

### Burrows Delta (function-word)

**Signal path** (glossary identifier): `voice_distance:deltas.function_words`; emitted path: `results.families.<family>.burrows_delta` from `voice_distance` (the function-word family) · **Family**: voice-distance · **Polarity**: ↑ (higher = more divergent) · **Status**: `empirically_oriented` · **Provenance**: `voice_profile_aggregation_v1`

John Burrows introduced Delta as a measure of stylistic difference. It has stayed in wide use because it is simple, fast, and works across text lengths.

The setup rests on function words (the, of, and, to, a, in, that, and so on). They appear in nearly every English document whatever the topic. Each writer uses them at characteristic relative frequencies, which vary only modestly with topic and register.

Delta turns that into a distance score:

1. From the baseline corpus, compute each top function word's relative frequency (its count divided by total tokens).
2. Compute, for each word, the baseline mean and the standard deviation across baseline documents. This captures how much the writer's rate for "the" varies from document to document.
3. For the draft, compute the same relative frequencies.
4. Standardize each of the draft's frequencies as a z-score against the baseline mean and SD. A z-score says how many standard deviations the draft sits from the baseline on that word.
5. Combine the z-scores into one number. Classic Delta takes the mean absolute z-score, and so does the shipped code (`family_distance` in `setec/core/stylometry_distance.py`): it averages the absolute z-scores, and a feature whose baseline SD is zero gets no z-score and is left out of the average. Two eligible z-scores of 1 and -3 give a Delta of 2. The glossary describes the shipped signal as a Euclidean or Mahalanobis-style norm of the z-scores, which would give the square root of 10 (about 3.16) for the same pair as a Euclidean norm (a Mahalanobis distance also depends on the features' covariance, and gives the same value only when that is the identity); that is a discrepancy in the glossary, and the code's mean is what the tool reports.

A Delta near zero means the draft's function-word profile matches the baseline closely. A larger Delta means several function words appear at rates the baseline does not predict.

The number of function words is a code default. `voice_distance.py` takes `--function-top` with default 100. Too few words makes the estimate unstable. Too many drifts toward content words, which carry topic.

**How to read it.** The most defensible read anchors on the writer's own spread. Compute Delta for each baseline document against the rest of the baseline (leave-one-out), build a distribution of within-writer Deltas, and ask where the draft falls in it. The code notes that "is this Delta large?" has no calibrated universal answer: Delta scales with text length and feature depth. Separately, `voice_distance --bootstrap` reports a percentile for function-word Manhattan distance against length-matched baseline windows. The percentile applies to that statistic. The code reports an overall `results.overall.weighted_delta` and a verbal band across feature families, with the band described in the code as heuristic.

**Caveats.** A heterogeneous baseline (blog posts, fiction and academic prose mixed together) inflates Delta against natural register shift, which can mislabel legitimate variation as distance. Baseline size and register matching matter more than any threshold. A high Delta says the draft sits far from the baseline on function words. It does not say why.

### Per-feature cosine distance

**Signal path** (glossary identifier): `voice_distance:cosines.function_words` (and other feature families); emitted path: `results.families.<family>.cosine_distance_to_centroid` (with `cosine_distance_to_baseline_mean` alongside) · **Family**: voice-distance · **Polarity**: ↑ · **Status**: `empirically_oriented` · **Provenance**: `voice_profile_aggregation_v1`

Delta measures distance in standardized units: how far the draft's feature vector sits from the baseline's. Cosine distance measures direction: how much the draft's vector points a different way. The glossary puts it this way: `1 - cosine_similarity(draft, baseline)` per feature-family vector, range `[0, 1]`, with cosine catching relative-shape changes and Delta catching magnitude changes.

A vector can change in two ways. It can keep its direction and change its length, as when every component scales by the same factor. Or it can change direction, as when some components rise while others fall. Cosine ignores the first kind and registers the second. A draft that uses function words in the same proportions at different overall rates has a low cosine distance, while Delta (which standardizes per feature) can still be high.

The framework computes cosine distance in several feature families, not only function words. Function-word cosine reads the same scaffolding as Delta. POS-trigram cosine reads syntactic-template habits. Punctuation cosine reads the mix of punctuation marks. Each family captures a different aspect of voice, and the families can disagree on a single document.

**How to read it.** Read Delta and cosine together. High Delta with low cosine suggests a shift in scale with the relative proportions preserved. High cosine with moderate Delta suggests a shift in shape. Both high means the profile has moved in both ways. Disagreement between families is itself informative about which aspect of voice differs.

**Caveats.** Cosine is less sensitive to uniform magnitude shifts, which is the reason to read it alongside Delta. Function-word counts stabilize faster than POS-trigram counts, so syntactic families need more text for a steady estimate. No typical ranges for cosine distance are published here: the glossary gives only the `[0, 1]` range, and no shipped constant sets typical values for author-internal or cross-author distance.

---

## Voice-drift signals

Voice-distance signals treat the baseline as one aggregate distribution. But a writer's archive may span a decade, and the aggregate assumes the writer's feature averages are stable across that span. Usually they are, sometimes they are not.

Voice-drift signals test the assumption by slicing the baseline by time. The tracker (`voice_drift_tracker.py`) groups documents into periods (default granularity is one year; quarter, month and custom boundaries are also supported), computes each feature's mean per period, and asks how much each feature moves from period to period.

The metric is the **coefficient of variation** (CV): the standard deviation of the per-period means divided by the mean of the per-period means. CV has no units, so it compares features of different magnitudes. A feature with mean 0.05 and SD 0.005 has the same CV as one with mean 0.50 and SD 0.050, because both vary by the same fraction of their level.

Drift tracking also affects how to read a voice-distance score. A draft that scores a large Delta against the whole archive may have moved on features that were stable across the writer's history, or on features that had been drifting anyway. Knowing which features drift lets a reader judge which interpretation fits.

The section ships two signals, the two halves of one analysis. Both require a baseline tagged with date information (a manifest `date_written` field or date-prefixed filenames), since the tracker cannot slice by time without it.

### Voice drift (cross-period coefficient of variation)

**Signal path** (glossary identifier): `voice_drift_tracker:drifting_features`; emitted path: `results.drift_scores.<family>.drifting` (a list of feature rows per family) · **Family**: voice-drift · **Polarity**: ↑ (high CV = drifting) · **Status**: `heuristic` · **Provenance**: none named in the glossary

The voice-drift signal lists the features whose per-period means vary most across the archive. These are the parts of a writer's usage that changed over time: vocabulary that came and went, punctuation habits that followed platform conventions, topical vocabulary that followed the writer's interests.

Per the glossary, the CV is `SD(period_means) / mean(period_means)`, with range `[0, inf)`. Features are ranked by descending CV and the top of the list is reported. The code default reports the top 15 (`DEFAULT_TOP_DRIFTING`). Features with an infinite CV (mean of zero) are skipped. Periods with fewer than 2 documents are dropped (`DEFAULT_MIN_DOCS_PER_PERIOD`).

The drift report describes the writer's history, not any specific draft. It answers questions a writer may not have considered: which parts of my usage stayed constant over the years, and which changed?

**How to read it.** The ranking is the useful output. The framework sets no CV cutoff for "drifting" and ships no CV bands. Read the ordering: features near the top changed most.

**Caveats.** Needs a date-tagged baseline. Periods with few documents give unreliable period means, which inflates CV artificially. Shorter periods trade resolution against per-period noise.

### Voice stability (low cross-period CV)

**Signal path** (glossary identifier): `voice_drift_tracker:stable_features`; emitted path: `results.drift_scores.<family>.stable` · **Family**: voice-drift · **Polarity**: ↓ (low CV = stable) · **Status**: `heuristic` · **Provenance**: none named in the glossary

Voice stability is the complement: the features with the lowest cross-period CV. These are the parts of a writer's profile that stayed consistent across the archive. The code default reports the top 15 (`DEFAULT_TOP_STABLE`), ranking by ascending CV among features with a finite CV and a positive mean.

Which features land at the stable end varies by writer and baseline. Function-word rates are often candidates because they change slowly, but the report is empirical: it shows what the archive shows.

The stability report is a description of the writer's own record. It can also help interpret a voice-distance result, since a draft that moves on stable features is moving on dimensions the writer's history shows they rarely change. It is a context for the distance score and not a verdict on its cause.

**How to read it.** As with drift, read the ranking. Read it alongside the number of periods. A low CV across only a few periods is weak evidence.

**Caveats.** Same date-tagging requirement as drift. Baselines with two or three documents per year give noisy rankings even when total volume is high. The default minimum is 2 documents per period.

---

## POV-voice signals

Multi-POV fiction asks a writer to produce two or more narrative voices in one manuscript, each tied to a character and persistent across that character's chapters. The stylometric question is whether the writer's POV voices are distinguishable in measurable terms, or whether they share so much of the writer's default voice that they read as one.

POV-voice signals apply the voice-distance machinery inside one manuscript, treating each POV character's prose as its own group. The manuscript's text is grouped by POV using the manifest `pov` field. For each POV the tool builds a voiceprint from the same feature families voice-distance uses (function words, POS-trigrams, punctuation and others), then computes pairwise Burrows-style Delta and cosine distance between every pair of POVs.

A pair with a high Delta and a high cosine distance is more separated on these features. A pair with a low Delta and a low cosine distance has less measurable separation. Because this reads the writer's own manuscript, it is a craft diagnostic that points at which pairs of voices differ least on the measured features, and it makes no claim about how the text was produced.

The section ships two signals: the full matrix, and a verdict that flags pairs below a threshold. These are voiceprints of a writer's own characters and are treated as sensitive input; the tool's output is private by default.

### POV voice-distance matrix

**Signal path** (glossary identifier): `pov_voice_profile:pairwise_distances`; emitted paths: `results.cross_pov_distances_weighted` and `results.cross_pov_distances_per_family` · **Family**: pov-voice · **Polarity**: ↑ (high = distinct POVs) · **Status**: `heuristic` · **Provenance**: none named in the glossary

The matrix reports, for each pair of POVs, a Burrows-style Delta and a cosine distance (`[0, 1]`) between their voiceprints.

How Delta is computed here matters. The glossary describes the units as Mahalanobis units, but that is a discrepancy with the code. In the code (`_pair_burrows_delta` in `pov_voice_profile.py`), the pairwise value is the mean absolute difference of per-feature z-scores between the two POV centroids (a Burrows-style calculation, not a Mahalanobis distance), with the z-score statistics taken over per-document feature vectors across all POVs and only features with nonzero SD included. The scale is the tool's own and is not the same as the single-baseline Delta in the voice-distance section.

Each POV needs enough text. The glossary requires at least 5K words per POV for stable estimates, and the code requires at least 2 documents per POV by default (`DEFAULT_MIN_DOCS_PER_POV`).

**How to read it.** The matrix is for inspection. Read the values and ask which pairs are far apart and which are close. The tool also lists the top distinguishing features per POV (default 15), which points at what differs. No cutoff in the matrix itself says what counts as "distinct enough".

**Caveats.** Needs a manifest with a `pov` field and enough text per POV. Manuscripts that rotate POV every few pages may not accumulate enough text per POV. Different genres tolerate different amounts of voice separation.

### POV voice-collapse verdict

**Signal path** (glossary identifier): `pov_voice_profile:voice_collapse_verdict`; emitted path: `results.voice_collapse_verdict` · **Family**: pov-voice · **Polarity**: ↓ (a low pairwise Delta sets the flag) · **Status**: `heuristic` · **Provenance**: none named in the glossary

The verdict applies a threshold to the weighted matrix (`results.cross_pov_distances_weighted`) and lists only the pairs whose Delta is strictly **lower** than the threshold. `results.voice_collapse_verdict` is a list of rows, sorted by Delta ascending, each with `pov_a`, `pov_b`, `burrows_delta`, `cosine_distance`, `verdict` (the string `potentially_collapsed`) and `threshold`. There is no Boolean and no row for the other pairs. Lower pairwise Delta therefore triggers the flag, and higher pairwise Delta means more separation on the measured features. The downward arrow above refers to this low-Delta trigger: the flag fires at the low end. The shipped default is a Delta of 0.5 (`DEFAULT_COLLAPSE_THRESHOLD` in `pov_voice_profile.py`), configurable with `--collapse-threshold`. The code comment calls it a soft threshold for diagnostic guidance, not a calibrated cutoff. It notes the value was chosen with reference to a Federalist Papers fixture, where within-author Deltas were smaller than between-author Deltas, so collapsed POVs would land below within-author noise.

The glossary describes the verdict as a boolean per pair with a genre-dependent threshold; the code emits the sparse row list above. A pair is missing from the list for one of two reasons: its Delta is at or above the threshold (a pair at exactly 0.5 is not listed at the default), or its Delta could not be computed. Look up the pair's `burrows_delta` in `results.cross_pov_distances_weighted` to tell which: a number means it was at or above the threshold, and a null means it was never measured (a row can carry a numeric `cosine_distance` beside a null `burrows_delta`, so check that field).

**How to read it.** The verdict is a triage flag. A flagged pair is worth a closer look at the matrix and the distinguishing features. An unlisted pair is not thereby well differentiated. Inspect the named per-feature differences rather than the presence or absence of a row.

**Caveats.** The 0.5 default is heuristic and not anchored to a labeled dataset. The right threshold depends on genre, on how much the writer's voice varies naturally, and on the number of POVs: with more POVs, the chance that some pair falls low by accident rises. Treat the flag as orientation.

---

## Mimicry / cosplay signals

Voice-distance signals ask whether a draft sits inside the writer's typical distribution. The mimicry audit asks a narrower question about two channels that can disagree: does the draft reuse the writer's recognizable surface phrasing, and does its underlying syntactic profile match the baseline?

The reasoning is that surface vocabulary is easier to borrow than underlying syntax. Signature phrases are visible, and a reader can pick them out. POS-trigram frequencies and similar syntactic habits are largely unconscious and invisible to readers, so they are harder to reproduce by deliberate imitation. So the audit reads two channels:

- A **lexical channel**: how much of the writer's signature phrasing survives in the target.
- A **distance channel**: the overall weighted voice distance (`results.voice_distance.weighted_delta`, which can combine several feature families), with a flagged POS-bigram KL result as a separate syntax-specific trigger.

Both channels agreeing is the ordinary case: lexical survival and syntactic distance both consistent with the same writer's usual range. High lexical survival together with a large weighted voice distance (or a flagged POS-bigram KL result) is the "cosplay" pattern: surface phrasing present, syntactic profile off. The audit is explicit that it refuses authorship verdicts. A cosplay flag records that the draft's two channels disagree. It does not say who or what produced it.

The section ships two signals, one per channel. The joint condition is where the diagnostic lives.

### Lexical mimicry survival rate

**Signal path** (glossary identifier): `mimicry_cosplay_audit:lexical_survival.survival_rate`; emitted path: `results.idiolect_survival.survival_rate` · **Family**: mimicry · **Polarity**: ↑ (high survival + high syntactic Delta = cosplay pattern) · **Status**: `heuristic` · **Provenance**: none named in the glossary

The survival rate measures how much of the writer's signature phrasing appears in the target. The signature set comes from the `idiolect_detector` output on the baseline: its preservation list of phrases that are characteristic of this writer rather than of English at large.

How the code computes it (`compute_idiolect_survival`): each phrase in the preservation list is searched for in the target, case-insensitively and on whole-phrase word boundaries (so "the" does not match inside "other"). The survival rate is the number of distinct phrases found at least once, divided by the number of phrases in the list. The glossary gives the range as `[0, 1]`. The rate is a fraction of distinct phrases, so it cannot exceed 1. Repetition is tracked separately, as a phrase density per 1,000 words, for a density-anomaly check.

A rate near 0 means few of the writer's signature phrases appear in the target. A rate near 1 means most do.

On its own the signal is not diagnostic: a draft can share many phrases with the baseline for many reasons. It is meaningful only next to the distance channel.

**How to read it.** Read it only together with the weighted voice distance. High survival alone reports that the draft shares phrases with the baseline. High survival together with a high weighted Delta (or a flagged POS-bigram KL result) is the pattern the audit flags. Report the distance separately.

**Caveats.** A baseline large enough to identify signature phrases reliably is required. With a thin baseline, the signature set is dominated by phrases that are frequent by chance, and survival becomes noisy. The audit's own caveats say its thresholds are documented defaults, not labeled-corpus-validated values.

### Distance channel (overall weighted voice distance)

**Signal path** (glossary identifier): `mimicry_cosplay_audit:syntactic_delta.overall`; emitted path: `results.voice_distance.weighted_delta` · **Family**: mimicry · **Polarity**: ↑ (high = dissociation from lexical surface) · **Status**: `heuristic` · **Provenance**: none named in the glossary

Syntactic mimicry applies the Burrows Delta idea to POS-trigram frequencies rather than function-word frequencies. POS-trigrams are three-tag sequences from part-of-speech tagging (such as determiner, adjective, noun). They capture grammatical-template habits the writer did not choose consciously. Function-word Delta reads small-word habits, and POS-trigram Delta reads construction habits.

In the shipped audit, this channel reads the overall `weighted_delta` that the `voice_distance` audit reports for the same target (supplied through `--voice-distance-json`). That value is a weighted combination across the voice-distance feature families, so it can include function words, character n-grams, dependency n-grams and other families as well as POS trigrams. The glossary describes the signal as Burrows Delta on POS-trigram relative frequencies in standardized distance units.

**The joint condition and shipped defaults.** The audit's default thresholds are `high_survival_threshold` 0.6 and `high_delta_threshold` 1.25 (`mimicry_cosplay_audit.py`; the code notes that 1.25 matches the "Light drift" cutoff in the voice-distance band). The "lexical without syntactic" shape fires when survival is at or above the first and either the weighted Delta is at or above the second or the upstream variance audit's POS-bigram KL block (`pos_bigram_kl`) carries `compressed` true. The code also tracks a separate density-anomaly shape, using a baseline density default of 5.0 phrases per 1,000 words, flagged as heuristic and calibration-pending. The audit states that these defaults are documented defaults and not validated on a labeled corpus.

**How to read it.** Syntactic Delta is interpretable alone as a voice-distance signal. The cosplay reading needs it jointly with lexical survival. Anchoring on the writer's own within-baseline spread is sharper than using the fixed defaults.

**Caveats.** Needs spaCy for POS tagging and a baseline large enough for stable trigram frequencies. POS-trigrams stabilize more slowly than function-word frequencies, because there are many more distinct trigrams than function words.
