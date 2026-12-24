### Fixed

- Eight acquirers labeled every item `era: pre_chatgpt` and `ai_status:
  pre_ai_human` unless told otherwise, so a 2025 post entered the reference pool
  as pre-ChatGPT human prose. `acquire_blog`, `acquire_blogger_takeout`,
  `acquire_corpus_template`, `acquire_courtlistener`, `acquire_govinfo_chrg`,
  `acquire_magazine`, `acquire_openalex_core` and `acquire_pdf_urls` now derive
  the era from each item's date. `ai_status` is `pre_ai_human` only for the
  `pre_chatgpt` era and `unknown` otherwise. An item dated only to 2022 or 2024
  is `undated`, because each of those years spans two eras. `--era`, and
  `--ai-status` where it exists, still win. **Manifests written earlier keep their old labels**: look
  for rows with a `date_written` of 2022-11-01 or later, or none, and an `era`
  of `pre_chatgpt`.
- `acquire_blog` applied `--since`/`--until` to the entries of a Substack
  sitemap index, whose dates say when each child sitemap changed. A window that
  ended in the past could drop the whole archive without a message.
- `mimicry_cosplay_audit` and `surface_disagreement_resolver` now read audit
  `--json` files. They looked for keys at the top level, found none under
  `results`, and reported unknown readings with exit code 0. An input marked
  `available: false` is not read, even if it holds partial results; the report
  carries a warning instead.
- `rewriting_invariance_audit` measures edit distance with difflib's `autojunk`
  off. On texts of 200 or more characters the old setting could score a light
  edit as a heavy one. **Distances from earlier versions are not comparable
  with new ones**. The tool version is now 1.1, and the provenance string names
  the setting. The tool ships no threshold, so no cutoff moves, but one you set
  yourself on version 1.0 scores needs setting again. A rewrite cut off at the
  output cap is now an error. Long passages take longer to compare: about 1
  second at 9,000 characters and 5 at 18,000.
- `calibration_drift_monitor` compares Tier 2 values as well as Tier 1, so a
  spaCy or model change that moves only those is reported. Tier 3 (sentence
  cohesion) is compared when both `snapshot` and `check` get the new `--tier3`.
  **Retake saved snapshots**: checked against an older one, the new values show as added
  signals, which counts as drift.
