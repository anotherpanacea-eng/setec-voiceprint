### Fixed

**Offline comparisons and report metadata.** `voice_distance` includes measured
zeros in its weighted average and returns a null weighted Delta with an
unavailable band when no compared feature has estimable baseline variance.
`punctuation_cadence_audit` withholds comparisons of empty distributions,
reports zero observed sentence endings without inventing periods, and returns
null for `comma_period_share` when there are no eligible internal marks.

`surprisal_audit` and computed `cosine_explanation` runs now report input
words separately from model tokens. The existing surprisal counters are unchanged.
`explain` shows structured refusals. `vp_offline_prototype` checks claim limits,
nests explanations under successful comparisons and directs LuAR users on
Apple silicon to CPU when they request MPS. The `pov_voice_profile` card
now documents `--no-spacy`.
