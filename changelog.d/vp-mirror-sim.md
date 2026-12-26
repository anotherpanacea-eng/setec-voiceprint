### Fixed

- The internal mirror gate (`_mirror_gate.py`, Spec 68) passed near-copies of the
  source. Its character comparison ignores common letters once the mirror reaches
  200 characters, so a lightly edited copy could score well below the `0.75` limit.
  Similarity is now the larger of that score and the share of words the two texts
  have in common in the same order. The limit is unchanged, and no text that
  exceeded it before passes it now. **Similarity scores from earlier versions are
  not comparable**, and mirrors accepted earlier may now fail.
