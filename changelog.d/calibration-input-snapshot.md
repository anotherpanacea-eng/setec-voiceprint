### Fixed

- Calibration now binds complete and partial scores to the manifest and
  selected text bytes used for scoring. On input drift, restore the
  original files or choose a fresh cache. For historical inspection of a
  compatible pre-snapshot complete cache, use `--require-cache-hit`.
  Earlier partial caches cannot safely resume. A worker that refuses
  unsafe inputs now marks its shard failed and releases the claim (#963).
