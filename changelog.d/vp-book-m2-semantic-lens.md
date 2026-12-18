### Added

**`book_scale_coherence_audit` — semantic lens (Spec 84 M2, VP-BOOK-1).** A new module,
`book_scale_semantic_lens.py`, measures how far a long text's meaning keeps moving, after Nhek,
Biancolillo and Defenu (arXiv 2612.06971, S2.3). The text is cut into non-overlapping windows of
2,048, 8,000 and 40,000 characters (a trailing window under half the scale is dropped and counted in
`dropped_tail_chars`). Each window is embedded as equal sub-windows of at most 1,024 characters, and
the window vector is the L2-normalized mean of the L2-normalized sub-window vectors, so every
sub-window weighs the same whatever the embedder. From the window cosine matrix, each scale reports
`global_similarity`, `novelty` (one minus a window's largest similarity to any earlier window:
series, mean, final, quartiles), `similarity_to_past` and `local_flow`. A scale with fewer than 8
windows reports `below_window_floor`. When no requested scale reaches 8 windows, or the text is
under 750 words, the run is refused (`text_too_short`); the word floor binds the paragraph lens too.
`--scale paragraph` adds an exploratory paragraph lens. Its windows come from the paragraph splitter
`semantic_trajectory_audit` uses, now registered as the text primitive `split_paragraphs_trajectory`,
applied to the raw text, then normalized. Each row
gives the window's character offsets in the normalized text and names its most similar earlier
window, the block counts the blank-line paragraphs, and the results list the five windows most
similar to an earlier one, with no threshold and no restatement call.
`--reference-dir` truncates each reference to the target's character count and, as the token lens does, leaves out copies of the target and duplicate references. It gives the target's
position and percentile when there are at least 20 references (with fewer, none is embedded), and it
refuses a `reference.json` whose `embedder` differs from the run's, lacks `model_id`, or carries
unknown keys. `--cache-dir` (which needs `--revision` pinned to a full commit SHA) and `--resume`
work unit by unit, as in the token lens. The cache binding adds the embedder's model id, revision
and resolved dtype, and a resumed entry must have every field a fresh block of its status and scale
has, with finite descriptors (or null below the window floor). A start line and one progress line per unit go to
stderr, and SIGINT or SIGTERM leaves no partial entry and exits 130. A failure inside the embedder
is an `internal_error` envelope, and a model that cannot be found is `bad_input`; error messages
name the failed step and exception type, never the text, a reference file name or a cache binding.
An error in the lens's own code keeps its traceback. A sub-window longer than the loaded model reads
is refused before encoding, since sentence-transformers would cut its tail silently (the `minilm`
alias, 256 tokens, is too short for 1,024-character sub-windows). Whether the backend
reproduces the paper embedder's last-token pooling (Spec 84 open question 2) is unverified. What
both lenses share (normalization, scale bands, reference positions, the unit cache, the errors) moves
from `book_scale_coherence_audit.py` into the library module `setec.core.book_scale_common`, so the
lens imports no other surface. The module has its own CLI for now (`--scale`,
`--model`, `--revision`, `--dtype`, `--device`, plus the reference and cache flags). Wiring
`--lens semantic` into `book_scale_coherence_audit.py` is a later step. Needs numpy and
sentence-transformers. Descriptive only: no authorship, AI/human or quality call.
