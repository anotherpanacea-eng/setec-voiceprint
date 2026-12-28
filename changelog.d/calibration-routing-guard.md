### Fixed

- Calibration now refuses a comparator or judge/generator slice that would
  reverse a selected signal's default direction. This blocks the entire
  survey before scoring, even with a polarity override. Use matching caches.
  Sharded calibration supports default routing only. A historical variance
  lookup alone does not establish a calibration direction. Existing signs,
  thresholds, labels and polarity checks are unchanged.
