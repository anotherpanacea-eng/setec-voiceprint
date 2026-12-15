### Fixed

Fix the acquirer defects the VP-ARC2 pilot smoke test found, and the
defects a review of those fixes found.

`acquisition_core`: the hard-wrap reflow and its paragraph QC now live
here (`reflow_hard_wraps`, `paragraph_qc`) instead of in two copies. A blank
line stays a paragraph break unless the sentence plainly runs on across it,
so a paragraph ending in a footnote marker ("concedes.12"), a heading or an
unpunctuated list no longer swallows the next paragraph; "OR" and "A" are no
longer read as function words, and an inline "(ii)" no longer splits a
sentence. `paragraph_qc` counts headings and list items separately and
reports the longest paragraph. The production fetcher's network-error line
no longer prints a URL's query string and scrubs query strings from the
exception message, so a key sent as a query parameter cannot reach the
terminal. `source_url_already_present` lets an acquirer skip a document an
earlier scraper version already wrote.

`acquire_everycrsreport` (legacy route): In Focus, Insight and Legal Sidebar
products are skipped by report number (`report-type-excluded`) before their
HTML is fetched; `--include-report-type` admits them again. The
`--min-words` floor counts prose only: the body is cleaned again with its
data tables removed (layout tables stay), so table words are no longer
subtracted twice. Footnote-reference links are removed and inline elements
unwrapped before text extraction, so "CO<sub>2</sub>", bold numbers and
linked text are kept and footnoted paragraphs stay whole. PDF-derived page
furniture is dropped: "link to page N" runs, "Congressional Research
Service" footers and page numbers, the footnote block above each footer and
the running title below it. A footnote block is dropped only when the body
above it carries a glued reference marker (a letter or closing quote,
punctuation, then the number), so a decimal ("2.5"), a dollar amount or
"FY10" no longer takes a numbered body line and the rest of its page with
it. The text is then reflowed, and the sidecar records `paragraph_qc` and
`footnote_lines_dropped`. `--spread-years` spreads a capped run across
publication years instead of walking reports.csv newest-first. A report
whose URL is already in the output directory is skipped as
`duplicate-source`. Scraper version 1.2: reflowed text hashes differently
from 1.1 output.

`acquire_mirrulations`: in `--metadata-mode standard`, the manifest
`date_written` is now the agency received date. It falls back to the posted
date, and `--date-written-from posted|none` changes the choice. The sidecar's
`date_written_basis` names the field used. Forwarded web-form emails
(`email-wrapper`: an Outlook From/Sent header block, or From and To lines
that both carry an address) and attached prior publications
(`likely-prior-publication`, with headings matched in any case, "DOI 10."
accepted, and "To Whom It May Concern" read as a letter) are skipped and
counted under the filter skips. `--flagged-content keep` keeps them and
lists the flags in the sidecar. The pdfminer text is reflowed with the
shared helper; its blank-line paragraph breaks are kept. The sidecar records
`paragraph_qc`, and an S3 key already in the output directory is skipped as
`duplicate-source`. Scraper version 1.3.

`acquire_openalex_core`: a run with no CORE key stops before any request,
with exit 2, and so does CORE answering HTTP 401 or 403
(`core-auth-failed`). CORE HTTP 429 responses are retried for the same DOI
after an exponential backoff (`--core-backoff-seconds`); after
`--core-max-429` consecutive 429s the run stops with exit 1
(`core-rate-limited`). A CORE network error or HTTP 5xx is
`core-unavailable`, a network skip rather than `no-fulltext`, and five in a
row stop the run with exit 1. CORE's "Not available for public API users."
placeholder is its own skip reason (`core-public-placeholder`); only real
full text resets the placeholder stop. A failed OpenAlex page (for example
HTTP 429 on the keyless daily budget) now ends the run with exit 1 instead
of 0. An optional OpenAlex key is read from `$OPENALEX_API_KEY` and sent as
the `api_key` parameter. Both keys are redacted from stderr and from the run
summary.

**Changed (new default):** `acquire_openalex_core` now selects
argument-shaped scholarship by default. The new `--preset argumentative` is
the default. It keeps English CC-licensed journal articles whose primary
OpenAlex subfield is philosophy, law, political science, public
administration, history, history and philosophy of science, literature,
classics, religious studies or cultural studies, and that have an
open-access repository copy. `--until` defaults to 2022-10-31 under this
preset, the end of the manifest's `pre_chatgpt` era. `--openalex-filter`
now replaces the preset's filter. After the full text is fetched, a paper
shaped like an empirical report is skipped as `empirical-shape` with its
counts: two or more Methods/Results-type headings, or a dense run of
p-values and confidence intervals backed by three test statistics or by
both kinds. Regression reporting (coefficients, standard errors and
significance-star legends) counts as test statistics; a z or r counts only
when a p-value follows it in the same clause. A bare "CI", "p = .5" or
"r = .2" no longer counts. `--empirical-shape keep`
turns the screen off. The screen applies under either preset, so
`--preset social-sciences-domain --empirical-shape keep` reproduces the
earlier whole-Social-Sciences pool and its 2021-12-31 default. The sidecar's
`openalex_selection` records the preset, whether `--openalex-filter`
replaced it, the exact filter sent and the screen mode (scraper version
1.1; the text is unchanged).
