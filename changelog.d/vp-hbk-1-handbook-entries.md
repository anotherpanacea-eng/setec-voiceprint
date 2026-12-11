### Added

The first offline handbook entries (VP-HBK-1), as draft Markdown in `docs/handbook/`.

- **Entries:** surprisal (`surprisal_audit`) and LuAR style embeddings (`voice_fingerprint`), on the nine-section template from `specs/vp-offline-handbook.md`.
- **Worked examples** are real runs on public-domain text, and their envelopes are in `docs/handbook/examples/`:
  - surprisal: TinyLlama on the *Pride and Prejudice* opening and *Federalist* No. 10;
  - LuAR: *Federalist* papers, in all three modes, with the public-domain input files the runs used in `docs/handbook/examples/federalist_luar_inputs/` and the commands to rerun them.
- **The first draft's illustrative surprisal example** is kept, marked superseded.
- **Concepts pages** (`docs/handbook/concepts/`): five pages of signal-level teaching adapted from the maintainer's signals primer, with every number checked against the shipped code or glossary, and the glossary-versus-code disagreements stated.
- **`BUILD-PLAN.md`** lists the remaining gaps and the discrepancies found between the cards, glossary, scripts catalog and code.

No code, card or behavior changes.
