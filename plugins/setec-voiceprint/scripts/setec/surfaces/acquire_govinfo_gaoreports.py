#!/usr/bin/env python3
"""acquire_govinfo_gaoreports.py — pull GAO reports from GovInfo GAOREPORTS.

Reads GovInfo's GAOREPORTS collection (a fixed archive of U.S. GAO products,
roughly 1990 to September 2008) through the GovInfo API and writes one
``.txt`` + ``.meta.json`` per admitted **report** into a private impostor
pool, plus a draft reference-pool manifest with ``corpus_role: impostor``
entries. GAO reports are the labelled second source inside the
policy-analysis genre (CRS is the first). Every manifest row carries
``register: policy_analysis`` (default), ``persona: gao`` (default), the
rendition URL as ``source`` (the provenance URL, as for every acquirer) and
the GovInfo package id as ``source_id``.

Selection:

* The collection is fixed: only listed packages whose id starts
  ``GAOREPORTS-`` are read.
* Products whose report number or title marks them as testimony (``T-`` /
  ``GAO-T-`` prefixes, ``…T`` suffix), correspondence (``…R`` suffix,
  joint-division numbers included), briefing reports (``…BR``), fact
  sheets (``…FS``) or legal decisions (bare ``B-`` file numbers, ``OGC-``)
  are excluded before any content fetch. Short products fall under the
  ``--min-words`` floor after cleaning.
* The published-date window is walked **one calendar year at a time** with
  a per-year cap, so a capped pull spreads across the archive instead of
  exhausting the first year the API returns. The default cap carries a
  thin year's shortfall forward to the later years; a year whose listing
  failed keeps its share.

Extraction prefers the report's text/HTML rendition and falls back to the
PDF text layer. Cleaning follows the rendition's real layout (trimmed live
samples are the test fixtures): it cuts the abstract, "Indexing Terms" block
and notice box; the cover, abbreviations and contents pages; the agency
comment letters and the contacts-and-staff, bibliography and
related-products sections; the "GAO's Mission" trailer; staff contact
paragraphs and the signature; footnotes the page cites, above a page
footer; and rule lines with their outline tags, folios, running heads and
markers. Hard wraps are then
reflowed into paragraphs by the shared ``acquisition_core.reflow_hard_wraps``,
and the sidecar records the shared ``paragraph_qc`` counts. The footnote,
appendix and agency-letter recognizers remove text only on strong evidence
and keep anything ambiguous. The recognizers are documented in
``references/acquire-govinfo-gaoreports-boundaries.md``. A report whose
cleaning removes more than 40% of its extracted words, or all of them (the
shared ``acquisition_core.over_cleaning`` guard), is refused as
``over-cleaned``.

Rate limits and failures: an HTTP 429 is retried for the same URL after a
backoff that doubles each time; after ``--max-429`` consecutive 429s the run
stops. Five consecutive network errors or 5xx answers also stop it, and an
HTTP 401/403 stops it at once with exit 2. A stopped run, or one in which
any year listing failed or answered without a ``packages`` list, exits 1
even if it acquired reports: the window was not exhausted, and a rerun
resumes. A run that refused a report as over-cleaned also exits 1.

Source shape (GovInfo API, the same services the CHRG acquirer uses):

  published  GET /published/{YYYY-MM-DD}/{YYYY-MM-DD}?collection=GAOREPORTS…
             -> {packages:[{packageId, dateIssued, title}], nextPage}
  summary    GET /packages/{packageId}/summary   -> {title, download:{…Link}}
             (a 404 takes the granule route; any other answer that is not a
             JSON object with a title refuses the package)
  granules   GET /packages/{packageId}/granules  (only when the summary has
             no usable download links)
  content    the summary's txt/htm link, else /packages/{id}/htm, else PDF

Key handling: the api.data.gov key is read from ``$GOVINFO_API_KEY`` only
(else the rate-limited public ``DEMO_KEY``); there is no command-line key
flag, so the key never lands in shell history. It is added to a request URL
only at the fetch boundary and only for ``https://api.govinfo.gov`` URLs.
Stored locators are key-free, and every URL this tool prints has its query
string stripped (``acquisition_core.url_without_query``), as does the
shared fetcher's network-error line.

Resume: output is per report and atomic. A rerun skips packages that
already have a sidecar in the output directory (repairing a missing
manifest row from the sidecar, after dropping a row cut off by a kill) and
treats ``--max-items`` / ``--per-year`` as totals for the output directory.
A refused package is evaluated again.

Privacy: output goes under ``ai-prose-baselines-private/impostors/
<register>/<persona>/`` and the shared privacy guard refuses paths outside
any directory named ``ai-prose-baselines-private``.

Usage:

    GOVINFO_API_KEY=... python3 scripts/acquire_govinfo_gaoreports.py \\
        --impostor-for argscope_policy_analysis \\
        --since 1990-01-01 --until 2008-12-31 \\
        --min-words 1500 --max-items 400 --dry-run
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import math
import os
import re
import sys
import time
import urllib.parse
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from setec.core import acquisition_core as ac  # noqa: E402

TASK_SURFACE = "voice_coherence_acquisition"
TOOL_NAME = "acquire_govinfo_gaoreports"
SCRAPER_VERSION = "1.2"

GOVINFO_API_BASE = "https://api.govinfo.gov"
GOVINFO_API_HOST = "api.govinfo.gov"
COLLECTION = "GAOREPORTS"   # fixed: the cleaner, author and register are GAO's
PACKAGE_PREFIX = "GAOREPORTS-"
DEFAULT_SINCE = "1990-01-01"
DEFAULT_UNTIL = "2008-12-31"
DEMO_KEY = "DEMO_KEY"  # rate-limited api.data.gov shared key
API_KEY_ENV = "GOVINFO_API_KEY"
PAGE_SIZE = 100
MAX_PAGES = 10000      # safety bound on pagination loops
DEFAULT_MAX_429 = 3            # consecutive HTTP 429s before the run stops
DEFAULT_BACKOFF_SECONDS = 30.0  # first wait after a 429, doubled each time
UNAVAILABLE_STOP = 5           # consecutive network errors / 5xx before stopping

# The agency was renamed on 2004-07-07 (GAO Human Capital Reform Act).
GAO_RENAME_DATE = _dt.date(2004, 7, 7)
AUTHOR_BEFORE_RENAME = "U.S. General Accounting Office"
AUTHOR_AFTER_RENAME = "U.S. Government Accountability Office"

MIN_RENDITION_CHARS = 200

# Summary keys read tolerantly; their presence varies by collection.
TEXT_LINK_KEYS = ("txtLink", "htmLink")
PDF_LINK_KEYS = ("pdfLink",)
NUMBER_FIELD_KEYS = ("reportNumber", "documentNumber", "productNumber")
TYPE_FIELD_KEYS = ("docClass", "documentType", "subType", "productType")

DEFAULT_STRIP_SELECTORS = (
    "nav", "header", "footer", ".site-header", ".site-footer",
)


# ---- Data ---------------------------------------------------------


@dataclass(frozen=True)
class PackageRef:
    """One package from the published listing."""
    package_id: str
    title: str
    date: _dt.date | None
    selection_year: int
    numbers: tuple[str, ...] = ()
    type_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProductClass:
    # report | testimony | correspondence | briefing_report | fact_sheet |
    # legal_decision
    kind: str
    evidence: str   # the rule that fired, e.g. "number:T-RCED-96-12"

    @property
    def excluded(self) -> bool:
        return self.kind != "report"


@dataclass
class Rendition:
    text: str
    kind: str              # htm | txt | pdf
    locator: str           # key-free URL
    wrapped: bool          # True when lines are hard-wrapped (pre/txt/pdf)
    decoded_sha256: str
    fallback_reason: str = ""


@dataclass
class CleanResult:
    text: str
    stats: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProcessOptions:
    persona: str
    author: str
    impostor_for: list[str]
    register: str
    register_match: str
    topic_match: str
    consent_status: str
    era: str
    since: _dt.date
    until: _dt.date
    api_key: str
    output_dir: Path
    manifest_path: Path
    max_items: int
    per_year: int | None
    min_words: int
    dry_run: bool
    allow_non_prose: bool
    strip_rules: str | None
    strip_aggressive: bool
    acquired_via: str
    max_429: int = DEFAULT_MAX_429
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS


# ---- Key hygiene --------------------------------------------------
#
# Every URL this tool prints or stores goes through
# ``ac.url_without_query``, so neither a key nor an echoed one survives.


def _on_api_host(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(url or "")
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == GOVINFO_API_HOST


def _keyed(url: str, key: str) -> str | None:
    """``url`` with ``api_key`` set, at the fetch boundary and only for the
    GovInfo API host (else ``None``). A key already in the query, such as
    one GovInfo echoes into ``nextPage``, is replaced."""
    if not _on_api_host(url):
        return None
    parts = urllib.parse.urlsplit(url)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if k.lower() != "api_key"]
    return parts._replace(query=urllib.parse.urlencode(query + [("api_key", key)])).geturl()


def _redact(text: str, key: str) -> str:
    return text.replace(key, "[REDACTED]") if key else text


# ---- URL builders -------------------------------------------------


def _govinfo_date(d: _dt.date) -> str:
    """GovInfo published-service bound: ``YYYY-MM-DD`` (the dateTime form
    returns HTTP 400; verified for the CHRG acquirer 2026-06-11)."""
    return d.isoformat()


def _published_url(start: str, end: str, *, page_size: int = PAGE_SIZE) -> str:
    """Key-free published-listing URL for the GAOREPORTS collection."""
    query = urllib.parse.urlencode(
        {"collection": COLLECTION, "pageSize": page_size, "offsetMark": "*"})
    return f"{GOVINFO_API_BASE}/published/{start}/{end}?{query}"


def _summary_url(package_id: str) -> str:
    return f"{GOVINFO_API_BASE}/packages/{package_id}/summary"


def _granules_url(package_id: str, *, page_size: int = PAGE_SIZE) -> str:
    query = urllib.parse.urlencode({"pageSize": page_size, "offsetMark": "*"})
    return f"{GOVINFO_API_BASE}/packages/{package_id}/granules?{query}"


def _package_content_url(package_id: str, content: str) -> str:
    return f"{GOVINFO_API_BASE}/packages/{package_id}/{content}"


def _granule_content_url(package_id: str, granule_id: str, content: str = "htm") -> str:
    return f"{GOVINFO_API_BASE}/packages/{package_id}/granules/{granule_id}/{content}"


# ---- Rate limits and stops ----------------------------------------


@dataclass
class FetchGuard:
    """Backs off on HTTP 429 and decides when the run must stop.

    ``fetch`` retries the same URL after ``backoff_seconds``, doubled on each
    consecutive 429, and stops the run after ``max_429`` of them. It also
    stops after ``UNAVAILABLE_STOP`` consecutive network errors or 5xx
    answers, and at once on 401/403 (a bad key or a robots refusal), which
    exits 2. Any other answer resets the counters.
    """
    max_429: int = DEFAULT_MAX_429
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS
    consecutive_429: int = 0
    consecutive_unavailable: int = 0
    stop_reason: str = ""
    stop_code: int = 1

    @property
    def stopped(self) -> bool:
        return bool(self.stop_reason)

    def fetch(self, fetcher: ac.Fetcher, keyed_url: str) -> ac.FetchResult | None:
        """Fetch ``keyed_url``; ``None`` once the run has been stopped."""
        display = ac.url_without_query(keyed_url)
        while not self.stopped:
            result = fetcher.fetch(keyed_url)
            status = result.status
            if status == 429:
                self.consecutive_unavailable = 0
                self.consecutive_429 += 1
                if self.consecutive_429 >= self.max_429:
                    self.stop_reason = (
                        f"GovInfo returned HTTP 429 {self.consecutive_429} times in a "
                        f"row (last: {display}); set {API_KEY_ENV} or wait for the "
                        "rate limit to reset"
                    )
                    return result
                delay = self.backoff_seconds * 2 ** (self.consecutive_429 - 1)
                sys.stderr.write(
                    f"  GovInfo rate limited (HTTP 429); backing off {delay:g}s "
                    f"before retrying {display}\n"
                )
                time.sleep(delay)
                continue
            if status in (401, 403):
                self.stop_reason = (
                    f"GovInfo refused the request (HTTP {status}, {display}): check "
                    f"{API_KEY_ENV} and that robots.txt allows the API host"
                )
                self.stop_code = 2
                return result
            self.consecutive_429 = 0
            if status == 0 or status >= 500:
                self.consecutive_unavailable += 1
                if self.consecutive_unavailable >= UNAVAILABLE_STOP:
                    self.stop_reason = (
                        f"GovInfo was unreachable or answered HTTP 5xx "
                        f"{self.consecutive_unavailable} times in a row"
                    )
                return result
            self.consecutive_unavailable = 0
            return result
        return None


def _unavailable(result: ac.FetchResult | None) -> bool:
    """True when the answer says nothing about the resource itself: the run
    stopped, or the request was rate-limited, refused, or failed upstream."""
    return result is None or result.status in (0, 401, 403, 429) or result.status >= 500


# ---- Pagination ---------------------------------------------------


def _iter_pages(
    start_url: str, fetcher: ac.Fetcher, key: str, list_key: str,
    on_error: Callable[[str, str], None] | None = None,
    guard: FetchGuard | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield items from a GovInfo paged list, following on-host nextPage.

    A page that cannot be fetched or parsed, or has no list under
    ``list_key`` (a 200 error object, say), ends the walk and is reported
    through ``on_error``; the caller treats the listing as incomplete.
    """
    guard = guard if guard is not None else FetchGuard()
    url: str | None = start_url
    pages = 0
    while url and pages < MAX_PAGES:
        keyed = _keyed(url, key)
        if keyed is None:
            if on_error:
                on_error("off-host-page", ac.url_without_query(url))
            return
        result = guard.fetch(fetcher, keyed)
        if result is None or not result.ok or not result.text:
            if on_error:
                status = "stopped" if result is None else result.status
                on_error(f"listing-fetch-failed:{status}", ac.url_without_query(url))
            return
        try:
            data = json.loads(result.text)
        except json.JSONDecodeError:
            data = None
        items = data.get(list_key) if isinstance(data, dict) else None
        if not isinstance(items, list):
            if on_error:
                on_error("listing-parse-failed", ac.url_without_query(url))
            return
        for item in items:
            if isinstance(item, dict):
                yield item
        next_url = data.get("nextPage")
        url = next_url if isinstance(next_url, str) and next_url else None
        pages += 1


# ---- Classification -----------------------------------------------


_TESTIMONY_TITLE_RE = re.compile(
    r"(?i)^\s*(?:testimony\b|statement\s+of\b)|\btestimony\s+before\b|"
    r"\bstatement\s+for\s+the\s+record\b"
)
_LEGAL_TITLE_RE = re.compile(
    r"(?i)\bdecision\s+of\s+the\s+comptroller\s+general\b|\bbid\s+protest\b|"
    r"^\s*(?:matter|file)\s+of\s*:"
)


def report_number_from_package(package_id: str) -> str:
    pid = (package_id or "").strip()
    if pid.upper().startswith(PACKAGE_PREFIX):
        pid = pid[len(PACKAGE_PREFIX):]
    return pid.upper()


def _number_core(number: str) -> str:
    core = re.sub(r"\s+", "", (number or "").upper())
    return re.sub(r"^GAO[-/]", "", core)


def classify_product(
    numbers: tuple[str, ...] | list[str], title: str,
    type_fields: tuple[str, ...] | list[str] = (),
) -> ProductClass:
    """Classify a GAO product from its report number(s), title, and any
    product-type metadata. Only ``report`` is admitted."""
    for number in numbers:
        core = _number_core(number)
        if not core:
            continue
        # Division prefixes repeat on joint products ("GGD-AIMD-98-42R").
        if core.startswith("T-") or re.fullmatch(r"(?:[A-Z]+-)*\d{2}-\d+T", core):
            return ProductClass("testimony", f"number:{number}")
        if re.fullmatch(r"(?:[A-Z]+-)*\d{2}-\d+R", core):
            return ProductClass("correspondence", f"number:{number}")
        if re.fullmatch(r"(?:[A-Z]+-)*\d{2}-\d+BR", core):
            return ProductClass("briefing_report", f"number:{number}")
        if re.fullmatch(r"(?:[A-Z]+-)*\d{2}-\d+FS", core):
            return ProductClass("fact_sheet", f"number:{number}")
        if re.fullmatch(r"B-\d+(?:[.-]\d+)*", core) or core.startswith("OGC-"):
            return ProductClass("legal_decision", f"number:{number}")
    for value in type_fields:
        low = (value or "").lower()
        if "testimony" in low:
            return ProductClass("testimony", f"type:{value}")
        if "correspondence" in low:
            return ProductClass("correspondence", f"type:{value}")
        if any(w in low for w in ("decision", "legal", "opinion")):
            return ProductClass("legal_decision", f"type:{value}")
    if _TESTIMONY_TITLE_RE.search(title or ""):
        return ProductClass("testimony", "title")
    if _LEGAL_TITLE_RE.search(title or ""):
        return ProductClass("legal_decision", "title")
    return ProductClass("report", "default")


def _string_values(obj: dict[str, Any], keys: tuple[str, ...]) -> tuple[str, ...]:
    out = []
    for k in keys:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            out.append(v.strip())
    return tuple(out)


# ---- Text extraction ----------------------------------------------


_HTML_SNIFF_RE = re.compile(r"(?i)<\s*(?:!doctype|html|body|pre|p|div)\b")
# Inline elements, unwrapped before the shared extractor runs: it puts every
# text node on its own line, so "<b>60</b>" or "CO<sub>2</sub>" would reach
# the reflow as lines it drops as page numbers. (The CRS legacy route unwraps
# the same set.)
_INLINE_TAGS = (
    "a", "abbr", "acronym", "b", "bdi", "bdo", "big", "cite", "code", "data",
    "dfn", "em", "font", "i", "kbd", "mark", "q", "s", "samp", "small", "span",
    "strike", "strong", "sub", "sup", "time", "tt", "u", "var",
)


def rendition_text(payload: str) -> tuple[str, bool]:
    """Decode a text/HTML rendition to ``(text, hard_wrapped)``.

    GovInfo text renditions wrap the report in ``<pre>``; that whitespace is
    preserved verbatim (column layout is evidence for table detection). Other
    HTML goes through the shared extractor and is treated as already
    paragraph-per-line. Inline elements are unwrapped first, and a ``<br>``
    or a source newline becomes a space, so each block reaches the cleaner
    as one line: a wrapped heading stays whole and "<b>60</b>" stays in its
    sentence. Plain text is returned as-is.
    """
    if not _HTML_SNIFF_RE.search(payload[:8192]):
        return payload, True
    from bs4 import BeautifulSoup  # type: ignore
    soup = BeautifulSoup(payload, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    pres = soup.find_all("pre")
    if pres:
        return "\n".join(p.get_text() for p in pres), True
    # Chrome goes first, so an inline chrome element cannot survive by
    # losing its class.
    for selector in DEFAULT_STRIP_SELECTORS:
        for tag in soup.select(selector):
            tag.decompose()
    for tag in soup.find_all(_INLINE_TAGS):
        tag.unwrap()
    for tag in soup.find_all("br"):
        tag.replace_with(" ")
    # Outside <pre>, HTML whitespace collapses: a newline is only a space.
    text, _title = ac.html_to_text(re.sub(r"[ \t\r\n\f]+", " ", str(soup)))
    return text, False


def pdf_text(data: bytes) -> str:
    """PDF text layer, pages separated by form feeds. ``""`` on failure.

    Raises ``RuntimeError("pypdf-not-installed")`` when pypdf is missing so
    the caller can name the cause rather than report an empty PDF.
    """
    if not data:
        return ""
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:
        raise RuntimeError("pypdf-not-installed") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception:
        return ""
    return "\f".join(pages)


# ---- Cleaning: rendition structure and furniture (reflow is shared) --
#
# GovInfo's GAOREPORTS text renditions (checked live 2026-12-15 against
# GAOREPORTS-HEHS-97-74 and GAOREPORTS-GAO-05-248; trimmed copies are the
# test fixtures under tests/fixtures/gao/) open with an abstract, an
# "Indexing Terms" block and an asterisk notice box, and close with
# "*** End of document. ***". The 1990s format puts a rule line carrying an
# outline tag ("==== COVER", "---- Chapter 0:1") under every heading. The
# 2000s format has a "Contents" page whose first entry is "Letter 1", and
# back-matter headings that share a line with their text ("GAO's
# Mission<TAB>The Government Accountability Office, ...").


_PAGE_MARK = "\x00GAO-PAGE\x00"
_FOLIO = r"(?:\d+|[ivxlcdm]+)"
_PAGE_ONLY_RE = re.compile(r"(?i)^[\[(]?\s*page\s+" + _FOLIO + r"\s*[\])]?$")
_PAGE_FOOTER_RE = re.compile(r"(?i)^page\s+" + _FOLIO + r"\s+GAO[-/]\S+.*$")
_FOOTER_PAGE_LAST_RE = re.compile(r"(?i)^GAO[-/]\S+.*\bpage\s+" + _FOLIO + r"$")
_BARE_NUMBER_RE = re.compile(r"(?i)^GAO[-/][A-Z0-9][A-Z0-9/.\-]*$")
_FILE_NUMBER_RE = re.compile(r"^B-\d{5,6}(?:\.\d+)?$")
_GAO_NUMBER_PREFIX_RE = re.compile(r"(?i)^GAO[-/](?:\d|[A-Z]+-\d|T-)")
_MARKER_RE = re.compile(
    r"(?i)^\[(?:end\s+of\s+(?:section|table|figure|chart|graphic|graph|box|"
    r"appendix|text\s+box)[^\]]*|(?:see|refer\s+to)\s+(?:the\s+)?pdf[^\]]*|"
    r"image[^\]]*|figure\s+omitted[^\]]*)\]\.?$"
)
# Any rule line. A trailing outline tag ("Chapter 0:1", "COVER") is the
# rendition's position marker, not text, so the whole line goes.
_RULE_RE = re.compile(r"^[=_\-*~]{5,}(?:\s*\S.*)?$")
# A rule line that carries an outline tag: the 1990s heading underline.
# "=" opens a division (chapter, appendix, letter), "-" a subdivision.
_TAGGED_RULE_RE = re.compile(r"^([=\-])\1{4,}\s+(\S(?:.*[^=\-\s])?)\s*$")
_BOX_BORDER_RE = re.compile(r"^\*{10,}$")
_BOX_LINE_RE = re.compile(r"^\*\*(?:\s.*)?$")
_BOX_NOTICE_RE = re.compile(r"(?i)\bASCII\s+representation\b")
_END_MARKER_RE = re.compile(r"(?i)^\*{3}\s*End\s+of\s+document\.?\s*\*{3}$")
_LETTERHEAD_RE = re.compile(
    r"(?i)^(?:GAO|(?:United\s+States|U\.S\.)\s+(?:Government\s+Accountability|"
    r"General\s+Accounting)\s+Office(?:,?\s+Washington,?\s+D\.?\s?C\.?\s+20548)?|"
    r"Washington,?\s+D\.?\s?C\.?\s+20548|"
    r"Accountability\s*\*\s*Integrity\s*\*\s*Reliability)$"
)
_CONTENTS_RE = re.compile(r"(?i)^(?:Table\s+of\s+)?Contents$")
_LETTER_RE = re.compile(r"(?i)^Letter$")
_ABBREVIATIONS_RE = re.compile(r"(?i)^(?:Abbreviations(?:\s+and\s+Acronyms)?|Acronyms)$")
# Back-matter headings, matched as line PREFIXES and case-sensitively: the
# 2000s rendition prints the heading and the first line of its text on one
# line, separated by a tab.
_TRAILER_RE = re.compile(
    r"^(?:GAO['’]s\s+Mission|Obtaining\s+Copies\s+of\b|Order\s+by\s+(?:Mail|Phone)\b|"
    r"Ordering\s+Information\b|To\s+Report\s+Fraud,)"
)
_BACK_SECTION = (
    r"(?:GAO\s+Contacts?(?:\s+and\s+Staff\s+Acknowledge?ments?)?|"
    r"Staff\s+Acknowledge?ments?|Major\s+Contributors\s+to\s+This\s+"
    r"(?:Report|Testimony|Briefing)|Related\s+GAO\s+Products|Bibliography)"
)
# The audited agency's letter on the draft, reprinted as an appendix: another
# author's prose. 1990s: "COMMENTS FROM THE DEPARTMENT OF ..." above a tagged
# rule; 2000s: "Appendix II: Comments from the Social Security Administration".
_COMMENTS_SECTION = r"Comments\s+from\s+\S.*"
# Sections dropped in the 1990s format: the heading block above a tagged rule.
_RULED_DROP_RE = re.compile(
    r"(?i)^(?:Cover|Abbreviations|" + _BACK_SECTION + r"|" + _COMMENTS_SECTION + r")$"
)
# Back-matter section headings in the 2000s format (whole line). A comment
# letter counts only with its "Appendix N:" prefix, so a body line that opens
# with "Comments from" is not taken for a heading.
_BACK_HEADING_RE = re.compile(
    r"(?i)^(?:(?:Appendix\s+[IVXLC]+:\s*)?" + _BACK_SECTION
    + r"|Appendix\s+[IVXLC]+:\s*" + _COMMENTS_SECTION + r")$"
)
# It ends a dropped section and is never a signature, so it errs wide:
# "Appendix III:" alone on its line (a heading wrapped after its colon) counts.
_APPENDIX_HEADING_RE = re.compile(r"^(?:Appendix|APPENDIX)\s+[IVXLC]+:(?:\s|$)")
_COPYRIGHT_RE = re.compile(
    r"(?i)^This\s+is\s+a\s+work\s+of\s+the\s+U\.\s?S\.\s+government\s+and\s+is\s+"
    r"not\s+subject\s+to\s+copyright"
)
# The letter's closing paragraph names staff and their phone numbers
# ("If you or your staff have any questions concerning this report, please
# call me at ..."). Any paragraph with a phone number or email address goes
# too.
_CONTACT_RE = re.compile(
    r"(?is)\bquestions\b.{0,120}?\b(?:this|the)\s+(?:report|letter|briefing|"
    r"testimony|statement)\b.{0,200}?\b(?:call|contact|reach)\s+me\b"
)
_PHONE_RE = re.compile(r"\(\d{3}\)\s*\d{3}[-\s]\d{4}\b|\b\d{3}[-.]\d{3}[-.]\d{4}\b")
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_SIGNOFF_RE = re.compile(
    r"(?i)^(?:sincerely(?:\s+yours)?|respectfully(?:\s+yours)?|very\s+truly\s+yours),?$"
)
# GAO text renditions print bullets as a lowercase "o". The shared reflow
# breaks before glyph bullets only, so the "o" is rewritten to one.
_GAO_BULLET_RE = re.compile(r"^\s*o\s+(?=\S)")
# A footnote's first line at the foot of a page: "1 See the source ...".
_FOOTNOTE_START_RE = re.compile(r"^(\d{1,3})\s+[A-Z\"“'(]")
# The body's reference to a footnote: its number glued to punctuation that
# follows a lowercase letter, a closing quote or bracket, or a four-digit
# year, with the next sentence or the end of the page after it ("estimates.1
# Officials", "September 2004.2"). A label such as "table II.12" or "figure
# A.3", a decimal ("2.5", "$1.50"), or a number the sentence runs on past is
# not one.
_FOOTNOTE_REF_LEAD = r"(?:[a-z\"'”’)\]]|(?<!\d)\d{4})[.,;:!?\"'”’)\]]+"
_FOOTNOTE_REF_TAIL = r"(?=\s+[^a-z\s]|\s*$)"

FRONT_SEARCH_LINES = 600   # the notice box sits under the abstract and index terms
BOX_MAX_LINES = 40
COVER_MAX_LINES = 120      # cover page between the notice box and "Contents"
ABBREV_MAX_LINE = 90
ABBREV_MAX_ENTRIES = 150
SIGNATURE_MAX_LINES = 4
# A run of lines this long or shorter is a paragraph. A longer run is a PDF
# page (pypdf keeps no blank lines), so it loses only the lines that match.
CONTACT_BLOCK_MAX_LINES = 12
FOOTNOTE_MAX_CONTINUATION = 8   # wrapped or blank lines between two footnotes


def _blank(line: str) -> bool:
    return line == _PAGE_MARK or not line.strip()


def _number_variants(numbers: list[str]) -> set[str]:
    out: set[str] = set()
    for n in numbers:
        core = _number_core(n)
        if len(core) >= 5:
            out.update({core, f"GAO-{core}", f"GAO/{core}"})
    return out


def _replace_ranges(lines: list[str], ranges: list[tuple[int, int]]) -> list[str]:
    """Replace each ``[start, end)`` range with one page mark."""
    out: list[str] = []
    pos = 0
    for start, end in sorted(ranges):
        if start < pos:
            start = pos
        if start >= end:
            continue
        out.extend(lines[pos:start])
        out.append(_PAGE_MARK)
        pos = end
    out.extend(lines[pos:])
    return out


def _drop_front_matter(lines: list[str]) -> tuple[list[str], dict[str, Any]]:
    """Cut the abstract, the "Indexing Terms" block and the notice box: every
    line through the closing border of the box that holds GovInfo's "This
    file contains an ASCII representation" notice."""
    n = len(lines)
    i = 0
    while i < min(n, FRONT_SEARCH_LINES):
        if _BOX_BORDER_RE.match(lines[i].strip()):
            close = next((j for j in range(i + 1, min(n, i + BOX_MAX_LINES))
                          if _BOX_BORDER_RE.match(lines[j].strip())), None)
            if close is None:
                break
            if any(_BOX_NOTICE_RE.search(line) for line in lines[i + 1:close]):
                return lines[close + 1:], {
                    "front_matter_status": "dropped_through_box",
                    "front_matter_lines_dropped": close + 1,
                }
            i = close
        i += 1
    return lines, {"front_matter_status": "absent", "front_matter_lines_dropped": 0}


def _trim_trailer(lines: list[str]) -> tuple[list[str], bool]:
    """Cut GAO back matter ("GAO's Mission", ordering and fraud-hotline
    blocks), matched as a line prefix in the last 25% of the text."""
    idx = next((i for i in range(int(len(lines) * 0.75), len(lines))
                if _TRAILER_RE.match(lines[i].strip())), None)
    if idx is None:
        return lines, False
    return lines[:idx], True


def _ruled_headings(lines: list[str]) -> list[tuple[int, str, str]]:
    """``(heading_start, level, heading_text)`` for each tagged rule line.

    The heading is the run of up to four non-blank lines directly above the
    rule ("GAO CONTACTS AND STAFF" / "ACKNOWLEDGMENTS").
    """
    out = []
    for r, line in enumerate(lines):
        m = _TAGGED_RULE_RE.match(line.strip())
        if not m:
            continue
        start = r
        while (start > 0 and r - start < 4 and not _blank(lines[start - 1])
               and not _RULE_RE.match(lines[start - 1].strip())):
            start -= 1
        heading = " ".join(lines[k].strip() for k in range(start, r))
        out.append((start, m.group(1), heading))
    return out


def _back_heading_lines(lines: list[str], i: int) -> int:
    """How many lines (1 or 2) the 2000s back-matter heading at ``lines[i]``
    takes, else 0. A heading may wrap onto the next line ("Appendix II:
    Comments from" / "the Social Security Administration")."""
    s = lines[i].strip()
    if _BACK_HEADING_RE.match(s):
        return 1
    if (i + 1 < len(lines) and not _blank(lines[i + 1])
            and _BACK_HEADING_RE.match(f"{s} {lines[i + 1].strip()}")):
        return 2
    return 0


def _drop_sections(lines: list[str], *, contents_kept: bool) -> tuple[list[str], list[str]]:
    """Drop the cover, abbreviations and back-matter sections: agency comment
    letters, GAO contacts and staff acknowledgments, bibliography, related
    GAO products.

    1990s format: a section runs from its heading to the next heading of the
    same or a higher level. A cover or abbreviations section with no later
    heading is kept rather than run to the end of the text. 2000s format
    (no tagged rules): a back-matter heading anywhere in the text runs to the
    next ``Appendix N:`` (or ``APPENDIX N:``) or back-matter heading, else to
    the end. The contents page, which lists the appendices, is dropped
    before this step. When it was kept instead (``contents_kept``: no
    recognized end), a listed appendix cannot be told from the appendix
    itself, so the 2000s scan does not run and the back matter stays.
    """
    dropped: list[str] = []
    ranges: list[tuple[int, int]] = []
    heads = _ruled_headings(lines)
    if heads:
        for idx, (start, level, heading) in enumerate(heads):
            if not _RULED_DROP_RE.match(heading):
                continue
            end = next((s for s, lvl, _h in heads[idx + 1:]
                        if level == "-" or lvl == "="), None)
            if end is None:
                if heading.lower() in ("cover", "abbreviations"):
                    continue
                end = len(lines)
            ranges.append((start, end))
            dropped.append(heading.lower())
    elif not contents_kept:
        i = 0
        while i < len(lines):
            size = _back_heading_lines(lines, i)
            if not size:
                i += 1
                continue
            j = i + size
            while j < len(lines) and not (
                    _APPENDIX_HEADING_RE.match(lines[j].strip())
                    or _back_heading_lines(lines, j)):
                j += 1
            ranges.append((i, j))
            dropped.append(" ".join(line.strip() for line in lines[i:i + size]).lower())
            i = j
    return _replace_ranges(lines, ranges), dropped


def _first_index(lines: list[str], pattern: re.Pattern[str], start: int, stop: int) -> int | None:
    for i in range(max(0, start), min(len(lines), stop)):
        if pattern.match(lines[i].strip()):
            return i
    return None


def _contents_end(line: str) -> bool:
    s = line.strip()
    return bool(_ABBREVIATIONS_RE.match(s) or _LETTER_RE.match(s)
                or (s != "GAO" and _LETTERHEAD_RE.match(s)))


def _drop_contents(lines: list[str], front_cut: bool) -> tuple[list[str], str, int]:
    """Drop a front table of contents. It ends at the abbreviations heading,
    the letterhead or a bare ``Letter`` heading (the 2000s contents list
    "Letter 1", so a bare "Letter" never appears there).

    When the notice box was cut, the lines between it and "Contents" are the
    cover page, with any Highlights page, and go too. A Highlights page
    anywhere else is kept. Returns ``(lines, status, cover_lines_dropped)``.
    """
    n = len(lines)
    start = _first_index(lines, _CONTENTS_RE, 0, int(n * 0.4) + 1)
    if start is None:
        return lines, "absent", 0
    end = next((i for i in range(start + 1, min(n, start + 400))
                if _contents_end(lines[i])), None)
    if end is None:
        return lines, "unbounded_retained", 0
    head = lines[:start]
    cover = 0
    if front_cut and start <= COVER_MAX_LINES:
        cover = sum(1 for line in head if not _blank(line))
        head = []
    return head + [_PAGE_MARK] + lines[end:], "dropped", cover


def _abbreviation_entry(line: str) -> bool:
    """A list line that opens with an abbreviation, a token with at least two
    capitals ("SSA", "DoD", "U.S.C."), and goes on in mixed case. "Letter",
    a letterhead or an all-capitals heading is not an entry."""
    parts = line.split(None, 1)
    return (len(parts) == 2 and len(line.strip()) <= ABBREV_MAX_LINE
            and sum(c.isupper() for c in parts[0]) >= 2
            and any(c.islower() for c in parts[1]))


def _drop_abbreviations(lines: list[str]) -> tuple[list[str], int]:
    """Drop an "Abbreviations" heading and the entries under it. The list
    ends at its first line that is not an entry, so a letter that follows
    with no blank line between (PDF text) stays."""
    n = len(lines)
    idx = _first_index(lines, _ABBREVIATIONS_RE, 0, int(n * 0.5) + 1)
    if idx is None:
        return lines, 0
    j = idx + 1
    while j < n and (_blank(lines[j]) or _RULE_RE.match(lines[j].strip())):
        j += 1
    k = j
    while k < n and _abbreviation_entry(lines[k]):
        k += 1
    if k == j or k - j > ABBREV_MAX_ENTRIES:
        return lines, 0
    return lines[:idx] + [_PAGE_MARK] + lines[k:], k - j


def _blocks(lines: list[str]) -> list[tuple[int, int]]:
    """``[start, end)`` of each run of non-blank lines."""
    out = []
    i = 0
    while i < len(lines):
        if _blank(lines[i]):
            i += 1
            continue
        j = i
        while j < len(lines) and not _blank(lines[j]):
            j += 1
        out.append((i, j))
        i = j
    return out


def _is_signature(block: list[str]) -> bool:
    """A signature block: one to four short lines, none ending a sentence,
    not a heading (a rule line, ``Appendix N:``, or an all-capitals block)."""
    if not 1 <= len(block) <= SIGNATURE_MAX_LINES:
        return False
    for line in block:
        s = line.strip()
        if (len(s) > 90 or s[-1] in ".?!:;" or _RULE_RE.match(s)
                or _APPENDIX_HEADING_RE.match(s)):
            return False
    letters = "".join(ch for ch in "".join(block) if ch.isalpha())
    return not letters.isupper()


def _lines_touched(parts: list[str], patterns: tuple[re.Pattern[str], ...]) -> set[int]:
    """Indexes of the ``parts`` that a match of any pattern overlaps. The
    parts are matched joined by spaces, so a match may span lines."""
    text = " ".join(parts)
    spans, pos = [], 0
    for part in parts:
        spans.append((pos, pos + len(part)))
        pos += len(part) + 1
    return {k for pattern in patterns for m in pattern.finditer(text)
            for k, (a, b) in enumerate(spans) if a < m.end() and m.start() < b}


def _drop_contacts(lines: list[str]) -> tuple[list[str], dict[str, int]]:
    """Drop staff contact paragraphs and the letter's signature block.

    A paragraph goes when it has a phone number or email address, or is the
    letter's "If you have any questions about this report, please call me"
    close. A run of more than ``CONTACT_BLOCK_MAX_LINES`` lines is not a
    paragraph but a PDF page, so only the lines a match touches go. After
    the close, a sign-off ("Sincerely yours,") and the signature block that
    follows it go too.
    """
    stats = {"contact_paragraphs_dropped": 0, "contact_lines_dropped": 0,
             "signature_lines_dropped": 0}
    blocks = _blocks(lines)
    drop: set[int] = set()
    for b, (start, end) in enumerate(blocks):
        parts = [line.strip() for line in lines[start:end]]
        text = " ".join(parts)
        closing = bool(_CONTACT_RE.search(text))
        if not (closing or _PHONE_RE.search(text) or _EMAIL_RE.search(text)):
            continue
        if end - start <= CONTACT_BLOCK_MAX_LINES:
            drop.update(range(start, end))
            stats["contact_paragraphs_dropped"] += 1
        else:
            touched = _lines_touched(parts, (_CONTACT_RE, _PHONE_RE, _EMAIL_RE))
            drop.update(start + k for k in touched)
            stats["contact_lines_dropped"] += len(touched)
        nxt = b + 1
        if nxt < len(blocks) and all(
                _SIGNOFF_RE.match(line.strip()) for line in lines[slice(*blocks[nxt])]):
            closing = True
            drop.update(range(*blocks[nxt]))
            stats["signature_lines_dropped"] += blocks[nxt][1] - blocks[nxt][0]
            nxt += 1
        if closing and nxt < len(blocks) and _is_signature(lines[slice(*blocks[nxt])]):
            drop.update(range(*blocks[nxt]))
            stats["signature_lines_dropped"] += blocks[nxt][1] - blocks[nxt][0]
    return ["" if i in drop else line for i, line in enumerate(lines)], stats


def _pop_footnotes(out: list[str], page_start: int) -> int:
    """Drop the footnote block that ends the page ``out[page_start:]`` (the
    lines above a page footer) and return how many lines went.

    Walking up, footnote starts must count down by one ("2 ...", above it
    "1 ..."), with at most ``FOOTNOTE_MAX_CONTINUATION`` wrapped or blank
    lines between two. The cut begins at the earliest start whose number the
    page above it cites, so a body line that opens with a number stays
    unless the page cites that number. The walk is the CRS legacy route's.
    The citation must have the reference's own shape (``_FOOTNOTE_REF_LEAD``,
    ``_FOOTNOTE_REF_TAIL``), so a numbered label such as "table II.12" is no
    evidence.
    """
    starts: list[tuple[int, int]] = []
    expected: int | None = None
    pending, i = 0, len(out)
    while i > page_start and pending <= FOOTNOTE_MAX_CONTINUATION:
        i -= 1
        m = _FOOTNOTE_START_RE.match(out[i].strip())
        if m and (expected is None or int(m.group(1)) == expected):
            starts.append((i, int(m.group(1))))
            expected, pending = int(m.group(1)) - 1, 0
            if expected < 1:
                break
        else:
            pending += 1
    for cut, n in reversed(starts):
        if re.search(_FOOTNOTE_REF_LEAD + str(n) + _FOOTNOTE_REF_TAIL,
                     " ".join(out[page_start:cut])):
            dropped = sum(1 for line in out[cut:] if not _blank(line))
            del out[cut:]
            return dropped
    return 0


def _drop_furniture(lines: list[str], numbers: list[str]) -> tuple[list[str], dict[str, int]]:
    """Replace page furniture with blanks or page marks; count what went. A
    page footer takes the page's cited footnotes with it."""
    stats = {"furniture_lines_dropped": 0, "running_head_lines_dropped": 0,
             "footnote_lines_dropped": 0}
    variants = _number_variants(numbers)

    def head_candidate(s: str) -> bool:
        if not s or len(s) > 120:
            return False
        upper = s.upper()
        return bool(_GAO_NUMBER_PREFIX_RE.match(s)) or any(v in upper for v in variants)

    counts = Counter(s for s in (ln.strip() for ln in lines) if head_candidate(s))
    out: list[str] = []
    page_start = 0  # where the current page begins in ``out``
    for line in lines:
        s = line.strip()
        if line == _PAGE_MARK:
            out.append(line)
            page_start = len(out)
            continue
        if not s:
            out.append("")
            continue
        if (_PAGE_ONLY_RE.match(s) or _PAGE_FOOTER_RE.match(s)
                or _FOOTER_PAGE_LAST_RE.match(s)):
            stats["furniture_lines_dropped"] += 1
            stats["footnote_lines_dropped"] += _pop_footnotes(out, page_start)
            out.append(_PAGE_MARK)
            page_start = len(out)
            continue
        if head_candidate(s) and counts[s] >= 2:
            stats["running_head_lines_dropped"] += 1
            out.append(_PAGE_MARK)
            page_start = len(out)
            continue
        if (_BARE_NUMBER_RE.match(s) or _FILE_NUMBER_RE.match(s)
                or _MARKER_RE.match(s) or _LETTERHEAD_RE.match(s)
                or _END_MARKER_RE.match(s) or _BOX_LINE_RE.match(s)
                or _RULE_RE.match(s)):
            stats["furniture_lines_dropped"] += 1
            out.append("")
            continue
        out.append(line.rstrip())
    return out, stats


def clean_gao_text(raw: str, numbers: list[str], *, wrapped: bool = True) -> CleanResult:
    """Strip the rendition's front and back matter and page furniture, then
    reflow with the shared ``acquisition_core.reflow_hard_wraps``.

    Steps, in order: the abstract, index terms and notice box; the trailer
    ("GAO's Mission" onward); the contents page, which lists the appendices
    and so goes before them; cover, abbreviations and back-matter sections;
    the abbreviations list; staff contact paragraphs and the signature; then
    footnotes above a page footer, rule lines, folios, running heads and
    markers.

    A page break reaches the reflow as a blank line, which it bridges only
    when the sentence plainly runs on. ``wrapped=False`` (structured HTML,
    one paragraph per line) puts a blank line after every line before the
    steps run, so each paragraph is its own block and the reflow joins lines
    only across such a run-on.
    """
    text = raw.replace("\r\n", "\n").replace("\r", "\n").expandtabs(8)
    text = text.replace("\f", "\n" + _PAGE_MARK + "\n")
    if not wrapped:
        text = re.sub(r"\n+", "\n\n", text)
    lines = text.split("\n")
    lines, stats = _drop_front_matter(lines)
    lines, stats["trailer_trimmed"] = _trim_trailer(lines)
    lines, stats["contents_status"], stats["cover_lines_dropped"] = _drop_contents(
        lines, front_cut=stats["front_matter_status"] == "dropped_through_box")
    lines, stats["sections_dropped"] = _drop_sections(
        lines, contents_kept=stats["contents_status"] == "unbounded_retained")
    lines, stats["abbreviation_lines_dropped"] = _drop_abbreviations(lines)
    lines, contact = _drop_contacts(lines)
    stats.update(contact)
    lines, furniture = _drop_furniture(lines, numbers)
    stats.update(furniture)
    body = "\n".join(
        "" if line == _PAGE_MARK else _GAO_BULLET_RE.sub("• ", line) for line in lines
    )
    paragraphs = [p for p in ac.reflow_hard_wraps(body).split("\n\n") if p.strip()]
    kept = [p for p in paragraphs if not _COPYRIGHT_RE.match(p)]
    stats["copyright_notice_dropped"] = len(paragraphs) - len(kept)
    return CleanResult(text="\n\n".join(kept).strip(), stats=stats)


# ---- Discovery ----------------------------------------------------


def year_windows(since: _dt.date, until: _dt.date) -> list[tuple[int, _dt.date, _dt.date]]:
    return [
        (y, max(since, _dt.date(y, 1, 1)), min(until, _dt.date(y, 12, 31)))
        for y in range(since.year, until.year + 1)
    ]


def iter_year_packages(
    options: ProcessOptions, fetcher: ac.Fetcher, year: int,
    start: _dt.date, end: _dt.date,
    on_error: Callable[[str, str], None] | None = None,
    guard: FetchGuard | None = None,
) -> Iterator[PackageRef]:
    url = _published_url(_govinfo_date(start), _govinfo_date(end))
    for pkg in _iter_pages(url, fetcher, options.api_key, "packages", on_error, guard):
        package_id = str(pkg.get("packageId") or "").strip()
        # Malformed, or outside the collection: never fetched or emitted.
        if not re.fullmatch(re.escape(PACKAGE_PREFIX) + r"[A-Za-z0-9._\-]+", package_id):
            continue
        yield PackageRef(
            package_id=package_id,
            title=str(pkg.get("title") or "").strip(),
            date=ac.parse_iso_date(pkg.get("dateIssued")),
            selection_year=year,
            numbers=(report_number_from_package(package_id),),
            type_fields=_string_values(pkg, TYPE_FIELD_KEYS),
        )


# ---- Fetch one report ---------------------------------------------


@dataclass
class FetchedReport:
    ref: PackageRef
    title: str
    numbers: tuple[str, ...]
    product: ProductClass
    rendition: Rendition | None = None
    failure: str = ""


def _fetch_json(
    url: str, fetcher: ac.Fetcher, key: str, guard: FetchGuard,
) -> tuple[dict[str, Any] | None, ac.FetchResult | None]:
    """``(json_object_or_None, result)``; result is ``None`` once stopped."""
    keyed = _keyed(url, key)
    if keyed is None:
        return None, None
    result = guard.fetch(fetcher, keyed)
    if result is None or not result.ok or not result.text:
        return None, result
    try:
        data = json.loads(result.text)
    except json.JSONDecodeError:
        return None, result
    return (data if isinstance(data, dict) else None), result


def fetch_report(
    ref: PackageRef, options: ProcessOptions, fetcher: ac.Fetcher,
    guard: FetchGuard | None = None,
) -> FetchedReport:
    """Summary -> classify again -> text rendition, else PDF fallback.

    When the summary request itself was rate-limited, refused or failed
    upstream, the fallbacks are skipped: they would hit the same limit. A
    summary that answered but is not a JSON object with a title cannot show
    testimony or correspondence, so the package is refused too; only a
    missing summary (404) goes on to the granule route. Either way the
    report comes back with ``failure`` set and no rendition.
    """
    guard = guard if guard is not None else FetchGuard()
    key = options.api_key
    summary_obj, summary_result = _fetch_json(
        _summary_url(ref.package_id), fetcher, key, guard)
    failure = ""
    if _unavailable(summary_result):
        failure = ("summary-unavailable:"
                   f"{'stopped' if summary_result is None else summary_result.status}")
    elif summary_result.status != 404 and not (
            summary_obj and isinstance(summary_obj.get("title"), str)
            and summary_obj["title"].strip()):
        failure = f"summary-invalid:{summary_result.status}"
    if failure:
        return FetchedReport(ref=ref, title=ref.title, numbers=ref.numbers,
                             product=classify_product(ref.numbers, ref.title,
                                                      ref.type_fields),
                             failure=failure)
    summary = summary_obj or {}
    title = str(summary.get("title") or "").strip() or ref.title
    numbers = tuple(dict.fromkeys(ref.numbers + _string_values(summary, NUMBER_FIELD_KEYS)))
    types = tuple(dict.fromkeys(ref.type_fields + _string_values(summary, TYPE_FIELD_KEYS)))
    product = classify_product(numbers, title, types)
    report = FetchedReport(ref=ref, title=title, numbers=numbers, product=product)
    if product.excluded:
        return report

    download = summary.get("download") if isinstance(summary.get("download"), dict) else {}
    text_urls = [download[k] for k in TEXT_LINK_KEYS
                 if isinstance(download.get(k), str) and _on_api_host(download[k])]
    pdf_urls = [download[k] for k in PDF_LINK_KEYS
                if isinstance(download.get(k), str) and _on_api_host(download[k])]
    if not text_urls:
        for gran in _iter_pages(_granules_url(ref.package_id), fetcher, key,
                                "granules", guard=guard):
            gid = str(gran.get("granuleId") or "").strip()
            if gid and re.fullmatch(r"[A-Za-z0-9._\-]+", gid):
                text_urls.append(_granule_content_url(ref.package_id, gid))
                break
        text_urls.append(_package_content_url(ref.package_id, "htm"))
    if not pdf_urls:
        pdf_urls.append(_package_content_url(ref.package_id, "pdf"))

    reasons: list[str] = []
    for url in dict.fromkeys(text_urls):
        keyed = _keyed(url, key)
        if keyed is None:
            continue
        result = guard.fetch(fetcher, keyed)
        if result is None:
            break
        if not result.ok or not result.text:
            reasons.append(f"text-fetch-failed:{result.status}")
            if guard.stopped:
                break
            continue
        text, wrapped = rendition_text(result.text)
        if len(text.strip()) < MIN_RENDITION_CHARS:
            reasons.append("text-rendition-empty")
            continue
        kind = "htm" if _HTML_SNIFF_RE.search(result.text[:8192]) else "txt"
        report.rendition = Rendition(
            text=text, kind=kind, locator=ac.url_without_query(url), wrapped=wrapped,
            decoded_sha256=hashlib.sha256(result.text.encode("utf-8")).hexdigest(),
        )
        return report
    for url in dict.fromkeys(pdf_urls):
        keyed = _keyed(url, key)
        if keyed is None or guard.stopped:
            continue
        # The bytes fetch reports no status, so it cannot feed the guard.
        data = fetcher.fetch_bytes(keyed)
        if not data:
            reasons.append("pdf-fetch-failed")
            continue
        try:
            text = pdf_text(data)
        except RuntimeError as exc:
            reasons.append(str(exc))
            continue
        if len(text.strip()) < MIN_RENDITION_CHARS:
            reasons.append("pdf-text-layer-empty")
            continue
        report.rendition = Rendition(
            text=text, kind="pdf", locator=ac.url_without_query(url), wrapped=True,
            decoded_sha256=hashlib.sha256(data).hexdigest(),
            fallback_reason=";".join(reasons) or "no-text-rendition",
        )
        return report
    if guard.stopped:
        reasons.append("run-stopped")
    report.failure = ";".join(reasons) or "no-rendition"
    return report


# ---- Resume state -------------------------------------------------


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Tolerant JSONL reader: a torn trailing line is ignored."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


@dataclass
class PriorState:
    sidecars: dict[str, tuple[Path, dict[str, Any]]] = field(default_factory=dict)
    by_year: Counter = field(default_factory=Counter)


def load_prior_state(options: ProcessOptions) -> PriorState:
    state = PriorState()
    if not options.output_dir.exists():
        return state
    for meta_path in sorted(options.output_dir.glob("*.meta.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        pid = meta.get("govinfo_package_id") if isinstance(meta, dict) else None
        txt = meta_path.with_name(meta_path.name[: -len(".meta.json")] + ".txt")
        if not isinstance(pid, str) or not txt.exists() or pid in state.sidecars:
            continue
        state.sidecars[pid] = (meta_path, meta)
        year = meta.get("selection_year")
        if isinstance(year, int):
            state.by_year[year] += 1
    return state


def repair_manifest(options: ProcessOptions, state: PriorState, summary: ac.RunSummary) -> int:
    """Append a manifest row for any sidecar whose package has none.

    Covers a kill between the atomic piece write and the manifest append,
    or during the append: a final row cut off without its newline is
    dropped first (``ac.end_manifest_on_newline``), so no row is appended
    onto its bytes. Rows are rebuilt from the sidecar plus the current run's
    options. A row is matched by ``source_id`` (the GovInfo package id),
    which no other acquirer writes in that form.
    """
    ac.end_manifest_on_newline(options.manifest_path)
    present = {
        row.get("source_id") for row in _read_jsonl(options.manifest_path)
        if isinstance(row.get("source_id"), str)
    }
    repaired = 0
    for pid, (meta_path, meta) in state.sidecars.items():
        if pid in present:
            continue
        txt = meta_path.with_name(meta_path.name[: -len(".meta.json")] + ".txt")
        try:
            cleaned = txt.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        piece = ac.AcquiredPiece(
            title=str(meta.get("title") or pid), author=str(meta.get("author") or ""),
            persona=options.persona, register=options.register,
            date_written=ac.parse_iso_date(meta.get("date_written")),
            source_url=str(meta.get("source_url") or ""), cleaned_text=cleaned,
            raw_byte_length=int(meta.get("raw_byte_length") or 0),
            preprocessing_meta=meta.get("preprocessing") or {},
            acquired_via=str(meta.get("scraper") or options.acquired_via),
            consent_status=options.consent_status, era=options.era,
            register_match=options.register_match, topic_match=options.topic_match,
            impostor_for=list(options.impostor_for),
        )
        _append_manifest(piece, txt, pid, options)
        repaired += 1
        summary.log_skip(reason="manifest-repaired", url=str(meta.get("source_url") or pid))
        sys.stderr.write(f"  repaired manifest row for {txt.name}\n")
    return repaired


def _append_manifest(piece: ac.AcquiredPiece, text_path: Path, package_id: str,
                     options: ProcessOptions) -> None:
    entry = ac.compose_manifest_entry(
        piece, text_path=text_path,
        manifest_relative_to=options.manifest_path.parent,
        language_status="unknown",
        # ``source`` stays the provenance URL compose_manifest_entry sets, as
        # for every other acquirer; ``persona`` names the GAO pool.
        extra={"source_id": package_id},
    )
    ac.append_manifest_entry(options.manifest_path, entry, fsync=True)


# ---- Per-report processing ----------------------------------------


def gao_author(date: _dt.date | None) -> str:
    if date is not None and date < GAO_RENAME_DATE:
        return AUTHOR_BEFORE_RENAME
    return AUTHOR_AFTER_RENAME


def process_report(
    report: FetchedReport, options: ProcessOptions, summary: ac.RunSummary,
) -> tuple[Optional[ac.AcquiredPiece], CleanResult]:
    """Clean -> over-cleaning guard -> preprocess -> word floor -> dedupe.
    Returns (piece, clean); the piece is ``None`` when the report is refused
    (logged as a skip)."""
    rendition = report.rendition
    assert rendition is not None
    locator = rendition.locator
    clean = clean_gao_text(rendition.text, list(report.numbers), wrapped=rendition.wrapped)
    over_cleaned = ac.over_cleaning(rendition.text, clean.text)
    if over_cleaned:
        summary.skipped_parse_error += 1
        summary.log_skip(reason="over-cleaned", url=locator, detail=over_cleaned)
        return None, clean
    if len(clean.text) < MIN_RENDITION_CHARS:
        summary.skipped_parse_error += 1
        summary.log_skip(reason="empty-body", url=locator, detail=f"len={len(clean.text)}")
        return None, clean
    cleaned, prep_meta = ac.preprocess_text(
        clean.text, rules=options.strip_rules,
        allow_non_prose=options.allow_non_prose,
        strip_aggressive=options.strip_aggressive,
    )
    if not cleaned or len(cleaned.strip()) < MIN_RENDITION_CHARS:
        summary.skipped_parse_error += 1
        summary.log_skip(reason="empty-after-preprocess", url=locator,
                         detail=f"clean={len(cleaned or '')}")
        return None, clean
    words = len(re.findall(r"\S+", cleaned))
    if words < options.min_words:
        summary.skipped_filtered += 1
        summary.log_skip(reason="below-min-words", url=locator,
                         detail=f"words={words} < {options.min_words}")
        return None, clean
    piece = ac.AcquiredPiece(
        title=report.title or report_number_from_package(report.ref.package_id),
        author=options.author or gao_author(report.ref.date),
        persona=options.persona, register=options.register,
        date_written=report.ref.date, source_url=locator, cleaned_text=cleaned,
        raw_byte_length=len(rendition.text.encode("utf-8")),
        preprocessing_meta=prep_meta, acquired_via=options.acquired_via,
        consent_status=options.consent_status, era=options.era,
        register_match=options.register_match, topic_match=options.topic_match,
        impostor_for=list(options.impostor_for),
    )
    existing = ac.content_hash_already_present(piece.content_hash, options.output_dir)
    if existing is not None:
        summary.skipped_duplicate += 1
        summary.log_skip(reason="duplicate-hash", url=locator, detail=existing.name)
        return None, clean
    summary.record_strip_meta(prep_meta)
    summary.total_cleaned_words += piece.word_count
    return piece, clean


def _remove_orphan_text(piece: ac.AcquiredPiece, output_dir: Path) -> bool:
    """Remove this piece's own text file when it has no sidecar.

    ``write_piece`` publishes the text before the sidecar. A kill between
    the two leaves a text file that resume cannot see (resume reads
    sidecars), and the rewrite would land beside it under a suffixed name.
    Only a file holding exactly this piece's bytes, at its plain stem, is
    removed.
    """
    stem = piece.filename_stem()
    text_path = output_dir / f"{stem}.txt"
    if not text_path.is_file() or (output_dir / f"{stem}.meta.json").exists():
        return False
    try:
        if text_path.read_bytes() != piece.cleaned_text.encode("utf-8"):
            return False
        text_path.unlink()
    except OSError:
        return False
    return True


def emit_report(
    piece: ac.AcquiredPiece, report: FetchedReport, clean: CleanResult,
    options: ProcessOptions, summary: ac.RunSummary,
) -> None:
    rendition = report.rendition
    assert rendition is not None
    summary.acquired += 1
    if options.dry_run:
        sys.stderr.write(
            f"  [dry-run] would write {piece.filename_stem()} "
            f"({piece.word_count} words, {rendition.kind})\n"
        )
        return
    if _remove_orphan_text(piece, options.output_dir):
        sys.stderr.write(
            f"  replaced an orphaned {piece.filename_stem()}.txt left by an "
            "interrupted write\n"
        )
    text_path, _meta = ac.write_piece(
        piece, output_dir=options.output_dir, scraper_version=SCRAPER_VERSION,
        extra_meta={
            "govinfo_package_id": report.ref.package_id,
            "govinfo_collection": COLLECTION,
            "report_numbers": list(report.numbers),
            "gao_product_type": report.product.kind,
            "selection_year": report.ref.selection_year,
            "rendition": rendition.kind,
            "rendition_fallback_reason": rendition.fallback_reason or None,
            "rendition_decoded_sha256": rendition.decoded_sha256,
            "cleaning": clean.stats,
            "paragraph_qc": ac.paragraph_qc(piece.cleaned_text),
            "rights_review_status": "pending",
            "extraction_completeness_status": "pending_source_review",
        },
    )
    _append_manifest(piece, text_path, report.ref.package_id, options)
    sys.stderr.write(
        f"  acquired {text_path.name} ({piece.word_count} words, {rendition.kind})\n"
    )


# ---- CLI ----------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=TOOL_NAME,
        description=(
            "Acquire GAO reports from GovInfo GAOREPORTS into a private "
            "policy-analysis impostor pool (persona: gao). The API key is read "
            f"from ${API_KEY_ENV}. See "
            "references/acquire-govinfo-gaoreports-boundaries.md."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--persona", default="gao",
                   help="Persona slug for emitted entries (default: gao).")
    p.add_argument("--author", default="",
                   help="Author display name override. Default: U.S. General "
                        "Accounting Office before 2004-07-07, U.S. Government "
                        "Accountability Office after.")
    p.add_argument("--impostor-for", nargs="+", required=True,
                   help="Persona slug(s) this impostor pool serves (required).")
    p.add_argument("--register", default="policy_analysis",
                   help="Manifest register (default: policy_analysis).")
    p.add_argument("--register-match", choices=["high", "medium", "low"], default="high")
    p.add_argument("--topic-match", choices=["high", "medium", "low"], default="medium")
    p.add_argument("--consent-status", default="public_record",
                   choices=["public_record", "cc_licensed", "fair_use_research",
                            "author_consent", "undocumented"],
                   help="Source posture (default: public_record). Does not clear "
                        "third-party material quoted in a report.")
    p.add_argument("--era", default="pre_chatgpt",
                   choices=["pre_chatgpt", "pre_ai_widespread",
                            "post_ai_widespread", "undated"])
    p.add_argument("--since", default=DEFAULT_SINCE,
                   help=f"Inclusive dateIssued lower bound, YYYY-MM-DD (default: {DEFAULT_SINCE}).")
    p.add_argument("--until", default=DEFAULT_UNTIL,
                   help=f"Inclusive dateIssued upper bound, YYYY-MM-DD (default: {DEFAULT_UNTIL}).")
    p.add_argument("--max-items", type=int, default=400,
                   help="Target total reports in the output dir; prior runs count (default: 400).")
    p.add_argument("--per-year", type=int, default=None,
                   help="Fixed cap per calendar year, prior runs counted. "
                        "Default: the remaining target spread over the "
                        "remaining years, so a thin year's shortfall moves "
                        "to the later years.")
    p.add_argument("--min-words", type=int, default=1500,
                   help="Drop reports below this cleaned word count (default: 1500).")
    p.add_argument("--output-dir",
                   help="Default: <baselines>/impostors/<register>/<persona>/.")
    p.add_argument("--emit-manifest",
                   help="Default: <output-dir>/draft_manifest.jsonl.")
    p.add_argument("--out", help="Write summary report here (JSON).")
    p.add_argument("--rate-limit", type=float, default=2.0,
                   help="Seconds between same-host requests (default: 2.0).")
    p.add_argument("--backoff-seconds", type=float, default=DEFAULT_BACKOFF_SECONDS,
                   help="First wait after an HTTP 429, doubled on each "
                        f"consecutive 429 (default: {DEFAULT_BACKOFF_SECONDS:g}).")
    p.add_argument("--max-429", type=int, default=DEFAULT_MAX_429,
                   help="Stop the run after this many consecutive HTTP 429 "
                        f"responses (default: {DEFAULT_MAX_429}).")
    ac.add_user_agent_arg(p)
    p.add_argument("--dry-run", action="store_true",
                   help="Inventory what would be acquired without writing.")
    ac.add_allow_empty_arg(p)
    p.add_argument("--allow-public-output", action="store_true",
                   help="Allow writing outside ai-prose-baselines-private/.")
    p.add_argument("--allow-non-prose", action="store_true",
                   help="Skip preprocessing's corpus-hygiene gate.")
    p.add_argument("--strip-rules",
                   help="Comma-separated subset of preprocessing rules.")
    p.add_argument("--strip-aggressive", action="store_true",
                   help="Also apply aggressive (link/citation) strip rules.")
    return p


def _strict_date(value: str, flag: str) -> _dt.date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"{flag} must be YYYY-MM-DD")
    try:
        return _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{flag} is not a calendar date") from exc


def parse_options(args: argparse.Namespace) -> ProcessOptions:
    """Resolve options. Raises ``ValueError`` on an invalid window."""
    since = _strict_date(args.since, "--since")
    until = _strict_date(args.until, "--until")
    if since > until:
        raise ValueError("--since is after --until")
    # The cutoff is the shared era band's, so a row labelled pre_chatgpt is
    # always dated inside that band.
    if args.era == "pre_chatgpt" and ac.era_from_date(until) != "pre_chatgpt":
        raise ValueError(
            f"--until {until} is outside the pre_chatgpt era band "
            "(acquisition_core.era_from_date)"
        )
    if args.max_items < 1 or (args.per_year is not None and args.per_year < 1):
        raise ValueError("--max-items and --per-year must be positive")
    if args.max_429 < 1 or args.backoff_seconds < 0:
        raise ValueError("--max-429 must be positive and --backoff-seconds non-negative")
    if args.output_dir:
        output_dir = Path(args.output_dir).expanduser()
    else:
        output_dir = ac.default_output_dir(register=args.register, author_slug=args.persona)
    manifest_path = (Path(args.emit_manifest).expanduser() if args.emit_manifest
                     else output_dir / "draft_manifest.jsonl")
    return ProcessOptions(
        persona=args.persona, author=args.author,
        impostor_for=list(args.impostor_for or []), register=args.register,
        register_match=args.register_match, topic_match=args.topic_match,
        consent_status=args.consent_status, era=args.era,
        since=since, until=until,
        api_key=os.environ.get(API_KEY_ENV) or DEMO_KEY,
        output_dir=output_dir, manifest_path=manifest_path,
        max_items=args.max_items, per_year=args.per_year,
        min_words=args.min_words, dry_run=args.dry_run,
        allow_non_prose=args.allow_non_prose, strip_rules=args.strip_rules,
        strip_aggressive=args.strip_aggressive,
        acquired_via=f"{TOOL_NAME}_{_dt.date.today().isoformat()}",
        max_429=args.max_429, backoff_seconds=args.backoff_seconds,
    )


def year_cap(options: ProcessOptions, years_left: int, earlier: int) -> int:
    """Cap for the current year: ``--per-year`` when given, else the target
    left after ``earlier`` reports (the window's earlier years, plus any from
    outside the window) spread over the remaining years, this one included,
    so a thin year's shortfall moves forward. A year whose listing failed is
    not thin: ``run`` counts its whole share as placed, so the later years
    do not take it. The counts come from the output directory, so a rerun
    allocates as one uninterrupted run would: the failed year gets its share
    back, not an earlier or a later year."""
    if options.per_year:
        return options.per_year
    return math.ceil(max(0, options.max_items - earlier) / max(1, years_left))


def run(args: argparse.Namespace, fetcher: ac.Fetcher | None = None) -> int:
    """Top-level driver."""
    try:
        options = parse_options(args)
    except ValueError as exc:
        sys.stderr.write(f"{TOOL_NAME}: {exc}\n")
        raise SystemExit(2)

    paths = [options.output_dir, options.manifest_path]
    if args.out:
        paths.append(Path(args.out).expanduser())
    ac.check_output_privacy(paths, allow_public=args.allow_public_output, tool=TOOL_NAME)

    if options.api_key == DEMO_KEY:
        sys.stderr.write(
            f"  note: {API_KEY_ENV} is unset; using the rate-limited DEMO_KEY.\n"
        )
    if fetcher is None:
        fetcher = ac.make_requests_fetcher(
            version=SCRAPER_VERSION, rate_limit_seconds=args.rate_limit,
            user_agent=getattr(args, "user_agent", None) or None,
        )
    summary = ac.RunSummary(
        draft_manifest_path=str(options.manifest_path) if not options.dry_run else None,
        output_dir=str(options.output_dir),
    )
    state = load_prior_state(options)
    if not options.dry_run:
        repair_manifest(options, state, summary)

    windows = year_windows(options.since, options.until)
    total = len(state.sidecars)
    # Reports already placed when a year's cap is set: those from outside
    # the window now, then each finished year's count.
    earlier = total - sum(state.by_year.get(year, 0) for year, _s, _e in windows)
    guard = FetchGuard(max_429=options.max_429, backoff_seconds=options.backoff_seconds)
    listing_failures: list[str] = []
    cap_met = False   # a year already full is done work, like an already-acquired skip
    sys.stderr.write(
        f"Acquiring GAO reports {options.since}..{options.until} into "
        f"{options.output_dir}\n  per-year cap "
        f"{options.per_year or 'remaining target / remaining years'}, "
        f"target {options.max_items}, already present {total}\n"
    )

    def listing_error(reason: str, url: str) -> None:
        summary.skipped_network_error += 1
        summary.log_skip(reason=reason, url=url)
        listing_failures.append(f"{reason} {url}")
        sys.stderr.write(f"  {reason}: {url}\n")

    for index, (year, start, end) in enumerate(windows):
        if total >= options.max_items or guard.stopped:
            break
        year_count = state.by_year.get(year, 0)
        per_year = year_cap(options, len(windows) - index, earlier)
        if year_count >= per_year:
            sys.stderr.write(f"  {year}: cap already met ({year_count})\n")
            cap_met = True
            earlier += year_count
            continue
        acquired_before = summary.acquired
        failures_before = len(listing_failures)
        for ref in iter_year_packages(options, fetcher, year, start, end,
                                      listing_error, guard):
            if guard.stopped:
                break
            display = _package_content_url(ref.package_id, "summary")
            if ref.date and not (options.since <= ref.date <= options.until):
                summary.skipped_filtered += 1
                summary.log_skip(reason="outside-window", url=display)
                continue
            product = classify_product(ref.numbers, ref.title, ref.type_fields)
            if product.excluded:
                summary.skipped_filtered += 1
                summary.log_skip(reason=f"excluded-{product.kind}", url=display,
                                 detail=product.evidence)
                continue
            if ref.package_id in state.sidecars:
                summary.skipped_duplicate += 1
                summary.log_skip(reason="already-acquired", url=display)
                continue
            try:
                report = fetch_report(ref, options, fetcher, guard)
            except Exception as exc:  # noqa: BLE001 - one report must not end the run
                summary.skipped_parse_error += 1
                summary.log_skip(reason="extract-error", url=display,
                                 detail=_redact(f"{type(exc).__name__}: {exc}", options.api_key))
                continue
            if report.product.excluded:
                summary.skipped_filtered += 1
                summary.log_skip(reason=f"excluded-{report.product.kind}", url=display,
                                 detail=report.product.evidence)
                continue
            if report.rendition is None:
                summary.skipped_network_error += 1
                summary.log_skip(reason="no-usable-rendition", url=display,
                                 detail=report.failure)
                sys.stderr.write(f"  no usable rendition: {display} ({report.failure})\n")
                continue
            try:
                piece, clean = process_report(report, options, summary)
            except Exception as exc:  # noqa: BLE001 - a bad report must not pin a resumed run
                summary.skipped_parse_error += 1
                summary.log_skip(reason="process-error", url=display,
                                 detail=_redact(f"{type(exc).__name__}: {exc}", options.api_key))
                continue
            if piece is None:
                continue
            emit_report(piece, report, clean, options, summary)
            total += 1
            year_count += 1
            # Stop here: drawing the next package may fetch another page.
            if total >= options.max_items or year_count >= per_year:
                break
        # A failed listing keeps the year's whole share. Released to the
        # later years, it would let them meet the target, and the rerun
        # would never read this year again.
        failed = len(listing_failures) > failures_before
        earlier += max(year_count, per_year) if failed else year_count
        sys.stderr.write(
            f"  {year}: +{summary.acquired - acquired_before} "
            f"(year total {year_count}/{per_year}, overall {total}/{options.max_items})\n"
        )

    stop_reason = guard.stop_reason
    if not stop_reason and listing_failures:
        stop_reason = (
            f"{len(listing_failures)} listing request(s) failed (first: "
            f"{listing_failures[0]}), so the window was not exhausted"
        )
    if stop_reason:
        sys.stderr.write(f"Stopped early: {stop_reason}. A rerun resumes.\n")
    over_cleaned = sum(s.get("reason") == "over-cleaned" for s in summary.skip_log)
    if over_cleaned:
        sys.stderr.write(
            f"{over_cleaned} report(s) refused as over-cleaned: cleaning removed "
            f"more than {ac.MAX_CLEANING_LOSS:.0%} of the extracted words or left "
            "none. See the skip log.\n"
        )
    for entry in summary.skip_log:
        entry["detail"] = _redact(entry.get("detail", ""), options.api_key)
    sys.stderr.write("\n" + summary.render_stderr())
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(summary.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if stop_reason:
        # Incomplete run: the summary is written, but the caller must not
        # treat the window as exhausted. A refused key is a configuration
        # error (2).
        return guard.stop_code if guard.stopped else 1
    if over_cleaned:
        return 1
    resumed_only = cap_met or any(
        s.get("reason") in ("duplicate-hash", "already-acquired", "manifest-repaired")
        for s in summary.skip_log
    )
    target_met = len(state.sidecars) >= options.max_items
    if summary.acquired == 0 and not args.allow_empty and not resumed_only and not target_met:
        sys.stderr.write(
            f"No GAO reports acquired. Verify {API_KEY_ENV}, the date window "
            "(GAOREPORTS covers roughly 1990 to September 2008), and with "
            "--dry-run the rendition and filters; pass --allow-empty to allow "
            "an empty run.\n"
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    return run(build_arg_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
