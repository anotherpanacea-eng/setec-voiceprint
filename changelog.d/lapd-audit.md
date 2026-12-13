### Added

- `lapd_audit` measures raw alignment imprint and its information-weighted
  discrepancy under a matched base and aligned model pair. It reports
  uncalibrated measurements with optional per-position contributions.
  The stdout dispatcher now preserves valid exit-3 contract refusals.
- `lapd_audit` adds SmolLM2-360M and Qwen2.5-0.5B pairs and
  `--local-files-only`. The hardware harness can measure a cached pair
  separately with `--phase lapd`.
