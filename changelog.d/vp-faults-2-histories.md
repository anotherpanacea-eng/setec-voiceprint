### Fixed

- `draft_history_analysis` could not report `sudden_shift` for three versions
  unless one step was exactly zero, because it compared the largest change with
  an average that included it. When two changes can be measured it now
  compares them with each other. Changes that point both ways are reported as a new shape,
  `mixed_direction`; they used to be called `gradual_drift`. **Some signals get
  a different shape label than before; the deltas are unchanged.**
- `dialogue_voice_audit` no longer treats "She", "He" or "Then" as part of a
  speaker's name. Lines tagged only with a pronoun go to the unattributed group.
- `within_doc_segmentation` refuses a window or stride of 0 (a stride of 0 never
  finished) and warns when a boundary touches one of the short windows at the end
  of the text. The distances are unchanged.
- `voice_drift_tracker` no longer reuses cached features across a change in
  whether spaCy is available, and reports granularity as `explicit` when periods
  come from `--periods-json`.
- `setec_run_set --resume` refuses a folder whose stored results are for another
  target, or for the same file before it was edited. It used to report them as
  readings of the new text. It also refuses when the folder's record of its
  target cannot be read. A folder from before that record existed is measured
  again, and the old results are kept beside the new ones as `.unverified`.
- `setec_run_set --resume` measures again when `--baseline-dir` names another
  folder or its files have changed, and keeps the old results as
  `.other-baseline`. It used to report them under the new baseline. A resume that
  leaves out the baseline the folder was measured against is refused. **Adding a
  baseline on a resume now measures every member again.**
- `setec_run_set` stops with `bad_input` when the `--baseline-dir` folder is missing
  or cannot be read, on a first run too.
- `known_editor_profile` states the `--z-threshold` that was used in its license,
  which always said 2.0, and describes when it reports `matches_profile`.
