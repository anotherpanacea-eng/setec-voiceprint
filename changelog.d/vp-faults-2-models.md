### Fixed

- `binoculars_calibrate` reports the false-positive rate at the low threshold
  (`fpr_at_low`). The old `fpr_at_high` was the share of human texts read as
  `human_likely`; it stays under that name and as `negatives_above_high`. When
  some texts were scored with a different score version, the version is `mixed`,
  a caveat gives the counts, and the report offers no thresholds to copy.
  The version now comes only from scores that were kept; one failed first text
  used to set it.
- `conformal_gate --direction two_sided` measures distance from a center that
  includes the target's score. The p-value used to fall at or below alpha more
  often than alpha on small calibration sets. **Two-sided p-values change.**
- `edit_magnitude_audit` says when the model read only 512 tokens of a
  longer text, and which end it read. The
  missing-checkpoint message and `--model` help no longer say that
  `train_edit_magnitude.py` produces a checkpoint; its training step is not
  implemented.
- `biber_features` warns when chunks were longer than the model reads.
- `intrinsic_dimension_audit` flags a run-on text whose points are words instead
  of sentences, and for short texts names the dimension that the reported slope
  gives (`first_fit_phd`) beside the median.
