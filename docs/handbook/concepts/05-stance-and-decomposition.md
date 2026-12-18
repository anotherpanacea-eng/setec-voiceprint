# Stance, bigram decomposition and repetition signals

> Adapted from the maintainer's signals primer, with every number checked against the shipped code or glossary at commit 029bc444. No value on this page is an AI or authorship verdict.

This page covers three groups of signals that all answer a "where, exactly?" question. The stance and modality signals (seven of them) describe how a writer relates to their own claims. The bigram-KL signal breaks one syntactic-divergence number into its parts. The two repetition signals show which words recur too often, globally and locally.

The metadata line under each signal follows `references/signals-glossary.md`. The glossary marks all ten signals `heuristic`. Under the glossary's own convention a `heuristic` signal carries no provenance, so none is listed. No stance, bigram or repetition value has a calibrated cutoff for any register. Where a number below comes from code, it is a shipped working default and is provisional.

All of these signals depend on register and on the writer. Legal briefs, scientific papers, op-eds and personal essays use these features at very different rates, and a value only means something against a comparison text of the same kind. Read each signal as a description of the text in front of you, and never as a statement about who or what produced it.

## Stance and modality signals

### The idea

Stance and modality markers show how a writer relates to their own claims. Some writers fill a paragraph with "must," "should" and "ought," which frames the claim as a requirement. Others use "may," "might" and "could," which frames it as a possibility. Some thread "I think" or "it seems to me" through an argument, which marks their own presence. Some reach for "clearly" and "obviously," which asserts confidence. Others write "this does not show" or "I am skeptical," which limits their own claims.

All of these stances are available to every writer at any moment. Writers choose among them at characteristic rates, and those rates are part of what we hear as voice.

### What the framework measures

The audit is `stance_modality_audit` (script `stance_modality_audit.py`, surface `voice_coherence`, stdlib only). It counts matches against seven hand-written lists of words and phrases, one per category, and reports each as a density: matches per 1,000 words. Overlapping matches inside one category are counted once, with the longest match winning (so "evidence shows" is one evidential, not two).

The seven categories are deontic modality, epistemic modality, hedges, boosters, evidentials, first-person stance, and refusal/negation. Each has its own entry below.

The glossary lists the density unit as "per 1000 tokens," while the code and the tool card count words (`count_words_unicode`). This page says "per 1,000 words" because that is what the code does.

The tool's JSON envelope emits densities under `results.category_densities_per_1k.<category>` and raw match counts under `results.category_counts.<category>`. The `markers.<category>.density_per_1k` strings in the glossary are glossary identifiers, not emitted paths.

None of the seven signals has a polarity in the glossary (the polarity field is empty). Higher is not better or worse. The signals are descriptive, and the useful comparison is against the same writer's baseline in the same register.

### The audit's own band

The script also reports a provisional "stance-shifted" band built from six checks. Each check is a hard-coded constant in `stance_modality_audit.py`. None is calibrated. The checks are:

| Flag | Condition in code |
|---|---|
| `hedge_booster_oscillation` | hedge density at least 3.0, booster density at least 3.0, and hedge share of (hedge + booster) between 0.3 and 0.7 |
| `booster_dominance` | booster density at least 5.0 and hedge density below 1.0 |
| `low_refusal_marker_density` | refusal density below 0.3, total marker density at least 12.0, and at least 500 words |
| `low_first_person_stance` | first-person density below 0.5 and at least 500 words |
| `high_deontic_modality` | deontic density at least 5.0 |
| `low_stance_entropy` | at least two categories above 0.5 per 1,000 and stance entropy below 1.0 bit |

The flagged fraction (flags divided by 6) maps to a band label: below 0.20 is "Lightly stance-shifted," below 0.50 is "Moderately stance-shifted," and 0.50 or more is "Heavily stance-shifted." Treat these labels as a convenient summary of how many of the six conditions held. They do not say who wrote the text or how it was edited. The tool card says explicitly that marker lists and bands are heuristic and that the tool gives no AI/human verdict.

### Reading the seven signals together

Single densities are hard to read. Joint patterns are easier to describe. These are descriptions of text, and each can arise from many causes (genre, editor, deadline, house style, translation):

- **Assertive profile.** High booster density, low epistemic density and low refusal density. Claims are stated without qualification.
- **Hedge-booster alternation.** High hedge density and high booster density in the same document. The code's `hedge_booster_oscillation` check looks for this co-elevation at document scale (both densities at least 3.0 per 1,000 words, hedge share of the two between 0.3 and 0.7). It does not look at where in the text the markers sit.
- **Prescriptive profile.** Deontic density well above what the genre would predict ("should," "must," "ought").
- **Depersonalized profile.** First-person stance density near zero, with evidential density high. "I think the policy has failed" and "research suggests the policy may have failed" are different stances on the same claim.

### Deontic modality density

**Signal path**: `results.category_densities_per_1k.deontic_modality` (count in `results.category_counts.deontic_modality`; glossary identifier `stance_modality_audit:markers.deontic_modality.density_per_1k`) · **Family**: stance-modality · **Polarity**: none · **Status**: `heuristic` · **Provenance**: none (heuristic)

Counts obligation language per 1,000 words: "must," "shall," "should," "ought to," "need to," "have to," "required to," plus a second list ("obliged," "obligated," "duty," "mandatory," "prohibited," "forbidden," "requisite"). The name comes from deontic logic, the branch of modal logic about obligation and permission.

The signal depends heavily on register. Legal briefs and policy memos rely on obligation language, because the genre argues what the law requires or what an agency must do. Personal essays and memoir are descriptive and use it far less. Fiction sits low unless a narrator is didactic.

**How to read it.** The within-genre, within-writer comparison is the useful one. A draft with much more deontic language than the same writer's earlier work in the same register has shifted toward a prescriptive voice. The code's `high_deontic_modality` flag fires at a density of 5.0 or more per 1,000 words, which is a provisional working cutoff.

**Caveats.** Register-dependent. The list covers common English markers. Specialized obligation vocabulary in legal or technical prose may fall outside it.

### Epistemic modality density

**Signal path**: `results.category_densities_per_1k.epistemic_modality` (count in `results.category_counts.epistemic_modality`; glossary identifier `stance_modality_audit:markers.epistemic_modality.density_per_1k`) · **Family**: stance-modality · **Polarity**: none · **Status**: `heuristic` · **Provenance**: none (heuristic)

Counts possibility and uncertainty language per 1,000 words: "may," "might," "could," "would," "probably," "likely," "presumably," "possibly," "conceivably," "plausibly." The name comes from epistemic logic, the branch of modal logic about knowledge and belief.

Epistemic markers do the opposite work from boosters. Where "clearly" asserts confidence, "may" and "might" qualify it. Academic and scientific writing leans heavily on this register, because scholarly convention rewards careful qualification. Journalism, blogs and op-eds use it less, and a lot of declarative fiction uses it rarely.

Note that the list includes "would," which is also common in narration and conditionals, so some of the count is not hedging at all.

**How to read it.** Low epistemic density is informative only against the writer's own baseline in the same register. It is most useful read together with booster and refusal density: low epistemic, high booster and low refusal together describe the assertive profile above.

**Caveats.** Register-dependent. The word list is short and will miss specialist hedging vocabulary.

### Hedge density

**Signal path**: `results.category_densities_per_1k.hedge` (count in `results.category_counts.hedge`; glossary identifier `stance_modality_audit:markers.hedge.density_per_1k`) · **Family**: stance-modality · **Polarity**: none · **Status**: `heuristic` · **Provenance**: none (heuristic)

Counts qualifying markers per 1,000 words: "somewhat," "sort of," "kind of," "more or less," "to some extent," "in some sense," "arguably," "in a sense," plus "roughly," "approximately," "broadly," "generally speaking," "on the whole." Hedges sit just below epistemic modality. Epistemic markers qualify whether a claim is true. Hedges qualify how precisely it is true.

Human writing tends to commit to one mode in a given passage. An assertive paragraph has boosters and few hedges. A cautious paragraph has hedges and few boosters. A writer who moves between modes usually signposts the shift. The `hedge_booster_oscillation` flag measures only document-wide co-elevation of the two densities; whether they actually alternate within sentences or paragraphs needs a reading of the text.

**How to read it.** A hedge density on its own says little. Read it with booster density. Both elevated across the document is what the flag reports. Both low is a plain, uncommitted style of a different kind.

**Caveats.** Hedge vocabulary varies strongly by register. Academic prose hedges naturally, and fiction and personal essay hedge less. The list covers common English markers only.

### Booster density

**Signal path**: `results.category_densities_per_1k.booster` (count in `results.category_counts.booster`; glossary identifier `stance_modality_audit:markers.booster.density_per_1k`) · **Family**: stance-modality · **Polarity**: none · **Status**: `heuristic` · **Provenance**: none (heuristic)

Counts assertive intensifiers per 1,000 words: "clearly," "obviously," "definitely," "certainly," "undeniably," "indeed," "of course," "without doubt," "without question," "as everyone knows," "crucially," "critically." Where hedges soften a claim, boosters amplify it.

Boosters are fine when earned. A writer who knows a claim is well supported can mark that confidence ("clearly, the data does not support the conclusion the agency drew"). The issue for a reader is a booster in front of a claim the text has not supported. That needs a human read of the passage, and the density alone cannot tell the two apart.

**How to read it.** The single-signal reading is informative only as a within-writer shift. The joint reading with hedge density is more informative: the code's `booster_dominance` flag fires when booster density is at least 5.0 and hedge density is below 1.0 (provisional, uncalibrated).

**Caveats.** Register-dependent. Op-ed, persuasive and advocacy writing legitimately run higher. The within-writer shift is more reliable than absolute density across registers.

### Evidential density

**Signal path**: `results.category_densities_per_1k.evidential` (count in `results.category_counts.evidential`; glossary identifier `stance_modality_audit:markers.evidential.density_per_1k`) · **Family**: stance-modality · **Polarity**: none · **Status**: `heuristic` · **Provenance**: none (heuristic)

Counts source-of-knowledge markers per 1,000 words: "seems," "suggests," "indicates," "reveals," "demonstrates," "shows," "implies," "points to," "appears to," plus phrases like "research shows" and "the data suggests." Evidentials say what kind of basis a claim rests on. "The data shows X" presents X as data-supported. "This indicates X" presents X as inferred.

Because the single-word list includes common verbs like "shows" and "appears," ordinary narration can score on this signal too.

**How to read it.** The signal records the framing of support, and it does not record whether support exists. A paragraph can contain several evidential markers without naming any study or source. Read it next to the citation-preservation signal if a baseline version exists: evidential framing with few attributions is a pattern worth a human look, and evidential framing with matching citations is what scholarly writing normally looks like. Neither is a verdict about authorship.

**Caveats.** Register-dependent. Specialized scientific evidentials may fall outside the list.

### First-person stance density

**Signal path**: `results.category_densities_per_1k.first_person_stance` (count in `results.category_counts.first_person_stance`; glossary identifier `stance_modality_audit:markers.first_person_stance.density_per_1k`) · **Family**: stance-modality · **Polarity**: none · **Status**: `heuristic` · **Provenance**: none (heuristic)

Counts explicit-ownership markers per 1,000 words: "I think," "I believe," "I suspect," "I argue," "we argue," "we suggest," "in my view," "in my opinion," "it seems to me," and similar phrases. They do two things at once. They mark the writer's perspective, and they soften the claim into a view rather than a declared fact.

Personal essay, memoir, opinion writing and philosophical argument depend on this layer. Other registers suppress it by convention: academic prose often prefers the passive, scientific prose confines "we" to methods sections, and journalism uses third-person observation.

**How to read it.** The signal is most informative for personal-voice writing where the writer's own baseline rate is high. A large fall from that baseline between two versions of a text means the writer's explicit presence has been reduced. That could be an editor's change, a house-style rule, a genre switch or a deliberate choice. The code's `low_first_person_stance` flag fires below 0.5 per 1,000 words in texts of at least 500 words. It is provisional, and it is meaningless for registers that avoid first-person stance by convention.

**Caveats.** Register-dependent. The list covers explicit phrases. Subtler perspective marking, through verb choice or modal constructions, is invisible to it.

### Refusal / negation density

**Signal path**: `results.category_densities_per_1k.refusal` (count in `results.category_counts.refusal`; glossary identifier `stance_modality_audit:markers.refusal.density_per_1k`) · **Family**: stance-modality · **Polarity**: none · **Status**: `heuristic` · **Provenance**: none (heuristic)

Counts self-limiting phrases per 1,000 words: "does not show," "cannot establish," "does not prove," "is not enough to," "premature to conclude," "too early to," and related frames by which a writer checks the limits of their own claims.

These markers are the writer's epistemic discipline made visible: this evidence supports X and does not support Y, this holds in the sample, and the sample may not generalize. A careful writer checks their own assertions routinely.

**How to read it.** A text that routinely checks its claims in the writer's earlier work, but shows almost none of that checking in a later version, has lost a visible feature of its argument style. The joint reading with booster and epistemic density is sharper than the single value. The code's `low_refusal_marker_density` flag fires when refusal density is below 0.3 per 1,000 words, total marker density is at least 12.0, and the text has at least 500 words. It is provisional.

**Caveats.** Strongly register-dependent. The phrase list captures common frames, and writers with idiosyncratic self-limiting vocabulary may score low even on scrupulous work.

## Bigram-KL signal

### The idea

The POS-bigram KL divergence signal (glossary id `baseline_divergences.pos_bigrams.kl`, emitted at `results.baseline_divergences.pos_bigrams.kl_to_baseline`, family tier2-syntax, in `variance_audit`) gives one number for how far a document's syntactic-template distribution sits from a baseline. The glossary gives it a length floor of 500 tokens and says it requires a baseline. That single number says a shift exists. It does not say which patterns shifted or in which direction.

The bigram-diff tool (`bigram_diff.py`, surface `smoothing_diagnosis`, requires spaCy and `en_core_web_sm`) breaks the total into per-bigram contributions. In pooled mode, with the same counts, default smoothing and no count filtering, its contributions sum to the rounded `variance_audit` total; mean mode gives a different number. The decomposition is the difference between knowing the distribution moved and knowing where it moved.

### Per-bigram KL contribution

**Signal path** (glossary identifier): `bigram_diff:top_contributors`; emitted at `results.diffs.mean.rows` and/or `results.diffs.pooled.rows` depending on mode · **Family**: bigram-kl · **Polarity**: ↑ (the glossary's direction: larger absolute contribution means more of the divergence is explained by that bigram) · **Status**: `heuristic` · **Provenance**: none (heuristic)

A POS bigram is a pair of adjacent part-of-speech tags, such as determiner followed by noun (DET-NOUN) or adposition followed by determiner (ADP-DET).

The math is the standard KL decomposition, explained in words. For each POS bigram b seen in either text, take p(b), the share of the target text's bigrams that are b, and q(b), the same share in the comparison set. The bigram's contribution is p(b) multiplied by log2(p(b) / q(b)). Adding up all contributions gives the total KL. The code (`pos_bigram_kl_contributions` in `setec/core/compression_thresholds.py`) sorts rows by absolute contribution, largest first, and also reports the probability difference, the log2 ratio, and up to three example token pairs per bigram.

The sign tells you the direction. A positive contribution means the target uses that template more than the comparison set does. A negative contribution means it uses it less. A template that fell away (large negative) next to one that rose (large positive) is a template substitution.

**How to read it.** Inspect the top contributors, and then read the passages where those bigrams cluster. The text display shows the top 20 (`--top`, default 20, configurable); the JSON keeps up to twice `--top` rows per mode. The tool compares one target against a set of comparator files (`--cluster-dir` or `--cluster-files`) in three modes: `mean` (average of per-file distributions), `pooled` (summed counts) and `both` (the default). This is measurement and inspection. A contribution says where two distributions differ. It does not say the difference is a problem, and syntactic divergence also reflects genre, topic, translation and deliberate craft choices. The tool's own license says it does not give an authorship verdict.

**Caveats.**

- Requires spaCy and a comparison set.
- Pooled mode applies Laplace add-alpha smoothing to the counts (`--smoothing-alpha`, default 1.0). Mean mode does not smooth counts and uses a tiny epsilon on probabilities instead. Without smoothing, low-count bigrams can produce large and unstable contributions, so compare both modes before reading the magnitude of the total.
- `--min-count` (default 1, no filter) can drop rare bigrams, but in mean mode it has no effect, as noted in the code's docstring.
- The decomposition is for POS bigrams. The framework has no word-bigram KL decomposition. For word-level inspection, the phraseology signals (lexical bundles and hapax phrases) are the nearest tools.

## Repetition signals

### The idea

Repetition is easy to hear aloud and easy to miss on a silent read, because the eye moves faster than the ear. The repetition signals (`repetition_audit.py`, surface `smoothing_diagnosis`) make recurrence visible by counting it, at two scales.

Vocabulary repetition ratio looks at the whole document: words used more than the writer's baseline uses them. Cluster maximum looks at a short stretch: words that recur many times inside one window, even when the whole-document rate looks normal.

The two signals expose different things. A high ratio means a word is used habitually across the document relative to the baseline. A high cluster maximum means the word is concentrated in one passage. Both are explanation tools. They show which words and which passages contribute to a lexical-compression reading (low type-token variety) so a reader can inspect them. The tool card says the audit is diagnostic only and that candidates are cues to read, not findings.

### Vocabulary repetition ratio

**Signal path**: `results.candidates[i].ratio` (glossary identifier `repetition_audit:candidates[i].ratio`) · **Family**: repetition · **Polarity**: ↑ (the glossary's direction: ratio above 1 means over-represented relative to the baseline) · **Status**: `heuristic` · **Provenance**: none (heuristic)

For each candidate word the tool computes its frequency per 1,000 tokens in the target and in the writer's baseline. The ratio is target frequency divided by baseline frequency. A ratio of 3.0 means the word appears in the target at three times its baseline rate.

Two details come from the code. The baseline frequency has a floor of 0.05 per 1,000 tokens (`smoothing=0.05`), so a word absent from the baseline gets a large but finite ratio. This is a floor and not Laplace smoothing. And words are reported only when ratio is at least `min_ratio`. The default is 1.0, so by default the output covers over-representation only (the API accepts `min_ratio=0.0`, which lifts that filter). Under-representation is not surfaced by default.

Candidates must also pass these default filters: at least 3 occurrences in the target (`--min-count`), at least 4 characters (`--min-word-len`; the tokenizer keeps letters and internal apostrophes, and apostrophes count toward length), and not in the built-in function-word list or a user-supplied anchors file (`--anchors`, for character names and other project-specific terms). Results are sorted by ratio, then by count.

The glossary states the range as `[0, ∞)` and the filter as `min_ratio ≥ 1.0`.

**How to read it.** Read the top of the list against the writer's baseline. A list dominated by topical nouns usually reflects subject matter, and subject-specific vocabulary is normal. A list dominated by transition words or generic connectives shows where the target's connective vocabulary differs from the baseline. That is a fact about the two texts and cannot say which tool, person or process produced the difference. Pair with cluster maximum for the full picture.

**Caveats.** The ratio is meaningless without a writer-specific baseline of comparable register. Intended motifs and domain terms will rank high. The signal does not report words the writer normally uses that are missing from the target.

### Cluster maximum

**Signal path**: `results.candidates[i].cluster_max` (glossary identifier `repetition_audit:candidates[i].cluster_max`) · **Family**: repetition · **Polarity**: ↑ (the glossary's direction: higher means more concentrated repetition) · **Status**: `heuristic` · **Provenance**: none (heuristic)

For each candidate word, the tool slides a window through the document (300 tokens by default, `--cluster-window`) and counts occurrences of the word in each window. The cluster maximum is the largest count found in any window. If the document is shorter than the window, it is the total count. The glossary describes it as "maximum occurrences of a word in any 300-token sliding window" and as a diagnostic for concentrated versus distributed repetition.

The signal complements the ratio. A topical word can have an unremarkable global rate and still sit many times in one passage. The cluster maximum identifies words worth searching for in the source text.

**How to read it.** Use it for inspection, not for thresholding. The candidate value itself has no cutoff, but the text renderer's separate clustered-words summary lists only words with `cluster_max` of at least 3. Look at the words with the highest values and read the passages where they cluster. The concentration is usually obvious on reading.

**Caveats.** The window is configurable and the 300-token default is a compromise. For the same text and word, a smaller window cannot yield a larger maximum count than a larger window, so the raw count rises with window size. A smaller window localizes a concentration more tightly, and a larger one counts a looser spread of occurrences. Compare counts only at the same window size. Prose with very short paragraphs, such as technical documentation, may suit a smaller window.

## Related references

- `plugins/setec-voiceprint/references/signals-glossary.md`: the full signal inventory with paths, polarity, status and provenance.
- `plugins/setec-voiceprint/references/aic-flags.md`: the flag taxonomy that consumes these signals.
- `plugins/setec-voiceprint/references/manifest-schema.md`: the baseline data format.
- `plugins/setec-voiceprint/references/distributional-diagnostics.md`: the POS-bigram KL signal that the bigram-diff tool decomposes.
- `plugins/setec-voiceprint/references/calibration-findings-2026-05-10.md` and `calibration-findings-2026-05-11-mage.md`: calibration evidence for the Tier 1 bands.
- `plugins/setec-voiceprint/scripts/calibration/PROVENANCE.md`: the provenance policy. Shipped bands are provisional whatever calibration anchor they cite.
- Tool cards: `capabilities.d/stance_modality_audit.yaml`, `bigram_diff.yaml`, `repetition_audit.yaml`.
