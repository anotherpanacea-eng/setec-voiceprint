### Added

**`book_scale_coherence_audit` — token statistics at book scale (Spec 85 M1, VP-BOOK-1).** A new
stdlib `smoothing_diagnosis` tool after Nhek, Biancolillo and Defenu (arXiv 2612.06971), who found
that token statistics separate generated from human books (Heaps exponent most strongly, then
vocabulary size, Zipf exponent and the median repeat gap) while scaling and entropy-rate
descriptors do not. It reports the token inventory (vocabulary size, type-token ratio, hapax
shares, Zipf and Heaps exponents with fit R-squared), token recurrence (repeat gaps, burstiness,
gap-bin entropy) and plug-in conditional entropies of order 0 to 4, each as `{value, status}`, with
undefined values left null and undersampled orders marked. `--reference-dir` truncates each
reference to the target's token count and gives the target's position and percentile (20
distinct references at least; copies of the target and duplicate references are left out
with a warning; references stream one file at a time; a declared tokenizer mismatch is refused).
Positions compare the whole target with prefixes of longer references, the kit's own method, so
they are not comparable with the paper's IQR offsets. `--cache-dir` and `--resume` make
long reference runs recoverable unit by unit, with progress on stderr. Texts under 750 words are
refused (`text_too_short`); results carry a scale band (`short`, `long_form`, `book`). The default
`wordpunct-v1` tokenizer needs nothing; `--tokenizer cl100k` (the paper's) needs tiktoken.
Descriptive only: no authorship, AI/human or quality call. The semantic lens (Spec 85 M2) follows.
