# Syntax, cohesion and rhetorical-pattern density (Tiers 2 and 3, AIC signals)

> Adapted from the maintainer's signals primer, with every number checked against the shipped code or glossary at commit 029bc444. No value on this page is an AI or authorship verdict.

Three groups of signals are covered here.

- **Tier 2** reads grammatical structure (part-of-speech patterns and dependency trees).
- **Tier 3** reads how meaning moves from sentence to sentence and paragraph to paragraph.
- **AIC pattern-density signals** count named rhetorical moves (the "not X, but Y" turn, three-item lists, parallel openings, striking paragraph endings) per unit of text.

All of them describe properties of a text. Each one has a polarity arrow in the glossary. Read that arrow as "the direction the framework associates with smoothing", where smoothing means the text has become more uniform, more predictable or more tidily connected. Smoothing has many ordinary causes: genre, register, a house style, heavy copyediting by a human, a simplified-English target, or a tool. A value on this page cannot tell you which cause applies, and it cannot tell you who or what wrote the text.

Sources of record: `plugins/setec-voiceprint/references/signals-glossary.md` (the glossary), `plugins/setec-voiceprint/scripts/setec/core/compression_thresholds.py` (the threshold registry), and the surface code under `plugins/setec-voiceprint/scripts/setec/surfaces/`.

## Reading the threshold numbers on this page

The registry holds one threshold per signal. Most are provisional starting values, not calibrated cut-offs.

- A signal with status `heuristic` has no labeled-corpus calibration behind it.
- A signal with status `empirically_oriented` was oriented by a calibration run on a specific corpus, with the provenance named in its metadata line.
- A signal with status `literature_anchored` leans on a published or reference-note value.
- The ROADMAP (`ROADMAP.md`, the "AIC-8 / AIC-9 calibration corpus" item) names the follow-on work: four labeled fixture corpora (idiom negatives, image-conjunction positives, aphoristic-essayist negatives, rewrite positives). Until that lands, the AIC thresholds stay provisional.
- Several signals sit in the same registry with a direction (`lt` or `gt`), a weight and a length floor. Those are used by the band integrator inside `variance_audit`. They are shipped defaults, and they ask to be compared against your own baseline.

---

## Tier 2: Syntactic signals

Tier 1 reads the page directly: word counts, sentence lengths, vocabulary. Tier 2 adds a processing step. The framework runs the text through spaCy (the glossary names `en_core_web_sm` or larger). spaCy labels each token with a part of speech (noun, verb, adjective, determiner, and so on) and builds a dependency tree that records which token each token depends on. Tier 2 signals read that tagged and parsed sequence. Tier 2 needs spaCy installed.

Most of Tier 2 works on **n-grams**, which are windows of N consecutive items. A bigram is two adjacent items and a trigram is three. Stylometry uses two kinds.

- **Word n-grams** count actual vocabulary, such as "going forward" or "paradigm shift". The Phraseology tools use these.
- **POS n-grams** count part-of-speech labels instead of words. "The careful writer" and "a hungry dog" are different words but the same label sequence (DET ADJ NOUN, giving the bigrams DET-ADJ and ADJ-NOUN). POS bigrams therefore read a writer's grammatical machinery without letting the topic leak in.

The raw entropy of a document can be computed without a baseline. KL divergence is only meaningful against a baseline.

### POS-bigram entropy

**Signal path**: `tier2.pos_bigrams.entropy_bits` · **Family**: tier2-syntax · **Polarity**: none (feeds POS-bigram KL) · **Status**: `empirically_oriented` · **Provenance**: `voice_profile_aggregation_v1`

**What it captures.** How varied the document's grammatical templates are.

**The computation.** Tag every token, form bigrams of adjacent tags within each sentence, and count each bigram across the document. Then take the Shannon entropy of that frequency table, in bits per bigram. A short sentence such as "The careful writer chose the word" tags as DET ADJ NOUN VERB DET NOUN and yields five bigrams: DET-ADJ, ADJ-NOUN, NOUN-VERB, VERB-DET, DET-NOUN.

**How to read it.** Higher entropy means the text spreads its use across many templates. Lower entropy means a few templates dominate. The raw number varies only within a narrow band, because a handful of bigrams (DET-NOUN, ADJ-NOUN, ADP-DET and similar) dominate nearly all English prose. The glossary gives "typically 7-9 for English" as an orientation range. The useful comparison is against the same writer's baseline, which is why this signal mainly feeds the KL signal below. No threshold is shipped for it directly.

**Tagset caveat (glossary and code differ).** The code (`variance_audit.py`, `pos_bigram_distribution`) tags with spaCy's coarse universal `pos_` attribute, which has 17 tags. With 17 tags there are 17 × 17 = 289 possible bigrams, so the maximum entropy is log2(289), about 8.17 bits. The glossary's upper figure of 9 therefore cannot be reached under that tagset. Treat the glossary range as a loose orientation and prefer within-baseline comparison.

**Caveats.** Requires spaCy. Tagger accuracy depends on register, and unusual constructions can tag less reliably than news-style prose.

### POS-bigram KL divergence

**Signal path**: glossary id `baseline_divergences.pos_bigrams.kl`; emitted at `results.baseline_divergences.pos_bigrams.kl_to_baseline` · **Family**: tier2-syntax · **Polarity**: ↑ · **Status**: `literature_anchored` · **Provenance**: `pos_bigram_kl_distributional_diagnostics`

**What it captures.** How far the document's POS-bigram distribution sits from a baseline distribution.

**The computation.** Build POS-bigram frequency tables for the target and the baseline. Apply Laplace (add-one) smoothing so that a bigram seen in only one table does not produce an infinite term (the code uses `alpha=1.0`, in `compression_thresholds.py`). Then compute

`KL(target ‖ baseline) = Σ p(b) × log2( p(b) / q(b) )`

summed over every bigram b. The result is in bits, never negative, and asymmetric. In words: it measures the extra bits you waste if you encode the target using the baseline's expectations. A target that spends probability on bigrams the baseline rarely sees scores high. A target that matches the baseline scores near zero.

**What a rise can mean.** The baseline can be a writer's own archive or a register-matched corpus. A rise says the target's template mix has moved away from the baseline's. One reading is that the long tail of unusual constructions (fronted modifiers, fragments, chained subordinators) has thinned out and the mass has gone to conventional templates. Other readings are a register shift, a different topic, a different editor, or a short target. The number alone does not say which.

**Shipped threshold.** `POS_BIGRAM_KL_HEURISTIC` in `compression_thresholds.py`: 0.15, direction greater-than, weight 2.0, length floor 500 words (the registry floors are word counts, checked against `n_words` by the band integrator; the glossary states its own minimum in tokens). The signal needs a baseline to mean anything. The registry calls the 0.15 line a starting calibration pending recalibration on a labeled corpus, so compare against your own baseline and not against a fixed range.

**Caveats.** Requires spaCy and a baseline. Sample size matters: a short target against a large baseline gives a steadier estimate than a short target against another short text. Smoothing the counts is essential, because unseen bigrams otherwise blow the number up.

### Mean dependency distance standard deviation (MDD SD)

**Signal path**: `tier2.mdd.sd` · **Family**: tier2-syntax · **Polarity**: ↓ · **Status**: `empirically_oriented` · **Provenance**: `editlens_v1_findings_2026-05-10` (da_AUC 0.585)

**What it captures.** How much the syntactic compactness of sentences varies across a document.

**The computation.** spaCy gives each token a syntactic head. The **dependency distance** of a token is the number of positions between it and its head, `|i − head.i|`. Take the sentence "The careful writer chose the word from the dictionary" (token positions 0 to 8, root "chose"):

| token | head | distance |
|---|---|---|
| The | writer | 2 |
| careful | writer | 1 |
| writer | chose | 1 |
| the | word | 1 |
| word | chose | 2 |
| from | chose | 3 |
| the | dictionary | 1 |
| dictionary | from | 2 |

The sentence's **mean dependency distance (MDD)** is the average, here 13 / 8 = 1.625. MDD SD is the standard deviation of the per-sentence MDD values across the document.

**How to read it.** A low MDD SD means sentences sit at similar syntactic compactness. A high MDD SD means compact sentences are mixed with long-distance ones (relative clauses, fronted modifiers, parentheticals). Heavy editing for clarity pulls outlier sentences toward a typical shape, and that lowers the SD. So do genres that reward uniform sentence shape, such as instructions. The framework pairs this with adjacent-cosine SD from Tier 3: low values in both is a stronger smoothing pattern than either alone.

**Shipped threshold.** `mdd_sd` in `compression_thresholds.py`: 0.7, direction less-than, weight 1.0, length floor 300 words. The glossary lists a minimum of 200 tokens and at least 2 sentences. The two minima disagree; the registry's 300 words is what the band integrator checks against `n_words`.

**Calibration note.** The provenance `editlens_v1_findings_2026-05-10` is a direction-aware AUC of 0.585 on one labeled corpus (see `references/calibration-findings-2026-05-10.md`). That is only slightly above chance (0.5). That corpus's human side was largely ESL student writing, so it does not generalize to other registers without a baseline of your own.

**Caveats.** Requires spaCy parsing. Needs at least 2 sentences to compute an SD. Parse accuracy depends on the register.

Related and descriptive: `dependency_distance_audit` reports the whole distribution of dependency distances, including the share of adjacent links (distance 1) and the long-range share (distance 7 or more). It is `heuristic`, has a length floor of 150 tokens, abstains without spaCy, and is not length-controlled (the glossary says to read it with mean sentence length).

---

## Tier 3: Semantic cohesion and trajectory signals

Tier 1 reads word and sentence shapes, and Tier 2 reads grammar. Tier 3 reads an approximation of meaning. It uses **sentence embeddings**: a small neural network turns each sentence into a vector of numbers, and sentences with similar meaning get similar vectors, even when they share no words. "Boy threw the ball" and "child tossed the sphere" end up close. "Boy threw the ball" and "the meeting starts at 3 p.m." end up far apart.

**Cosine similarity** compares two vectors by the angle between them. It ranges from −1 to +1 in principle, and 1 means they point the same way. It ignores vector length, so it reflects direction of meaning and not sentence length. The glossary documents the Tier 3 mean as a value in [0, 1].

**Embedding backend.** The embedding-backend module (`core/embedding_backend.py`) sets `DEFAULT_MODEL` to the alias `mxbai`, and its alias table also includes `minilm` (`sentence-transformers/all-MiniLM-L6-v2`). The `variance_audit` Tier 3 legacy path, used when no model is chosen, still runs all-MiniLM-L6-v2. If sentence-transformers cannot be installed, `variance_audit` falls back to TF-IDF cosine, and it reports which method ran (`sentence-transformers (all-MiniLM-L6-v2)` or `tfidf-cosine`). Absolute values differ between backends, so compare only within one backend.

Tier 3 reads a document's **trajectory**: how its content moves from sentence to sentence and paragraph to paragraph. A flat, steady trajectory means every transition sits at a similar distance. A varied trajectory has sharp turns, asides and callbacks. Neither shape is good or bad. Technical documentation naturally reads tighter than a personal essay.

### Adjacent-sentence cosine, mean

**Signal path**: `tier3.adjacent_cosine.mean` · **Family**: tier3-trajectory · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: none stated in the glossary

**The computation.** Embed every sentence. For each adjacent pair, compute the cosine. Average the series. The result is the typical semantic closeness of consecutive sentences. A text that stays on one topic with explicit transitions scores high. A text with abrupt turns scores lower.

**Polarity, with a disagreement to know about.** The glossary lists this signal as ↑ (higher means tighter cohesion). The code does not treat that direction as settled. In the registry, `adjacent_cosine_mean` is 0.60 with direction less-than, status `empirically_oriented`, provenance `mage_5k_polarity_audit_2026-05-18`. The code comment there records that the 2026-05-18 audit on the MAGE benchmark found raw AUC of 0.41 to 0.45 across four embedding models, the opposite sign from the cohesion-rises-with-smoothing expectation, against that benchmark's curated human comparator. Because the direction flips between corpora, the signal is deliberately **gated out of the unbaselined band** (`_POLARITY_UNBASELINED_GATE` in `variance_audit.py`). It only counts when you supply a `comparator_class` to the audit. A baseline directory by itself does not satisfy that condition. This is the clearest case on this page of why the arrows are corpus-relative, and why you should compare a text to your own baseline and not to a fixed number.

**How to read it.** Read the mean together with the SD (next entry). Genre matters, so a given reading carries different meaning in a software-architecture document than in a personal essay. The glossary's minimum is 2 sentences, and the registry applies a floor of 200 words.

**Caveats.** Depends on the embedding model and on whether the TF-IDF fallback ran. Needs at least 2 sentences.

### Adjacent-sentence cosine, standard deviation

**Signal path**: `tier3.adjacent_cosine.sd` · **Family**: tier3-trajectory · **Polarity**: ↓ · **Status**: `empirically_oriented` · **Provenance**: `editlens_v1_findings_2026-05-10` (da_AUC 0.681); see `references/calibration-findings-2026-05-10.md`

**The computation.** Take the same series of adjacent-sentence cosines and compute its standard deviation. The mean says how close neighbors are on average. The SD says whether that closeness varies. Natural prose mixes tight transitions (continuing a thought) and loose ones (changing topic, adding an aside). A text where every transition sits at about the same distance has a low SD.

**How to read it.** Low SD means uniform transitions. The pair (mean, SD) carries more information than either number: a high mean with a low SD describes steady, uniformly tight cohesion, while a moderate mean with a high SD describes uneven, wandering cohesion. Genre again matters: focused technical writing is uniform by design.

**Shipped threshold.** `adjacent_cosine_sd` in `compression_thresholds.py`: 0.12, direction less-than, weight 1.0, length floor 300 words. The glossary calls this the strongest of the Tier 3 signals on the EditLens run (da_AUC 0.681, with the same ESL-heavy comparator caveat as above). A da_AUC of 0.681 is a modest separation on that one corpus.

**Caveats.** Same backend dependencies as the mean. A low SD in technical documentation is expected.

### Semantic trajectory cosine series

**Glossary identifier**: `semantic_trajectory_audit:window_trajectories[i].cosine_to_next` (not an emitted path). **Emitted path**: `results.trajectory.adjacent_cosines.values` · **Family**: tier3-trajectory · **Polarity**: ↔ (diagnostic, not thresholded) · **Status**: `heuristic` · **Provenance**: none stated in the glossary

**The computation.** Split the document into windows, embed each window, and compute the cosine between each window and the next. The default windowing is by paragraph. Paragraphs shorter than `MIN_PARA_TOKENS` (25) are merged into a neighbor, and very long paragraphs are split at sentence boundaries (`semantic_trajectory_audit.py`). Other strategies are one window per sentence, or fixed-token windows (`--window-strategy fixed-token`, with `--window-size` defaulting to 200). The output is a list of per-window-pair cosines.

**How to read it.** Read the shape of the list, not any single number. Dips often mark a turn: a new image, a new anecdote, a shift in argument. Rises mark returns, such as a callback to an earlier thread. A flat series says the text stays on one theme or in one mode. A varying series traverses several. The raw series has no threshold above which it is "bad". Separately, the surface emits `results.provisional_banding`, which places the mean into a rough band and adds alerts (a run of 5 or more windows with cosine at or above 0.9, and an absolute regression slope of 0.01 or more). Those alerts are stamped `user-baseline-required` and are prompts to read, not findings. The audit also reports a **flatness** summary: the fraction of window pairs whose cosine is above each of 0.85, 0.90 and 0.95, and the longest consecutive run above 0.90. These cut-offs are descriptive counts in the code, not calibrated bands. They are useful because ten high values spread through a document differ from ten in a row.

**Caveats.** Windowing choice changes the numbers: token windows are finer-grained and noisier than paragraph windows. Needs an embedding backend (TF-IDF fallback exists in the Tier 3 path). Most useful as an aid to reading the text yourself, not as an automated alert.

### Semantic trajectory slope

**Glossary identifier**: `semantic_trajectory_audit:trajectory_analysis.slope` (not an emitted path). **Emitted path**: `results.trajectory.drift.regression.slope` (with `intercept` and `r_squared` alongside) · **Family**: tier3-trajectory · **Polarity**: ↔ · **Status**: `heuristic` · **Provenance**: none stated in the glossary

**The computation.** Fit an ordinary least squares line to the cosine-to-next series against window position. The audit reports the slope, the intercept (the fitted cosine at the start) and R² (how much of the series' variance the line explains, in [0, 1]). A positive slope means consecutive windows get closer as the document proceeds. A negative slope means they drift apart. R² near zero means the line explains little and the slope is mostly noise.

**How to read it.** No direction is inherently a problem. A chapter that opens with mixed reflective passages and closes with a tight summary has a positive slope. An essay that piles up examples may have a negative slope. A very different reading arises when a section with a different internal cohesion level is appended to a draft: the series shows a step, and the fitted line gets an inflated slope. The per-window series shows the step directly. The slope is a triage number that tells you where to look. The provisional absolute-slope alert (0.01 per window) is a prompt of the same kind. The series is the evidence. Segment-level changes in cohesion have many ordinary causes (a different drafting session, a pasted abstract, a template conclusion), so a step marks a place to read, not a conclusion.

**Caveats.** On short documents the regression is dominated by single-window noise, and with few windows R² is unstable. The audit uses ordinary least squares, which a single outlier window can pull. No robust regression is implemented.

---

## AIC pattern-density signals

These signals count named rhetorical moves from the AIC pattern catalog (`references/aic-flags.md`) and report their density. Unlike Tiers 1 to 3, which measure word, sentence and embedding properties, they look for specific devices. The central idea is stated in `aic-flags.md`: every rhetorical device works in moderation, and a text that spends one device constantly has a measurable density elevation. Frequency against a register-matched or personal baseline is the primary reading. Whether an individual instance is earned is a secondary check that you make by reading it.

They need no language model and no baseline to run. When you do have a baseline of your own, the audit reports per-pattern density in your baseline and the delta. Without one, you only have the shipped provisional thresholds below, and those are starting values.

**Rhetoric background.** `references/laundering-vocabulary.md` names four "laundering" moves, in which a surface form that usually marks completed work is deployed without the work behind it: calibration laundering (precision figures standing in for measurement), procedural laundering (methodology scaffolding), audit laundering (cross-model agreement standing in for verification), and aesthetic-authority laundering (vivid imagery and aphoristic closes standing in for completed thought). This is rhetorical analysis of surface forms. It is a way of describing why the patterns read as they do. A density of any of these patterns does not show who or what produced the text. Human writers in some registers (political speech, polemic, sermons, aphoristic essays) use these devices heavily and deliberately.

The signals fall into three AIC families.

- **AIC-7 (discourse leak):** correctio, triplet, manifesto cadence and professional parallel stack.
- **AIC-8 (aesthetic authority laundering):** image conjunction and prestige-metaphor scatter.
- **AIC-9 (closure inflation):** kicker density.

Every signal below carries `Status: heuristic`. No density threshold in this section is calibrated against a labeled corpus.

**Counting unit.** The glossary describes AIC-7 densities per 1,000 tokens. The standalone `aic_pattern_audit` computes `count / target_words * 1000`, so it is per 1,000 words. Treat the two as close but not identical. All AIC-7, AIC-8 and AIC-9 registry entries carry a length floor of 400 words; the density-per-1,000 units above are separate from that floor.

### Correctio density

**Signal path** (glossary identifier): `patterns.correctio.density_per_1k`; emitted at `results.patterns.correctio.density_per_1k` by `aic_pattern_audit` and `results.audit.patterns.correctio.density_per_1k` by `variance_audit` · **Family**: aic-7-discourse-leak · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: none in the glossary (the glossary documents a single-author case-study figure, quoted in words in the code comment and in tokens in the glossary, so it is not a directly comparable calibration point)

**What it is.** The correctio is an old figure: assert something, retract it, and replace it with a stronger or more careful claim. The familiar form is "not X, but Y". Used sparingly it shows that the writer considered and rejected a default reading. Used at every turn it becomes a cadence of refinement with little content behind it.

**What the code matches** (`aic_pattern_audit.py`). Two regular expressions, applied per sentence:

- an inline form, "not [just | merely | only | simply] X, but Y", where X runs from 2 to 80 characters with no sentence-ending period and is closed by a comma or semicolon, followed by "but";
- an "It / That / This is | was | will be not X" frame, counted only when an affirming "It / That / This ..." follows in the same sentence or begins the next one.

Each sentence counts at most once. Variants such as "X is not merely Y, it is Z" are only partly covered by these two patterns, so the count is a floor on the move and not a full count of it.

**Shipped threshold.** `correctio_density` in `compression_thresholds.py`: 12.0 per 1,000, direction greater-than, weight 1.0, length floor 400. The glossary points to a single-author case study for one essayist and calls it "a single-author empirical anchor, not a calibrated band". Its unit (words in the code comment, tokens in the glossary) differs between sources, so do not use it as a calibration pair with the 12.0 line. This repository ships no register-typical correctio band, so this page gives none.

**How to read it.** The most useful reading is a shift against the same writer's own baseline, using the same counting method on both. Inspect the matched sentences themselves. Philosophical argument and polemic use the move at high rates deliberately. The pattern set is template-based and misses forms outside the two expressions above.

### Triplet density

**Signal path** (glossary identifier): `patterns.triplet.density_per_1k`; emitted at `results.patterns.triplet.density_per_1k` by `aic_pattern_audit` and `results.audit.patterns.triplet.density_per_1k` by `variance_audit` · **Family**: aic-7-discourse-leak · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: none stated in the glossary

**What it is.** The triplet, or tricolon, is a three-item list with a terminal "and": "of the people, by the people, for the people". It works when each item earns its place, and it becomes a tic when three items are chosen because three sounds complete, as in "clear, concise, and actionable".

**What the code matches.** One regular expression, `TRIPLET_PATTERN`: two to four comma-separated items of up to three words each, closed by "and" or "or" plus a final item. The glossary describes this as 3- or 4-item lists. Each sentence with a match counts once. Note that the code does **not** apply any part-of-speech filter to exclude technical enumerations such as lists of chemical elements or compass points. Those will count, so check the matches in technical text.

**Shipped threshold.** `triplet_density` in `compression_thresholds.py`: 8.0 per 1,000, direction greater-than, weight 1.0, length floor 400.

**How to read it.** Compare against the same writer's baseline or a register-matched baseline. The signal will also count writers whose register relies on tricolon (speeches, sermons, polemic). It pairs naturally with correctio density and kicker density, since a paragraph that ends on a kicker built around a triplet, after a correctio, is a common combination.

### Manifesto cadence density

**Signal path** (glossary identifier): `patterns.manifesto_cadence.density_per_1k`; emitted at `results.patterns.manifesto_cadence.density_per_1k` by `aic_pattern_audit` and `results.audit.patterns.manifesto_cadence.density_per_1k` by `variance_audit` · **Family**: aic-7-discourse-leak · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: none stated in the glossary

**What it is.** Anaphora: consecutive sentences that open with the same words ("We shall fight on the beaches, we shall fight on the landing grounds ..."). Each repeat borrows the weight of the head and adds its own, so the figure builds. It amplifies content that earns it. When the content does not, the repetition supplies emotional force the content lacks.

**What the code matches.** `detect_manifesto_cadence` compares the first two words of each sentence (lower-cased, punctuation removed). A run of identical heads of at least `min_run` consecutive sentences counts as one instance, whether the run is three sentences or five. The audit calls it with a fixed run of 3 (`min_run=3`). The CLI accepts `--manifesto-min-run`, but in this version the value is not forwarded, so the effective minimum is three sentences.

**Shipped threshold.** `manifesto_cadence_density` in `compression_thresholds.py`: 3.0 per 1,000, direction greater-than, weight 1.0, length floor 400.

**How to read it.** Read the triggering runs. One anaphoric passage at a high point of an argument is rhetorical work. A run at every paragraph boundary is a pattern. Because the head is only two words, a document that opens many consecutive sentences with the same discourse marker ("However, ..." "Moreover, ...") can trigger the match without any rhetorical intent. Declamatory registers (speeches, polemic, sermons) trigger it naturally.

### Professional parallel stack density

**Signal path** (glossary identifier): `patterns.professional_parallel_stack.density_per_1k`; emitted at `results.patterns.professional_parallel_stack.density_per_1k` by `aic_pattern_audit` and `results.audit.patterns.professional_parallel_stack.density_per_1k` by `variance_audit` · **Family**: aic-7-discourse-leak · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: none stated in the glossary

**What it is.** Anaphora at paragraph scale: adjacent paragraphs that open with the same scaffold ("A professor may use ...", "A researcher may use ...", "A student may submit ..."). Used well, parallel openings tell the reader that parallel claims follow. The pattern is a concern when the scaffold is organizing content that does not develop distinct claims at parallel depth. It is the paragraph-level cousin of procedural laundering in the rhetoric above.

**What the code matches** (`detect_professional_parallel_stack`). Paragraphs are split on blank lines. For each paragraph, the first sentence is taken, a leading determiner (a, an, the, these, those, my, our, their, his, her) is dropped, and the next two words form the opener. The check then compares the **second word** of that opener across adjacent paragraphs, which is usually a modal or verb ("may", "can"). A run of three or more adjacent paragraphs with the same second word counts as one instance.

**Glossary and code differ.** The glossary says "2+ adjacent paragraphs". The code requires a run of 3 or more (`run >= 3`). This page follows the code. The code compares the second word only.

**Shipped threshold.** `professional_parallel_stack_density` in `compression_thresholds.py`: 2.0 per 1,000, direction greater-than, weight 1.0, length floor 400.

**How to read it.** Inspect the flagged paragraph runs and ask whether the parallel openings bracket genuinely parallel claims. The detector keys on "A X may Y" shapes, so it will miss parallel scaffolds with other grammar. Documents with inconsistent paragraph breaks give noisy results. Structured reports, policy memos and executive summaries use parallel openings by design.

### Image conjunction

**Signal path** (glossary identifier): `aic_8_9.image_conjunction_density.value`; emitted by `variance_audit` at `results.audit.aic_8_9.image_conjunction_density.value` · **Family**: aic-8-laundering · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: none (the thresholds below are the framework's own starting values over the Brysbaert et al. 2014 concreteness norms; the glossary says calibration is pending)

**What it is.** A small jolt of vividness made by pairing a concrete word with an abstract one: "constraints humming", "the machinery of grief". Done rarely and deliberately this is good writing. Done at every turn it stops surprising. The framework's working name for the move is *eyeball kick*, a term the Turkey City Lexicon borrows from Ginsberg.

**What counts as a conjunction** (`image_conjunction.py`). The code collects candidate word pairs from the dependency parse (adjective-noun, noun-noun compound, subject-verb, attribute complement, and "X of Y" genitives). A pair is recorded only if both conditions hold:

1. the two words' concreteness ratings, from the Brysbaert norms, differ by at least `T1 = 2.5` (`DEFAULT_T1_CONCRETENESS_GAP`);
2. the cosine similarity of their word vectors is at most `T2 = 0.4` (`DEFAULT_T2_EMBEDDING_SIMILARITY`).

The word vectors are spaCy's `en_core_web_md` or `en_core_web_lg` (the glossary states this requirement). Words missing from either the norms or the vectors are skipped.

**Why two filters.** The concreteness gap alone also fires on conventional phrases ("heavy burden", "sharp decline"). Those pairs are close in embedding space, because the words co-occur often. The second filter removes pairs that are close, leaving pairs whose words are far apart. The glossary and `ROADMAP.md` are candid that this separation is imperfect. The ROADMAP records that several of the specification's own example pairs fail the gap test on the Brysbaert data (for instance, "machinery" and "grief" have a gap of 2.05, below 2.5). Treat flagged and unflagged pairs as prompts to read, not as ground truth.

**Density.** The count of conjunctions per 1,000 tokens. **Shipped threshold:** `image_conjunction_density` in `compression_thresholds.py`: 15.0, direction greater-than, weight 1.0, length floor 400. The CLI help for `image_conjunction.py` lists two orientation starting points for `--baseline`: 5 per 1,000 for contemporary essay and 7 per 1,000 for literary fiction. Both are described there as specification starting points, and they are not measured values.

**Availability.** The Brysbaert norms do not ship with this project, because they are the publisher's file. This signal depends on that norms file and reports as unavailable until you supply it.

**How to read it.** Elevation against a baseline you trust, not the absolute number, is the reading. It is most informative alongside prestige-metaphor scatter and kicker density. Literary registers use the device freely, so a high figure in fiction is expected.

### Prestige metaphor

**Signal path** (glossary identifier): `aic_8_9.prestige_metaphor_density.domain_scatter_entropy`; emitted by `variance_audit` at `results.audit.aic_8_9.prestige_metaphor_density.domain_scatter_entropy` · **Family**: aic-8-laundering · **Polarity**: ↑ (high entropy together with elevated density) · **Status**: `heuristic` · **Provenance**: none (the 0.7 entropy threshold is a starting value, calibration pending; like image conjunction it reports unavailable until the Brysbaert norms are fetched)

**What it is.** A class of serious-sounding metaphors that draw on a recurring set of domains: "the architecture of grief", "the topology of attention", "the grammar of desire". One such metaphor can be fine. The pattern of interest is **scatter**: many such metaphors across many unrelated domains in one short text, without committing to any one domain.

**The computation** (`prestige_metaphor.py`). Take the image conjunctions found above. For each, classify the abstract or scaffolding word into a domain. The classifier uses a fixed vocabulary of 18 prestige domains (architecture, biology, cartography, choreography, ecology, economy, geology, geometry, grammar, infrastructure, machinery, mathematics, music, navigation, ritual, theater, topology, weather), with a WordNet hypernym fallback when WordNet is available. Then compute the Shannon entropy of the domain distribution, normalized to [0, 1]. A value near 0 means the metaphors concentrate on one domain. A value near 1 means they spread evenly across many.

**Shipped threshold.** `prestige_metaphor_scatter` in `compression_thresholds.py`: 0.7, direction greater-than, weight 1.0, length floor 400. The surface's `flag_fires` has two branches. With no baseline value supplied, it fires on entropy alone (`entropy > T3`, with `T3 = 0.7`). With a baseline supplied, it also requires the density of **classified prestige metaphors** (only conjunctions whose scaffolding word was assigned a domain, a narrower count than all image conjunctions) to exceed that baseline. The raw entropy is reported either way.

**How to read it.** High density with low entropy is thematic work, such as a novel about labor that keeps returning to machinery. High density with high entropy is the scattering pattern: architecture, topology, grammar and economy all in the same short essay. The domain classification is the weakest link. The fixed list is brittle and is a fallback. The entropy is the operative number. Academic prose that draws on a few theoretical domains will have low entropy as a matter of course.

### Kicker density

**Signal path** (glossary identifier): `aic_8_9.kicker_density.value`; emitted by `variance_audit` at `results.audit.aic_8_9.kicker_density.value` · **Family**: aic-9-closure-inflation · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: none (register-typical baselines pending the calibration corpus run)

**What it is.** A striking sentence at the end of a paragraph does rhetorical work, and works because it is used sparingly. When every paragraph ends on a quotable summary, the device has become a habit. The framework's working name for the habit is *kickerism*.

**What counts as a kicker** (`kicker_density.py`). A paragraph's final sentence is kicker-shaped when all four conditions hold:

1. it has at most 15 words (`DEFAULT_WORD_LIMIT`, adjustable);
2. it ends in a period (a final `?`, `!`, ellipsis or closing quote disqualifies it);
3. it contains no digit;
4. it contains no proper noun (spaCy's proper-noun tag when available, otherwise a capitalization heuristic, and the output records which ran).

**The computation.** Density is the proportion of paragraphs whose final sentence is kicker-shaped, a value in [0, 1]. The output also carries `spacing_variance`, a secondary measure of whether kickers are spread evenly through the document or clustered. A single dense stretch of aphorism is often deliberate. Kickers at every paragraph are the pattern the signal targets.

**Shipped threshold.** `kicker_density` in `compression_thresholds.py`: 0.25 (25 percent of paragraphs), direction greater-than, weight 1.0, length floor 400. The glossary quotes a figure of about 0.08 as a specification orientation value for a contemporary essay. It is not a measured value and is not part of the shipped threshold.

**How to read it.** Compare against the writer's own archive or the register's baseline. A writer in an aphoristic genre will have a high natural rate, and the same text should be judged against that genre's baseline. The shape test is a heuristic. It misses aphoristic sentences that contain a name or a number, and it catches aphoristic essayists' ordinary endings.

### The joint reading

The glossary and `laundering-vocabulary.md` describe a combined pattern of image conjunction, prestige-metaphor scatter and kicker density rising together at paragraph ends. The framework's informal name for the gesture is *performing landing*. The seven signals separate it into measurable parts. When several elevate together against a baseline, the useful next step is to read the flagged passages and ask what the passages are doing. The density pattern is a description of surface form. It is not a statement about who or what produced the text.

---

## What this page does not license

- No signal here is an AI-provenance verdict or an authorship verdict.
- Polarity arrows give the direction the framework associates with smoothing. Several of them flip sign between corpora (see the adjacent-cosine mean entry), which is why the framework asks for a baseline of your own.
- Provisional thresholds are starting values for a band integrator. Do not treat any single threshold as a pass/fail line.
- Mixed patterns, such as a high count of one signal with others near a baseline, are mixed patterns. They do not indicate which parts of a text were written by whom or by what.
