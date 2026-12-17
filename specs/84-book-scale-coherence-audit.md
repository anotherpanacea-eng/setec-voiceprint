# 84-book-scale-coherence-audit

> Describe how a long text grows its vocabulary, how regularly its tokens
> recur, and how far its meaning keeps moving into new territory or circles
> back, at stated length scales, against an operator-supplied matched-length
> reference. Voiceprint only measures and reports (no verdict, no combined
> score). The measures are descriptive; any downstream use is outside the
> claim license (owner ruling 2026-12-12; see § Downstream use).

- **Status:** Built, in review: M1 token lens (`book_scale_coherence_audit.py`,
  PR #886) and M2 semantic lens (`book_scale_semantic_lens.py`, PR #901, which
  keeps its own CLI until `--lens semantic` is wired into the M1 script); M3
  gated.
- **Tier:** near-term for M1 (stdlib token lens); research-grade for M2
  (embedding lens); M3 replication gated.
- **GPU required:** no for M1; inference-optional for M2 (CPU works; the
  paper's 7B embedder needs the local box).
- **Upstream / prior art:** Nhek, Biancolillo and Defenu, *Natural in form,
  artificial in meaning: AI writing at book scale*, arXiv 2612.06971
  (submitted 2026-12-04). Code is announced at
  github.com/sarin-the-clone/coherence (Zenodo DOI 10.5281/zenodo.23749960);
  neither resolved when this spec was written (2026-12-11), so everything
  below is built from the paper's supplementary definitions (S2.2.4, S2.3,
  tables S4, S6, S8). Related shipped work here: `semantic_trajectory_audit`
  (adjacent-window cosines on `voice_coherence`), `manuscript_audit` and
  `manuscript_repetition_audit` (manuscript-scale smoothing reads),
  `cross_doc_novelty_profile` (per-feature position against a pool).
- **License decision:** clean-room the method. The paper's definitions are
  plain formulas (Heaps and Zipf fits, repeat-gap statistics, plug-in
  conditional entropies, cosine-matrix summaries). No code, generated text or
  corpus manifest from the authors is vendored. If the repository appears
  later, its license is checked before anyone reads its code for parity, and
  parity is checked on outputs only.

## Motivation

**What the paper found.** The authors generated 49 analysed book-length texts
(about one million tokens each) with Mistral-7B-Instruct-v0.3 in an iterative
self-conditioning loop at sampling temperature 1.0 to 1.4, and compared them
with 10,068 Project Gutenberg books longer than 100,000 tokens (cl100k_base
tokens; about 75,000 words). Three findings matter here:

1. The long-range "statistical physics" signatures (autocorrelation decay,
   spectral exponent, Hurst exponents, entropy, perplexity, Lempel-Ziv
   complexity, mutual-information decay) stayed inside the natural range even
   for degenerate generators. Every one had variable importance below 1 in
   the discriminant. They do not separate the corpora, so this spec does not
   build them.
2. Token statistics did separate them. At matched length the generated books
   grew vocabulary more slowly (Heaps exponent offset -2.29 natural IQRs, the
   strongest discriminator), used a smaller inventory (vocabulary size -1.19,
   type-token ratio -0.93, hapax share -0.81), had a steeper rank-frequency
   curve (Zipf +1.29), and recurred more regularly: repeat gaps were longer at
   the median (+1.66) and less bursty.
3. Semantic coherence separated them too. With windows embedded by a separate
   model (gte-Qwen2-7B-instruct), generated books were more self-similar
   (global similarity +0.71 to +0.82 IQRs at all three window scales) and less
   novel. Novelty, defined as one minus a window's maximum similarity to any
   earlier window, separated only at the largest scale (40,000 characters,
   offset -0.65, VIP 1.13); at 8,000 characters the offset was -0.45 and at
   2,048 characters (about 400 words) it was -0.02, which is no separation.

A three-component PLS-DA over 44 descriptors reached a run-grouped
cross-validated AUC of 0.997 (26 of 1,047 natural books and 2 of 49 generated
runs misclassified). This spec does not build that classifier.

**Why voiceprint wants the descriptors.** SETEC already reads smoothing at
sentence and paragraph scale (`variance_audit` tier 3, `paragraph_audit`) and
reads repetition against a writer's baseline (`repetition_audit`,
`manuscript_repetition_audit`). Nothing in the kit measures vocabulary growth
as a curve, token recurrence as a gap distribution, or whether a long text
keeps reaching new semantic territory. `semantic_trajectory_audit` measures
adjacent-window similarity (the paper's "local flow"), but has no
novelty-against-all-earlier-windows read and no global self-similarity. These
are orthogonal axes: a text can pass every sentence-scale smoothing read and
still circle the same few ideas across a manuscript.

**The paragraph question.** A use proposed for this project is checking
whether successive paragraphs of an essay advance the argument or restate it.
The paper does not validate that scale. Its smallest window (about 400 words)
showed no novelty difference. A paragraph-scale novelty read is therefore
specified below as an exploratory lens with no published support, useful for
pointing a reader at candidate restatements and nothing more.

## Scale: what each measure needs, and what degrades

All counts below use words as counted by the M1 default tokenizer, so they
hold for either tokenizer. The paper's floor (100,000 cl100k tokens) is about
75,000 words.

| Band (`scale_band`) | Words | Token lens | Semantic lens |
|---|---|---|---|
| `book` | 75,000 or more | Matches the paper's validated range. | All three window scales have at least 8 windows from about 53,000 words up. |
| `long_form` | 7,500 to 75,000 | Computable; outside the validated range. Length-dependent descriptors are only comparable against a reference truncated to the same length. | 2,048 and 8,000 character scales usually computable; the 40,000 scale needs about 53,000 words. |
| `short` | 750 to 7,500 | Heaps fit spans less than one decade; order 3 and 4 conditional entropies are undersampled; repeat gaps are right-censored by length. Reported with per-descriptor status. | Only the 2,048 character scale can reach 8 windows (from about 2,700 words), and the paper found no novelty separation there. Paragraph lens available. |
| refused | under 750 | `text_too_short` envelope. | `text_too_short` envelope, the paragraph lens included (it also needs 8 paragraph windows). |

**Passage-length texts (250 to 450 words).** The project's working unit sits
below every floor. One passage is about one 2,048-character window, so
semantic novelty is undefined; it holds about 500 tokens, under the 1,000-token
start of the paper's Heaps fit; order-4 contexts are almost all unique. Every
per-passage read is refused. Concatenating unrelated passages into a pseudo-book
is also refused by the claim license: each new passage would register as
novel by construction, and repeat gaps would measure topic switches. For sets
of passages, the existing `set_level_diversity` tools
(`homogeneity_audit`, `corpus_novelty_audit`, `distinct_diversity_audit`)
remain the right instruments. Full essays (1,500 words and up) can use the
paragraph lens; chapters, manuscripts and corpora of books can use the rest.

## Method

Both lenses apply the paper's normalization (S2.1): Unicode NFKC, collapse
runs of whitespace to one space; case and digits are kept. The token lens and
the character-window scales normalize the whole text first. The paragraph lens
is the exception: it splits paragraphs on the raw text (the splitter needs the
blank lines that whitespace collapse would remove), then normalizes inside
each paragraph window.

### M1: token lens (stdlib, model-free)

**Tokenizer.** Default `wordpunct-v1`: maximal runs of Unicode letters and
digits (word characters other than `_`, allowing one internal apostrophe or
hyphen between them) and every other non-space character, `_` included, as
its own token; case kept.
This is a documented deviation from the paper's subword tokens. Optional
`--tokenizer cl100k` lazily imports `tiktoken` and reproduces the paper's
setup (marks in `[.,!?;:]` space-separated before encoding, then
`cl100k_base`; the first use downloads the BPE file unless
`TIKTOKEN_CACHE_DIR` already holds it). Values from the two tokenizers are not comparable; the
tokenizer id and the token count are in every envelope, and a reference
comparison refuses a tokenizer mismatch.

**Descriptors** (paper table S6; the order-0 entropy is added for context):

- *Distribution:* vocabulary size V; type-token ratio V/n; hapax share of
  types V1/V and of tokens V1/n; top-1 and top-10 token shares; Zipf
  exponent (OLS of log10 frequency on log10 rank over types with frequency
  at least 2, which needs at least 3 such types; report the negated slope); Heaps exponent (OLS of log10 V(m) on
  log10 m over up to 32 rounded, deduplicated log-spaced prefix lengths from
  min(1,000, n) to n, n included; needs at least 3 points spanning at least
  a doubling, so n of at least 2,000). Fit R-squared
  values are reported as diagnostics beside each exponent.
- *Recurrence:* for every non-first occurrence of a token, the gap to its
  previous occurrence. Mean gap; mean and median log2 gap; coefficient of
  variation; burstiness B = (sd - mean) / (sd + mean) with population sd
  (B > 0 bursty, about 0 Poisson-like, < 0 regular); entropy of the dyadic
  log-bin distribution (bins floor(log2 g)).
- *Predictability:* plug-in entropies S0 (order 0) and conditional S1 to S4
  from overlapping (k+1)-token windows; redundancy 1 - Sk/S0; entropy gain
  S0 - Sk; OLS slope of Sk over k = 0..4. All base 2.

**Undersampling and censoring are reported, not hidden.** For each order k,
`occurrences_per_context` = (n - k) / distinct k-token contexts. When it is
below 2 the value is still reported (paper parity: the paper's order-4 values
are undersampled too) with `status: plug_in_undersampled`. Types that never
recur contribute no gap; their share is the hapax type share. Heaps carries `status: short_range` when its
prefixes span less than one decade (n under 10,000).

**Undefined values are null, never invented.** Any descriptor whose formula
is undefined on the input gets `value: null` and `status: undefined` with a
`reason`: redundancy when S0 is 0 (a text of one repeated token), a Zipf or
Heaps fit with fewer than its required points (Zipf needs at least 3 types
with frequency 2 or more, as in paper S2.2.4; Heaps needs 3 prefix points
spanning a doubling), and recurrence
statistics when no token recurs. No convention such as 0/0 = 0 is applied.

### M2: semantic lens (embedding tier)

**Windows.** Non-overlapping character windows at 2,048, 8,000 and 40,000
characters (paper table S8), cut at exact character offsets as in the paper.
A trailing window shorter than half the scale is dropped and counted in
`dropped_tail_chars`. Any window longer than 1,024 characters is split into
equal sub-windows of at most 1,024 characters; each is embedded and the window
vector is the L2-normalized mean of its sub-window vectors (paper S2.3.2).

**Embedder.** `EmbeddingBackend` from
`plugins/setec-voiceprint/scripts/setec/core/embedding_backend.py`, default
`DEFAULT_MODEL`, any `MODEL_ALIASES` key or full model id via `--model`. The
paper's embedder (`Alibaba-NLP/gte-Qwen2-7B-instruct`, last-token pooling)
can be named as a full id on the local box; whether the backend reproduces its
pooling is a build-time check (open question 2). Model id, revision and dtype
go in every envelope; values from different embedders are not comparable.
Before encoding, a sub-window whose token count exceeds the loaded model's
limit is refused (`bad_input`), since sentence-transformers would cut its
tail silently. `--cache-dir` needs `--revision` pinned to a full 40-character
commit SHA; a branch or tag such as `main` can move upstream.

**Descriptors per scale** (paper S2.3.3), from the cosine matrix Q of the n
window vectors in reading order:

- `global_similarity`: mean of Q over i != j.
- `novelty`: for each window i > 1, 1 - max over j < i of Q[i][j]. Reported
  as the full series, its mean, its final value, and its quartiles.
- `similarity_to_past`: for each window i > 1, the mean of Q[i][j] over
  j < i. Mean and final value.
- `local_flow`: mean of Q[i][i-1].

A scale with fewer than 8 windows reports `status: below_window_floor` and no
values. If no scale reaches the floor, the envelope is `text_too_short`.

**Exploratory paragraph lens** (`--scale paragraph`): windows are paragraphs
from the same splitter `semantic_trajectory_audit` uses (`split_windows`
with strategy `paragraph`, which joins very short paragraphs and splits very
long ones), applied to the raw text before any whitespace collapse. Needs at least 8 windows. Beyond the four descriptors above, each
paragraph row carries `most_similar_earlier_index` and that similarity, and
the results list the five paragraphs with the highest similarity to an
earlier one, in descending order. That ranking is a reading aid; it applies
no threshold and names no paragraph a restatement. The claim license states
that the paper found no novelty separation at this scale.

### Matched-length reference positions (both lenses)

`--reference-dir DIR` names a folder of operator-supplied `.txt` texts.
Each reference text at least as long as the target is truncated to the
target's length (token count for M1, character count for M2) and measured with
the same settings. This is the kit's own method, not the paper's: the paper
measured natural books whole and standardized them by the median and IQR of
their length bin, and truncated only the generated runs. Positions here
therefore compare a whole target with prefixes of longer texts, and are not
comparable with the paper's published offsets in IQR units; the claim license
says so. For each descriptor
the results give the reference median, IQR, the target's position
(x - median) / IQR, the target's mid-rank percentile among the references
(100 × (references below + half the references tied) / n),
and the number of references used. Fewer than 20 usable references gives
`status: reference_too_small` and no positions; a descriptor whose reference
IQR is 0 gets `status: zero_iqr` and no position. Reference texts shorter than
the target are skipped and counted. A reference whose normalized text equals
the target's, or an earlier reference's, is left out, counted and warned
about, so the floor of 20 counts distinct texts. References are read,
measured and released one file at a time, with a progress line per file, so
memory does not grow with the reference set; a file that cannot be read or
decoded is reported by name. An optional `reference.json` in the
folder declares the reference set's `tokenizer` (and, for M2, embedder) and
`provenance` (a string; any other value is `bad_input`); a declared tokenizer
that differs from the run's is refused with `bad_input`. The reference's
provenance is the operator's responsibility and is echoed with the count in
the claim license `comparison_set`. No reference distribution ships with the kit.

### Long-running work: recoverable, visible, continuable

A reference comparison means measuring the target plus at least 20 texts
that are each at least as long, and the semantic lens embeds each one at up
to three scales, so a run can take a long time on a CPU host. Following
`AGENTS.md` (long-running surfaces), the build holds to all three
requirements from its first PR, on the `--cache-dir` pattern of
`narrative_decision_long_form`:

- **Work unit.** One text (the target or one reference) measured by one lens
  at one scale and one truncation length. Units are independent, so a crash
  loses at most the unit in progress.
- **Cache.** With `--cache-dir DIR`, each finished unit is written
  atomically (temporary file, then rename) under a key that binds the text's
  SHA-256, the lens, the tokenizer id or the embedder's model id, revision and
  dtype, the scale, the truncation length, the normalization id and the
  script version. Content hash alone is never the key: each entry is named by
  the SHA-256 of its canonical binding JSON, so a run under another tokenizer
  or script version writes its own entries and never overwrites finished
  ones. A change to any computation bumps the script version, so stale
  entries are never reused.
- **Resume.** `--resume` (requires `--cache-dir`) reuses every unit whose
  stored binding equals the live binding; an entry whose binding differs, or
  that cannot be read, is refused with `bad_input`, never silently recomputed
  or trusted. The semantic lens also checks a reused block has every field
  its status and scale produce. The cache does not try to detect deliberate
  hand edits to an operator's own entries. Without
  `--resume`, existing entries for the same binding are ignored and
  overwritten. A reference run without `--cache-dir` warns on stderr that an
  interrupted run starts over.
- **Progress.** One line per text to stderr: text index, total texts
  (skipped files included), digest prefix, truncation, and whether the unit
  was computed, reused or skipped. The envelope reports `units_total`,
  `units_computed` and `units_reused` (measured units only).
- **Interruption.** An interrupt or error during a write removes the
  temporary file, so no partial entry is left; the default SIGINT and SIGTERM
  handling ends the run non-zero.

## Contract (the testable interface)

- **task_surface:** `smoothing_diagnosis` (existing). Rationale: the paper's
  separating descriptors read as narrowing and regularizing at manuscript
  scale, the same family as `manuscript_audit`. The semantic lens could
  instead sit on `voice_coherence` beside `semantic_trajectory_audit`; one id
  on one surface is the default (open question 1).
- **CLI:**
  `python3 plugins/setec-voiceprint/scripts/book_scale_coherence_audit.py TARGET.txt`
  with `--lens {tokens,semantic,both}` (default `tokens`),
  `--tokenizer {wordpunct-v1,cl100k}` (default `wordpunct-v1`),
  `--scale {2048,8000,40000,paragraph}` (repeatable; default the three
  character scales), `--model`, `--revision`, `--dtype`, `--device` (as in
  `semantic_trajectory_audit`), `--reference-dir DIR`, `--cache-dir DIR`,
  `--resume`, `--quiet` (no progress lines), `--json`, `--out`,
  `--markdown-out`. One stdlib script in `plugins/setec-voiceprint/scripts/`,
  as `text_distortion_distance` is; M1 accepts only `--lens tokens`.
- **JSON envelope:** built with `build_output()`; refusals use the existing
  error kinds `text_too_short`, `missing_dependency` and `bad_input`.
  `results` keys:
  - `scale_band`, `word_count`, `normalization` (`nfkc+ws-collapse`).
  - `tokens` (when the lens ran): `tokenizer`, `token_count`, and blocks
    `distribution`, `recurrence`, `predictability`, each descriptor an object
    `{value, status}` plus the diagnostics named above.
  - `semantic` (when the lens ran): `embedder` {model_id, revision, dtype},
    and per scale `{status, n_windows, dropped_tail_chars,
    global_similarity, novelty {series, mean, final, quartiles},
    similarity_to_past {mean, final}, local_flow}`; the paragraph scale adds
    `rows` and `most_similar_earlier_top5`.
  - `reference` (when given): `status`, `n_used`, `n_skipped_short`, and per
    descriptor `{median, iqr, position, percentile}`.
  No key named or shaped like a verdict, label, band of the inference target,
  selection or pass/fail. No combined score across descriptors.
- **Claim license:** *licenses* descriptive measurement of vocabulary growth,
  token inventory, token recurrence, local predictability, and semantic
  self-similarity and novelty at the stated scales, and a position against an
  operator-supplied reference truncated to the same length. *Refuses*: any
  claim that a text is machine-written or human-written; any per-passage read
  below the floors; pseudo-books concatenated from unrelated passages; quality,
  factual accuracy or comprehension (the paper's own caveat); comparison
  across tokenizers or embedders; reading any one descriptor as a quality
  verdict; positions are not comparable with the paper's IQR offsets (see
  § Matched-length reference positions). The measures are descriptive and any
  downstream use is outside the license (owner ruling 2026-12-12). Additional
  caveats carried
  verbatim in the block: one generator (a 7B instruct model from 2024), high
  sampling temperature, one self-conditioning framework, Project Gutenberg as
  the only natural reference (public-domain, one language, underrepresents
  contemporary prose), no frontier, human-edited or collaboratively written
  texts in the comparison; the separating descriptors and their size may move
  with generator, decoding and editing.
- **capabilities.d entry** (new fragment book_scale_coherence_audit.yaml,
  shaped like `plugins/setec-voiceprint/capabilities.d/semantic_trajectory_audit.yaml`):
  `id: book_scale_coherence_audit`, `surface: smoothing_diagnosis`,
  `status: heuristic`, `handoff: none`, `compute.tier: core` for M1 (the
  semantic lens's cost goes in `cost_note`), `length_floor_words: 750`,
  `dependencies.python: []`, `python_optional: [tiktoken,
  sentence_transformers, numpy]`, `use_when`: manuscript- or corpus-scale
  question about vocabulary growth, recurrence regularity, or whether meaning
  keeps moving; `do_not_use_when`: passage-length text, sets of short
  passages (use `set_level_diversity`), or an authorship or AI/human
  question. Plus the drop-in
  `plugins/setec-voiceprint/scripts/tests/_golden_capabilities/book_scale_coherence_audit.json`
  fragment; no count literals.
- **Docs:** a signals-glossary entry in
  `plugins/setec-voiceprint/references/signals-glossary.md` that carries the
  paper's direction-of-difference table (table S4) for orientation only; a
  routing line in the smoothing-diagnosis skill; a `changelog.d/` fragment
  naming the id verbatim.
- **Dependencies / footprint:** M1 stdlib (`unicodedata`, `re`, `math`,
  `collections`); numpy optional. M2 uses the existing sentence-transformers
  tier. Cost for M2 is about three embedding passes over
  `total_chars / 1,024` sub-windows: a 75,000-word book (about 450,000
  characters) is roughly 440 sub-windows per scale, about 1,300 in all,
  minutes on CPU with the default embedder.

## Test contract

File (new): test_book_scale_coherence_audit.py under
plugins/setec-voiceprint/scripts/tests/.

1. **Envelope and posture.** A public-domain text of at least 7,500 words
   builds a valid envelope on `smoothing_diagnosis` with a claim-license block;
   a recursive walk of `results` finds no verdict, label, selection or
   pass/fail key and no cross-descriptor score.
2. **Floors.** A 400-word passage returns a `text_too_short` envelope for
   both lenses; a 3,000-word text in `--lens semantic` reports the 8,000 and
   40,000 scales as `below_window_floor`.
3. **Determinism.** Two M1 runs on the same input produce identical
   `results`.
4. **Exponent pins.** A stream of 5,000 distinct tokens gives a Heaps
   exponent of 1.0 and recurrence statistics `undefined` (no token recurs);
   a stream of one token repeated 2,000 times gives a Heaps exponent of 0.0,
   a Zipf exponent `undefined`, S0 through S4 equal to 0 and every redundancy
   `undefined`, and the whole envelope still validates (no division error, no
   non-finite value); texts of 800, 1,005 and 1,999 tokens, whose prefixes
   from 1,000 tokens span less than a doubling, give a Heaps exponent
   `undefined`, and 2,000 tokens gives `short_range`; frequencies constructed as
   round(C / r) give a Zipf exponent within 0.05 of 1.0.
5. **Recurrence pins.** A strictly periodic sequence (period p) gives every
   gap equal to p, CV 0 and burstiness -1; a sequence whose gaps are 99 gaps
   of 1 and one gap of 10,000 (sd above mean) gives burstiness above 0.
6. **Predictability pins.** A deterministic cycle gives S1 = 0; an order-4
   computation on a short random stream reports `plug_in_undersampled`.
7. **Semantic math** (on the pure function that takes the window-vector
   matrix; no model needed): identical vectors give global similarity 1 and
   novelty 0 for every i > 1; mutually orthogonal vectors give novelty 1 and
   global similarity 0; permuting window order leaves `global_similarity`
   unchanged and changes the novelty series.
8. **Duplication fixture.** The 5,000-distinct-token stream from test 4,
   concatenated with itself, keeps V at 5,000 and lowers the Heaps exponent
   from 1.0 to about 0.77 (checked against the 32-point fit above). This is a
   pinned fixture, not a general metamorphic property: for other inputs,
   doubling n moves the sampled prefixes and the exponent can rise.
9. **Reference positions.** A reference folder of 20 distinct public-domain
   texts, each longer than the target, gives a finite position and a
   percentile in [0, 100] for every descriptor with nonzero IQR; 20
   references built as the target followed by distinct tails (so each
   truncates to the target) give `zero_iqr`; copies of the target and
   duplicate references are left out, warned and not counted toward the 20;
   19 usable references give `reference_too_small`; a reference built with a
   different tokenizer gives `bad_input`.
10. **Paragraph boundaries survive normalization.** A text of eight
    paragraphs of at least 100 words, separated by blank lines, gives eight
    paragraph windows (and so passes both the 750-word floor and the window
    floor), with whitespace collapsed inside each.
11. **Resume.** A reference run with `--cache-dir` (M1 lens, synthetic or
    public-domain texts) and a second run with `--resume` give identical
    `results`, the second reporting every unit reused; deleting some cache
    entries and resuming recomputes only those and still gives identical
    `results`; resuming against an entry whose stored binding was changed to
    another tokenizer or embedder, or whose descriptors were hand-edited,
    returns `bad_input`. A run under another tokenizer writes separate entries.
    The same contract applies to the M2 lens in its build PR.
12. **Missing dependency.** `--lens semantic` without sentence-transformers,
    and `--tokenizer cl100k` without tiktoken, each return a
    `missing_dependency` envelope; the default M1 run imports neither.

Fixtures are public-domain or synthetic only.

## Calibration posture

Ships `heuristic` and uncalibrated. Positions are relative to whatever
reference the operator supplies; the kit asserts no direction as evidence of
anything. **M3 replication (gated, local box):** build a matched-length
reference from public-domain Project Gutenberg books the fleet already holds,
measure long model-written texts on public-domain or model-written subjects,
and check whether the paper's directions (Heaps, vocabulary size, Zipf,
repeat-gap median, 40,000-character novelty) reproduce with a current
frontier model and with human-edited model text. Producing book-length model
text costs model calls, so M3 needs the operator's go with a call cap. Its
receipt goes in `plugins/setec-voiceprint/scripts/calibration/PROVENANCE.md`.
A null or reversed result is a finding to record, and it would narrow the
claim license.

## PR split

1. **M1 build:** token lens, launcher and module, capability fragment and
   golden, glossary entry, changelog fragment, the unit cache with
   `--resume` and progress, tests 1 to 6, 8, 9, 11, 12 (M1 parts).
2. **M2 build:** semantic lens with the three character scales and the
   paragraph lens, on the same unit cache, tests 2, 7, 9 to 12 (M2 parts).
3. **M3:** replication protocol and receipt, after the operator's go.

## Downstream use

**Owner ruling 2026-12-12:** the claim license says only that the measures
are descriptive and that any downstream use is outside the license, because
this is a detection and measurement surface (revision and optimization live in
setec-voicewright). One caution for a consumer, not license text: each
descriptor can be moved cheaply (rare-word stuffing raises vocabulary growth,
topic hopping raises novelty, and the paper's closest-to-natural generator was
the one that wandered), so judge any use on something it did not optimize.

## Out of scope / non-goals

- The scaling and informational family (autocorrelation, spectral and Hurst
  exponents, Lempel-Ziv, mutual-information decay): the paper shows they do
  not separate the corpora.
- The PLS-DA classifier or any trained discriminator, and any AUROC claim.
- A shipped natural reference distribution.
- Per-passage reads.
- Any optimization machinery inside voiceprint. Voiceprint measures; a
  consumer such as setec-voicewright decides whether and how to optimize
  (see § Downstream use).

## Open questions

1. **Surface.** `smoothing_diagnosis` for one id (default here), or split the
   semantic lens into a second id on `voice_coherence` beside
   `semantic_trajectory_audit`?
2. **Embedder parity.** Default to the kit's `DEFAULT_MODEL` (cheap, CPU) and
   treat the paper's 7B embedder as an optional full id, or require the 7B
   model for any reference comparison meant to mirror the paper? Whether
   `EmbeddingBackend` applies last-token pooling for that model is checked at
   build time. The M2 build loaded no model, so pooling parity is unverified.
3. **Paragraph lens.** Ship in M2 as specified, or hold it until a small
   check (for example, planted restatements in public-domain essays) shows it
   ranks them above ordinary paragraphs?
4. **Tail windows.** Drop a trailing window under half the scale (default
   here), or keep every partial window?
5. **Paragraph-lens floor.** The scale table exempts the paragraph lens from
   the 750-word refusal (it needs 8 paragraphs), and test 10 has eight
   40-word paragraphs pass the window floor. The M2 build refuses any text
   under 750 words, the paragraph lens included, as § Passage-length texts
   ("Every per-passage read is refused") and the claim license do. Amend the
   table row and test 10 to the build, or exempt the paragraph lens in the
   build? Owner's ruling. Pending it, the table row and test 10 follow the
   build (outside reviews of 12-16 and 12-17 recommended keeping the floor);
   exempting the paragraph lens later is a small, reversible change.
