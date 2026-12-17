### Added

**`acquire_govinfo_gaoreports` — GAO reports from GovInfo GAOREPORTS (VP-ARC2).** A new
acquirer for GovInfo's fixed GAOREPORTS archive (about 1990 to September 2008), the
labelled second source in the policy-analysis genre next to CRS. It reads the key from
`GOVINFO_API_KEY` only, never prints it, and strips query strings from every printed or
stored URL. The collection is fixed (there is no `--collection` flag), and a listed package
whose id does not start `GAOREPORTS-` is never fetched. It walks the published-date window
one year at a time. By default each year's cap is the target left after the window's
earlier years spread over the remaining years, so a thin early year passes its shortfall
forward. A year whose listing failed keeps its share, under `--per-year` too, so the later
years cannot take it.
The counts come from the output directory, so a rerun allocates as one uninterrupted run
would: a year whose listing failed gets its share back. Testimony (`T-`, `GAO-T-`, `…T`),
correspondence (`…R`, including joint-division numbers), briefing reports (`…BR`), fact
sheets (`…FS`) and legal decisions (`B-`, `OGC-`) are excluded before any content fetch,
and short products fall under the word floor. Only a missing summary (404)
goes on to the granule route; a summary that answers but is not a JSON object with a title
refuses the package, so testimony marked only there cannot pass. The text or HTML rendition
is used when there is one, with the PDF text layer as fallback. In HTML, each superscript
footnote reference is marked first, inline elements are then unwrapped, and a single `<br>`
or a source newline inside a block becomes a space, so "<b>60</b> states" or
"CO<sub>2</sub>" keeps its number and a wrapped heading stays whole; two or more `<br>` in a
row are a paragraph break.

Cleaning follows the layout of the live text renditions; trimmed copies of a 1997 and a
2005 report are the test fixtures. The footnote, appendix and agency-letter steps act only
on unambiguous forms and keep anything ambiguous: some furniture may remain, but body prose
is not lost to a guess. Cleaning drops the abstract, the
"Indexing Terms" block and the notice box; the cover and contents pages, with any
Highlights page between the cover and the contents; the abbreviations list, whose entries
must open with an abbreviation; the agency comment letters, which the audited agency wrote,
under a heading that is a line of its own and names only the agency (a heading on a line
where the letter's prose runs on is no heading), wherever they start and when their heading
wraps, up to the next appendix heading even when that one wraps after its colon; the GAO
contacts and staff, bibliography and related-products sections; the "GAO's Mission"
trailer; staff contact paragraphs and the signature; footnotes just above a page footer
that the page cites with a superscript reference (a number in plain text, such as
"table II.12" or "29 C.F.R. 1910.12", is no citation, so a text or PDF rendition keeps its
footnotes); and rule lines with their outline tags, folios, running heads, letterhead and
markers. A contents page with no recognized end is kept, and then no 2000s-format
back-matter section is dropped, because a listed appendix cannot be told from the appendix
itself. In PDF text, which has no blank lines, only the lines that hold a phone number, an
email address or the letter's close are dropped. Hard wraps are then reflowed by the
shared `acquisition_core.reflow_hard_wraps`, and each sidecar records the shared
`paragraph_qc` counts, what each cleaning step did and the words removed by category
(cover, contents, contacts, back matter, footnotes, furniture). A report whose cleaning
removes more than 40% of its extracted words, all of them, or every substantive paragraph
of the report body (the text before the first appendix) is refused as `over-cleaned` (the
shared `acquisition_core.over_cleaning` guard and its `MAX_CLEANING_LOSS`), and the run
names each refused report with its loss on stderr. A refusal is logged in the output
directory and checked again by every later run, so a rerun whose caps are met cannot clear
it unseen.

An HTTP 429 is retried after a backoff that doubles each time (`--backoff-seconds`), and
`--max-429` consecutive 429s stop the run. Five network errors or 5xx answers in a row also
stop it, and a refused key (401/403) stops it with exit 2. A stopped run, or one with a
failed listing page (including a page without a `packages` list), exits 1 even when it
acquired reports, and so does a run that refused a report as over-cleaned or in which an
earlier refusal still stands. Once the cap is reached, no further listing page is fetched.

Manifest rows carry `register: policy_analysis`, `persona: gao`, the rendition URL as
`source` and the GovInfo package id as `source_id`. Output is per report and resumable: a
rerun skips reports already written and evaluates refused packages again, a manifest row
cut off by a kill is dropped before the row is rebuilt from the sidecar, a text file
orphaned by an interrupted write is replaced rather than duplicated, and the shared
privacy guard applies. With `--era pre_chatgpt`, `--until` must fall inside the shared
`pre_chatgpt` era band. Two shared helpers it reuses are now public:
`acquisition_core.url_without_query` and `acquisition_core.end_manifest_on_newline`.

**`policy_analysis` register leaf.** `policy_analysis` is now an allowed manifest register,
in tier `public_composed` (`register_tiers.d/policy_analysis.json`, with the register-taxonomy
pins updated). The frozen `register_families/v2` classifier does not map it.

Per the owner's 2026-12-14 ruling, CRS reports are also policy analysis, not policy briefs.
This change leaves `acquire_everycrsreport` alone. Its `--register` flag has no default and
its help still suggests `policy_brief`, so pass `--register policy_analysis` to put CRS rows
beside GAO's. The v2 classifier scores `policy_brief` rows as `formal_legal_policy`, but
`policy_analysis` rows resolve to its `unknown` sentinel, which it never scores.
