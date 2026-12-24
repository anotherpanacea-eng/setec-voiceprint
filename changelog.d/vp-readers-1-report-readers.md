### Fixed

- `confounder_audit` no longer ranks `ai_smoothing` for a text declared
  `--ai-status pre_ai_human`. The explanation moves to a new
  `ruled_out_explanations` list with the reason and the score it would have
  had. Before this, it ranked first for Federalist No. 70 (1788). Other
  authorship states keep the full ranking.
- `confounder_audit` no longer says a supplied report was not provided. A
  signal that was measured but falls between its cutoffs is listed under the
  new `neutral_readings`, and a supplied report with no usable reading is
  described that way in `missing_evidence`.
- `confounder_audit` reads the part-of-speech divergence that `variance_audit`
  writes, and follows that tool's 500-word floor. It looked for a field name
  the producer does not use, so the signal was never counted.
- `confounder_audit --aic-json` now has an effect: it reads the `patterns`
  block that `aic_pattern_audit` writes.
- `before_after_restoration` checks phrase survival against current
  `idiolect_detector` reports, which list phrases as objects. It matches whole
  phrases, so "men" does not survive inside "government", and it says why when
  a report it read could not be checked.
- `evidentiary_conditions_gate` counts distinct impostor writers from a
  `general_imposters` report. It compared the document count with its floor of
  five writers.
