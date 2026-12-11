# What stylometry measures, and the Tier 1 variance signals

> Adapted from the maintainer's signals primer, with every number checked against the shipped code or glossary at commit 029bc444. No value on this page is an AI or authorship verdict.

## What stylometry is

Stylometry is the practice of measuring how writing is written. It looks at how a text says things, not what it says: the lengths of its sentences, the words it leans on most often, the rhythm of its punctuation, the way one paragraph leans into the next. A writer's habits leave a measurable trace in these patterns, much as a speaker's voice is recognizable on the telephone. The trace can be averaged, compared and quantified.

SETEC Voiceprint is a software framework that computes those measurements. Its signals glossary (`plugins/setec-voiceprint/references/signals-glossary.md`) lists 105 signals. This handbook explains them: what each signal captures, why that is worth capturing, how the math works, how to read the output, and where the signal can mislead you.

The handbook has two readers. The first is the operator who runs SETEC on a document and wants to know what the output means. The second is the writer, editor or researcher who wants to understand what stylometric measurement does, and what kind of evidence it produces and does not produce. Each entry starts with a compressed metadata line (signal path, family, polarity, status, provenance). The prose after it carries the explanation.

## Why these particular measurements

Three convictions organize the framework's choice of signals.

**Voice is real and measurable.** Readers can often recognize a few sentences by a writer they know well before any byline appears. The recognition is not magic. A writer's habits of word choice, sentence shape and pacing are stable enough to be identified from a sample. Stylometry asks what those habits look like when expressed as numbers.

**Smoothing has a direction, and the framework measures it.** Text that has been heavily edited or normalized tends to drift toward a safer, more uniform version of professional prose. The tendencies are describable. Sentences converge on similar lengths. Vocabulary moves toward common, high-frequency words. Cohesion tightens. Transitions become explicit where a human writer would imply them. Hedges and rough edges thin out. Each tendency shows up in the quantities the glossary measures. A signal's polarity arrow records which way the framework associates that signal with smoothing. It describes a property of the text. It does not say who or what produced the text.

**No single measurement should be load-bearing.** A document with low burstiness might have been heavily smoothed, or its writer might simply favor short, uniform sentences. A document with high connective density might simply be signposted by design, as a careful academic essay is. Every signal has known failure modes. Under the framework's "Stylometry to the people" policy (`plugins/setec-voiceprint/scripts/calibration/PROVENANCE.md`), SETEC ships methods and provenance rather than verdict thresholds, because no single signal generalizes across registers and corpora. The handbook documents what each signal captures and what it can be confused with.

## How the signals are organized

The glossary groups signals by what they need in order to run.

- **Tier 1 (variance signals)** read sentence lengths, vocabulary counts and surface features straight from the text. No parser, embedding or outside reference is needed.
- **Tier 2 (syntactic signals)** need part-of-speech tagging and dependency parsing through spaCy.
- **Tier 3 (semantic cohesion and trajectory)** needs sentence embeddings, typically from the sentence-transformers library.
- **Tier 4 (surprisal)** needs a small causal language model to compute per-token predictability.

Later groups compare a draft against a writer's own baseline corpus (voice-distance, voice-drift, point-of-view and mimicry signals). Others check whether a revision kept the document's substantive content (semantic preservation), or describe phrase-level habits (phraseology) and punctuation and stance habits (punctuation cadence, stance and modality). Two decomposition groups at the end (bigram-KL and repetition) help explain divergence that earlier measurements have already shown.

A typical workflow runs Tier 1 and Tier 2 first as a screen. It moves to Tier 3 and the baseline-comparison signals when the screen shows something worth a closer look, then uses the decomposition tools to see where the divergence comes from.

## A note on numbers and thresholds

Many signals have ranges that people quote from memory. This handbook keeps only sourced numbers. Each number on a page comes from one of four places: a shipped threshold or constant in the code (named with its file), a value stated in the signals glossary with its provenance, a published literature value that the glossary's provenance names, or a plain definition (a formula's range, a default window size). Where an informal "typical range" has no such source, the page leaves it out and says the signal varies by register.

The provisional compression band uses eligible standalone signals and can also include POS-bigram KL when a baseline is supplied. Baseline z-scores are reported separately. `variance_audit.py` combines the signals that are eligible for a given document into a provisional compression band (`results.compression.band`): it sums the weights of the flagged signals, divides by the weight of all eligible signals, and reports "Lightly smoothed" below 0.15, "Moderately smoothed" below 0.40 and "Heavily smoothed" at or above it ("Insufficient signal" when nothing is eligible). A signal is eligible only if its registry length floor, counted in words (`n_words`), is met, and `adjacent_cosine_mean` takes part in the unbaselined band only when a `comparator_class` is supplied. Documents under 200 words carry a reliability note. They live in `COMPRESSION_HEURISTICS` in `plugins/setec-voiceprint/scripts/setec/core/compression_thresholds.py` and are provisional. When you have the same writer's other documents, compare against them: a personal-baseline z-score is more reliable than any absolute cutoff. The "Stylometry to the people" policy exists because thresholds that work on one corpus and one register routinely fail on another. For load-bearing thresholds, calibrate locally against your own corpora (see `scripts/calibration/PROVENANCE.md`).

## Reading guide: status labels and polarity

Each signal carries a status label saying what its shipped band rests on. The glossary defines five.

- **`calibrated`**: tested against a named labeled corpus with reported performance metrics. The glossary says the framework ships no signal as `calibrated`, because the policy above refuses to promote corpus-derived thresholds to load-bearing defaults.
- **`literature_anchored`**: based on published metric behavior in peer-reviewed or recognized open-access work. The provenance cites the publication. In Tier 1 these are MATTR and Shannon entropy.
- **`empirically_oriented`**: based on local experimentation against framework fixtures or corpus measurements. The provenance cites the local source. In Tier 1 these are burstiness B, sentence-length SD, FKGL SD and connective density, all measured on the EditLens v1 validation split (2026-05-10), recorded in `plugins/setec-voiceprint/references/calibration-findings-2026-05-10.md`.
- **`heuristic`**: a plausible working value awaiting validation. The provenance is null. In Tier 1 these are MTLD and Yule's K. The calibration-corpus track in `ROADMAP.md` is the named promotion path.
- **`structural_only`**: feeds downstream signals and is not thresholded directly. In Tier 1 this is function-word ratio, which feeds Burrows Delta.

Polarity arrows in the metadata line record the direction the framework associates with smoothing.

- **↓**: lower values are in the smoothing direction.
- **↑**: higher values are in the smoothing direction.
- **↔**: both extremes can matter.
- **—**: no polarity is registered. The signal is read relative to a baseline instead of against a threshold.

An arrow is an orientation for reading the number. It is not a classification of the text.

Signal paths in `code formatting` match the JSON keys that `variance_audit.py` emits.

Counts of how many signals sit in each status are not repeated here. The glossary's own distribution table does not sum to its stated total of 105 signals, so this page does not quote it. Tier 1's nine signals do count cleanly from the glossary: four `empirically_oriented`, two `literature_anchored`, two `heuristic`, one `structural_only`.

---

## Tier 1: Variance signals

Tier 1 measurements work directly with what is on the page: how long sentences are, how many distinct words appear, how often the same construction returns. They are cheap to compute because no parsing or embedding is involved.

All Tier 1 signals look for one phenomenon: writing that has lost some of its natural variability. Most fluent prose mixes things up. Long sentences sit next to short ones. Vocabulary turns over instead of recycling. Transitions are sometimes explicit and sometimes implied. Reading difficulty shifts as the text moves between concrete description and abstract argument. The mix is not random. The writer chooses it sentence by sentence, and the mix is part of voice.

Smoothing tends to flatten that mix. Sentence lengths converge on an average. Vocabulary moves onto safer high-frequency words. Transitions become uniformly explicit. Reading difficulty narrows toward one grade level. None of these changes is wrong on its own, and each can occur in ordinary human prose: technical writing favors consistent sentence shape, instructional writing rewards limited vocabulary, and legal prose stacks connectives. When several compressions appear together, especially against the same writer's earlier work, the joint pattern is what the framework calls a smoothing pattern. It is a description of the text and says nothing about how the text was made.

The Tier 1 signals break that pattern into measurable parts. Each is interpretable alone, but the value comes from reading several together against the writer's own baseline. The framework reports each signal separately, and it also reports the provisional aggregate band described above. The band is a fraction of eligible evidence under the shipped heuristics. It is not a statement about how the text was made.

The nine Tier 1 signals are sentence-length burstiness, sentence-length standard deviation, moving-average type-token ratio (MATTR), measure of textual lexical diversity (MTLD), Yule's K, Shannon entropy, Flesch-Kincaid grade level standard deviation (FKGL SD), connective density and function-word ratio.

### Sentence-length burstiness (B)

**Signal path**: `tier1.sentence_length.burstiness_B` · **Family**: tier1-variance · **Polarity**: ↓ · **Status**: `empirically_oriented` · **Provenance**: `editlens_v1_findings_2026-05-10` (da_AUC 0.683, FPR 0.93%, TPR 7.0%; glossary)

Part of a writer's voice lives in how sentences sit next to one another. A paragraph by Hemingway is mostly short, sharp, declarative sentences. A paragraph by Henry James sprawls across many clauses with several levels of subordination. Within any one writer, though, sentences usually are not all the same length. A short observation lands after a long meditation. A question opens a paragraph. A fragment punctuates a longer argument. The mix is part of the music.

Burstiness measures whether that mix is present in a document or has been smoothed away.

**The math.** Take the standard deviation of the sentence lengths (in words) and the mean sentence length. Then compute `B = (SD − mean) / (SD + mean)`. The result lies in [−1, 1] (the glossary and `sentence_length_stats` in `variance_audit.py` agree on the formula). A value near −1 means sentences are nearly all the same length. A value near +1 means a few outlier sentences, very short or very long, dominate the distribution. Because mean sentence length is usually larger than the spread around it, most prose gives a negative value.

Dividing by a sum that includes the mean makes the number comparable across writers. A writer who averages short sentences and a writer who averages long ones can both mix their lengths well. Burstiness normalizes for the difference in average size, so the score reflects the mixing and not the scale.

**What drives the signal.** When prose is smoothed, sentences tend to converge on a target length. The short fragment after a long meditation disappears because it reads as inconsistent with a steady, professional register. Burstiness drops because the mix is gone, even if the average length has not changed.

**Shipped threshold.** `COMPRESSION_HEURISTICS["burstiness_B"]` in `compression_thresholds.py` flags values below −0.40 (direction `lt`, weight 2.0, length floor 200 words). The code comment explains the choice: essayistic prose with long sentences can reach about −0.40 on its own (the comment cites a pre-AI testimony text at −0.40), so the cutoff is set low enough to spare that register. The threshold is provisional. An EditLens-based calibration on 2026-05-10 (1,506 essays, per the findings file) derived a different cutoff of −0.6227 at FPR 0.93% and TPR 7.0%. That result is kept as an audit record under the policy and is not loaded as the shipped threshold.

**How to read it.** Burstiness works best as a within-author signal. One writer producing two documents on different topics will register similar burstiness if their sentence-mixing habits are stable. A sharp departure from that writer's usual range is the thing to look at. The document may be an experiment with a new register, or it may have been smoothed by aggressive editing. The number alone cannot say which. Literary fiction with deliberate pacing (rapid short sentences in action, long ones in reflection) can sit low on this scale for stylistic reasons. For a single-author audit, a personal-baseline z-score is sharper than the absolute threshold.

**Caveats.** Burstiness depends heavily on register. Technical documentation scores low because the genre rewards consistent sentence shape. Treat the absolute number as orientation. The within-author shift is the evidence. Documents under the 200-word floor are below the length at which the shipped heuristic applies.

---

### Sentence-length standard deviation

**Signal path**: `tier1.sentence_length.sd` · **Family**: tier1-variance · **Polarity**: ↓ · **Status**: `empirically_oriented` · **Provenance**: `editlens_v1_findings_2026-05-10` (da_AUC 0.695; glossary)

Burstiness divides by the mean to make scores comparable across writers. Sentence-length standard deviation skips that step and reports the raw spread in words. Both read the same phenomenon, the variety of sentence lengths, but they answer slightly different questions. Burstiness asks how lively the mix is, normalized for this writer's average sentence size. The standard deviation asks how far apart the long and short sentences are in absolute terms.

**The math.** Collect every sentence's word count and take the standard deviation of that series. The result is in words, over the range [0, ∞). A larger SD means a wider spread of sentence lengths around the mean, and a small SD means sentences cluster tightly. (The glossary describes this as a population SD. The code in `sentence_length_stats` uses Python's `statistics.stdev`, which is the sample SD. The two differ only slightly on long documents.)

**Pairing with burstiness.** Burstiness catches the case where the average length is preserved but the mix is gone. The raw SD catches the case where the mix survives but the overall scale has collapsed, so that every sentence now falls in a narrow band of lengths. The two often move together when text has been smoothed, but reading them as a pair shows which dimension of variation has narrowed.

**Shipped threshold.** `COMPRESSION_HEURISTICS["sentence_length_sd"]` flags values below 5.0 words (direction `lt`, weight 0.5, length floor 5000 words). The code comment says the threshold was raised so that it almost never fires, because mean sentence length varies so much by register. The framework leans on burstiness and personal-baseline z-scores instead. The glossary lists the length floor as 200 tokens, while the code uses 5000 words for this threshold. The page reports both and treats the code value as what the shipped heuristic uses.

**How to read it.** In the 2026-05-10 EditLens findings this was the strongest standalone variance signal (da_AUC 0.695). The glossary still advises using the personal-baseline z-score over the raw absolute threshold.

**Caveats.** The raw SD depends on register in the same way burstiness does. Conversational and fragmented styles widen the distribution, and uniform technical styles narrow it. Neither says anything about how the text was produced.

---

### Moving-average type-token ratio (MATTR)

**Signal path**: `tier1.mattr.value` · **Family**: tier1-variance · **Polarity**: ↓ · **Status**: `literature_anchored` · **Provenance**: `mattr_literary_fiction_baseline_window_50` (literary fluent fiction sits at 0.70 to 0.82 at window 50; glossary)

The simplest question to ask about vocabulary is whether the writer keeps reaching for new words or keeps returning to the same ones. Type-token ratio (TTR) is the direct measurement: count the unique words in a stretch of text and divide by the total number of words. A passage where every word differs gives TTR = 1.0. A passage where the same ten words cycle endlessly gives a TTR near zero.

Raw TTR has a flaw: it depends on document length. The longer the document, the lower the TTR, because every writer eventually reuses common words. A 500-word essay and an 80,000-word novel are not comparable on raw TTR, because document length alone pushes the longer text's TTR down.

**The math.** MATTR fixes this by reading the document through a small window. Slide a 50-token window across the text (the code default is `window=50` in `variance_audit.py`). In each window, compute the local TTR (unique words divided by 50). Average all the local scores. The result describes how much vocabulary turnover happens in a typical 50-word stretch, independent of how long the document is. It lies in [0, 1]. If the document has fewer words than the window, `mattr` falls back to the whole-input TTR (unique words divided by total words).

**What drives the signal.** Heavily edited or normalized prose tends to replace less common words with their nearest safe, high-frequency synonym. The effect is small per word and accumulates over thousands of words. The vocabulary collapses onto a smaller stable set, and the local TTR falls.

**Shipped threshold.** `COMPRESSION_HEURISTICS["mattr"]` flags values below 0.65 (direction `lt`, weight 1.0, length floor 300 words). The glossary notes that fluent literary fiction sits between 0.70 and 0.82 at window 50. That literary baseline is the literature anchor. The 0.65 cutoff is a provisional heuristic and sits below the anchor range.

**How to read it.** The anchor is for literary-fluent fiction. Other registers differ: instructional and technical prose uses a narrower working vocabulary and scores lower without anything having been smoothed. The within-author shift is the useful reading, and the absolute number is orientation.

**Caveats.** MATTR is window-sensitive. A larger window includes more repeated words and gives lower values, so comparisons across documents must use the same window size. The framework default is 50. MATTR also reflects vocabulary compression and says nothing directly about rhythm, which burstiness measures separately.

---

### Measure of textual lexical diversity (MTLD)

**Signal path**: `tier1.mtld` · **Family**: tier1-variance · **Polarity**: ↓ · **Status**: `heuristic` · **Provenance**: null (glossary: noisy below the length floor of 500 tokens)

MATTR's small window solves the document-length problem at the cost of averaging away long-range vocabulary patterns. A novelist might introduce a new vocabulary cluster in chapter four (a new setting, a new procedure) and MATTR will register a local boost and then return to the average. MTLD takes the complementary approach. It asks how long a writer can go before vocabulary starts to repeat heavily.

**The math.** Walk through the document token by token. At each new token, recompute the running type-token ratio (running unique count over running total). The TTR starts at 1.0, because the first token is unique, and it decays as common words recur. When the running TTR falls to 0.72 or below, count one "factor" and reset the counters. Keep walking and keep counting factors. At the end, any unfinished trailing stretch earns fractional credit, `(1 − last TTR) / (1 − 0.72)`, capped at one factor. Divide the total token count by the number of factors to get the average number of tokens per factor. If the factor total is still zero after that trailing credit, the code returns the whole token count. Then run the same procedure backward through the document and average the two passes. The default threshold is 0.72 (`threshold: float = 0.72` in `variance_audit.py`) and it is the standard value in the published MTLD literature. The range is [0, ∞) tokens.

A writer with broad, steadily refreshed vocabulary produces factors that take many tokens to fill. A writer with narrow or recycled vocabulary produces short factors because the running TTR drops quickly. Averaging the forward and backward passes reduces the noise from where the threshold happens to fall near the end of the document.

**What drives the signal.** As with MATTR, prose that has been normalized onto stable high-frequency vocabulary recycles words faster, so each factor fills in fewer tokens.

**Shipped threshold.** `COMPRESSION_HEURISTICS["mtld"]` flags values below 60.0 (direction `lt`, weight 1.0, length floor 500 words). It is a plain heuristic with no provenance. Vocabulary breadth varies a great deal between literary, essayistic and technical registers, so a personal baseline is more informative than the cutoff.

**How to read it.** MTLD is more robust than MATTR on long documents because the threshold-and-reset approach adapts to document length without needing a window choice. Read the shift against the writer's own earlier work.

**Caveats.** MTLD is noisy near and below its 500-word floor. The score then depends sensitively on where the 0.72 crossings happen to fall. For short manuscripts, use a personal baseline and treat the number as rough orientation.

---

### Yule's K

**Signal path**: `tier1.yules_k` · **Family**: tier1-variance · **Polarity**: ↑ · **Status**: `heuristic` · **Provenance**: null (glossary: sensitive to high-frequency-word outliers; length floor 500 tokens)

MATTR and MTLD describe how many words are distinct. Yule's K asks a related question: of the words this writer uses, how concentrated is the usage on a small set of very frequent words? Two writers can have similar MATTR if both produce similar fractions of distinct words. One may get there by using a few words very often and the rest once or twice. The other may spread usage more evenly. Yule's K separates those cases.

**The math.** The formula is G. Udny Yule's. For each unique word, count how often it appears. Square each count (a word seen 10 times contributes 100, a word seen twice contributes 4) and sum the squares, giving M₂. Then `K = 10⁴ × (M₂ − N) / N²`, where N is the total number of tokens. The 10⁴ factor only keeps the result from being inconveniently small. For nonempty input the value is bounded above by `10,000 × (1 − 1/N)`, reached when one word makes up the whole text. The range is therefore [0, 10,000).

K reads the second moment of the word-frequency distribution. Squaring punishes concentration. A single word that appears 100 times adds 10,000 to M₂, while one hundred different words that each appear once add only 100 in total. A writer who recycles a small set of words gets a high K, and a writer who spreads usage more evenly gets a low K. That is why the polarity arrow is ↑, the opposite of MTLD: K rises as lexical diversity falls.

**What drives the signal.** Prose that has been normalized onto stable, register-appropriate vocabulary can keep most of its distinct words while shifting usage toward safer high-frequency choices. K responds to that flattening of the usage distribution even when the raw vocabulary size barely changes.

**Shipped threshold.** `COMPRESSION_HEURISTICS["yules_k"]` flags values above 200.0 (direction `gt`, weight 1.0, length floor 500 words). It is provisional and has no provenance.

**How to read it.** K varies widely across registers. Literary prose, news writing and technical manuals have very different natural vocabulary concentration, so a high K on a technical manual says only that it looks like a technical manual. The within-author reading is the useful one: score K as a personal-baseline z-score on long documents, comparing a text with the same writer's other texts in a comparable register. Cross-register comparisons are close to meaningless for K.

**Caveats.** K is sensitive to the few highest-count function words (the, of, and, to, a), whose counts dominate M₂ in any register. Some implementations strip function words first so the signal reflects content words. The framework keeps function words, following the original Yule formulation, and stripping them changes K substantially. Do not compare K values computed with different conventions.

---

### Shannon entropy (vocabulary entropy)

**Signal path**: `tier1.shannon_entropy_bits` · **Family**: tier1-variance · **Polarity**: ↓ · **Status**: `literature_anchored` · **Provenance**: `shannon_entropy_native_fiction_literature` (native English fiction sits at 9.5 to 10.5 bits per token in the literature; glossary)

Information theory gives a third way to measure lexical diversity. MATTR asks how many distinct words appear in a typical window. MTLD asks how long a text can sustain vocabulary turnover. Shannon entropy asks how predictable the next word is, given the document's word-frequency distribution.

**The math.** For each unique word i, compute its frequency p_i (its count divided by the total token count). Then `H = −Σ p_i log₂(p_i)`, summed over all unique words. The result is in bits per token, and its range is [0, log₂(vocab_size)]. If every word were equally likely, entropy would be at its maximum. If one word appeared constantly and the others rarely, entropy would be low, because the constant word is highly predictable.

Entropy reads the shape of the frequency distribution more than its raw size. A document with a large vocabulary in which one word accounts for a large share of all tokens will score lower than a document with the same vocabulary spread more evenly. In that sense entropy measures concentration, like Yule's K, but in information units (bits, the number of binary choices needed on average to specify the next token) and not in statistical-moment units.

**What drives the signal.** Prose normalized onto safer high-frequency words concentrates usage on a smaller central set. Entropy falls even if the number of distinct words stays the same.

**Shipped threshold.** `COMPRESSION_HEURISTICS["shannon_entropy"]` flags values below 7.0 bits per token (direction `lt`, weight 1.0, length floor 2000 words). This is deliberately low. The code comment says the literature reports 9.5 to 10.5 bits per token for native fiction, but that empirical testing on pre-AI human prose across registers found values from 8.0 to 9.6. The threshold was therefore set very low so that it does not fire on writers whose vocabulary is naturally focused, and the comment advises using a personal baseline instead.

**How to read it.** The 9.5 to 10.5 literature value is for native English fiction. Other registers differ, especially focused-vocabulary writing such as manuals. The within-author shift is the load-bearing reading, and the cross-register variation is too large for an absolute cutoff.

**Caveats.** Entropy depends on vocabulary scope as well as on distribution shape. A technical manual that uses a narrow but evenly spread vocabulary scores low from the narrowness alone. Short texts give unstable estimates, which is why the length floor is 2000 words.

---

### Flesch-Kincaid grade level standard deviation (FKGL SD)

**Signal path**: `tier1.fkgl.sd` · **Family**: tier1-variance · **Polarity**: ↓ · **Status**: `empirically_oriented` · **Provenance**: `editlens_v1_findings_2026-05-10` (da_AUC 0.635 on the EditLens v1 corpus; see `references/calibration-findings-2026-05-10.md`)

The Flesch-Kincaid grade level formula gives one number for the reading difficulty of a piece of writing, scaled to U.S. school grades. It combines sentence length (longer is harder) with syllables per word (more syllables is harder): `FKGL = 0.39 × W + 11.8 × (Sy / W) − 15.59`, where W is words per sentence and Sy is syllables per sentence (the formula as printed in the glossary).

For a whole document you can average FKGL, which is what most reading-level tools report. A more interesting question hides in the per-sentence data: how much does difficulty vary from sentence to sentence? A document where every sentence sits near one grade level reads very differently from one that ranges widely, even if both average the same. The first reads as homogeneous and pulled toward a target. The second shows the writer choosing simpler sentences when the rhythm calls for it and harder ones when the argument requires.

**The math.** Compute FKGL for each sentence, then take the standard deviation across sentences. The range is [0, ∞) grade levels. A small value means sentences cluster tightly around the average difficulty.

**What drives the signal.** A low FKGL SD means narrower readability variation from sentence to sentence. Text that has been rewritten for uniform readability tends to pull complex sentences toward a moderate level and lift under-developed ones toward the same level.

**Shipped threshold.** `COMPRESSION_HEURISTICS["fkgl_sd"]` flags values below 1.5 (direction `lt`, weight 1.5, length floor 200 words). The AUC of 0.635 is a result on the EditLens v1 corpus. It is not a universal cutoff, and the registry value is a provisional orientation value.

**How to read it.** The personal-baseline reading is the sharper one, as for the other Tier 1 signals. A value far below the same writer's usual range means the sentence-to-sentence difficulty has narrowed. Whether the cause is a deliberate readability pass, a copyedit or a style choice is a separate question the number does not answer.

**Caveats.** FKGL on very short fragments is noisy and can even be undefined or negative, because syllables per word becomes erratic. The document-level standard deviation is less affected because the noisy values average out. Fiction with short-sentence pacing, such as action sequences and dialogue exchanges, can raise FKGL SD for reasons unrelated to editing. Treat that as register variation.

---

### Connective density

**Signal path**: `tier1.connective_density.per_1000_tokens` · **Family**: tier1-variance · **Polarity**: ↑ · **Status**: `empirically_oriented` · **Provenance**: `editlens_v1_findings_2026-05-10` (da_AUC 0.529); see `references/calibration-findings-2026-05-10.md`

In much expository writing, only some transitions get a marker word such as "furthermore," "however" or "moreover." Others are left implicit, and the reader is trusted to follow the logic from one sentence to the next. In a hypothetical five-sentence paragraph, one explicit connective, or none, would be unremarkable.

A heavily signposted text marks almost every step. In a hypothetical example, "Furthermore" opens the second sentence, "Moreover" the third, "Therefore" the fourth. The logic is spelled out at every step, and read aloud the text can sound like an outline that was kept after it became a draft.

**The math.** The shipped `CONNECTIVES` set in `variance_audit.py` holds 39 words and phrases (furthermore, moreover, however, therefore, additionally, consequently, in addition, in conclusion, in particular, for example, in other words, as a result, and so on). The signal counts word-boundary matches in the lowercased text and divides by the audit's word-token count to give a rate per 1,000 tokens, so documents of different lengths can be compared. The range is [0, ∞).

**What drives the signal.** Many genres use explicit structure markers heavily. Essayistic and literary registers tend to leave transitions implicit. Academic, technical, legal and policy writing tend to signpost explicitly. A raised rate therefore describes how much of the argument's structure has been made explicit. It does not identify an author.

**Shipped threshold.** `COMPRESSION_HEURISTICS["connective_density"]` flags values above 20.0 per 1,000 tokens (direction `gt`, weight 2.0, length floor 200 words). It is a single register-free cutoff taken from the EditLens measurements and is provisional. In those measurements this was the weakest of the six measured variance signals (da_AUC 0.529), so the cutoff separates the two sets of texts only slightly.

**How to read it.** Compare against the same writer's own register. If a writer's archived essays show a low rate and a new piece shows a much higher one, the new piece is doing something different, for example adding signposting. The reason still needs another source of evidence. Academic prose naturally runs higher because the genre rewards explicit signposting, so read it differently for this signal.

**Caveats.** The connective list is hand-curated. A writer with a strongly personal set of transitional moves (a habitual "and so" or "in other words") may fall outside it. Technical writing, legal prose and policy memos use heavy connectives for genre reasons. Personal-baseline z-scores are more robust than the shipped cutoff.

---

### Function-word ratio

**Signal path**: `tier1.function_words.function_word_ratio` · **Family**: tier1-variance · **Polarity**: — (not thresholded; feeds Burrows Delta) · **Status**: `structural_only` · **Provenance**: none; used downstream by the Burrows Delta voice-distance signal

Function words are the small machinery of English grammar: pronouns, articles, prepositions, auxiliaries, conjunctions and modal verbs. They carry little content by themselves. A writer does not choose "the" or "of" the way they choose "burnished" or "luminous." They appear constantly, and they make up about half of the words in a typical English text. Strip them out and what remains looks like a topical word cloud, not prose.

**The math.** The function-word ratio is the count of word tokens that belong to the curated `FUNCTION_WORDS` set, divided by the total word-token count. The range is [0, 1]. The glossary notes that it is stable across registers within an author, typically 0.45 to 0.55.

That steadiness is why the ratio is uninteresting on its own. A hypothetical ratio of 0.51 looks like nothing in particular. The ratio is scaffolding for one of the oldest and strongest voice signals in stylometry: the distribution inside it. Two authors writing on the same topic will have about the same overall ratio but different relative frequencies for individual function words. Each author tends to favor certain words ("the," "of," "and") at their own stable rates. The differences are tiny in any single sentence and stabilize across thousands of words. Those per-word proportions feed the Burrows Delta voice-distance signal described later in this handbook.

**How to read it.** The aggregate ratio is orientation, not evidence. Values outside the glossary's 0.45 to 0.55 range are unusual and worth noting. A document with heavy code-switching or substantial non-English content can fall outside it. The ratio does not separate any pair of authors, or any pair of production methods, on its own. The analytical work happens downstream, when the per-word distribution is compared against an author baseline.

**Caveats.** The `FUNCTION_WORDS` set is curated for English. Multilingual documents distort the ratio because non-English tokens fall outside the set and count as content words. The signal is not registered in `COMPRESSION_HEURISTICS` and should not be thresholded directly.
