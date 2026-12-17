### Changed

`acquire_openalex_core` now selects argument-shaped scholarship by default.
The default `--openalex-filter` keeps English CC-licensed journal articles
whose primary OpenAlex subfield is philosophy, law, political science,
public administration, history, history and philosophy of science,
literature, classics, religious studies or cultural studies, and that have
an open-access repository copy. `--until` now defaults to 2022-10-31 (it
was 2021-12-31), the end of the manifest's `pre_chatgpt` era, including
when `--openalex-filter` is given. After the full text is fetched, a paper
shaped like an empirical report is skipped as `empirical-shape` with its
counts: two or more Methods/Results-type headings, or a dense run of
p-values and confidence intervals backed by three test statistics or by
both kinds. Regression reporting (coefficients, standard errors and
significance-star legends) counts as test statistics; a z or r counts only
when a p-value follows it in the same clause, and a bare "CI", "p = .5" or
"r = .2" does not count. `--empirical-shape keep` turns the screen off,
whichever filter is used. The `--openalex-filter` help gives the earlier
whole-Social-Sciences filter; with `--until 2021-12-31 --empirical-shape
keep` it reproduces the earlier pool. The sidecar's `openalex_selection`
records the exact filter sent and the screen mode (scraper version 1.1; the
text is unchanged).
