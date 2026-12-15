### Added

**`acquire_govinfo_gaoreports` — GAO reports from GovInfo GAOREPORTS (VP-ARC2).** A new
acquirer for GovInfo's fixed GAOREPORTS archive (about 1990 to September 2008), the
labelled second source in the policy-analysis genre next to CRS. It reads the key from
`GOVINFO_API_KEY` only, never prints it, and strips query strings from every printed or
stored URL. It walks the published-date window one year at a time with a per-year cap, so
a capped pull spreads across the archive. Testimony (`T-`, `GAO-T-`, `…T`),
correspondence (`…R`) and legal decisions (`B-`, `OGC-`) are excluded before any content
fetch, and short products fall under the word floor. The text or HTML rendition is used
when there is one, with the PDF text layer as fallback. Folios, report-number headers,
running heads, letterhead, contents, back matter and a Highlights page that duplicates
the report are dropped. Hard wraps are then reflowed by the shared
`acquisition_core.reflow_hard_wraps`, and each sidecar records the shared `paragraph_qc`
counts. Manifest rows carry `register: policy_analysis`, `source: gao` and the GovInfo
package id as `source_id`. Output is per report and resumable, and the shared privacy
guard applies.

Per the owner's 2026-12-14 ruling, CRS reports are also policy analysis, not policy briefs.
Run `acquire_everycrsreport` with `--register policy_analysis`; its own default is
unchanged.
