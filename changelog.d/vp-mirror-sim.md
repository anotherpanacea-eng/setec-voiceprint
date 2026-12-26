### Fixed

- The internal mirror gate (`_mirror_gate.py`, Spec 68) passed near-copies of the
  source. It used difflib's default `autojunk`, which ignores common characters
  once the mirror reaches 200 characters, so a lightly edited copy could score
  well below the `0.75` limit. The setting is now off and the limit is unchanged.
  **Similarity scores from earlier versions are not comparable** for mirrors of
  200 or more characters, and mirrors accepted earlier may now fail. Long texts
  take longer: about 10 seconds at 3,000 words, a minute at 8,000 and 8 minutes at
  the 20,000-word ceiling.
