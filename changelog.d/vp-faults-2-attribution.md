### Fixed

- `embedding_attribution` reported a fit that overshot the cosine as 100 percent
  explained and `well-named`. Coverage now falls as the fit moves away from the
  cosine on either side. Its license said a negative contribution means the pair
  diverges on that feature; the sign comes from the fitted weight, and
  `direction` is the field that says shared or divergent.
- `evidentiary_conditions_gate` set no limit when the register match was missing
  or unavailable, so it could return the highest posture. It now stops at
  `internal_triage`. **Runs with a baseline and no register match can report a
  lower posture than before.**
- `controls_audit` reports an exact tie as `equidistant_from_controls`. It used
  to say the text was closer to the known-smoothed control.
- `house_style_decomposition` refuses any level holding one document, including
  one listed twice: its distances all came out as 0.0 and read as a perfect match.
  It also refuses a document with no prose in it, which would hide that case. A feature family that does not vary at a level is left out of the
  contrast and gets no attribution, for the same reason. A copy of the target stored
  under another name or wrapped in markup is refused too, and a missing organization now names the
  `_org.txt` file to add.
- `crosslingual_voice_distance` says when `delta` is a cosine distance because
  the baseline has no spread: a new `delta_method` field, a warning and the
  Markdown label. When that cosine is needed and one side holds none of the selected
  n-grams, it now returns no distance; it used to return 1.0. Its license no longer
  says the punctuation, length and script profiles are part of the distance.
