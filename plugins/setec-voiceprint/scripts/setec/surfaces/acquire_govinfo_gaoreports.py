#!/usr/bin/env python3
"""acquire_govinfo_gaoreports.py — pull GAO reports from GovInfo GAOREPORTS.

Reads GovInfo's GAOREPORTS collection (a fixed archive of U.S. GAO products,
roughly 1990 to September 2008) through the GovInfo API and writes one
``.txt`` + ``.meta.json`` per admitted **report** into a private impostor
pool, plus a draft reference-pool manifest with ``corpus_role: impostor``
entries. GAO reports are the labelled second source inside the
policy-analysis genre (CRS is the first), so every manifest row carries
``register: policy_analysis`` (default), ``source: gao`` and the GovInfo
package id as ``source_id``.

Selection:

* Products whose report number or title marks them as testimony (``T-`` /
  ``GAO-T-`` prefixes, ``GAO-yy-nnnT`` suffix), correspondence (``…R``
  suffix), or legal decisions (bare ``B-`` file numbers, ``OGC-``) are
  excluded before any content fetch. Short products fall under the
  ``--min-words`` floor after cleaning.
* The published-date window is walked **one calendar year at a time** with
  a per-year cap, so a capped pull spreads across the archive instead of
  exhausting the first year the API returns.

Extraction prefers the report's text/HTML rendition and falls back to the
PDF text layer. Hard wraps are reflowed into paragraphs and GAO page
furniture is dropped (``Page N`` folios, report-number headers and running
heads, ``[End of section]``-style markers, the cover letterhead, the
trailing "GAO's Mission" back matter, the table of contents, and the
"Highlights" page when it duplicates the report body). The recognizers are
documented in ``references/acquire-govinfo-gaoreports-boundaries.md`` and
must be checked against the live source with ``--dry-run`` before a bulk
pull.

Source shape (GovInfo API, the same services the CHRG acquirer uses):

  published  GET /published/{YYYY-MM-DD}/{YYYY-MM-DD}?collection=GAOREPORTS…
             -> {packages:[{packageId, dateIssued, title}], nextPage}
  summary    GET /packages/{packageId}/summary   -> {title, download:{…Link}}
  granules   GET /packages/{packageId}/granules  (only when the summary has
             no usable download links)
  content    the summary's txt/htm link, else /packages/{id}/htm, else PDF

Key handling: the api.data.gov key is read from ``$GOVINFO_API_KEY`` only
(else the rate-limited public ``DEMO_KEY``); there is no command-line key
flag, so the key never lands in shell history. It is added to a request URL
only at the fetch boundary and only for ``https://api.govinfo.gov`` URLs.
Stored locators are key-free, every URL this tool prints has its query
string stripped, and stderr is filtered for the key value for the duration
of a run (the shared fetcher prints the full URL on a network error).

Resume: output is per report and atomic. A rerun skips packages that
already have a sidecar in the output directory (repairing a missing
manifest row from the sidecar), honors a private resume ledger of
content-dependent refusals made under the same processing parameters, and
treats ``--max-items`` / ``--per-year`` as totals for the output directory.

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
import urllib.parse
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from setec.core import acquisition_core as ac  # noqa: E402

TASK_SURFACE = "voice_coherence_acquisition"
TOOL_NAME = "acquire_govinfo_gaoreports"
SCRAPER_VERSION = "1.0"

GOVINFO_API_BASE = "https://api.govinfo.gov"
GOVINFO_API_HOST = "api.govinfo.gov"
DEFAULT_COLLECTION = "GAOREPORTS"
PACKAGE_PREFIX = "GAOREPORTS-"
DEFAULT_SINCE = "1990-01-01"
DEFAULT_UNTIL = "2008-12-31"
# VP-ARC2 human-text cutoff. ``--era pre_chatgpt`` refuses a later window.
HUMAN_TEXT_CUTOFF = _dt.date(2022, 11, 30)
DEMO_KEY = "DEMO_KEY"  # rate-limited api.data.gov shared key
API_KEY_ENV = "GOVINFO_API_KEY"
PAGE_SIZE = 100
MAX_PAGES = 10000      # safety bound on pagination loops

GAO_SOURCE = "gao"
# The agency was renamed on 2004-07-07 (GAO Human Capital Reform Act).
GAO_RENAME_DATE = _dt.date(2004, 7, 7)
AUTHOR_BEFORE_RENAME = "U.S. General Accounting Office"
AUTHOR_AFTER_RENAME = "U.S. Government Accountability Office"

LEDGER_NAME = "gao_resume_ledger.jsonl"
LEDGER_SCHEMA = "gaoreports-resume-ledger/v1"
DEFAULT_HIGHLIGHTS_OVERLAP = 0.4
HIGHLIGHTS_SHINGLE = 4
MIN_RENDITION_CHARS = 200

# Summary keys read tolerantly; their presence varies by collection.
TEXT_LINK_KEYS = ("txtLink", "htmLink")
PDF_LINK_KEYS = ("pdfLink",)
NUMBER_FIELD_KEYS = ("reportNumber", "documentNumber", "productNumber")
TYPE_FIELD_KEYS = ("docClass", "documentType", "subType", "productType")

DEFAULT_STRIP_SELECTORS = (
    "nav", "header", "footer", ".site-header", ".site-footer",
)

# Dispositions recorded in the resume ledger: deterministic given the
# fetched content and the processing fingerprint. Network failures are
# deliberately absent so a rerun retries them.
LEDGERED_REASONS = frozenset({
    "below-min-words", "empty-body", "empty-after-preprocess",
    "excluded-testimony", "excluded-correspondence",
    "excluded-legal_decision",
})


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
    kind: str       # report | testimony | correspondence | legal_decision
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
    collection: str
    api_key: str
    output_dir: Path
    manifest_path: Path
    max_items: int
    per_year: int | None
    min_words: int
    highlights_overlap: float
    dry_run: bool
    resume: bool
    allow_non_prose: bool
    strip_rules: str | None
    strip_aggressive: bool
    acquired_via: str


# ---- Key hygiene --------------------------------------------------


def _display_url(url: str) -> str:
    """URL safe to print or store: query string and fragment removed."""
    parts = urllib.parse.urlsplit(url or "")
    return urllib.parse.urlunsplit(parts._replace(query="", fragment=""))


def _is_govinfo_api_url(url: str) -> bool:
    try:
        parts = urllib.parse.urlsplit(url or "")
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == GOVINFO_API_HOST


def _strip_key(url: str) -> str:
    """Drop any ``api_key`` parameter (e.g. echoed into a nextPage URL)."""
    parts = urllib.parse.urlsplit(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
         if k.lower() != "api_key"]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q)))


def _add_query(url: str, **params: Any) -> str:
    """Return ``url`` with ``params`` set (existing keys overwritten)."""
    parts = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    q.update({k: str(v) for k, v in params.items()})
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q)))


def _keyed(url: str, key: str) -> str | None:
    """Add the key at the fetch boundary — only for the GovInfo API host."""
    if not _is_govinfo_api_url(url):
        return None
    return _add_query(_strip_key(url), api_key=key)


class _RedactingStream:
    """Text-stream proxy that masks secret values before writing."""

    def __init__(self, inner: Any, secrets: list[str]) -> None:
        self._inner = inner
        self._secrets = [s for s in secrets if s]

    def write(self, text: str) -> int:
        for secret in self._secrets:
            text = text.replace(secret, "[REDACTED]")
        return self._inner.write(text)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _redact(text: str, key: str) -> str:
    return text.replace(key, "[REDACTED]") if key else text


# ---- URL builders -------------------------------------------------


def _govinfo_date(d: _dt.date) -> str:
    """GovInfo published-service bound: ``YYYY-MM-DD`` (the dateTime form
    returns HTTP 400; verified for the CHRG acquirer 2026-06-11)."""
    return d.isoformat()


def _published_url(
    start: str, end: str, *, collection: str = DEFAULT_COLLECTION,
    page_size: int = PAGE_SIZE, offset_mark: str = "*",
) -> str:
    """Key-free published-listing URL."""
    return _add_query(
        f"{GOVINFO_API_BASE}/published/{start}/{end}",
        collection=collection, pageSize=page_size, offsetMark=offset_mark,
    )


def _summary_url(package_id: str) -> str:
    return f"{GOVINFO_API_BASE}/packages/{package_id}/summary"


def _granules_url(package_id: str, *, page_size: int = PAGE_SIZE) -> str:
    return _add_query(
        f"{GOVINFO_API_BASE}/packages/{package_id}/granules",
        pageSize=page_size, offsetMark="*",
    )


def _package_content_url(package_id: str, content: str) -> str:
    return f"{GOVINFO_API_BASE}/packages/{package_id}/{content}"


def _granule_content_url(package_id: str, granule_id: str, content: str = "htm") -> str:
    return f"{GOVINFO_API_BASE}/packages/{package_id}/granules/{granule_id}/{content}"


# ---- Pagination ---------------------------------------------------


def _iter_pages(
    start_url: str, fetcher: ac.Fetcher, key: str, list_key: str,
    on_error: Callable[[str, str], None] | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield items from a GovInfo paged list, following on-host nextPage."""
    url: str | None = start_url
    pages = 0
    while url and pages < MAX_PAGES:
        keyed = _keyed(url, key)
        if keyed is None:
            if on_error:
                on_error("off-host-page", _display_url(url))
            return
        result = fetcher.fetch(keyed)
        if not result.ok or not result.text:
            if on_error:
                on_error("listing-fetch-failed", _display_url(url))
            return
        try:
            data = json.loads(result.text)
        except json.JSONDecodeError:
            if on_error:
                on_error("listing-parse-failed", _display_url(url))
            return
        if not isinstance(data, dict):
            return
        for item in data.get(list_key) or []:
            if isinstance(item, dict):
                yield item
        next_url = data.get("nextPage")
        url = _strip_key(next_url) if isinstance(next_url, str) and next_url else None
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
        if core.startswith("T-") or re.fullmatch(r"\d{2}-\d+T", core):
            return ProductClass("testimony", f"number:{number}")
        if re.fullmatch(r"(?:[A-Z]+-)?\d{2}-\d+R", core):
            return ProductClass("correspondence", f"number:{number}")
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


def rendition_text(payload: str) -> tuple[str, bool]:
    """Decode a text/HTML rendition to ``(text, hard_wrapped)``.

    GovInfo text renditions wrap the report in ``<pre>``; that whitespace is
    preserved verbatim (column layout is evidence for table detection). Other
    HTML goes through the shared extractor and is treated as already
    paragraph-per-line. Plain text is returned as-is.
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
    text, _title = ac.html_to_text(payload, strip_selectors=DEFAULT_STRIP_SELECTORS)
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


# ---- Cleaning: furniture, Highlights, reflow ----------------------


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
_RULE_RE = re.compile(r"^[=_\-*~]{5,}\s*(.*)$")
_LETTERHEAD_RE = re.compile(
    r"(?i)^(?:GAO|United\s+States\s+(?:Government\s+Accountability|General\s+"
    r"Accounting)\s+Office|U\.S\.\s+(?:Government\s+Accountability|General\s+"
    r"Accounting)\s+Office|Washington,?\s+D\.?\s?C\.?\s+20548|"
    r"Accountability\s*\*\s*Integrity\s*\*\s*Reliability)$"
)
_HIGHLIGHTS_RE = re.compile(
    r"(?i)^(?:GAO\s+)?Highlights(?:\s+of\s+GAO[-/]\S+.*)?$"
)
_CONTENTS_RE = re.compile(r"(?i)^(?:Table\s+of\s+)?Contents$")
_LETTER_RE = re.compile(r"(?i)^Letter$")
_TRAILER_RE = re.compile(
    r"(?i)^(?:GAO['’]s\s+Mission|Obtaining\s+Copies\s+of\s+GAO\s+Reports\s+and\s+"
    r"Testimony|Order(?:ing)?\s+(?:by\s+Mail|by\s+Phone|Information)|To\s+Report\s+"
    r"Fraud,\s+Waste,\s+and\s+Abuse\s+in\s+Federal\s+Programs)$"
)
_COPYRIGHT_RE = re.compile(
    r"(?i)^This\s+is\s+a\s+work\s+of\s+the\s+U\.\s?S\.\s+government\s+and\s+is\s+"
    r"not\s+subject\s+to\s+copyright"
)
_LIST_ITEM_RE = re.compile(r"^(?:[-*•·o]\s+|\(?\d{1,2}[.)]\s+|\([a-z]\)\s+)")
_TABLE_LINE_RE = re.compile(r"\S {3,}\S")
_TERMINAL = ".?!:\"”’"


def _number_variants(numbers: list[str]) -> set[str]:
    out: set[str] = set()
    for n in numbers:
        core = _number_core(n)
        if len(core) >= 5:
            out.update({core, f"GAO-{core}", f"GAO/{core}"})
    return out


def _drop_furniture(lines: list[str], numbers: list[str]) -> tuple[list[str], dict[str, int]]:
    """Replace page furniture with blanks or page marks; count what went."""
    stats = {"furniture_lines_dropped": 0, "running_head_lines_dropped": 0}
    variants = _number_variants(numbers)

    def head_candidate(s: str) -> bool:
        if not s or len(s) > 120:
            return False
        upper = s.upper()
        return bool(_GAO_NUMBER_PREFIX_RE.match(s)) or any(v in upper for v in variants)

    counts = Counter(s for s in (ln.strip() for ln in lines) if head_candidate(s))
    out: list[str] = []
    for line in lines:
        s = line.strip()
        if line == _PAGE_MARK:
            out.append(line)
            continue
        if not s:
            out.append("")
            continue
        if (_PAGE_ONLY_RE.match(s) or _PAGE_FOOTER_RE.match(s)
                or _FOOTER_PAGE_LAST_RE.match(s)):
            stats["furniture_lines_dropped"] += 1
            out.append(_PAGE_MARK)
            continue
        if head_candidate(s) and counts[s] >= 2:
            stats["running_head_lines_dropped"] += 1
            out.append(_PAGE_MARK)
            continue
        if (_BARE_NUMBER_RE.match(s) or _FILE_NUMBER_RE.match(s)
                or _MARKER_RE.match(s) or _LETTERHEAD_RE.match(s)):
            stats["furniture_lines_dropped"] += 1
            out.append("")
            continue
        rule = _RULE_RE.match(s)
        if rule:
            stats["furniture_lines_dropped"] += 1
            out.append("")
            if rule.group(1).strip():
                out.extend([rule.group(1).strip(), ""])
            continue
        out.append(line.rstrip())
    return out, stats


def _shingles(text: str, n: int = HIGHLIGHTS_SHINGLE) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def _first_index(lines: list[str], pattern: re.Pattern[str], start: int, stop: int) -> int | None:
    for i in range(max(0, start), min(len(lines), stop)):
        if pattern.match(lines[i].strip()):
            return i
    return None


def _drop_highlights(lines: list[str], threshold: float) -> tuple[list[str], dict[str, Any]]:
    """Drop the front "Highlights" page only when it is bounded and its word
    4-grams are mostly contained in the rest of the report."""
    n = len(lines)
    start = _first_index(lines, _HIGHLIGHTS_RE, 0, int(n * 0.3) + 1)
    if start is None:
        return lines, {"highlights_status": "absent", "highlights_overlap": None}
    end = None
    for i in range(start + 1, min(n, int(n * 0.5) + 1)):
        s = lines[i].strip()
        if _CONTENTS_RE.match(s) or _LETTER_RE.match(s):
            end = i
            break
    if end is None:
        return lines, {"highlights_status": "unbounded_retained", "highlights_overlap": None}
    block = _shingles("\n".join(lines[start:end]))
    rest = _shingles("\n".join(lines[end:]))
    overlap = (len(block & rest) / len(block)) if block else 0.0
    stats = {"highlights_overlap": round(overlap, 3)}
    if block and overlap >= threshold:
        stats["highlights_status"] = "dropped_duplicate"
        return lines[:start] + [_PAGE_MARK] + lines[end:], stats
    stats["highlights_status"] = "retained_not_duplicate"
    return lines, stats


def _drop_contents(lines: list[str]) -> tuple[list[str], str]:
    """Drop a front table of contents bounded by a standalone ``Letter``."""
    n = len(lines)
    start = _first_index(lines, _CONTENTS_RE, 0, int(n * 0.4) + 1)
    if start is None:
        return lines, "absent"
    end = _first_index(lines, _LETTER_RE, start + 1, min(n, start + 400))
    if end is None:
        return lines, "unbounded_retained"
    return lines[:start] + [_PAGE_MARK] + lines[end:], "dropped"


def _trim_trailer(lines: list[str]) -> tuple[list[str], bool]:
    """Cut GAO back matter ("GAO's Mission", ordering info) in the last 25%."""
    idx = _first_index(lines, _TRAILER_RE, int(len(lines) * 0.75), len(lines))
    if idx is None:
        return lines, False
    return lines[:idx], True


def _join(parts: list[str]) -> str:
    out = parts[0]
    for part in parts[1:]:
        if len(out) >= 2 and out.endswith("-") and out[-2].isalpha() and part[:1].islower():
            out += part   # keep the hyphen: "cost-" + "effective"
        else:
            out += " " + part
    return out


def _reflow_block(lines: list[str]) -> list[str]:
    """Join one blank-line-delimited block of hard-wrapped lines."""
    stripped = [ln.strip() for ln in lines]
    if sum(bool(_TABLE_LINE_RE.search(s)) for s in stripped) >= max(2, len(lines) / 2):
        return ["\n".join(ln.rstrip() for ln in lines)]
    lens = sorted(len(s) for s in stripped)
    typical = lens[len(lens) // 2] if len(lines) >= 3 else lens[-1]
    indents = [len(ln) - len(ln.lstrip(" ")) for ln in lines]
    base_indent = min(indents)
    paras: list[str] = []
    cur: list[str] = []

    def flush() -> None:
        if cur:
            paras.append(re.sub(r" {2,}", " ", _join(cur)))
            cur.clear()

    for i, s in enumerate(stripped):
        # An indented line opens a paragraph, except as the hanging-indent
        # continuation of a list item.
        indented = indents[i] > base_indent + 2 and not (
            cur and _LIST_ITEM_RE.match(cur[0]))
        if cur and (_LIST_ITEM_RE.match(s) or indented):
            flush()
        cur.append(s)
        if i == len(stripped) - 1:
            break
        if (i == 0 and s[0].isupper() and s[-1] not in _TERMINAL + ",;"
                and len(s) < 0.6 * max(len(x) for x in stripped[1:])):
            flush()   # a short heading line directly above its paragraph
        elif len(lines) >= 3 and s[-1] in _TERMINAL and len(s) < 0.6 * typical:
            flush()   # a short last line ends the paragraph
    flush()
    return paras


def _reflow(lines: list[str], wrapped: bool) -> tuple[list[str], int]:
    """Lines -> paragraphs, merging a paragraph split by a page break."""
    blocks: list[tuple[list[str], bool]] = []
    cur: list[str] = []
    pending_break = False
    for line in lines + [""]:
        if line == _PAGE_MARK or not line.strip():
            if cur:
                blocks.append((cur, pending_break))
                cur = []
                pending_break = False
            if line == _PAGE_MARK:
                pending_break = True
            continue
        cur.append(line)
    paras: list[tuple[str, bool]] = []
    for block, after_break in blocks:
        produced = _reflow_block(block) if wrapped else [ln.strip() for ln in block]
        for j, p in enumerate(produced):
            paras.append((p, after_break and j == 0))
    merged: list[str] = []
    joins = 0
    for text, after_break in paras:
        if (after_break and merged and merged[-1][-1] not in _TERMINAL
                and text[:1].islower() and "\n" not in merged[-1]):
            merged[-1] = _join([merged[-1], text])
            joins += 1
        else:
            merged.append(text)
    return merged, joins


def clean_gao_text(
    raw: str, numbers: list[str], *, wrapped: bool = True,
    highlights_threshold: float = DEFAULT_HIGHLIGHTS_OVERLAP,
) -> CleanResult:
    """Drop GAO page furniture and reflow hard wraps into paragraphs."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").expandtabs(8)
    text = text.replace("\f", "\n" + _PAGE_MARK + "\n")
    lines = text.split("\n")
    lines, stats = _drop_furniture(lines, numbers)
    lines, hl = _drop_highlights(lines, highlights_threshold)
    stats.update(hl)
    lines, stats["contents_status"] = _drop_contents(lines)
    lines, stats["trailer_trimmed"] = _trim_trailer(lines)
    paragraphs, stats["page_break_joins"] = _reflow(lines, wrapped)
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
) -> Iterator[PackageRef]:
    url = _published_url(
        _govinfo_date(start), _govinfo_date(end), collection=options.collection,
    )
    for pkg in _iter_pages(url, fetcher, options.api_key, "packages", on_error):
        package_id = str(pkg.get("packageId") or "").strip()
        if not package_id or not re.fullmatch(r"[A-Za-z0-9._\-]+", package_id):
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


def _fetch_json(url: str, fetcher: ac.Fetcher, key: str) -> dict[str, Any] | None:
    keyed = _keyed(url, key)
    if keyed is None:
        return None
    result = fetcher.fetch(keyed)
    if not result.ok or not result.text:
        return None
    try:
        data = json.loads(result.text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def fetch_report(ref: PackageRef, options: ProcessOptions, fetcher: ac.Fetcher) -> FetchedReport:
    """Summary -> classify again -> text rendition, else PDF fallback."""
    key = options.api_key
    summary = _fetch_json(_summary_url(ref.package_id), fetcher, key) or {}
    title = str(summary.get("title") or "").strip() or ref.title
    numbers = tuple(dict.fromkeys(ref.numbers + _string_values(summary, NUMBER_FIELD_KEYS)))
    types = tuple(dict.fromkeys(ref.type_fields + _string_values(summary, TYPE_FIELD_KEYS)))
    product = classify_product(numbers, title, types)
    report = FetchedReport(ref=ref, title=title, numbers=numbers, product=product)
    if product.excluded:
        return report

    download = summary.get("download") if isinstance(summary.get("download"), dict) else {}
    text_urls = [
        _strip_key(download[k]) for k in TEXT_LINK_KEYS
        if isinstance(download.get(k), str) and _is_govinfo_api_url(download[k])
    ]
    pdf_urls = [
        _strip_key(download[k]) for k in PDF_LINK_KEYS
        if isinstance(download.get(k), str) and _is_govinfo_api_url(download[k])
    ]
    if not text_urls:
        for gran in _iter_pages(_granules_url(ref.package_id), fetcher, key, "granules"):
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
        result = fetcher.fetch(keyed)
        if not result.ok or not result.text:
            reasons.append(f"text-fetch-failed:{result.status}")
            continue
        text, wrapped = rendition_text(result.text)
        if len(text.strip()) < MIN_RENDITION_CHARS:
            reasons.append("text-rendition-empty")
            continue
        kind = "htm" if _HTML_SNIFF_RE.search(result.text[:8192]) else "txt"
        report.rendition = Rendition(
            text=text, kind=kind, locator=_display_url(url), wrapped=wrapped,
            decoded_sha256=hashlib.sha256(result.text.encode("utf-8")).hexdigest(),
        )
        return report
    for url in dict.fromkeys(pdf_urls):
        keyed = _keyed(url, key)
        if keyed is None:
            continue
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
            text=text, kind="pdf", locator=_display_url(url), wrapped=True,
            decoded_sha256=hashlib.sha256(data).hexdigest(),
            fallback_reason=";".join(reasons) or "no-text-rendition",
        )
        return report
    report.failure = ";".join(reasons) or "no-rendition"
    return report


# ---- Resume state -------------------------------------------------


def processing_fingerprint(options: ProcessOptions) -> str:
    params = {
        "scraper_version": SCRAPER_VERSION,
        "min_words": options.min_words,
        "highlights_overlap": options.highlights_overlap,
        "strip_rules": options.strip_rules,
        "strip_aggressive": options.strip_aggressive,
        "allow_non_prose": options.allow_non_prose,
    }
    blob = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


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
    ledger: dict[str, str] = field(default_factory=dict)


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
    fingerprint = processing_fingerprint(options)
    for row in _read_jsonl(options.output_dir / LEDGER_NAME):
        if (row.get("schema") == LEDGER_SCHEMA and row.get("fingerprint") == fingerprint
                and isinstance(row.get("package_id"), str)
                and row.get("status") in LEDGERED_REASONS):
            state.ledger[row["package_id"]] = row["status"]
    return state


def repair_manifest(options: ProcessOptions, state: PriorState, summary: ac.RunSummary) -> int:
    """Append a manifest row for any sidecar whose package has none.

    Covers a kill between the atomic piece write and the manifest append.
    Rows are rebuilt from the sidecar plus the current run's options.
    """
    present = {
        row.get("source_id") for row in _read_jsonl(options.manifest_path)
        if row.get("source") == GAO_SOURCE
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
        extra={"source": GAO_SOURCE, "source_id": package_id},
    )
    ac.append_manifest_entry(options.manifest_path, entry, fsync=True)


def _ledger(options: ProcessOptions, package_id: str, status: str) -> None:
    if options.dry_run or status not in LEDGERED_REASONS:
        return
    ac.append_manifest_entry(options.output_dir / LEDGER_NAME, {
        "schema": LEDGER_SCHEMA, "package_id": package_id, "status": status,
        "fingerprint": processing_fingerprint(options),
    }, fsync=True)


# ---- Per-report processing ----------------------------------------


def gao_author(date: _dt.date | None) -> str:
    if date is not None and date < GAO_RENAME_DATE:
        return AUTHOR_BEFORE_RENAME
    return AUTHOR_AFTER_RENAME


def process_report(
    report: FetchedReport, options: ProcessOptions, summary: ac.RunSummary,
) -> tuple[Optional[ac.AcquiredPiece], CleanResult | None, str]:
    """Clean -> preprocess -> word floor -> dedupe. Returns (piece, clean, status)."""
    rendition = report.rendition
    assert rendition is not None
    locator = rendition.locator
    clean = clean_gao_text(
        rendition.text, list(report.numbers), wrapped=rendition.wrapped,
        highlights_threshold=options.highlights_overlap,
    )
    if len(clean.text) < MIN_RENDITION_CHARS:
        summary.skipped_parse_error += 1
        summary.log_skip(reason="empty-body", url=locator, detail=f"len={len(clean.text)}")
        return None, clean, "empty-body"
    cleaned, prep_meta = ac.preprocess_text(
        clean.text, rules=options.strip_rules,
        allow_non_prose=options.allow_non_prose,
        strip_aggressive=options.strip_aggressive,
    )
    if not cleaned or len(cleaned.strip()) < MIN_RENDITION_CHARS:
        summary.skipped_parse_error += 1
        summary.log_skip(reason="empty-after-preprocess", url=locator,
                         detail=f"clean={len(cleaned or '')}")
        return None, clean, "empty-after-preprocess"
    words = len(re.findall(r"\S+", cleaned))
    if words < options.min_words:
        summary.skipped_filtered += 1
        summary.log_skip(reason="below-min-words", url=locator,
                         detail=f"words={words} < {options.min_words}")
        return None, clean, "below-min-words"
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
        return None, clean, "duplicate-hash"
    summary.record_strip_meta(prep_meta)
    summary.total_cleaned_words += piece.word_count
    return piece, clean, "ok"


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
    text_path, _meta = ac.write_piece(
        piece, output_dir=options.output_dir, scraper_version=SCRAPER_VERSION,
        extra_meta={
            "govinfo_package_id": report.ref.package_id,
            "govinfo_collection": options.collection,
            "report_numbers": list(report.numbers),
            "gao_product_type": report.product.kind,
            "selection_year": report.ref.selection_year,
            "source": GAO_SOURCE,
            "rendition": rendition.kind,
            "rendition_fallback_reason": rendition.fallback_reason or None,
            "rendition_decoded_sha256": rendition.decoded_sha256,
            "cleaning": clean.stats,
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
            "policy-analysis impostor pool (source: gao). The API key is read "
            f"from ${API_KEY_ENV}. See "
            "references/acquire-govinfo-gaoreports-boundaries.md."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--collection", default=DEFAULT_COLLECTION,
                   help="GovInfo collection (default: GAOREPORTS).")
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
                   help="Cap per calendar year, prior runs counted. Default: "
                        "ceil(max-items / years in window).")
    p.add_argument("--min-words", type=int, default=1500,
                   help="Drop reports below this cleaned word count (default: 1500).")
    p.add_argument("--highlights-overlap", type=float, default=DEFAULT_HIGHLIGHTS_OVERLAP,
                   help="Drop a bounded Highlights page when at least this share "
                        "of its word 4-grams recur in the report (default: "
                        f"{DEFAULT_HIGHLIGHTS_OVERLAP}; uncalibrated).")
    p.add_argument("--output-dir",
                   help="Default: <baselines>/impostors/<register>/<persona>/.")
    p.add_argument("--emit-manifest",
                   help="Default: <output-dir>/draft_manifest.jsonl.")
    p.add_argument("--out", help="Write summary report here (JSON).")
    p.add_argument("--rate-limit", type=float, default=2.0,
                   help="Seconds between same-host requests (default: 2.0).")
    ac.add_user_agent_arg(p)
    p.add_argument("--dry-run", action="store_true",
                   help="Inventory what would be acquired without writing.")
    p.add_argument("--no-resume", action="store_true",
                   help="Ignore prior sidecars and the resume ledger (content "
                        "dedupe still applies).")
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
    if args.era == "pre_chatgpt" and until > HUMAN_TEXT_CUTOFF:
        raise ValueError(
            f"--until {until} is after the pre_chatgpt human-text cutoff "
            f"{HUMAN_TEXT_CUTOFF}"
        )
    if args.max_items < 1 or (args.per_year is not None and args.per_year < 1):
        raise ValueError("--max-items and --per-year must be positive")
    if not 0.0 < args.highlights_overlap <= 1.0:
        raise ValueError("--highlights-overlap must be in (0, 1]")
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
        since=since, until=until, collection=args.collection,
        api_key=os.environ.get(API_KEY_ENV) or DEMO_KEY,
        output_dir=output_dir, manifest_path=manifest_path,
        max_items=args.max_items, per_year=args.per_year,
        min_words=args.min_words, highlights_overlap=args.highlights_overlap,
        dry_run=args.dry_run, resume=not args.no_resume,
        allow_non_prose=args.allow_non_prose, strip_rules=args.strip_rules,
        strip_aggressive=args.strip_aggressive,
        acquired_via=f"{TOOL_NAME}_{_dt.date.today().isoformat()}",
    )


def run(args: argparse.Namespace, fetcher: ac.Fetcher | None = None) -> int:
    """Top-level driver. stderr is key-redacted for the whole run."""
    key = os.environ.get(API_KEY_ENV) or ""
    original = sys.stderr
    sys.stderr = _RedactingStream(original, [key] if len(key) >= 6 else [])
    try:
        return _run(args, fetcher)
    finally:
        sys.stderr = original


def _run(args: argparse.Namespace, fetcher: ac.Fetcher | None) -> int:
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
    state = load_prior_state(options) if options.resume else PriorState()
    if options.resume and not options.dry_run:
        repair_manifest(options, state, summary)

    windows = year_windows(options.since, options.until)
    per_year = options.per_year or math.ceil(options.max_items / len(windows))
    total = len(state.sidecars)
    sys.stderr.write(
        f"Acquiring GAO reports {options.since}..{options.until} into "
        f"{options.output_dir}\n  per-year cap {per_year}, target {options.max_items}, "
        f"already present {total}\n"
    )

    def listing_error(reason: str, url: str) -> None:
        summary.skipped_network_error += 1
        summary.log_skip(reason=reason, url=url)
        sys.stderr.write(f"  {reason}: {url}\n")

    for year, start, end in windows:
        if total >= options.max_items:
            break
        year_count = state.by_year.get(year, 0)
        if year_count >= per_year:
            sys.stderr.write(f"  {year}: cap already met ({year_count})\n")
            continue
        acquired_before = summary.acquired
        for ref in iter_year_packages(options, fetcher, year, start, end, listing_error):
            if total >= options.max_items or year_count >= per_year:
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
            if ref.package_id in state.ledger:
                reason = state.ledger[ref.package_id]
                summary.skipped_filtered += 1
                summary.log_skip(reason="resume-ledger", url=display, detail=reason)
                continue
            try:
                report = fetch_report(ref, options, fetcher)
            except Exception as exc:  # noqa: BLE001 - one report must not end the run
                summary.skipped_parse_error += 1
                summary.log_skip(reason="extract-error", url=display,
                                 detail=_redact(f"{type(exc).__name__}: {exc}", options.api_key))
                continue
            if report.product.excluded:
                status = f"excluded-{report.product.kind}"
                summary.skipped_filtered += 1
                summary.log_skip(reason=status, url=display, detail=report.product.evidence)
                _ledger(options, ref.package_id, status)
                continue
            if report.rendition is None:
                summary.skipped_network_error += 1
                summary.log_skip(reason="no-usable-rendition", url=display,
                                 detail=report.failure)
                sys.stderr.write(f"  no usable rendition: {display} ({report.failure})\n")
                continue
            try:
                piece, clean, status = process_report(report, options, summary)
            except Exception as exc:  # noqa: BLE001 - a bad report must not pin a resumed run
                summary.skipped_parse_error += 1
                summary.log_skip(reason="process-error", url=display,
                                 detail=_redact(f"{type(exc).__name__}: {exc}", options.api_key))
                continue
            if piece is None or clean is None:
                _ledger(options, ref.package_id, status)
                continue
            emit_report(piece, report, clean, options, summary)
            total += 1
            year_count += 1
        sys.stderr.write(
            f"  {year}: +{summary.acquired - acquired_before} "
            f"(year total {year_count}/{per_year}, overall {total}/{options.max_items})\n"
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

    resumed_only = any(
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
