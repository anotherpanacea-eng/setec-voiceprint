# GovInfo GAOREPORTS acquisition boundaries

`acquire_govinfo_gaoreports` stages GAO reports from GovInfo's GAOREPORTS
collection as a labelled second source in the policy-analysis genre. Every
draft manifest row carries `register: policy_analysis`, `persona: gao`,
`era: pre_chatgpt` and `consent_status: public_record` by default, with the
GovInfo package id as `source_id`. `source` is the key-free rendition URL,
as in every acquirer's rows; the per-report sidecar keeps the same URL as
`source_url`. `policy_analysis` is a registered leaf (tier
`public_composed`). The frozen `register_families/v2` classifier does not
map it, so it resolves to that classifier's `unknown` sentinel.

GAOREPORTS is a fixed archive covering roughly 1990 to September 2008
(<https://govinfo.gov/help/gaoreports>). The default window is
1990-01-01..2008-12-31. With `--era pre_chatgpt` the tool refuses an
`--until` outside the shared `pre_chatgpt` era band
(`acquisition_core.era_from_date`, which ends it on 2022-10-31).

**What has been checked live.** The 2026-12-15 independent review checked
the API shapes with `DEMO_KEY`: the `published` listing, `nextPage`, the
summary's `download.txtLink` / `pdfLink`, and `docClass`. The text layout
below was checked against two live renditions, `GAOREPORTS-HEHS-97-74`
(1997) and `GAOREPORTS-GAO-05-248` (2005). Trimmed copies are the test
fixtures in `scripts/tests/fixtures/gao/`. They were read through a markdown
fetch, so exact whitespace and the raw HTML wrapper are not verified. Two
reports do not cover eighteen years of layouts. Before a bulk pull, run
`--dry-run` on a single year, then read a few emitted texts next to their
PDFs.

## Selection

The collection is fixed, because the cleaner, the author names and the
register defaults are GAO's. There is no `--collection` flag, and a listed
package whose id does not start `GAOREPORTS-` is never fetched.

Products are classified from the report number taken from the package id
(and from any `reportNumber` / `documentNumber` / `productNumber` summary
field), then from any product-type field, then from the title. Only reports
are admitted. Division prefixes may repeat on joint products
(`GGD-AIMD-98-42R`).

| Excluded as | Evidence |
|---|---|
| testimony | number starts `T-` or `GAO-T-`, or ends in `T` after the serial (`GAO-05-123T`); title starts "Testimony" or "Statement of", or contains "testimony before" or "statement for the record" |
| correspondence | number ends in `R` after the serial (`GAO-08-1048R`, `GAO/HEHS-96-12R`, `GGD-AIMD-98-42R`) |
| briefing report | number ends in `BR` (`NSIAD-93-295BR`) |
| fact sheet | number ends in `FS` (`RCED-94-13FS`) |
| legal decision | bare `B-nnnnnn` file number, `OGC-` number, or a "Decision of the Comptroller General" / "bid protest" / "Matter of:" title |

Listing-level exclusions are decided without fetching the package. A
summary-level exclusion costs one summary fetch. Short products that are
not excluded by number fall under `--min-words` (default 1500) after
cleaning. Special publications (`SP`) and other suffixes are admitted.

## Per-year spread

The window is walked one calendar year at a time. `--max-items` and
`--per-year` count reports already in the output directory.

- **Default.** Each year's cap is the target left after the window's
  earlier years, divided by the remaining years, this one included, and
  rounded up. Reports from years outside the window count as already
  placed. A year with too few eligible reports moves its shortfall to the
  later years. The early 1990s are thin (the review counted 271 packages
  for 1990 to 1993, against 1,169 in 2005).
- A year whose listing failed is not a thin year: its whole share counts
  as placed, so the later years in the same run do not take it. Under
  `--per-year` its cap's unfilled places are held back from `--max-items`
  in the same way.
- The counts come from the output directory, so a rerun allocates as one
  uninterrupted run would. A year whose listing failed gets its share back
  on the rerun; neither an earlier nor a later year takes it.
- **`--per-year N`.** A fixed cap. The shortfall of a thin year is not moved.
- The last years can still leave the total below `--max-items` when they
  run out too.

## Rate limits and incomplete runs

`DEMO_KEY` is the default key and is rate-limited.

- An HTTP 429 is retried for the same URL after `--backoff-seconds`
  (default 30), doubled on each consecutive 429. After `--max-429`
  (default 3) in a row, the run stops.
- Five network errors or 5xx answers in a row also stop it.
- HTTP 401 or 403 (a bad key, or a robots refusal) stops it at once.
- When a package summary is rate-limited, refused or fails upstream, its
  granule, HTM and PDF fallbacks are not tried. The package is skipped as
  `no-usable-rendition` and retried on the next run.
- A listing page that answers without a `packages` list (a 200 error
  object, say) is a failed listing (`listing-parse-failed`), not the end
  of the listing.
- Once the run or the year reaches its cap, no further package is drawn,
  so no further listing page is fetched.
- The PDF fetch reports no status, so it does not count toward the 429
  stop.

Exit codes:

- **2:** a refused key (401/403).
- **1:** a stopped run, or a run in which any listing page failed (skip
  reason `listing-fetch-failed:<status>` or `listing-parse-failed`), even if
  it acquired reports. The window was not exhausted, and a rerun resumes.
- **1:** a run that refused any report as `over-cleaned`, or in which an
  earlier run's refusal still stands (see Cleaning, and Resume).
- **1:** a run that acquired nothing, unless it was a rerun that only found
  done work, or `--allow-empty` was passed.
- **0:** otherwise.

## Rendition

The tool takes the summary's `txtLink` or `htmLink`. Without either, it
uses the first granule's HTM, then `/packages/{id}/htm`. A missing summary
(404) takes the same route. A summary that answers but is not a JSON object
with a title refuses the package (`no-usable-rendition`, detail
`summary-invalid:<status>`): without it, testimony or correspondence that
only the summary marks would pass as a report. The next run tries again.

A `<pre>` rendition is read as hard-wrapped text. Other HTML goes through
the shared extractor and is treated as one paragraph per line. First, each
superscript footnote reference becomes a private-use mark, the footnote
step's evidence (Cleaning, step 7): a `<sup>` number right after
punctuation ("estimates.<sup>1</sup>"), or a link to a fragment of the
page whose text is a number and that is set as a superscript. A
superscript after a letter or digit (an exponent) and a same-page link
that is not a superscript (a section cross-reference) stay as text. Inline
elements (`<b>`, `<sub>`, `<a>` …) are then unwrapped, and a single `<br>`
or a source newline inside a block becomes a space, so each block is one
line: a number inside an element ("<b>60</b> states", "CO<sub>2</sub>")
stays in its sentence, even with newlines around it, and a heading wrapped
with `<br>` stays whole. Two or more `<br>` in a row are a paragraph break,
as in a block that sets its paragraphs apart with `<br><br>` alone. If no
text rendition gives at least 200 characters, the PDF text layer is used via
pypdf. The sidecar records `rendition` (`htm`, `txt` or `pdf`) and
`rendition_fallback_reason`. Image-only PDFs have no text layer and are
refused (`no-usable-rendition`). OCR is out of scope.

## Cleaning

The live text renditions have this layout:

- An abstract, then an "Indexing Terms" block (`REPORTNUM:`, `ACCNO:`,
  `SUBJECT:` …), then an asterisk box holding the notice "This file contains
  an ASCII representation of the text of a GAO report".
- **1990s:** each heading sits directly above a rule line that carries an
  outline tag (`==== COVER`, `==== ABBREV`, `==== LETTER`,
  `---- Chapter 0:1`, `==== Appendix XIII`). There is no Contents page.
- **2000s:** a cover page; "Contents", whose first entry is "Letter 1"
  (never a bare "Letter"); "Abbreviations"; the copyright notice; and the
  letterhead "United States Government Accountability Office Washington, DC
  20548". Back-matter headings share a line with their text, separated by a
  tab ("GAO's Mission⇥The Government Accountability Office, …").
- The letter closes with a contact paragraph that names staff with phone
  numbers, then a signature.
- The text ends with "*** End of document. ***".

The steps run in this order, before the reflow. The sidecar's
`cleaning.steps` object records what each one did (the counts named
below), and the rest of `cleaning` the words removed by category (see the
guard below). The footnote, appendix and agency-letter steps act only on
unambiguous forms and keep anything ambiguous: some furniture left in the
text is acceptable, lost body prose is not.

1. **Front matter** (`front_matter_status`, `front_matter_lines_dropped`):
   everything through the closing border of the box that holds the notice,
   searched for in the first 600 lines. Without such a box nothing is cut.
2. **Trailer** (`trailer_trimmed`): from the first line in the last 25% of
   lines that *starts with* "GAO's Mission", "Obtaining Copies of", "Order
   by Mail" / "Order by Phone", "Ordering Information" or "To Report Fraud,"
   (case-sensitive), to the end.
3. **Contents** (`contents_status`, `cover_lines_dropped`): a "Contents"
   line in the first 40% of the text, through the abbreviations heading, the
   letterhead or a bare "Letter" line, whichever comes first. Without one of
   those closes the contents are kept (`unbounded_retained`), and step 4
   drops no 2000s-format section: it cannot tell an appendix the contents
   list ("Appendix II: Comments from … 32") from the appendix itself, and
   reading the listing as a heading erased the whole letter up to the next
   appendix heading. When step 1 cut the box, and the
   contents start within 120 lines of it, the cover page before them goes
   too. A Highlights page between the box and the contents goes with the
   cover; a Highlights page anywhere else is kept. The contents list the
   appendices, so they go before step 4 looks for appendix headings.
4. **Sections** (`sections_dropped`): the cover, abbreviations, agency
   comment letters, GAO contacts and staff acknowledgments, major
   contributors, bibliography and related GAO products.
   - 1990s format: a section runs from its heading block (up to four lines
     above the tagged rule) to the next heading of the same or a higher
     level. A cover or abbreviations section with no later heading is kept.
     A comment letter's heading is "COMMENTS FROM" and the agency's name
     ("COMMENTS FROM THE DEPARTMENT OF HEALTH AND HUMAN SERVICES").
   - 2000s format: a back-matter heading ("Appendix III: GAO Contacts and
     Staff Acknowledgments", "Appendix II: Comments from the Social Security
     Administration") anywhere in the text runs to the next `Appendix N:`
     (or `APPENDIX N:`) heading or back-matter heading, else to the end. An
     `Appendix N:` line ends the section even when the heading wraps right
     after its colon. The heading that starts a section is a whole line, or
     two lines when it wraps ("Appendix II: Comments from" / "the Social
     Security Administration"). A comment letter counts only with its
     `Appendix N:` prefix, so a body line that opens with "Comments from" is
     not taken for a heading.
   - In both formats a comment letter's heading names the agency and stops:
     after "Comments from" (and "the"), only capitalised words joined by a
     lowercase "of", "the", "and", "for", "on", "in", "to", "at" or "&". A
     heading on a line where the letter's prose runs on ("… Department of
     Labor We agree", or in HTML a heading joined to its text by a single
     `<br>`) is no heading, and the letter stays.
   - A comment letter is written and signed by the audited agency, so it is
     not GAO prose. GAO's replies printed after the letter go with it.
5. **Abbreviations** (`abbreviation_lines_dropped`): the "Abbreviations"
   heading and the entries under it. An entry opens with an abbreviation, a
   token with at least two capitals ("SSA", "DoD", "U.S.C."), and goes on in
   mixed case. The list ends at its first other line, so "Letter", a
   letterhead or a letter that follows with no blank line between (PDF
   text) stays.
6. **Staff contacts** (`contact_paragraphs_dropped`,
   `contact_lines_dropped`, `signature_lines_dropped`):
   - A paragraph goes when it holds a phone number or an email address, or
     is the letter's close ("If you have any questions about this report,
     please call me").
   - A run of more than 12 lines without a blank line is a PDF page, not a
     paragraph. Only its lines that hold a match go (`contact_lines_dropped`).
   - After that close, a sign-off ("Sincerely yours,") goes, and so does
     the signature block that follows it.
   - A signature block is one to four short lines, none ending a sentence,
     not all capitals and not an `Appendix N:` heading.
7. **Furniture** (`furniture_lines_dropped`, `running_head_lines_dropped`,
   `footnote_lines_dropped`):
   - Footnotes just above a folio footer: walking up from the footer, lines
     that open with a number and a capital ("1 See the source …") and count
     down ("2 …" above "1 …"), with up to eight wrapped or blank lines
     between two. The cut starts at the earliest one whose number the page
     above cites with a superscript reference (see Rendition), and nothing
     else: a number in plain text is no evidence, whatever its shape
     ("estimates.1", "table II.12", "29 C.F.R. 1910.12", a section link
     that is not a superscript). So a body line that opens with a number
     ("12 States …") stays unless the page cites 12 with a superscript, and
     in a text or PDF rendition, which has no superscripts, every footnote
     stays. The walk and the evidence are the CRS legacy route's. The
     references' marks are removed after this step.
   - Every rule line of five or more `= _ - * ~` characters, together with
     its outline tag.
   - Notice-box lines (`** … **`) and "*** End of document. ***".
   - Folios: `Page N` (Arabic or Roman numerals, optionally bracketed),
     `Page N  GAO-… title` footers, and `GAO-… title … Page N` footers.
   - Report-number headers: bare `GAO-…` / `GAO/…` lines and bare
     `B-nnnnnn` file numbers.
   - Running heads: a line of 120 characters or fewer that starts with a GAO
     number or contains the package's own number, and occurs at least twice.
   - Markers: `[End of section]`, `[End of table]`, `[See PDF for image]`
     and similar standalone brackets.
   - Letterhead lines: "GAO", "United States Government Accountability
     Office" / "General Accounting Office" (with or without "Washington, DC
     20548" on the same line), and "Washington, D.C. 20548".
8. After the reflow, the "This is a work of the U.S. government…" notice
   paragraph (`copyright_notice_dropped`).

After the recognizers, the text goes through the shared
`acquisition_core.reflow_hard_wraps` (the same reflow CRS and Mirrulations
use; its rules are in `references/acquire-corpus-pattern.md`). GAO adds two
things in front of it:

- A dropped folio, running head, section or form feed reaches the reflow as
  a blank line. The reflow joins across it only when the sentence plainly
  runs on.
- GAO's `o` bullets are rewritten to `•`, so each one opens a list item.

A non-`<pre>` HTML rendition is one paragraph per line, so every line is
given a blank line before the cleaning steps run. The sidecar records the
shared `paragraph_qc` counts.

**Over-cleaning guard.** After cleaning, the shared
`acquisition_core.over_cleaning` compares the cleaned text with the
extracted rendition (front matter and notice box included). The report is
refused, as skip reason `over-cleaned` (counted as a parse error), when
cleaning removed more than 40% of the words
(`acquisition_core.MAX_CLEANING_LOSS`, the one constant all guarded
acquirers share), left none, or left no substantive paragraph (40 words or
more) of the report body though the body had one. The body is the text
after the front matter and contents steps, up to the first appendix heading
(an `Appendix N:` line, or a 1990s rule tagged `Appendix`): a recognizer
that erases the letter can keep a long appendix and stay under 40%. A
back-matter heading without an appendix number does not end the body. The
detail gives the word counts and the words removed by category. The other
reports are still written; at the end the run names each refused report
with its loss on stderr, whether or not `--out` wrote a summary, and exits
1. The likelier cause is a recognizer that fired on body text, not that
much furniture, so read the refused report's rendition before blaming the
threshold. The trimmed live fixtures cannot show how close full reports
come to the line: with their bodies cut to a few paragraphs, cleaning
removes 72% (1997) and 79% (2005) of their words. A short report with a
long agency letter in its text may also cross it, and so does a text
rendition that holds little but the abstract and image placeholders. So
read the `over-cleaned` skips of the recommended single-year `--dry-run`
before a bulk pull.

For a report the guard passed, the sidecar's `cleaning` record gives the
guard's policy (`cleaning-guard/1`), the extracted and cleaned word counts,
and `removed_words` by category, which add up to the words removed:

- `cover`: the front matter, the cover page, cover sections and the
  copyright notice;
- `contents`: the contents page and the abbreviations;
- `contacts`: contact paragraphs, the signature, and the contacts,
  acknowledgments and contributors sections;
- `back_matter`: the trailer and the other back-matter sections, agency
  letters included;
- `footnotes`: footnote blocks and the references' marks;
- `furniture`: rule lines, folios, running heads, markers and letterhead
  lines, and what the reflow drops or joins.

Known limits:

- Headings stay as short paragraphs ("EXECUTIVE SUMMARY", "Appendix I:
  Objectives, Scope, and Methodology"), and so do the date and the
  addressee lines of the letter. `paragraph_qc` counts the headings as
  unterminated.
- A body paragraph of up to 12 lines that quotes a phone number or email
  address (a hotline, say) is dropped with the contact paragraphs.
- Abbreviation lists broken by blank lines lose only their first block, and
  an entry whose expansion wraps onto a second line ends the cut there.
- Footnotes go only above a folio footer and only when the page above cites
  them with a superscript reference, so only from a structured HTML
  rendition. Every footnote of a text or PDF rendition stays, and so does
  one cited in plain text, cited by a superscript right after a letter
  ("program<sup>3</sup>", read as an exponent), or above a running head
  alone. A plain-text reference stays in the text ("2004.2" in the 2005
  fixture), as in CRS: it cannot be told from a decimal or a citation.
- An agency letter goes only under a heading that is a line of its own
  (step 4). It stays, and with it the agency's prose, when its heading
  shares a line with the letter's text (in HTML, a heading joined to its
  text by a single `<br>`), wraps onto a third line, or names the agency
  with a number or a lowercase word other than the joining words.
- While the contents page is kept (step 3), the 2000s-format agency
  letters, contacts, bibliography and related-products sections stay in
  the text. Staff contact paragraphs still go (step 6).
- In PDF text, a paragraph whose last line is nearly full width merges with
  the next one, because pypdf does not preserve blank lines. A large
  `paragraph_qc.longest_paragraph_words` shows it. The notice box belongs to
  the text rendition, so step 1 is not expected to fire on PDF text (not
  checked live). So in PDF text the cover and a Highlights page are kept,
  and step 6 drops only the lines of the letter's close that hold a match:
  the rest of the close and the signature can remain.
- Column-aligned table rows lose their spacing, and each row becomes its own
  short paragraph.
- These recognizers come from two live reports and cannot cover every GAO
  layout across eighteen years.

## Resume and keys

Each report is written atomically as one `.txt` + `.meta.json`, and the
manifest row is appended with fsync. On a rerun:

- Packages with a sidecar are skipped without a fetch.
- A sidecar without a manifest row gets its row rebuilt from the sidecar and
  the current options. A final row cut off by a kill mid-append is dropped
  first (the shared `acquisition_core.end_manifest_on_newline`), so the
  rebuilt row starts on a line of its own.
- A report refused as over-cleaned is logged in
  `over_cleaned_refusals.jsonl` in the output directory, one row per
  verdict (a package's last row stands; a dry run writes none). Every later
  run checks each standing refusal again, and fetches the report when its
  own walk did not reach it (the year's cap was met, or the year lies
  outside the window), so a rerun whose caps are met cannot exit 0 past a
  refusal. A refusal the cleaner now passes is cleared; the report itself
  is written only when a walk reaches it under the caps. A refusal that
  cannot be checked (the run stopped, or the report could not be fetched)
  stands, named with its recorded loss, and the run exits 1.
- Nothing else is remembered. A package refused for its content otherwise
  (below the floor, empty, excluded at the summary stage) or lost to a
  network failure is fetched and evaluated again.
- A year whose `--per-year` cap is already met counts as done work, so a
  rerun of a finished pull exits 0 when no refusal stands.
- A text file left without its sidecar by a kill between the two writes is
  replaced when the same report is written again, not duplicated beside it.
- `SCRAPER_VERSION` 1.3 changed the cleaning (footnotes, agency letters,
  `<br>`) and the sidecar's `cleaning` record. Start a fresh output
  directory rather than resume into one that an earlier version wrote.

The key comes only from `$GOVINFO_API_KEY`; without it the tool uses
`DEMO_KEY`. It is added only to `https://api.govinfo.gov` request URLs. An
`api_key` echoed into a `nextPage` URL is replaced, and off-host pages or
links are never fetched with the key. Printed and stored URLs have no query
string (the shared `acquisition_core.url_without_query`), and the shared
requests fetcher strips the query string from its network-error lines as
well.

## Rights and review

`public_record` describes the accessibility of a federal publication. It
does not clear third-party material that a report quotes or reproduces.
Each sidecar records `rights_review_status: pending` and
`extraction_completeness_status: pending_source_review`. A draft entry is
reference-pool intent, not production registration.
