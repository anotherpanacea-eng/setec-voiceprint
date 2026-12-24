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
  `idiolect_detector` reports, which list phrases as objects, and says why
  when a report it read could not be checked. It and `confounder_audit` now
  share one whole-phrase match that splits words as the detector does: "men"
  does not survive inside "government", nor "neil" inside "O'Neil", and
  "well worn" survives in "well-worn". Curly and straight apostrophes give
  the same answer.
- `evidentiary_conditions_gate` checks its floor of five impostor writers
  against writers. It compared the document count, and skipped the floor when
  `general_imposters` refused a pool for having too few writers. That refusal
  report now carries the number of writers as `n_impostor_personas`.
