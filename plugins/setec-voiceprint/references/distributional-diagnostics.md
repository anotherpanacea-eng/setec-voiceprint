# Layer A: Distributional Diagnostics

The mathematical layer. Measures whether the prose has been smoothed into the AI mode-collapsed region of stylometric space, regardless of which specific patterns appear on the surface.

## The Mode-Collapse Claim

A useful conceptual lens — though not a literal claim about what every AI-prose detector computes — is that RLHF-aligned LLM output tends to occupy a narrower, lower-variance sub-region of human stylometric space. This compression is not an accident of training data; it is a consequence of policy-gradient optimization against human preference signals that reward "helpful, polished, neutral" prose. Different detectors compute different operations on the resulting prose surface (Burrows Delta on function-word distance, GLTR on token rank, DetectGPT/Fast-DetectGPT on local curvature, Binoculars on cross-perplexity ratio, EditLens on embedding shift, Pangram on labeled examples). Their outputs correlate because the underlying compressions are correlated, not because they are different formulations of one master metric.

Formally, for any stylometric variable X (sentence length, FKGL, function-word frequency, etc.):

- p_human(X) is approximately log-normal or power-law with high variance and fat tails
- p_LLM(X) is approximately Gaussian, concentrated near the mode of p_human, with variance often an order of magnitude smaller

The detection signal is the variance ratio σ²_LLM / σ²_human < 1, accompanied by reduced kurtosis (thinner tails). The restoration target is the inverse: reintroduce variance, especially in the tails, without losing coherence.

This layer reports per-document quantiles on each variance signal. The aggregated magnitude (Lightly / Moderately / Heavily smoothed) is a function of how many signals fall in compressed bands and by how much.

## The Eleven Signals

### 1. Sentence-Length Variance

**What it measures.** The dispersion of sentence lengths across the document, in tokens.

**Formulas.** Mean μ, standard deviation σ, range. The Goh-Barabási burstiness coefficient normalizes:

```
B = (σ − μ) / (σ + μ),  B ∈ [−1, +1]
```

B < 0 indicates sub-Poisson regularity (mode collapse). B = 0 is Poisson-like. B > 0 is super-Poisson with fat tails (human territory).

**Why LLMs trip it.** Training rewards fluent middle-length sentences. Most outputs cluster 14-22 words. Decoding heuristics (top-k, nucleus) further compress variance.

**Human reference.** Working ranges, with no published source on record: 80-200 tokens² for matched-genre human essays and 15-60 tokens² for matched RLHF-LLM essays. Muñoz-Ortiz et al. (Artificial Intelligence Review 2024, §4.1.1) report that sentence lengths vary less in news text from six LLMs (LLaMA, Falcon and Mistral models) than in human news articles. They do not give these ranges.

**Caveat.** The evidence on diffusion-based LLMs is mixed. Tarım & Onan (2025) describe LLaDA's burstiness as close to human, but they report lower mean burstiness than human text for both LLaDA and the autoregressive LLaMA, with LLaDA lowest in the generation task (0.184, against 0.334 for human text; Table 2, §5.2). They measure burstiness as σ/μ of sentence lengths, not as B. The paper does not show that this signal is specific to autoregressive models.

**Interpretation.** σ < 8 and B near 0 is heavily smoothed. σ in 8-12 with B slightly positive is moderately smoothed. σ > 12 with B > 0.2 is human territory for most prose registers. Literary fiction often shows σ > 15.

### 2. MATTR (Moving-Average Type-Token Ratio)

**What it measures.** Lexical diversity normalized for length. Window of 50 tokens (configurable), running TTR averaged across windows.

**Formula.**

```
MATTR = (1/(N − w + 1)) · Σ_k V_k / w
```

where w is window size, V_k is unique types in window k, N is total tokens.

**Why LLMs trip it.** RLHF-trained LLMs at default temperature show constrained diversity; they prefer canonical synonym distributions. Martínez et al. (ACM TIST 2025) tested ChatGPT and found that, across the temperatures that still produced valid text, MATTR rose only slightly with temperature.

**Human reference.** MATTR for fluent native-English fiction at window 50: typically 0.70-0.82. LLM outputs at default temperature: 0.62-0.72.

**Interpretation.** MATTR < 0.65 in narrative prose suggests heavy smoothing or limited vocabulary scope. The signal is genre-sensitive: technical writing runs lower than literary fiction.

### 3. MTLD (Measure of Textual Lexical Diversity)

**What it measures.** Length-robust lexical diversity computed as average run-length before TTR drops below the τ = 0.72 plateau, computed forward and backward and averaged.

**Algorithm.** Walk the text. Track running TTR. When it crosses τ = 0.72, increment factor count and reset. Final MTLD = N / number of factors. Repeat backward; average.

**Why LLMs trip it.** Same mechanism as MATTR. Lexical preferences narrow under RLHF.

**Human reference.** Fluent native fiction: MTLD typically 80-130. LLM outputs at default temperature: 60-90.

**Interpretation.** MTLD < 70 in literary or narrative prose suggests heavy smoothing.

### 4. Yule's K

**What it measures.** Length-invariant vocabulary concentration.

**Formula.**

```
K = 10⁴ · (M₂ − N) / N²
```

where M₂ = Σ i² · f_v(i, N) and f_v(i, N) is the frequency of types occurring i times in a text of length N.

**Why LLMs trip it.** Yule's K detects how concentrated vocabulary use is on a small number of frequent types. LLMs over-rely on safe high-frequency connectives ("furthermore," "moreover," "additionally") which inflates K.

**Human reference.** K for fluent native fiction: 80-150 (lower K = more even distribution). LLM outputs: often 150-220 (more concentrated on frequent terms).

**Interpretation.** Tanaka-Ishii and Aihara (Computational Linguistics 2015) identify K and Rényi-2 entropy as the best length-constancy measures. K > 200 in fluid narrative prose is suspicious.

### 5. Shannon Entropy of Token Distribution

**What it measures.** Evenness of token usage, not vocabulary size. A text with 100 types each used once has H = log 100. A text with one dominant type has lower H.

**Formula.**

```
H = − Σ_w p(w) · log p(w)
```

**Why LLMs trip it.** RLHF concentrates probability mass on safe connectives and high-register nouns. Entropy drops because the distribution loses evenness even if vocabulary size is preserved.

**Human reference.** Reported in bits per token. Native fiction typically 9.5-10.5 bits/token. LLM outputs typically 9.0-9.8.

**Interpretation.** Use jointly with Yule's K. Both compressed at once is a strong signal.

### 6. Per-Sentence FKGL Variance

**What it measures.** How much readability fluctuates across sentences within the document.

**Formula.** Compute Flesch-Kincaid Grade Level for each sentence, take standard deviation.

```
FKGL_i = 0.39 · (W_i / 1) + 11.8 · (Sy_i / W_i) − 15.59
```

per sentence, where W_i = words, Sy_i = syllables.

**Why LLMs may trip it.** The hypothesis is that RLHF compresses readability to a Goldilocks zone, typically FKGL 9-13 with std ≈ 1.0. Human writing shows std ≈ 3-4 on matched material; technical paragraphs spike to grade 14, anecdotes drop to grade 6. These figures were attributed to a 2024 medRxiv preprint by Liu et al. that could not be found, so treat them as unsourced.

**Human reference.** Native fluent prose: FKGL std typically 3-5 across sentences. LLM outputs: typically 0.8-1.5.

**Interpretation.** FKGL std < 1.5 in any genre is a strong smoothing signal. The mean is less informative than the spread.

### 7. Adjacent-Sentence Cosine Similarity

**What it measures.** Cohesion between consecutive sentences via embedding similarity. LLMs maintain tighter topical coherence; humans digress.

**Formula.** Embed each sentence (sentence-transformers, Sentence-BERT, or TF-IDF). Compute cosine similarity for each adjacent pair. Report mean and standard deviation.

```
cos(s_i, s_{i+1}) = e(s_i) · e(s_{i+1}) / (‖e(s_i)‖ · ‖e(s_{i+1})‖)
```

**Why LLMs trip it.** LLMs maintain coherent topic context across long stretches; human prose has natural digressions, examples, and asides. Mean adjacent cosine runs higher for LLMs, and the standard deviation runs lower (consistent tightness).

**Human reference.** Mean adjacent cosine for native fiction: 0.30-0.55. LLM outputs: 0.50-0.70. Std for native fiction: 0.15-0.25. LLM outputs: 0.08-0.15.

**Interpretation.** Mean > 0.60 with std < 0.15 indicates "too tidy" cohesion. This is the Coh-Metrix signal in modern form.

### 8. Function-Word Distribution

**What it measures.** Frequencies of the top 100-200 function words (articles, prepositions, conjunctions, pronouns, modals).

**Comparison.** Cosine similarity or Burrows' Delta between document distribution and a baseline distribution.

```
Δ(X, Y) = (1/n) · Σᵢ |z_i(X) − z_i(Y)|
```

z-scored against a reference corpus, n = top-200 most frequent words. The Cosine Delta variant (Smith & Aldridge 2011, confirmed by Evert et al. DSH 2017) outperforms classical L1 Delta on long texts.

**Why LLMs trip it.** Function words are deployed below conscious authorial control, but RLHF optimizes the connective layer toward "polished" defaults: heavy use of "furthermore," "moreover," "additionally," "it is important to note," and a narrow set of preferred determiners and prepositions. Authorial idiolect (one writer's preference for "yet" over "but," another's habitual "kind of") gets smoothed away.

**Human reference.** A writer's function-word fingerprint stays remarkably stable across topics and registers. Burrows' Delta between two passages by the same author typically Δ < 0.7. Same author across years still Δ < 0.9. Different authors typically Δ > 1.2.

**Interpretation.** If the writer has a baseline corpus of their own prior work, Δ > 1.0 between baseline and current draft is a strong smoothing signal.

**Where it lives in the toolkit.** The Layer A `variance_audit.py` reports only `function_word_ratio` (a single scalar) plus the per-word frequencies. The full Burrows-style Delta and Cosine Delta against a writer/register baseline live in `voice_distance.py` (Surface 2: voice-coherence comparison), which produces a per-family distance score with named feature deviations. The two surfaces answer different questions: Layer A asks "is this distribution compressed against typical human prose"; the voice-coherence surface asks "how far is this from the writer's own baseline." Run both for full coverage.

### 9. POS-Bigram KL Divergence

**What it measures.** Syntactic preferences encoded as part-of-speech bigram distributions. Captures patterns like DT-JJ-NN noun-phrase chains, MD-VB modal-verb usage, RB-JJ adverbial pre-modification.

**Formula.** For document distribution P and reference distribution Q:

```
KL(P‖Q) = Σ_x P(x) · log(P(x) / Q(x))
```

Or symmetric Jensen-Shannon:

```
JSD(P, Q) = ½·KL(P‖M) + ½·KL(Q‖M),  M = ½(P + Q)
```

**Why LLMs trip it.** LLMs concentrate mass on a small set of preferred syntactic templates. KL(human ‖ LLM) tends to be larger than KL(human_a ‖ human_b) in the tails of the bigram distribution. The signal is largely topic-invariant.

**Human reference.** Cross-human KL is typically small (< 0.05) on matched genres. Human-vs-LLM KL on matched genres typically 0.10-0.30.

**Interpretation.** Requires spaCy or similar POS tagger. KL > 0.15 against a human reference distribution is a meaningful signal.

**Where it lives in the toolkit.** `variance_audit.py` reports POS-bigram entropy of the target alone in every run (a target-only diagnostic of how concentrated the distribution is). When `--baseline-dir` is supplied, the script also aggregates POS-bigram counts across the baseline corpus and reports KL(target ‖ baseline) and JSD(target, baseline) under `baseline_divergences.pos_bigrams`, with Laplace smoothing on the union of bigrams seen in either distribution. Cross-human KL on matched genres typically falls below 0.05; KL above 0.15 against a register-matched human baseline is the meaningful syntactic-template-collapse signal the literature describes.

**Corpus-hygiene guard.** POS-bigram KL is computed on preprocessed text by default. The preprocessor strips suspected non-prose (HTML/CSS/JS scaffolding, code fences, loose CSS blocks, conservative HTML tags, JSON-shaped blocks, ASCII tables, and YAML front matter) before spaCy sees either the target or the baseline. This is symmetric: a rule applied to the target is also applied to every baseline file. The JSON `preprocessing` block records token counts by rule and names the dominant stripping source so users can tell whether a KL reading was protected from markup contamination or deliberately run with `--allow-non-prose`.

### 10. Mean Dependency Distance Variance

**What it measures.** Variation in syntactic complexity across sentences, measured through dependency parse distances.

**Formulas.** For a dependency edge from head h to dependent d:

```
DD(h, d) = |pos(h) − pos(d)|
MDD(sentence) = (1/(n−1)) · Σ |DD_i|
```

over n−1 non-root edges. Report MDD per sentence; take SD across sentences.

**Why LLMs trip it.** Two studies support the dependency-distance minimization principle, against different baselines. Liu Haitao (J. Cognitive Science 2008) found that sentences in corpora of 20 languages have shorter dependencies than random dependency structures of the same length. Futrell, Mahowald, Gibson (PNAS 2015) kept each sentence's tree and shuffled its word order: across 37 languages, total dependency length grows more slowly with sentence length than in random projective orders. That LLMs cluster MDD in a narrower distribution is this layer's working assumption, not a finding of either study. Lee et al. (2024) compared simplifications of 220 sentences and report a mean MDD of 2.90 for the originals, 2.77 after human simplification and 2.87 after ChatGPT-3.5 simplification. The difference across the three sets was not statistically significant (p = 0.07), and the standard deviations were nearly equal (0.63, 0.60 and 0.62), which gives no sign of a narrower spread.

**Human reference.** Native fluent prose: MDD-SD across sentences typically 0.8-1.4. LLM outputs: typically 0.4-0.7.

**Interpretation.** Requires spaCy. MDD-SD < 0.7 indicates compressed syntactic variation.

### 11. Connective Density

**What it measures.** Frequency of explicit discourse markers: "furthermore," "moreover," "additionally," "in addition," "however," "therefore," "thus," "consequently," "in conclusion," "to summarize," "it is important to note," "notably," "interestingly."

**Formula.** Count occurrences from a tracked list per 1000 tokens.

**Why LLMs trip it.** RLHF rewards explicit structure. Cohesion gets glued every two or three sentences with a discourse marker, where human writing leaves gaps and trusts the reader.

**Human reference.** Fluent native prose: 5-15 explicit connectives per 1000 tokens. LLM outputs: typically 25-50.

**Interpretation.** Density > 25 per 1000 tokens is a meaningful signal. Combined with high adjacent-sentence cosine, it confirms "too tidy" cohesion.

## Computing the Signals

The script `scripts/variance_audit.py` computes all eleven signals where dependencies are available. The script handles graceful degradation:

- **Tier 1 (always works):** sentence-length stats, MATTR, MTLD, Yule's K, Shannon entropy, FKGL stats, connective density. Requires only the Python standard library; `textstat` tightens FKGL when available and `nltk` is reserved for the future idiolect detector but neither is currently a hard dependency.
- **Tier 2 (requires spaCy):** POS-bigram KL, MDD variance.
- **Tier 3 (requires sentence-transformers or scikit-learn):** adjacent-sentence cosine similarity. Falls back to TF-IDF cosine if no sentence embedder is available.

Output is JSON plus a human-readable summary. The script accepts an optional baseline corpus directory; with one supplied, it reports per-signal z-scores relative to the baseline aggregate, plus a length-floor warning when the target is below the heuristic's word-count floor.

For more reliable inference at small N or with small baseline file counts, pass `--bootstrap` (with `--baseline-dir`) to replace per-signal z-scores with empirical percentiles drawn from length-matched windows of the baseline. The bootstrap samples random length-N word-slices from each baseline file, pools the per-window statistic values into an empirical distribution at the target's length, reports the target's percentile in that distribution, and uses `scipy.stats.bootstrap` to put a BCa confidence interval on the percentile. The empirical-percentile path is the recommended comparison for short targets (below 1,000 words) or small baselines (fewer than 10 files); the z-score path stays useful for quick interactive runs and matches what the literature reports.

## Interpreting the Bands

The aggregate magnitude (Lightly / Moderately / Heavily smoothed) is a function of how many signals fall in the compressed band and by how much.

**Lightly smoothed.** One or two signals show meaningful compression; most signals fall in the human-reference range. Typical of human-drafted prose lightly polished by AI for grammar, with most original variance preserved. Restoration scope: targeted variance reinjection on the compressed signals.

**Moderately smoothed.** Three to five signals show meaningful compression. Sentence-length variance and FKGL std almost certainly compressed. Adjacent-sentence cosine elevated. Typical of human-drafted prose moderately revised by AI, or AI-drafted prose with light human editing. Restoration scope: variance reinjection at the document level, plus pattern-flag work at Layer B.

**Heavily smoothed.** Six or more signals show meaningful compression. Sentence-length distribution narrow, lexical diversity low, FKGL clustered tightly, function-word distribution close to LLM defaults, connective density high, adjacent-sentence cosine high with low std. Typical of fully AI-drafted prose, or human-supervised AI rewriting. Restoration scope: rebuild from the bottom up; treat the draft as outline rather than text.

These bands are calibrated against genre baselines. A literary fiction draft and a policy-brief draft can both score "Lightly smoothed" despite very different absolute statistics, because the relevant comparison is against the writer's own register.

## What Compressed Variance Predicts

Layer A signals predict which Layer B flags are likely to fire:

| Compressed Layer A signal | Likely Layer B flag |
|---|---|
| Sentence-length variance | AIC-3 (Echo Stack), AIC-1 (Generic Hand) |
| MATTR / MTLD / Yule's K | AIC-1, AIC-7 (Lexical Convergence subtype) |
| FKGL std | AIC-1, AIC-3 |
| Adjacent-sentence cosine high, std low | AIC-7 (Cohesion that's too tidy), AIC-2 (Velvet Fog) |
| Function-word distribution near LLM default | AIC-7 (Discourse Leak), AIC-1 |
| POS-bigram KL high | AIC-7, AIC-3 |
| MDD-SD compressed | AIC-3 (sentence-level uniformity) |
| Connective density high | AIC-7 (Cohesion-too-tidy) |

If Layer A flags compression and the predicted Layer B flags don't fire, the writer probably has unusual register conventions. Note this and run Layer C if voice attribution is supplied.

If Layer A is clean and Layer B flags fire, the smoothing is below the variance signals' detection threshold. This happens with sophisticated paraphrase or careful AI editing that preserves variance while imposing pattern.

## Calibration Warnings

**Genre matters.** Technical writing has tighter natural variance than literary fiction. Policy briefs run higher in connective density than essays. The genre baseline is the reference, not "human writing in general."

**Short text degrades the diagnostic.** Below 200 words, variance estimates become noisy. Below 50 words they are meaningless. Layer A is unreliable for paragraphs and short passages; use Layer B and C only.

**ESL writing.** Lower lexical diversity, lower MATTR, lower text perplexity, narrower sentence-length variance are typical of fluent non-native English. This places ESL writing in the same low-variance region as LLM output. Do not run this skill on ESL-authored text as if its compressed variance were AI provenance. Pangram's hard-negative mining on ESL corpora handles this for production detection; this skill defers to the writer's judgment about whether ESL conventions explain the signature.

**Diffusion LLMs.** Whether these signals hold for diffusion-based models (LLaDA) is not established. Tarım & Onan (2025) tested burstiness, perplexity and type-token ratio, with mixed results (see Signal 1). They did not test most of the other signals here.

**Domain shift.** Baselines built on contemporary literary fiction will mis-calibrate for historical pastiche, experimental prose, or genre-marked work (epistolary, found-document, dialect). When the writer is working in such a register, ask for a custom baseline (their own prior work in the same register).

**Heavy paraphrase ceiling.** As paraphraser quality approaches the human distribution, all stylometric signals converge toward 0.5 AUROC (Sadasivan et al. 2023). Layer A operates well below that asymptote with current LLMs but cannot exceed it. When Layer A is clean and the writer suspects AI involvement anyway, source triage at Layer C is the remaining tool.

**Writer-specific calibration.** Empirical testing on a real writer's corpus (mixed fiction and blog/essay registers, pre-AI samples from 2017-2024) showed pre-AI prose with burstiness B values from -0.06 to -0.40 and Shannon entropy from 8.0 to 9.6 bits/token. Both ranges overlap heavily with what literature reports as the LLM mode-collapsed region. Heuristic thresholds that catch typical AI prose will fire on writers with focused vocabularies, fragment-heavy styles, or essayistic long-sentence registers. The skill's heuristic thresholds have been tightened (burstiness B threshold at -0.4 rather than the literature-suggested -0.2; Shannon entropy threshold dropped to 7.0 with a length floor of 2000 words) so that they fire only on substantially compressed prose. For writers in the suspect region, even tightened heuristics will be unreliable; the personal-baseline z-score is the operative diagnostic.

**Personal baseline z-scores tell a different story than absolute heuristics.** Same empirical test: against a personal pre-AI fiction baseline, an AI-assisted chapter of the same writer scored MATTR z = -3.59, MTLD z = -2.57, FKGL std z = -1.34, Shannon entropy z = -1.16, sentence-length SD z = -1.19, connective density z = +1.07. Multiple |z| > 1.0 in the compression direction. The chapter scored "Lightly smoothed" by absolute heuristics (because all values fell within the writer's natural region), but clearly compressed against the writer's own baseline. The signal exists; it requires the personal reference frame to surface.

## What Layer A Cannot Do

Layer A measures variance compression in the surface form. It cannot determine:

- Whether the human or the AI contributed the ideas
- Whether a flagged passage is earned (Sebald hedges as a formal strategy; the variance signals don't distinguish that from AI smoothing)
- Whether the writer's natural style happens to fall in the compressed region (some writers genuinely produce uniform sentence lengths and bland connective layers; the diagnostic flags this but cannot adjudicate it)
- Anything below 50 words

Layers B and C handle these questions. Layer A's job is to magnitude the smoothing and predict which patterns to look for.

## References

- Liu Haitao (2008). Dependency distance as a metric of language comprehension difficulty. *Journal of Cognitive Science* 9(2).
- Futrell, Mahowald, Gibson (2015). Large-scale evidence of dependency length minimization in 37 languages. *PNAS* 112(33).
- Tanaka-Ishii and Aihara (2015). Computational constancy measures of texts. *Computational Linguistics* 41(3).
- Martínez, Hernández, Conde, Reviriego, Merino-Gómez (2025). Beware of words: Evaluating the lexical diversity of conversational LLMs using ChatGPT as case study. *ACM Transactions on Intelligent Systems and Technology* 16(6). arXiv 2402.15518.
- Muñoz-Ortiz, Gómez-Rodríguez, Vilares (2024). Contrasting linguistic patterns in human and LLM-generated news text. *Artificial Intelligence Review* 57(10).
- Lee, Leroy, Kauchak, Just (2024). Role of dependency distance in text simplification: A human vs ChatGPT simplification comparison. arXiv 2406.17787.
- Liu et al. (2024). Readability variance in GPT-4 lay summaries. medRxiv preprint. *Not found: no matching record in Crossref or by web search as of December 2026.*
- Tarım and Onan (2025). Can you detect the difference? arXiv 2507.10475.
- Xu and Zubiaga (2025). Understanding the effects of RLHF on the quality and detectability of LLM-generated texts. arXiv 2503.17965. (Finds RLHF outputs longer and more repetitive. Compared with the supervised model, detection improved for instruction following and worsened for question answering (Table 5). It does not report a collapse in readability variance.)
- Sadasivan, Kumar, Balasubramanian, Wang, Feizi (2023). Can AI-generated text be reliably detected? arXiv 2303.11156.
- Evert et al. (2017). Understanding and explaining Delta measures for authorship attribution. *Digital Scholarship in the Humanities*.
- Burrows (2002). Delta: A measure of stylistic difference and a guide to likely authorship. *Literary and Linguistic Computing* 17(3).
