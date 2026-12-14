### Added

**`book_scale_coherence_audit` — semantic lens (Spec 84 M2, VP-BOOK-1).** A new module,
`book_scale_semantic_lens.py`, measures how far a long text's meaning keeps moving, after Nhek,
Biancolillo and Defenu (arXiv 2612.06971, S2.3). The text is cut into non-overlapping windows of
2,048, 8,000 and 40,000 characters (a trailing window under half the scale is dropped and counted in
`dropped_tail_chars`). Each window is embedded as equal sub-windows of at most 1,024 characters, and
the window vector is their L2-normalized mean. From the window cosine matrix, each scale reports
`global_similarity`, `novelty` (one minus a window's largest similarity to any earlier window:
series, mean, final, quartiles), `similarity_to_past` and `local_flow`. A scale with fewer than 8
windows reports `below_window_floor`. When no requested scale reaches 8 windows, or the text is
under 750 words, the run is refused (`text_too_short`). `--scale paragraph` adds an exploratory
paragraph lens: each row names the paragraph's most similar earlier paragraph, and the results list
the five paragraphs most similar to an earlier one, with no threshold and no restatement call.
`--reference-dir` truncates each reference to the target's character count. It gives the target's
position and percentile when there are at least 20 references, and it refuses a `reference.json`
that declares a different embedder. `--cache-dir` and `--resume` work unit by unit, as in the token
lens. The cache binding adds the embedder's model id, revision and resolved dtype. One progress line
per unit goes to stderr, and SIGINT or SIGTERM leaves no partial entry. The module has its own CLI
for now (`--scale`, `--model`, `--revision`, `--dtype`, `--device`, plus the reference and cache
flags). Wiring `--lens semantic` into `book_scale_coherence_audit.py` is a later step. Needs numpy
and sentence-transformers. Descriptive only: no authorship, AI/human or quality call.
