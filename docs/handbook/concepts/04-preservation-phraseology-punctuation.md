# Preservation, phraseology and punctuation signals

> Adapted from the maintainer's signals primer, with every number checked against the shipped code or glossary at commit 029bc444. No value on this page is an AI or authorship verdict.

Three families of signals sit apart from the distance and smoothing measures. They share one trait: all of them carry no polarity. None has a direction the framework associates with smoothing. They report counts, rates and rank lists, and a reader compares them against a before text or a baseline.

- **Semantic preservation** compares a text before and after a revision and reports what content was kept.
- **Phraseology** compares a draft against a baseline of one writer's multi-word habits.
- **Punctuation cadence** reports how a text uses marks, and compares that profile to a baseline.

Every signal below is `heuristic` status with null provenance, per `references/signals-glossary.md`. That means the method is a working approximation and has no published calibration behind it. Treat each one as a description of the text, a checkpoint for human reading.

## Semantic preservation signals

The earlier signal families ask about voice: does this text still sound like its baseline? Semantic preservation asks a different question: does this text still say what the earlier version said?

The measurement needs two texts, a "before" and an "after". The tool is `semantic_preservation_check`, run with `--before` and `--after` files. It counts three substantive things in each version and reports the change: declarative sentences (a rough proxy for claims), named entities (people, places, organizations), and citation or attribution frames. It also tracks four lexical categories: stance markers, modal verbs, causal-claim markers and hedges. This page covers the three that the glossary documents. The other four work the same way, on short word lists.

A concrete picture of what the counts can show. Suppose a sentence reads "According to the Halvorsen ruling, the agency exceeded its statutory authority." A later version reads "The agency may have acted improperly." The sentence still has a subject and a verb. The named source is gone, and so is the specific finding. The three counts register the loss of a citation frame and a named entity even though the sentence count may not move. The page describes how that kind of change is measured. It does not say what caused it.

Some points apply to all three signals.

- The check is a before/after measurement. It reports what a revision kept and what it did not. It does not say whether a loss was a mistake. A consolidated duplicate and a stripped source look alike in a count.
- The same method runs on both versions, so counting errors largely cancel in the comparison. The delta is more reliable than either absolute count.
- The tool reads counts and lexical items. It cannot see that two differently worded phrases mean the same thing. The author's own review of what changed remains the load-bearing step.

**Verdict thresholds.** The tool turns counts into a label (`preserved`, `shifted_dropped`, `shifted_added`, `shifted_changed` or `unknown`). In `setec/surfaces/semantic_preservation_check.py` the defaults are `drift_threshold = 0.20` and `min_count_for_threshold = 5`. The comparisons are strict: a ratio of count change to the before count must exceed 0.20 in magnitude, so a drop of exactly 20 percent does not trigger the large-count branch. The small-count branch applies only when **both** counts are below five (`max(before, after) < 5`). It then uses absolute movement instead. The tool's own caveat calls these thresholds heuristic and calibration-pending.

The rule differs by category. Claim inventory reads count movement alone: below the floor, a change of 2 or more declares a shift; at or above it, a ratio beyond plus or minus 0.20 does. The other categories (entities, citations, and the four lexical ones) also read the added and dropped item lists. Below the floor, `shifted_added` needs 2 or more added items and at most 1 dropped, `shifted_dropped` is the mirror case, and 2 or more of each gives `shifted_changed`. At or above the floor, `shifted_added` needs the count ratio above 0.20 and more items added than dropped; `shifted_dropped` is the mirror; and `shifted_changed` fires when both the dropped count and the added count reach 20 percent of the respective totals.

### Claim inventory preservation

**Signal path**: `semantic_preservation_check:results.categories.claim_inventory.count_before` (plus `count_after` and `verdict`; glossary identifier: `preservation.claim_inventory.before_count`) · **Family**: semantic-preservation · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This signal counts declarative sentences in each version. The count is a proxy for how many propositions the text asserts. A lower count after revision means sentences were removed or merged. A higher count means sentences were added.

How it counts, from the code: the text is split into sentences. A sentence ending in a question mark is skipped. A sentence ending in an exclamation mark is skipped if it is under 80 characters. Everything else counts as one claim.

The method is crude on purpose. A sentence with three coordinated clauses counts once. A fragment counts once. A long sentence joined with semicolons counts once. None of that matters much for the comparison, because the same rule runs on both texts.

The verdict for this category reads counts only. The code does not diff individual sentences, because sentence identity is too brittle to match across a revision. It applies the count-only rule above to the two counts: a strict ratio beyond plus or minus 0.20, or a change of 2 or more when both counts are below five.

**How to read it.** Read the change, then read the text. A reduction can mean redundancy was cut or that distinctions were lost. The count tells you where to look. It does not tell you which happened.

**Caveats.** The sentence splitter miscounts abbreviations, run-ons and fragments. Absolute counts are noisy. Treat the result as a checkpoint.

---

### Named-entity preservation

**Signal path**: `semantic_preservation_check:results.categories.named_entities.*` (`count_before`, `count_after`, `items_dropped`, `items_added`, `items_shared`, `verdict`; glossary identifier: `preservation.named_entities.*`) · **Family**: semantic-preservation · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This signal counts proper-noun entities (the glossary lists persons, organizations and geopolitical entities) in each version. It reports which specific entities appear in one version and not the other, so a reader can check them.

Two methods, chosen by what is installed. When spaCy and its English model are available, its named-entity recognizer supplies the entities. When they are not, a regex fallback collects runs of capitalized words, skipping the first word of each sentence. The fallback is noisier and produces false positives on capitalized common nouns. The count is of distinct entity strings, since the code collects them into a set.

A loss of named entities means the text points at fewer particular things. Naming a specific court, report or person gives a reader something to look up. A generic replacement ("the agency", "a recent report") does not. The signal measures that difference in the count. It does not judge whether the generic wording is better or worse for the piece.

**How to read it.** When a text has few entities, read the list of dropped items rather than the percentage. Losing 4 of 8 is a different situation from losing 4 of 60. The small-count rule in the code (item-difference conditions when both counts are below five) exists for the same reason.

**Caveats.** Recognizer quality depends on the model. Compare two versions with the same pipeline, since counts change with model version and configuration. Persons, places and organizations are counted together.

---

### Citation / authority preservation

**Signal path**: `semantic_preservation_check:results.categories.citations_and_authorities.*` (`count_before`, `count_after`, `items_dropped`, `items_added`, `items_shared`, `verdict`; glossary identifier: `preservation.citations_and_authorities.*`) · **Family**: semantic-preservation · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This signal counts evidential frames: the wording a writer uses to attach a claim to a source. The code matches five templates:

1. "according to ..."
2. a name followed by a saying verb ("X said", "X wrote", "X notes")
3. a name followed by an arguing verb ("X argued", "X contends", "X maintains")
4. a generic source noun followed by a finding verb ("research shows", "studies found", "evidence suggests")
5. a parenthetical author-year citation, such as (Name, 2020)

Matching is by regex, so coverage is limited to these templates. Phrases outside them ("X has demonstrated") are not counted. Writers in legal or scientific citation styles may use frames the templates miss.

Notice that template 4 matches generic sources too. "Research shows" counts as a frame even though it names nobody. So the signal counts attribution-shaped wording, and it cannot tell whether a frame points at a real, checkable source. A text can swap named attributions for generic ones and keep the same citation count. Pair this signal with named-entity preservation: a drop in both says the text now names fewer sources and fewer particulars.

**How to read it.** Read the list of dropped and added frames, not the total alone. The lists hold template labels (such as `according to X`) and counts, so swapping one named source for another under the same template does not show up here. Where citations are part of the argument, any large drop deserves a look at the text. For counts of five or more, a `shifted_dropped` label needs a count ratio below minus 0.20 (a drop of exactly 20 percent does not qualify) and more dropped than added items.

**Caveats.** Pattern coverage is limited. The signal records that attribution wording changed. Whether the new wording is accurate is a question for the author.

---

## Phraseology signals

Voice lives partly in the multi-word constructions a writer reaches for without thinking: the recurring three-word bundle, the favored sentence template, the idiom, the stance gesture. Most writers do not know which phrases are theirs, but a large enough archive shows them.

Phraseology signals compare a target document against a baseline of one writer's prose. They answer: how much of the baseline's phrase inventory shows up in the target? The tool is `phraseological_signature_audit`. It reports five categories, each with its own counts. Categories run independently, and a `--category` option selects a subset.

- **Lexical bundles:** 3- and 4-grams that recur in the baseline.
- **Slot frames:** templates with variable slots ("not X but Y").
- **Idioms:** a curated list of conventional English set phrases.
- **Stance frames:** a small curated set of evaluative gestures.
- **Hapax phrases:** 3-grams that appear exactly once in the baseline.

These are measurements of overlap with a baseline. A low value means the target shares fewer phrases with that baseline. It does not say why. A different topic, register or author, or a revision, can each produce it. No value here is an authorship verdict.

### Lexical bundle survival

**Signal path**: `phraseological_signature_audit:categories.lexical_bundles` (glossary identifier); emitted path: `results.categories.lexical_bundles` · **Family**: phraseology · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

The baseline's bundles are every 3-gram and 4-gram that occurs at least twice in the baseline (`--bundle-min-count`, default 2). Survival rate is the fraction of those bundles that appear at least once in the target. The range is [0, 1]. The report also gives the number of baseline bundles, the number surviving, the target's bundle density per 1,000 words, and a sample of the most frequent baseline bundles.

The intuition: a writer's recurring constructions ("the question is whether", "in the same way that" are typical shapes) are part of how they frame moves, and a text by the same writer on a similar topic will reuse some of them. The survival rate describes how many.

**How to read it.** Compare against survival rates for other documents scored against the same baseline. The code ships no threshold. A rate depends on the baseline's size, the target's length and the topic. Read it together with a syntactic distance signal: shared phrases with a very different syntactic profile is a combination worth a closer read of the text itself, and the glossary describes high lexical survival with high syntactic Delta as the "cosplay" pattern.

**Caveats.** Lowering `min_count` admits chance bundles into the baseline and makes the signal noisier. Function-word and content-word bundles count equally.

---

### Slot-frame survival

**Signal path**: `phraseological_signature_audit:categories.slot_frames` (glossary identifier); emitted path: `results.categories.slot_frames` · **Family**: phraseology · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

A slot frame is a partial construction with variable positions: "not X but Y", "the X of the Y", "the more X, the more Y". The fixed words are the frame and the slots hold content. A writer can fill the same frame with different content for years, so the frame works as a structural habit, separate from vocabulary.

The code ships 12 frames (`_SLOT_FRAME_PATTERNS`): `not_X_but_Y`, `the_X_of_the_Y`, `as_X_as_Y`, `X_if_X_is_Y`, `what_X_is_Y`, `neither_X_nor_Y`, `either_X_or_Y`, `between_X_and_Y`, `from_X_to_Y`, `more_X_than_Y`, `less_X_than_Y` and `the_more_X_the_more_Y`. The glossary says "~20 curated frames". The code count is 12, and this page uses the code. For each frame the report gives hit counts in the target and in the baseline, plus examples, and an overall density per 1,000 words.

**How to read it.** Read per-frame counts for the target and baseline side by side. Because frames are common in ordinary English, some are frequent in every register. The value of the signal is the per-writer profile: which frames a writer favors and how often. Compare rates per 1,000 words rather than raw hits when lengths differ.

**Caveats.** A writer whose habitual frames are not in the curated 12 will show little in this signal. Register affects the rates strongly.

---

### Idiom survival

**Signal path**: `phraseological_signature_audit:categories.idioms` (glossary identifier); emitted path: `results.categories.idioms` · **Family**: phraseology · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This signal counts hits from a curated list of conventional English idioms such as "all things considered", "at the end of the day" and "be that as it may". The code's `_IDIOMS` list has 44 entries (the glossary says about 45), and the report states the dictionary size. For each side it gives the idioms found in the target, those found in the baseline, those shared, and those found only in the baseline.

Idioms are register markers. They tend to come from spoken English, and writers differ in how much they use them. A writer who uses a spoken idiom where another would use a formal connective is drawing on a different lexical pool.

**How to read it.** Read the "baseline only" and "shared" lists. They show which of the writer's idioms appear in the target. A target with a different topic or register will have different idiom rates. Compare rates, with similar lengths.

**Caveats.** The list is English-specific and hand-built. Regional, generational or professional idioms are not in it, so a writer who relies on those will show low counts regardless of the text.

---

### Stance-frame survival

**Signal path**: `phraseological_signature_audit:categories.stance_frames` (glossary identifier); emitted path: `results.categories.stance_intensifier_frames` · **Family**: phraseology · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This signal counts evaluative gestures that mark the writer's own position. Naming note: in the code the category key is `stance_intensifier_frames`, and the glossary uses `stance_frames`. The code has 7 patterns (`_STANCE_FRAME_PATTERNS`), not the glossary's "~8": `really_very`, `perhaps_it_is_that`, `I_can_only_X`, `the_question_is_whether`, `it_seems_to_me`, `what_is_X_is_Y` and `to_X_a_Y`.

Stance frames carry little content of their own. Their job is to show perspective. A text with many of them has an audible first-person presence. A text with few reads as impersonal. Both are legitimate registers.

**How to read it.** The signal is register-specific. It is informative for personal-voice and essayistic writing, where such gestures are part of the baseline. For technical, legal and scientific writing, baseline counts are low and the signal says little. Compare target and baseline rates per 1,000 words.

**Caveats.** Seven patterns cover a narrow slice of stance language. A writer whose gestures are other than these will register near zero on genuine work.

---

### Hapax-phrase survival

**Signal path**: `phraseological_signature_audit:categories.hapax_phrase_survival` (glossary identifier); emitted path: `results.categories.hapax_phrase_survival` · **Family**: phraseology · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

A hapax phrase is an n-gram that appears exactly once in the whole baseline. The default order is n = 3 (`--hapax-n`). Survival rate is the fraction of the baseline's hapax phrases that appear at least once in the target. The range is [0, 1]. The report gives the baseline hapax count, the survivor count, the rate and a sample of survivors.

Hapaxes sit at the opposite end of the frequency spectrum from bundles. Bundles are what a writer uses constantly. Hapaxes are one-off phrasings, often tied to a single topic or moment. Because they are one-offs, rates are low for almost any text. A single reading is hard to interpret.

The signal is most useful beside a syntactic distance signal. The glossary recommends pairing them for cosplay adjudication. A text that reuses an unusual share of a baseline's one-off phrasings while its syntax stays distant is a combination for a human to inspect, with the verbatim overlap visible in the survivor sample.

**How to read it.** Look at the survivor sample. If specific phrases were reused verbatim, the sample shows them. The code ships no threshold for this signal.

**Caveats.** Lower n produces more candidates and more noise. With a small baseline, the hapax set mostly contains phrases that are rare by chance. The code does not enforce a baseline size floor for this signal.

---

## Punctuation cadence signals

Punctuation is easy to overlook as part of voice, yet the mix of marks is a habit like any other: how often a writer ends a sentence with a question, how often a clause is interrupted by a parenthesis, how often a semicolon does a period's work.

The tool is `punctuation_cadence_audit`. It reads a target text, optionally against a baseline directory (`--baseline-dir`), and reports per-mark densities, the sentence-final distribution, interruption grammar, punctuation bigrams and a comma-period share. With a baseline it also gives per-signal z-scores and a Manhattan distance over normalized punctuation distributions.

Like the other families on this page, these signals report distributions. A shift from a baseline says the punctuation profile changed. It does not say why, and a changed profile is not evidence about who or what produced the text. Editors, house styles and tools such as typesetting software can all change punctuation. Text that has been normalized (for example, converting double hyphens to dashes) changes it too.

### Sentence-final punctuation distribution

**Signal path**: `punctuation_cadence_audit:results.sentence_final_distribution` (glossary identifier: `sentence_final_distribution`) · **Family**: punctuation · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This reports the share of sentence-final marks that are periods, question marks and exclamation points. Each share is in [0, 1] and the three shares sum to 1 over the marks counted. The code's regexes match a period, question mark or exclamation point only when whitespace or the end of the text comes immediately after the mark. A mark followed by a closing quotation mark or bracket (`...done."`) therefore does not match, and such sentence endings are not counted. The glossary lists em-dash, ellipsis and quote endings as well. The code does not count those, so the shipped distribution has three entries. If a text has no sentence-final marks at all, the code reports period 1.0.

Writers differ in how often they ask questions or exclaim, and the habit tends to be stable across a writer's work. The distribution is most meaningful against that writer's own baseline.

**How to read it.** Compare the question and exclamation shares to the baseline's. The compression band described below uses one shipped rule on this signal: it flags `uniform_sentence_finals` when periods are 98 percent or more of at least 10 sentence-final marks.

**Caveats.** Sentence-boundary detection is regex-based. Abbreviations, decimals and quoted speech can distort counts, and a mark inside a quotation counts for the text's own cadence.

---

### Punctuation bigrams

**Signal path**: `punctuation_cadence_audit:results.punctuation_bigrams` (glossary identifier: `punctuation_bigrams`) · **Family**: punctuation · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This signal records how marks combine. The code finds each run of two or more adjacent punctuation characters with nothing between them (a comma followed directly by a closing quote, a comma followed by an em-dash) and takes the leading pair of the run as one bigram: only the first two characters of each run count, so `?!?` adds `?!` once and its second pair, `!?`, is not counted. It reports the 20 most common (`most_common(20)`).

So the list is the top 20 **leading pairs of punctuation runs**, not of all touching pairs. For runs of two marks, the usual case, the two are the same; runs of three or more contribute only their first pair. The glossary describes the output as "top-20 most common adjacent punctuation pairs", which overstates it for longer runs.

The top-20 list is a fingerprint of local rhythm: the contact patterns between quotation marks, commas, dashes and brackets. Two writers with similar overall comma and period counts can still differ in which marks they put side by side.

**How to read it.** The signal is diagnostic and has no threshold. Compare two rank lists. Bigrams in the baseline's top ten that are missing from the target's top 20 are less frequent in the target than its twentieth-ranked pair. That does not show they are absent: only the 20 most common pairs are reported, so a pair outside the list may still occur.

**Caveats.** The result depends on text normalization. Tokenizers and cleaners treat em-dashes, en-dashes and ellipses differently. Use the same preprocessing on baseline and target.

---

### Interruption grammar (parentheticals, em-dashes, appositives)

**Signal path**: `punctuation_cadence_audit:results.interruption_grammar` (glossary identifier: `interruption_grammar`) · **Family**: punctuation · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This reports how often a clause is broken by an aside. It gives three densities, plus their total. The unit in the code is per 1,000 words (`parenthetical_per_1k`, `em_dash_aside_per_1k`, `comma_appositive_per_1k`, `total_interruption_per_1k`). The glossary says per 1,000 tokens. The code divides by a word count, so this page follows the code.

How each one is detected, from the regexes in the surface:

- **Parenthetical:** text inside paired parentheses, 3 to 200 characters, with no nested parentheses or line breaks.
- **Em-dash aside:** text between two dash marks, 3 to 150 characters, with no em dash or line break inside. A dash mark is an em dash or a run of two or more hyphens (`--`, `---`).
- **Comma appositive:** a short stretch of words between two commas. The code's own comment says this one is approximate.

Interruption density describes how a writer structures thought at the clause level. Some prose runs in plain main clauses. Other prose qualifies itself as it goes. The densities register that difference.

**How to read it.** Compare each density against a baseline for the same register. Read the three separately. A text can change in one pattern and not the others. The signal says less for registers that seldom use asides, such as technical prose.

**Compression band.** The surface also computes a band over six rhythm flags (`comma_period_dominance`, `low_semicolon_density`, `low_em_dash_density`, `low_interruption_grammar`, `uniform_sentence_finals`, `low_punctuation_bigram_diversity`). Shipped cutoffs include a semicolon density under 0.3 per 1,000 words, an em-dash density under 0.5 per 1,000 words, and a total interruption density under 3.0 per 1,000 words, each applied only at 500 words or more. The band is "Lightly regularized" below a flagged fraction of 0.20, "Moderately regularized" below 0.50, and "Heavily regularized" otherwise. The code comments mark all of these as calibration-pending heuristic thresholds. Treat the band as a rough summary of how many flags fired. It does not say how the text was produced.

**Caveats.** Em-dash detection depends on preprocessing. Hyphens, en-dashes and em-dashes can be collapsed by upstream tools. The comma-appositive pattern over-matches ordinary comma-separated lists.

---

### Comma-period share

**Signal path**: `punctuation_cadence_audit:results.comma_period_share` (glossary identifier: `comma_period_share`) · **Family**: punctuation · **Polarity**: none · **Status**: `heuristic` · **Provenance**: null

This is a single-number summary of the balance between commas and sentence-ending marks. Its range is [0, 1].

The glossary and the code define it differently, and both are stated here.

- **Glossary:** `(periods + semicolons) / (periods + semicolons + commas)`. High values mean sentence-ending marks dominate, which loosely goes with shorter sentences. Low values mean commas dominate, which loosely goes with longer, more subordinated sentences. The glossary adds "Hemingway near 1, James near 0" as endpoint illustrations.
- **Code** (`audit_punctuation_cadence` in `setec/surfaces/punctuation_cadence_audit.py`): `(commas + periods) / internal_marks`, where internal marks are commas, semicolons, colons, em-dashes, opening parentheses, ellipses and periods. The period count here is the **sentence-final** period count (a period followed by whitespace or end of text), so a period before a closing quote is not counted, while an abbreviation period followed by a space is counted. When the denominator is zero the share defaults to 1.0, which also fires the `comma_period_dominance` flag, so a text with no counted internal marks looks maximally dominated. In this form the share is high whenever commas and periods together make up most of the punctuation, and it does not say anything about sentence length. The shipped flag `comma_period_dominance` fires at 0.95 or above, meaning almost no other mark is in use.

Until the two are reconciled, read the shipped number as a measure of how narrow the punctuation range is, and apply the glossary's sentence-length reading only if you compute the glossary formula yourself: take comma and semicolon counts from `raw_counts`, and recover the period count as `results.sentence_final_distribution.period` multiplied by `results.n_sentence_final` (`raw_counts` has no period entry). The distribution value alone is a share, not a count: one period and one question mark give a `period` value of 0.5, so adding it to the comma and semicolon counts would mix units. The recovered count uses the audit's own sentence-final rule (a period followed by whitespace or the end of the text), so it is not the glossary's plain count of periods.

**How to read it.** Compare against the same writer's baseline, computed by the same version of the tool. The within-writer shift is informative. The absolute value is orientation only.

**Caveats.** The signal does not distinguish coordinating commas from subordinating ones. For a sharper view of subordination, pair it with the dependency-distance signals and with the punctuation bigrams above.
