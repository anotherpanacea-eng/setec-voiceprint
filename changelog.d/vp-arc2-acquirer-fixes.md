### Fixed

Fix the acquirer defects the VP-ARC2 pilot smoke test found, and the
defects a review of those fixes found.

`acquisition_core`: the hard-wrap reflow and its paragraph QC now live
here (`reflow_hard_wraps`, `paragraph_qc`) instead of in two copies. A blank
line stays a paragraph break unless the sentence plainly runs on across it,
so a paragraph ending in a footnote marker ("concedes.12"), a heading or an
unpunctuated list no longer swallows the next paragraph; "OR" and "A" are no
longer read as function words, and an inline "(ii)" no longer splits a
sentence. A line over 160 characters is read as a paragraph of its own, so
the paragraphs of an HTML report with a long table or list are not merged
when its short lines pull the wrap-width estimate down. `paragraph_qc`
counts headings and list items separately and reports the longest
paragraph. The production fetcher's network-error line no longer prints a
URL's query string and scrubs query strings from the exception message, so
a key sent as a query parameter cannot reach the terminal.
`source_url_already_present` lets an acquirer skip, before fetching it, a
document an earlier scraper version already wrote; the run summary's
"Skipped (duplicate)" line counts these with the duplicate-hash skips. It
counts a document only while its text still hashes to its sidecar's
`content_hash`, so an emptied or edited text is fetched again, and
`restore_manifest_entry` writes back a manifest entry lost to a kill before
the append, a torn final line or a deleted manifest before the document is
skipped, so a rerun no longer reports such output as complete. A restored
entry pairs stored facts with the new run's options, so the acquirer's own
admission checks run first, and a document they refuse is skipped as
`restore-refused` with no entry written. A document fetched again replaces
its manifest row (`replace_manifest_entry`), so recovery leaves one entry
per source. The over-cleaning guard (`over_cleaning`) refuses a document
whose source cleaner removed more than 40% (`MAX_CLEANING_LOSS`) of its
extracted words, or all of them: it is skipped as `over-cleaned` and the run
exits 1.

`acquire_everycrsreport` (legacy route): In Focus, Insight and Legal Sidebar
products are skipped by report number (`report-type-excluded`) before their
HTML is fetched; `--include-report-type` admits them again. A reports.csv
without a report-number column turns this filter off with a warning. Data
tables are removed before text extraction (layout tables stay), so the text
and its `--min-words` floor hold prose only. Footnote-reference links
(numbered superscript links to a fragment of the same page) are removed and
inline elements unwrapped before text extraction, so "CO<sub>2</sub>", bold
numbers, linked text and a numbered link to another document or to a
section of the same page ("section 12") are kept and footnoted paragraphs
stay whole; a section link is no evidence for a footnote block. PDF-derived page
furniture is dropped: "link to page N" runs, "Congressional Research
Service" footers and page numbers, the footnote block above each footer and
the running title below it. A footnote block is dropped from its first
footnote whose number the body above it on the same page cites, with a
glued reference marker (a letter or closing quote, punctuation, then the
number) or a linked reference the HTML pass removed. So a decimal ("2.5"),
a dollar amount, "FY10", a wrapped line that starts with a number cited on
an earlier page, or one that starts with the number just below a cited
footnote's ("12 States" above footnote 13) no longer takes a numbered body
line and the rest of its page with it, and a footnote cited by a linked
superscript no longer stays in the text. The text is then
reflowed, and the sidecar records `paragraph_qc` and
`footnote_lines_dropped`. `--spread-years` spreads a capped run across
publication years instead of walking reports.csv newest-first. A report
whose URL is already in the output directory is skipped as
`duplicate-source` before its HTML is fetched; a lost manifest entry is not
written back for one below the run's `--min-words`. A report whose cleaning
removes more than 40% of its extracted words is refused as `over-cleaned`.
Scraper version 1.2: the reflowed text without data tables hashes
differently from 1.1 output.

`acquire_mirrulations`: in `--metadata-mode standard`, the manifest
`date_written` is now the agency received date. It falls back to the posted
date, and `--date-written-from posted|none` changes the choice; off mode
refuses the flag. The sidecar's `date_written_basis` names the field used.
A comment whose date falls in a later era than `--era` (received in 2023
under the default `pre_chatgpt`) is skipped as `era-date-conflict`, so the
manifest never pairs a 2023 date with a pre-ChatGPT era. Forwarded web-form
emails (`email-wrapper`: an Outlook From/Sent header block, or From and To
lines that both carry an address, with no other header needed) and attached
prior publications
(`likely-prior-publication`, with headings matched in any case, "DOI 10."
accepted, and "To Whom It May Concern" read as a letter) are skipped and
counted under the filter skips. `--flagged-content keep` keeps them and
lists the flags in the sidecar. The pdfminer text is reflowed with the
shared helper; its blank-line paragraph breaks are kept. The sidecar records
`paragraph_qc`, and an S3 key already in the output directory is skipped as
`duplicate-source` before its text is read. Its lost manifest entry is
written back only if it passes this run's checks: a verified receipt in
standard mode, the `date_written` this run derives, the era, no content
flags under `--flagged-content skip`, and `--min-words`. The reflow is held
to the over-cleaning guard. Scraper version 1.3.

`acquire_openalex_core`: a run with no CORE key stops before any request,
with exit 2, and so does CORE answering HTTP 401 or 403
(`core-auth-failed`). CORE HTTP 429 responses are retried for the same DOI
after an exponential backoff (30 seconds, doubling); after three
consecutive 429s the run stops with exit 1 (`core-rate-limited`). A CORE
network error or HTTP 5xx is `core-unavailable`, a network skip rather than
`no-fulltext`, and five in a row stop the run with exit 1. CORE's "Not
available for public API users." placeholder is its own skip reason
(`core-public-placeholder`); only real full text resets the placeholder
stop. A failed OpenAlex page (for example HTTP 429 on the keyless daily
budget), or one without a `results` list (a 200 error object), now ends the
run with exit 1 instead of 0. A run that reaches `--max-items` stops before
requesting another page, so a failure there no longer turns a finished run
into exit 1. An empty or unparseable `--since` or `--until` (such as `''`
or 2012-02-31) stops the run with exit 2 before any request instead of
widening the window to the default. An optional OpenAlex key is read from `$OPENALEX_API_KEY`
and sent as the `api_key` parameter. Neither key is printed or written to
the manifest or the run summary; an unexpected extraction error is logged
with its exception class only, since its message can quote the keyed URL.
