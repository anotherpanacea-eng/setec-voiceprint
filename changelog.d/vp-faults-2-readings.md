### Fixed

- `prestige_metaphor` records carry `domain_source` (operator, hardcoded or
  wordnet). The license said the records showed this, and they did not.
- `period_ruler` warns when a passage gave no full scene window and a shorter piece
  was scored, and returns an error result when a model cannot be loaded. It used to
  stop with a traceback. The license says that the architecture band compares
  with the whole reference pool, not the date window.
- `homogeneity_audit` explains that `effective_modes` counts the directions in
  which texts differ, not how far. Near-copies can give a high value.
- `compression_edit_distance_audit` explains that deletions barely register: a
  text cut in half scores as low as an unchanged copy. Sizes are in bytes, not
  bits.
- `semantic_preservation_check` now says that its name search without spaCy
  misses a name that appears only at the start of a sentence. It warned only of
  the opposite error.
