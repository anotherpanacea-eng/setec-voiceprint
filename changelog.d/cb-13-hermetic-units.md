### Fixed

**Hermetic mode: call-time re-checks, the legacy MiniLM Tier 3 and the surprisal launchers' torch probes (CB-13, review items A1-A3, sites S2, S6-S10).** Under `setec_hermetic_backend=stub`:

- The API judge returned by `make_api_judge`, the `rewriting_invariance_audit` rewrite function and the `a1_prompt_extraction` provider callables refuse at call time, so one built before the mode was set sends no request. The rewrite backend and the prompt-extraction judge also refuse at construction, before any SDK import. `rewriting_invariance_audit` reports that refusal as `Rewrite backend error: ...` with exit 1, and `a1_prompt_extraction` as one `error:` line with exit 2 before any story is read. Other construction failures propagate as before. The `mock` judge still runs.
- `variance_audit`'s legacy MiniLM Tier 3 does not import `sentence-transformers` when the mode is on at import (the probe is deferred to the first mode-off call, so clearing the mode restores today's behavior), and `_st_available()` re-reads the mode at call time before the cached model, so a MiniLM loaded earlier is not reused. Every `tier3` field then equals a run on a machine without `sentence-transformers` (the TF-IDF cosine when scikit-learn is present). With the mode off the import probe and availability are unchanged. This also covers `manuscript_audit`.
- `fast_detect_curvature`, `specdetect_audit` and `structural_shuffle_audit` refuse before their `import torch` probe through their existing `backend construction failed` line and exit 3, with the message `SurprisalBackend._load` raises (`surprisal_backend.HERMETIC_REFUSAL`). `structural_shuffle_audit`'s scorer validation still runs first.

- `storyscope_atlas` `submit`, `collect` and `headless` refuse before reading the run, importing the SDK or resolving the `claude` executable, reported as `refused: ...` with exit 2 (sites S7, S8). The other steps are unaffected.

Nothing is substituted. Tests intercept model and provider imports with a `sys.meta_path` hook (including `google.genai`), with positive controls and mode-off rows.
