### Fixed

- `chapter_distinctiveness_audit --json` applies `--top-per-chapter` when it is
  given, and says how many there were in `n_candidates`; without it, every
  candidate is still listed. A negative value is refused.
- `manuscript_repetition_audit` has a table for words flagged in a middle number of
  chapters. With 12 or more chapters they were in neither of its two tables. It also says how many words come before the first chapter heading and
  so are not scored.
- `fairness_dialect_guardrails` raises the posture cap shown beside a condition that
  the baseline covers. It always showed the uncovered cap.
- `model_family_attribution` treats the labels `human_authors`, `human_text`, `human_prose`,
  `real_people` and a few close variants as the human class, which may never be the
  reported top. A label with a version in it still does not match.
- The caveats of `fairness_dialect_guardrails`, `model_family_attribution` and
  `manuscript_repetition_audit` no longer describe an interaction matrix, a
  source test and a ranking formula that do not exist.
