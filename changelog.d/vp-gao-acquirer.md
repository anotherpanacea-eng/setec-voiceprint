### Added

**`acquire_govinfo_gaoreports` — GAO reports from GovInfo GAOREPORTS (VP-ARC2).** A new
acquirer for GovInfo's fixed GAOREPORTS archive (about 1990 to September 2008), the
labelled second source in the policy-analysis genre next to CRS. It reads the key from
`GOVINFO_API_KEY` only, never prints it, and strips query strings from every printed or
stored URL. It walks the published-date window one year at a time. By default each year's
cap is the remaining target spread over the remaining years, so a thin early year passes
its shortfall forward. Testimony (`T-`, `GAO-T-`, `…T`), correspondence (`…R`, including
joint-division numbers), briefing reports (`…BR`), fact sheets (`…FS`) and legal decisions
(`B-`, `OGC-`) are excluded before any content fetch, and short products fall under the
word floor. The text or HTML rendition is used when there is one, with the PDF text layer
as fallback.

Cleaning follows the layout of the live text renditions; trimmed copies of a 1997 and a
2005 report are the test fixtures. It drops the abstract, the "Indexing Terms" block and
the notice box; the cover, abbreviations and contents pages, with any Highlights page
between the cover and the contents; the agency comment letters, which the audited agency
wrote; the GAO
contacts and staff, bibliography and related-products sections; the "GAO's Mission"
trailer; staff contact paragraphs and the signature; and rule lines with their outline
tags, folios, running heads, letterhead and markers. In PDF text, which has no blank lines,
only the lines that hold a phone number, an email address or the letter's close are
dropped. Hard wraps are then reflowed by the shared `acquisition_core.reflow_hard_wraps`,
and each sidecar records the shared `paragraph_qc` counts and what each cleaning step
removed.

An HTTP 429 is retried after a backoff that doubles each time (`--backoff-seconds`), and
`--max-429` consecutive 429s stop the run. Five network errors or 5xx answers in a row also
stop it, and a refused key (401/403) stops it with exit 2. A stopped run, or one with a
failed listing page, exits 1 even when it acquired reports.

Manifest rows carry `register: policy_analysis`, `persona: gao`, the rendition URL as
`source` and the GovInfo package id as `source_id`. Output is per report and resumable: a
rerun skips reports already written and evaluates refused packages again, a text file
orphaned by an interrupted write is replaced rather than duplicated, and the shared
privacy guard applies. With `--era pre_chatgpt`, `--until` must fall inside the shared
`pre_chatgpt` era band.

**`policy_analysis` register leaf.** `policy_analysis` is now an allowed manifest register,
in tier `public_composed` (`register_tiers.d/policy_analysis.json`, with the register-taxonomy
pins updated). The frozen `register_families/v2` classifier does not map it.

Per the owner's 2026-12-14 ruling, CRS reports are also policy analysis, not policy briefs.
This change leaves `acquire_everycrsreport` alone. Its `--register` flag has no default and
its help still suggests `policy_brief`, so pass `--register policy_analysis` to put CRS rows
beside GAO's. The v2 classifier scores `policy_brief` rows as `formal_legal_policy`, but
`policy_analysis` rows resolve to its `unknown` sentinel, which it never scores.
