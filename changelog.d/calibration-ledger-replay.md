### Changed

- Single-signal calibration requires a fresh explicit `--out`. Use
  `--update-ledger` for deliberate private updates. New audit records
  identify required local inputs and preserve scoring and bootstrap
  settings in a versioned argument list. Check private slots against a
  local JSON record of the original inputs before scoring. Cached replays require the
  original compatible cache, including the seeded sample. Missing active
  model settings on legacy partial caches require a fresh run. Source and
  license stay unknown without a matching declaration. See the
  calibration provenance guide for legacy entries and privacy details.
