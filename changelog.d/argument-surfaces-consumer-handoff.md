### Fixed

- `argument_certainty_calibration` and `cross_doc_argument_consistency` are
  declared `handoff: experimental`, so `capabilities.py list --consumer
  apodictic --handoff experimental` finds them. They shipped in 2.0.0 as
  `handoff: none` ("not a consumer surface") although apodictic consumes them.
- `argument_certainty_calibration`'s manifest entry no longer lists the
  positional target, and its examples pass `--target`, so the documented
  invocation satisfies its required `target` group. The script still accepts
  a positional path.
