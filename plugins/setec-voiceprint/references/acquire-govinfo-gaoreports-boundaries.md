# GovInfo GAOREPORTS acquisition boundaries

`acquire_govinfo_gaoreports` stages GAO reports from GovInfo's GAOREPORTS
collection as a labelled second source in the policy-analysis genre. Every
draft manifest row carries `register: policy_analysis`, `source: gao`,
`persona: gao`, `era: pre_chatgpt` and `consent_status: public_record` by
default, with the GovInfo package id as `source_id`. The per-report sidecar
keeps the key-free rendition URL as `source_url`.

GAOREPORTS is a fixed archive covering roughly 1990 to September 2008
(<https://govinfo.gov/help/gaoreports>). The default window is
1990-01-01..2008-12-31. With `--era pre_chatgpt` the tool refuses an
`--until` later than 2022-11-30, the VP-ARC2 human-text cutoff.

**Not verified against the live API.** The collection code, the
`GAOREPORTS-` package-id prefix and the summary `download` link keys follow
the GovInfo services the CHRG acquirer verified on 2026-06-11. They have not
been checked for this collection. Before a bulk pull, run with `--dry-run`
against a single year. Then read a few emitted texts next to their PDFs.

## Selection

Products are classified from the report number taken from the package id
(and from any `reportNumber` / `documentNumber` / `productNumber` summary
field), then from any product-type field, then from the title. Only reports
are admitted.

| Excluded as | Evidence |
|---|---|
| testimony | number starts `T-` or `GAO-T-`; new-style `GAO-yy-nnnT`; title starts "Testimony" or "Statement of", or contains "testimony before" or "statement for the record" |
| correspondence | number ends in `R` after the serial (`GAO-08-1048R`, `GAO/HEHS-96-12R`) |
| legal decision | bare `B-nnnnnn` file number, `OGC-` number, or a "Decision of the Comptroller General" / "bid protest" / "Matter of:" title |

Listing-level exclusions are decided without fetching the package. A
summary-level exclusion costs one summary fetch. Short products that are
not excluded by number fall under `--min-words` (default 1500) after
cleaning. Special publications (`SP`) and other suffixes are admitted.

## Per-year spread

The window is walked one calendar year at a time. Each year is capped at
`--per-year`, which defaults to `ceil(max-items / years in window)`.
`--max-items` and `--per-year` count reports already in the output
directory. A year with too few eligible reports leaves the total below
`--max-items`, and the shortfall is not moved to later years. Raise
`--per-year` to fill it.

## Rendition

The tool takes the summary's `txtLink` or `htmLink`. Without either, it
uses the first granule's HTM, then `/packages/{id}/htm`. A `<pre>`
rendition is read as hard-wrapped text. Other HTML goes through the shared
extractor and is treated as one paragraph per line. If no text rendition gives at least 200
characters, the PDF text layer is used via pypdf. The sidecar records
`rendition` (`htm`, `txt` or `pdf`) and `rendition_fallback_reason`.
Image-only PDFs have no text layer and are refused (`no-usable-rendition`).
OCR is out of scope.

## Cleaning

These physical-line recognizers run before reflow:

- Folios: `Page N` (Arabic or Roman numerals, optionally bracketed),
  `Page N  GAO-… title` footers, and `GAO-… title … Page N` footers.
- Report-number headers: bare `GAO-…` / `GAO/…` lines and bare `B-nnnnnn`
  file numbers.
- Running heads: a line of 120 characters or fewer that starts with a GAO
  number or contains the package's own number, and occurs at least twice.
- Markers: `[End of section]`, `[End of table]`, `[See PDF for image]` and
  similar standalone brackets, rule lines of five or more `= _ - * ~`
  characters (trailing heading text is kept), and the letterhead lines
  "GAO", "United States Government Accountability Office" / "General
  Accounting Office" and "Washington, D.C. 20548".
- Front matter: a "Contents" line in the first 40% of the text, through the
  next standalone "Letter" line. Without that close the contents are kept.
- Highlights: a "Highlights" / "Highlights of GAO-…" line in the first 30%
  of the text, through the next standalone "Contents" or "Letter" line. The
  block is dropped only when at least `--highlights-overlap` (default 0.4,
  uncalibrated) of its word 4-grams recur in the rest of the report.
  Otherwise it is kept. The sidecar records `highlights_status` and the
  measured overlap, so the threshold can be calibrated.
- Back matter: the first "GAO's Mission", "Obtaining Copies of GAO Reports
  and Testimony", ordering-information or fraud-reporting heading in the
  last 25% of lines, and everything after it.
- The "This is a work of the U.S. government…" notice paragraph.

After the recognizers, the text goes through the shared
`acquisition_core.reflow_hard_wraps` (the same reflow CRS and Mirrulations
use; its rules are in `references/acquire-corpus-pattern.md`). GAO adds two
things in front of it:

- A dropped folio, running head or form feed reaches the reflow as a blank
  line. The reflow joins across it only when the sentence plainly runs on.
- GAO's `o` bullets are rewritten to `•`, so each one opens a list item.

A non-`<pre>` HTML rendition is one paragraph per line, so every line is
given a blank line before the reflow. The sidecar records the shared
`paragraph_qc` counts.

Known limits:

- Cover lines such as "Report to Congressional Requesters" are kept.
- In PDF text, a paragraph whose last line is nearly full width merges with
  the next one, because pypdf does not preserve blank lines. A large
  `paragraph_qc.longest_paragraph_words` shows it.
- Column-aligned table rows lose their spacing, and each row becomes its own
  short paragraph.
- These recognizers are narrower than all GAO layouts across eighteen years.

## Resume and keys

Each report is written atomically as one `.txt` + `.meta.json`, and the
manifest row is appended with fsync. On a rerun:

- Packages with a sidecar are skipped without a fetch.
- A sidecar without a manifest row gets its row rebuilt from the sidecar and
  the current options.
- Refusals that depend only on content (below the floor, empty, excluded at
  the summary stage) are kept in `gao_resume_ledger.jsonl`, bound to a
  fingerprint of the processing parameters. Changing `--min-words`,
  `--highlights-overlap` or the preprocessing flags re-evaluates them.
- Network failures are always retried.
- `--no-resume` ignores the sidecars and the ledger, but content-hash dedupe
  still applies.

The key comes only from `$GOVINFO_API_KEY`; without it the tool uses
`DEMO_KEY`. It is added only to `https://api.govinfo.gov` request URLs. An
`api_key` echoed into a `nextPage` URL is removed, and off-host pages or
links are never fetched with the key. Printed and stored URLs have no query
string. For the length of a run, stderr masks the key value, because the
shared requests fetcher prints the full URL on a network error.

## Rights and review

`public_record` describes the accessibility of a federal publication. It
does not clear third-party material that a report quotes or reproduces.
Each sidecar records `rights_review_status: pending` and
`extraction_completeness_status: pending_source_review`. A draft entry is
reference-pool intent, not production registration.
