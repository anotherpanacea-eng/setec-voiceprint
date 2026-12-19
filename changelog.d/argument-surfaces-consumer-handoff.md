### Fixed

- `argument_certainty_calibration` and `cross_doc_argument_consistency` are
  declared `handoff: experimental`, so `capabilities.py list --consumer
  apodictic --handoff experimental` finds them. 2.0.0 made them apodictic
  consumer surfaces but left them `handoff: none` ("not a consumer surface").
  The R1 bundle validator now rejects `none` or `internal` on any entry that
  carries `min_setec_version`.
- `argument_certainty_calibration` declares `--target` as a required input
  (no one-member group), and its examples and handbook run pass it. The script
  still accepts a positional path, but no longer both at once: passing a path
  and `--target` is now an argparse error instead of silently reading
  `--target`. Both argument surfaces now cite the signals glossary instead of
  specs that were never committed.
- `idiolect_detector`'s example now passes `--target-dir`, a member of its
  required `target` group.
