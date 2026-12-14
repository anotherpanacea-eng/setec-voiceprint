### Fixed

Fix the acquirer defects the VP-ARC2 pilot smoke test found.

`acquire_everycrsreport` (legacy route): In Focus, Insight and Legal Sidebar
products are now skipped by report number (`report-type-excluded`) before
their HTML is fetched. `--include-report-type` admits them again. The
`--min-words` floor now counts prose only, so words inside `<table>` elements
no longer count toward it. The PDF-derived text is cleaned before
preprocessing: "link to page N" runs, "Congressional Research Service" page
footers and their page numbers are dropped, and hard-wrapped lines are joined
into blank-line paragraphs, including across blank lines that fall
mid-sentence. The sidecar records a `paragraph_qc` count. `--spread-years`
spreads a capped run evenly across publication years instead of walking
reports.csv newest-first. Scraper version 1.2: reflowed text hashes
differently from 1.1 output.

`acquire_mirrulations`: in `--metadata-mode standard`, the manifest
`date_written` is now the agency received date. It falls back to the posted
date, and `--date-written-from posted|none` changes the choice. The sidecar's
`date_written_basis` names the field used. Forwarded web-form emails
(`email-wrapper`) and attached prior publications
(`likely-prior-publication`) are skipped and counted under the filter skips.
`--flagged-content keep` keeps them and lists the flags in the sidecar. The
pdfminer text is reflowed the same way as CRS. Scraper version 1.3.

`acquire_openalex_core`: a run with no CORE key now stops before any request,
with exit 2. CORE HTTP 429 responses are retried for the same DOI after an
exponential backoff (`--core-backoff-seconds`). After `--core-max-429`
consecutive 429s the run stops with exit 1 (`core-rate-limited`). CORE's
"Not available for public API users." placeholder is now its own skip reason
(`core-public-placeholder`) rather than `no-fulltext`. An optional OpenAlex
key is read from `$OPENALEX_API_KEY` and sent as the `api_key` parameter.
Both keys are redacted from stderr and from the run summary.
