### Fixed

**Hermetic mode now covers every model and provider construction site (CB-13).** Under `setec_hermetic_backend=stub`, a launcher refuses, or behaves as if the dependency were absent, before it imports a model library, reuses a cached model or builds a client. Nothing is substituted. One stdlib-only module, `setec.core.hermetic`, now defines the mode; the dispatcher, the judge factory, the embedding and surprisal backends, `lapd_audit`, `period_lm_contrast`, `meaning_preservation` and the Colab tool read it there. Spec: `specs/svp-hermetic-construction-sites.md`.

Refuse, through each tool's existing error path:

- `voice_fingerprint` (exit 3) and the surfaces that use its encoders: `cosine_explanation` and `embedding_attribution` (`missing_dependency`, with the mode named and no install advice) and the crosslingual `--encoder` block (`available: false`; the parser-free distance is unchanged).
- `book_scale_semantic_lens`: `missing_dependency`. It used to import torch and then report `internal_error` on a machine with the embedding packages.
- `fast_detect_curvature`, `specdetect_audit` and `structural_shuffle_audit`: exit 3, before their `import torch` probe.
- `edit_magnitude_audit --model` (exit 3), `rewriting_invariance_audit` with a live judge (exit 1), the `a1_prompt_extraction` provider judges (exit 2, before any story is read), and `storyscope_atlas` `submit`, `collect` and `headless` (`refused:`, exit 2). The model-free paths and the mock judge still run.
- `lapd_audit` still refuses, now with the same message as every other surprisal surface.

Behave as if the dependency were absent:

- `variance_audit`'s legacy MiniLM Tier 3, and so `manuscript_audit`: every `tier3` field equals a run on a machine without `sentence-transformers`. `manuscript_audit --chapter-audit-cache` no longer reuses Tier 3 results across a change of mode.
- `biber_features`, `period_ruler`, `period_lm_contrast` and `meaning_preservation`: their existing `missing_dependency` reason, plus ` (setec_hermetic_backend=stub)`.
- `dependency_check`: `torch`, `transformers` and `sentence_transformers` are reported missing, and neither the terminal survey nor `--suggest` gives install advice for them.

One exception: spaCy imports torch itself when it loads and torch is installed. That still happens under the mode in every tool that loads spaCy, for example `variance_audit` and `manuscript_audit`. It loads no model.

With the mode off, three things change. A `manuscript_audit` chapter cache now records whether the mode was on. Importing `variance_audit` or running `manuscript_audit` no longer imports `sentence-transformers` up front; Tier 3 checks for it when it runs, with the same result. And `dependency_check` writes UTF-8, so its terminal survey no longer crashes when output is piped on Windows and a dependency is missing.
