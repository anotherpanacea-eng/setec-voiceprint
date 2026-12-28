### Fixed

- Compute average precision at distinct score thresholds in the standard-library fallback used by validation and calibration. Reordering tied scores can no longer change the point estimate.
- Recompute older fallback interval caches because bootstrap draws can create ties even from distinct scores. Existing scored records and scikit-learn checkpoints remain reusable. Regenerate historical fallback reports for corrected estimates and intervals. Thresholds and ROC AUC are unchanged.
