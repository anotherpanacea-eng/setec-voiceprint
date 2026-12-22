#!/usr/bin/env python3
"""acquire_everycrsreport.py — pull Congressional Research Service reports.

The legacy route reads EveryCRSReport.com's bulk index (``reports.csv``) and writes one
``.txt`` + ``.meta.json`` per admitted report into a private impostor
pool, plus a draft manifest with ``corpus_role: impostor`` entries.

CRS reports are structured federal policy analysis. Federal-government text
is generally public domain in the US, but embedded third-party matter
requires document-level review. EveryCRSReport exposes a deep pre-2022
archive through a scripted bulk index and per-report HTML (no API key).
The legacy path builds the ``policy_brief`` population
baseline that ``argmove_profile.py`` later profiles.

Source shape (https://www.everycrsreport.com/download.html):

  reports.csv     one row per report (latest version only): report
                  number, metadata-JSON path, SHA1, latest pub date,
                  title, latest PDF filename, latest HTML filename.
  per-report HTML at https://www.everycrsreport.com/<latestHTML>.

By default this script fetches the latest HTML per report (preferred over PDF —
clean text, no OCR), extracts the body, drops the CRS masthead / cover
metadata / "Author Information" / "Contacts" trailer, and admits reports
at or above ``--min-words`` (default 1500). Data tables are removed before
text extraction, so the text and its word floor hold prose only and a
table cannot carry a two-pager over the floor. (A layout table, whose
cells hold running prose, is kept.)

Short-form products are excluded by report type before any HTML fetch:
In Focus (``IF``), Insight (``IN``) and Legal Sidebar (``LSB``) report
numbers are skipped as ``report-type-excluded`` unless the operator passes
``--include-report-type in_focus`` (or ``insight`` / ``legal_sidebar``).

The legacy HTML is often PDF-derived: hard line wraps, blank lines in the
middle of sentences, "link to page N" runs, and at each page break a
footnote block, a "Congressional Research Service" footer, a page number
and the report title as a running header. Before text extraction the
legacy route drops superscript footnote-reference links and unwraps inline
elements (so "CO<sub>2</sub>" stays "CO2", and a linked number stays on
the line of the text around it); after it, it drops that page furniture
and reflows hard-wrapped text so each paragraph is one block separated by
a blank line (``acquisition_core.reflow_hard_wraps``). A footnote block is
dropped from its first footnote whose number the body above it on the
same page cites with a superscript reference the HTML pass removed. A
number in plain text ("concedes.13", "table II.12") or an ordinary
same-page link, such as a section cross-reference, is no evidence for a
footnote, so a page whose references are not superscripts keeps its
footnotes. The report is skipped as ``over-cleaned``, named on stderr with
its loss, and the run exits 1 when cleaning removes more than
``acquisition_core.MAX_CLEANING_LOSS`` (40%) of the extracted words,
leaves none, or leaves no substantive paragraph of the report body. The
sidecar records ``paragraph_qc`` counts (``acquisition_core.paragraph_qc``),
``footnote_lines_dropped`` (the lines removed as footnotes) and
``cleaning``: the guard's policy, the words before and after cleaning and
the words removed by category (cover, footnotes, contacts, furniture). A
report whose ``source_url`` is already in the output directory with a
``cleaning`` record under the current policy, and with text that still
matches its sidecar's hash, is skipped as ``duplicate-source`` before its
HTML is fetched. A missing manifest entry for it is written back first,
unless the stored text is below ``--min-words`` (``restore-refused``). A
copy written before the guard is fetched and checked again. A report
fetched again replaces the old copy's manifest row for this output
directory; the old copy's files stay where they are.

``reports.csv`` lists reports newest-first, so a capped run clusters in the
last year of the window. ``--spread-years`` instead takes candidates from
each publication year in turn (one acquisition per year per round, in a
stable hash order within a year) so the cap is shared evenly across years.

Historical mode selects exact dated versions from per-report metadata in
finite batches. It emits candidate text, a source sidecar, and a private
receipt without a draft manifest. It retains recoverable visible text,
including summaries and author blocks, subject to nontext limitations.

Privacy: legacy text is corpus-baseline input; historical text is private
candidate material. By default, output goes
under ``ai-prose-baselines-private/impostors/<register>/<persona>/`` and
the privacy guard refuses paths outside any directory named
``ai-prose-baselines-private``. Pass ``--allow-public-output`` only for
non-personal corpora in legacy mode; historical mode rejects the override.

Robots: honors robots.txt by default (the shared ``Fetcher``); ships no
override flag, matching ``acquire_blog.py``.

The exact ``reports.csv`` column names and HTML-URL shape are resolved
tolerantly (case-insensitive candidate matching), but the operator should
run ``--dry-run`` against live ``reports.csv`` once before a bulk pull to
confirm discovery and the body selector — see
``references/acquire-corpus-pattern.md``.

Usage:

    python3 scripts/acquire_everycrsreport.py \\
        --persona crs \\
        --impostor-for argscope_policy_brief \\
        --register policy_brief \\
        --consent-status public_record \\
        --era pre_chatgpt \\
        --since 2010-01-01 --until 2021-12-31 \\
        --min-words 1500 --max-items 400

See ``internal/SPEC_acquire_distant_genre.md`` for design context.
"""

from __future__ import annotations

import argparse
import csv
import datetime as _dt
import hashlib
import os
import tempfile
import io
import json
import re
import sys
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

# Resolve repo-relative imports the same way the other scripts do.

from setec.core import acquisition_core as ac  # noqa: E402

TASK_SURFACE = "voice_coherence_acquisition"
TOOL_NAME = "acquire_everycrsreport"
# 1.2: legacy text is boilerplate-stripped, loses its data tables and is
# reflowed (content hashes differ from 1.1 output for the same report).
# 1.3: page-seam reflow (sentences cut at a PDF page break are rejoined).
SCRAPER_VERSION = "1.3"

# The public bulk index. Positional ``reports_csv_url`` defaults to this.
DEFAULT_REPORTS_CSV_URL = "https://www.everycrsreport.com/reports.csv"

# Legacy institutional display label; historical actual bylines need source review.
CRS_AUTHOR = "Congressional Research Service"

# Column-name candidates in reports.csv, matched case-insensitively
# against the actual header so a casing/underscore change upstream
# doesn't silently break discovery. The first match wins.
CSV_TITLE_COLS = ("title",)
CSV_HTML_COLS = ("latesthtml", "latest_html", "html", "htmlfilename")
CSV_DATE_COLS = (
    "latestpubdate", "latest_pub_date", "date", "pubdate", "lastmodified",
)
CSV_NUMBER_COLS = ("number", "reportnumber", "report_number", "id")

# Body-container selectors tried in order before falling back to <body>.
# CRS HTML on EveryCRSReport wraps the report in a content container;
# html_to_text already drops <nav>/<header>-ish noise globally, so the
# <body> fallback is safe when none of these match.
DEFAULT_CONTENT_SELECTORS = (
    "#report", ".report", "#content", ".report-content",
    "article", "main",
)

# Stripped on every CRS page: site chrome and the metadata sidebar.
DEFAULT_STRIP_SELECTORS = (
    "nav", "header", "footer", ".site-header", ".site-footer",
    ".metadata", ".cover", ".sidebar", ".report-metadata",
    ".summary-box", ".breadcrumb",
)

# Trailer headings that mark the end of substantive argument in a CRS
# report (contact block / author block). Trimmed only when they appear
# in the last fifth of the text so a substantive appendix is preserved. The
# heading can be the last line once the author table under it is dropped.
_TRAILER_HEADING_RE = re.compile(
    r"\n\s*(?:Author Information|Author Contact Information|Contacts?|"
    r"Acknowledgments?)\s*(?:\n|$)",
    re.IGNORECASE,
)

# CRS product type from the report-number prefix. Anything not listed is a
# full "report" (R, RL, RS, legacy numeric 98-123, ...). Longest prefix first.
_REPORT_TYPE_PREFIXES = (
    ("LSB", "legal_sidebar"),
    ("IF", "in_focus"),
    ("IN", "insight"),
)
SHORT_FORM_REPORT_TYPES = tuple(t for _, t in _REPORT_TYPE_PREFIXES)


def report_type(number: str) -> str:
    """Classify a CRS report number (``IF11998`` -> ``in_focus``)."""
    n = (number or "").strip().upper()
    for prefix, kind in _REPORT_TYPE_PREFIXES:
        if re.match(prefix + r"\d", n):
            return kind
    return "report"


@dataclass
class ItemMeta:
    """One discovered report from reports.csv."""
    locator: str          # absolute URL to the report HTML
    title: str = ""
    date: _dt.date | None = None
    number: str = ""
    # Lines the page-furniture pass removed as footnote blocks; set by
    # extract_one and recorded in the sidecar.
    footnote_lines_dropped: int = 0
    # Set by extract_one when the over-cleaning guard refuses the cleaned
    # text (acquisition_core.over_cleaning); the report is then skipped.
    over_cleaned: str | None = None
    # The sidecar's ``cleaning`` record (acquisition_core.cleaning_record):
    # words before and after cleaning and the words removed by category.
    cleaning: dict[str, Any] | None = None


@dataclass
class ProcessOptions:
    """User-facing options + resolved defaults for the per-report pipeline."""
    persona: str
    author: str
    impostor_for: list[str]
    register: str
    register_match: str
    topic_match: str
    consent_status: str
    era: str
    since: _dt.date | None
    until: _dt.date | None
    output_dir: Path
    manifest_path: Path
    max_items: int
    min_words: int
    dry_run: bool
    allow_non_prose: bool
    strip_rules: str | None
    strip_aggressive: bool
    acquired_via: str
    content_selector: str | None = None
    language_status: str = "unknown"
    excluded_report_types: frozenset[str] = frozenset(SHORT_FORM_REPORT_TYPES)
    spread_years: bool = False


# ---- Discovery ----------------------------------------------------


def _resolve_column(fieldnames: list[str], candidates: Iterable[str]) -> str | None:
    """Return the actual header matching any candidate (case-insensitive)."""
    lower_map = {name.lower().strip(): name for name in fieldnames if name}
    for cand in candidates:
        actual = lower_map.get(cand)
        if actual is not None:
            return actual
    return None


def _html_url(csv_url: str, html_value: str) -> str:
    """Build the absolute report-HTML URL from a reports.csv cell.

    Accepts a full URL (used as-is), a site-root-relative path, or a bare
    filename — all resolved against the reports.csv URL's base.
    """
    html_value = (html_value or "").strip()
    if not html_value:
        return ""
    if html_value.startswith(("http://", "https://")):
        return html_value
    return urllib.parse.urljoin(csv_url, html_value)


def discover_items(
    csv_url: str,
    options: ProcessOptions,
    fetcher: ac.Fetcher,
) -> Iterable[ItemMeta]:
    """Fetch reports.csv and yield one ItemMeta per in-window report.

    Column names are resolved tolerantly. Rows with no HTML filename
    (PDF-only legacy reports) are skipped — logged by the caller via the
    ``no-html`` reason. The date-window filter is applied here on the
    CSV's publication date (cheap; avoids fetching out-of-window HTML).
    Raises ValueError with the available headers if the title or HTML
    column can't be resolved, so a schema change fails loudly.
    """
    result = fetcher.fetch(csv_url)
    if not result.ok or not result.text:
        sys.stderr.write(
            f"  reports.csv unreachable: {csv_url} (status={result.status})\n"
        )
        return

    reader = csv.DictReader(io.StringIO(result.text))
    fieldnames = list(reader.fieldnames or [])
    title_col = _resolve_column(fieldnames, CSV_TITLE_COLS)
    html_col = _resolve_column(fieldnames, CSV_HTML_COLS)
    date_col = _resolve_column(fieldnames, CSV_DATE_COLS)
    number_col = _resolve_column(fieldnames, CSV_NUMBER_COLS)
    if not title_col or not html_col:
        raise ValueError(
            "reports.csv is missing an expected title/HTML column. "
            f"Found headers: {fieldnames}. Expected a title column in "
            f"{CSV_TITLE_COLS} and an HTML column in {CSV_HTML_COLS}."
        )
    if not number_col and options.excluded_report_types:
        # The type filter reads the report number; without it every row
        # looks like a full report.
        sys.stderr.write(
            "  warning: reports.csv has no report-number column (expected one "
            f"of {CSV_NUMBER_COLS}), so report-type filtering is off: In Focus, "
            "Insight and Legal Sidebar products are not excluded.\n"
        )

    for row in reader:
        html_value = (row.get(html_col) or "").strip()
        title = (row.get(title_col) or "").strip()
        date = ac.parse_iso_date(row.get(date_col)) if date_col else None
        number = (row.get(number_col) or "").strip() if number_col else ""

        # Cheap date-window filter before we ever fetch the HTML.
        if options.since and date and date < options.since:
            continue
        if options.until and date and date > options.until:
            continue

        url = _html_url(csv_url, html_value)
        yield ItemMeta(locator=url, title=title, date=date, number=number)


# ---- Extraction ---------------------------------------------------


def _trim_crs_trailer(text: str) -> str:
    """Drop the contact/author trailer when it sits in the last fifth.

    Conservative: only trims at a trailer heading that appears past the
    80% mark, so a mid-document "Contacts" subsection or a substantive
    appendix isn't truncated.
    """
    if not text:
        return text
    cutoff = int(len(text) * 0.8)
    last_match = None
    for m in _TRAILER_HEADING_RE.finditer(text):
        if m.start() >= cutoff:
            last_match = m
            break
    if last_match is not None:
        return text[: last_match.start()].rstrip()
    return text


# ---- PDF-derived page furniture + hard-wrap reflow ----------------

_LINK_TO_PAGE_RE = re.compile(r"(?:\blink to page \d+\b\s*)+", re.IGNORECASE)
_CRS_FURNITURE_LINE_RE = re.compile(
    r"^(?:Congressional Research Service(?:\s+\d{1,4})?"
    r"|(?:https?://)?(?:www\.)?crsreports\.congress\.gov\S*(?:\s+[A-Z]{1,3}\d{3,6})?"
    r"|Prepared for Members and Committees of Congress)$"
)
_PAGE_NUMBER_LINE_RE = re.compile(r"^\d{1,4}$")
# The first line of a footnote at the foot of a PDF page: "12 See ...".
_FOOTNOTE_START_RE = re.compile(r"^(\d{1,3})\s+[A-Z\"“'(]")
# Continuation lines allowed between two footnote starts (a wrapped footnote).
_FOOTNOTE_MAX_CONTINUATION = 8
# The mark a footnote reference removed from the HTML leaves in the text
# (its number between two private-use characters), so the furniture pass can
# still read it as a marker; ``_clean_report_text`` drops the marks after it.
# It is the only evidence for a footnote: a number in plain text ("concedes.13",
# "table II.12", "29 C.F.R. 1910.12") is never read as a reference.
_REF_MARK = "\ue000{n}\ue001"
_REF_MARK_RE = re.compile(r"\ue000\d{1,3}\ue001")


def _norm_line(text: str) -> str:
    return " ".join(text.split()).casefold()


def _words(text: str) -> int:
    return len(text.split())


def _pop_footnote_block(out: list[str], page_start: int) -> list[str]:
    """Remove the numbered footnote block at the end of ``out`` (a PDF page).

    ``out[page_start:]`` is the current page. Walking up from the footer,
    footnote starts must count down by one ("14 ...", above it "13 ...");
    up to ``_FOOTNOTE_MAX_CONTINUATION`` wrapped lines may sit between two
    starts. The cut begins at the earliest start whose own number the page's
    body above it carries as the mark of a superscript reference, bare or
    linked, that the HTML pass removed (``_REF_MARK``). A number in plain
    text is no evidence, so a body line that happens to open with a number is kept,
    even when it opens with the number just below a cited footnote's ("12
    States" above footnote 13). Neither the walk nor the mark search leaves
    the page, so a footnote cited on an earlier page cannot take a numbered
    body line on this one. Returns the lines removed.
    """
    starts: list[tuple[int, int]] = []  # (line index, number), bottom up
    expected: int | None = None
    pending = 0
    i = len(out)
    while i > page_start and pending <= _FOOTNOTE_MAX_CONTINUATION:
        i -= 1
        m = _FOOTNOTE_START_RE.match(out[i])
        if m and (expected is None or int(m.group(1)) == expected):
            starts.append((i, int(m.group(1))))
            expected = int(m.group(1)) - 1
            pending = 0
            if expected < 1:
                break
            continue
        pending += 1
    for cut, n in reversed(starts):
        if _REF_MARK.format(n=n) in "\n".join(out[page_start:cut]):
            dropped = out[cut:]
            del out[cut:]
            return dropped
    return []


def strip_crs_page_furniture(
    text: str, title: str = "",
) -> tuple[str, int, dict[str, int]]:
    """Drop the PDF page furniture the legacy HTML carries.

    Removes "link to page N" runs (anywhere in a line), whole-line
    "Congressional Research Service" footers (with an optional page
    number), crsreports.congress.gov lines, the cover's "Prepared for
    Members and Committees of Congress", a bare page-number line directly
    beside a removed footer, the numbered footnote block just above a
    footer, and the running header (a line that is the whole report
    ``title``) just below one. A line that held only furniture is removed
    outright rather than left blank. A page break becomes exactly one blank
    line, which the reflow bridges only when the sentence plainly runs on.

    Returns the text, the number of lines removed as footnote blocks, and
    the words removed by category (``cover``, ``footnotes``, ``furniture``).
    """
    footnote_lines = 0
    removed = {"cover": 0, "footnotes": 0, "furniture": 0}
    out: list[str] = []
    page_start = 0  # where the current page begins in ``out``
    after_footer = False
    title_norm = _norm_line(title)
    for raw in text.splitlines():
        line = " ".join(_LINK_TO_PAGE_RE.sub(" ", raw).split())
        removed["furniture"] += _words(raw) - _words(line)
        if not line and _words(raw):
            continue
        if _CRS_FURNITURE_LINE_RE.match(line):
            cover = line == "Prepared for Members and Committees of Congress"
            removed["cover" if cover else "furniture"] += _words(line)
            # A page number printed just above the footer goes too, and the
            # page's footnote block above that.
            while out and not out[-1]:
                out.pop()
            if out and _PAGE_NUMBER_LINE_RE.match(out[-1]):
                removed["furniture"] += _words(out.pop())
            block = _pop_footnote_block(out, page_start)
            footnote_lines += len(block)
            removed["footnotes"] += sum(_words(b) for b in block)
            while out and not out[-1]:
                out.pop()
            page_start = len(out)
            after_footer = True
            continue
        if after_footer:
            if not line or _PAGE_NUMBER_LINE_RE.match(line) or (
                title_norm and _norm_line(line) == title_norm
            ):
                removed["furniture"] += _words(line)
                continue
            after_footer = False
            # The page break reads as one blank line: the reflow joins
            # across it only when the sentence plainly runs on.
            if out and out[-1]:
                out.append("")
        out.append(line)
    return "\n".join(out).strip(), footnote_lines, removed


# Inline elements unwrapped before text extraction. ``html_to_text`` puts
# every text node on its own line, so without this "CO<sub>2</sub>" or
# "needs <b>60</b> votes" split into lines the reflow then reads as page
# numbers or page furniture.
_INLINE_TAGS = (
    "a", "abbr", "acronym", "b", "bdi", "bdo", "big", "cite", "code", "data",
    "dfn", "em", "font", "i", "kbd", "mark", "q", "s", "samp", "small", "span",
    "strike", "strong", "sub", "sup", "time", "tt", "u", "var",
)
_FOOTNOTE_REF_TEXT_RE = re.compile(r"^\[?\*?\d{1,3}\]?$")
_LINK_TO_PAGE_TEXT_RE = re.compile(r"(?:link to page \d+\s*)+", re.IGNORECASE)
# The text of an inline element that, alone on a line, would be dropped as a
# page number.
_INLINE_NUMBER_RE = re.compile(r"\s*\d{1,4}\s*")
# A table is page layout, not data, when its cells average this many words.
_LAYOUT_TABLE_WORDS_PER_CELL = 40


def _is_layout_table(table: Any) -> bool:
    cells = table.find_all(["td", "th"])
    if not cells:
        return True
    words = len(re.findall(r"\S+", table.get_text(" ")))
    return words / len(cells) >= _LAYOUT_TABLE_WORDS_PER_CELL


def _keep_inline_number(tag: Any) -> None:
    """Join a number set in an inline element to the text around it when
    source line breaks would leave it alone on its line ("section\\n<a
    href='#s12'>12</a>\\nof the act"), where it would be dropped as a page
    number. In HTML that whitespace is a space; a number that shares its
    line with text is left as it is."""
    from bs4 import NavigableString  # type: ignore

    number = tag.get_text()
    if not _INLINE_NUMBER_RE.fullmatch(number):
        return
    prev, nxt = tag.previous_sibling, tag.next_sibling
    prev_text = str(prev) if type(prev) is NavigableString else None
    next_text = str(nxt) if type(nxt) is NavigableString else None
    before = (prev_text[len(prev_text.rstrip()):] if prev_text is not None else "\n")
    after = (next_text[:len(next_text) - len(next_text.lstrip())]
             if next_text is not None else "\n")
    if "\n" not in before + number[:len(number) - len(number.lstrip())]:
        return
    if "\n" not in number[len(number.rstrip()):] + after:
        return
    if prev_text is not None:
        prev.replace_with(prev_text.rstrip() + " ")
    tag.string = number.strip()
    if next_text is not None:
        nxt.replace_with(" " + next_text.lstrip())


def _prepare_report_html(html: str, protected_selectors: Iterable[str]) -> str:
    """Return report HTML ready for ``html_to_text``.

    Drops "link to page N" anchors, footnote-reference anchors (a link to a
    fragment of the same page, ``href="#..."``, whose text is a 1-3 digit
    number and which is set as a superscript), bare superscript numbers
    right after punctuation, and data tables (not layout tables, whose cells
    hold running prose): table cells are not prose in a voice corpus. A
    dropped reference leaves its ``_REF_MARK``, the furniture pass's
    evidence for the footnote it cites. A same-page link that is not a
    superscript, such as a section cross-reference, is kept as text.
    Then unwraps inline elements so each paragraph comes out as one line,
    keeping a number set in one on the line of the text around it
    (``_keep_inline_number``). Chrome is removed first so an
    inline chrome element cannot survive by losing its class. Elements
    matched by ``protected_selectors`` (the content selectors) are kept.
    """
    from bs4 import BeautifulSoup, NavigableString  # type: ignore

    soup = BeautifulSoup(html, "lxml")
    for sel in DEFAULT_STRIP_SELECTORS:
        for tag in soup.select(sel):
            tag.decompose()
    protected: set[int] = set()
    for sel in protected_selectors:
        try:
            protected.update(id(el) for el in soup.select(sel))
        except Exception:
            continue
    for a in soup.find_all("a"):
        text = a.get_text(" ", strip=True)
        # Only a superscript link is a footnote reference; an ordinary
        # same-page link ("section <a href='#section12'>12</a>") keeps its
        # number and is no evidence for a footnote.
        if (
            str(a.get("href") or "").startswith("#")
            and _FOOTNOTE_REF_TEXT_RE.match(text)
            and (a.find_parent("sup") is not None or a.find("sup") is not None)
        ):
            a.replace_with(_REF_MARK.format(n=re.sub(r"\D", "", text)))
        elif _LINK_TO_PAGE_TEXT_RE.fullmatch(text):
            parent = a.parent
            a.decompose()
            if parent is not None and parent.name == "sup" and not parent.get_text(strip=True):
                parent.decompose()
    for sup in soup.find_all("sup"):
        prev = sup.previous_sibling
        text = sup.get_text(strip=True)
        if (
            _FOOTNOTE_REF_TEXT_RE.match(text)
            and isinstance(prev, NavigableString)
            and re.search(r"[.,;:!?\"'”’)\]]$", str(prev))
        ):
            sup.replace_with(_REF_MARK.format(n=re.sub(r"\D", "", text)))
    for table in soup.find_all("table"):
        if not _is_layout_table(table):
            table.decompose()
    for tag in soup.find_all(_INLINE_TAGS):
        # A tag inside a number already joined has left the tree.
        if id(tag) not in protected and tag.parent is not None:
            _keep_inline_number(tag)
            tag.unwrap()
    return str(soup)


def _clean_report_text(text: str, title: str) -> tuple[str, int, dict[str, int]]:
    """Furniture first (it would otherwise be joined into prose), then the
    trailer while headings are still on their own lines, then reflow. The
    reference marks the furniture pass read as evidence go before the trailer.
    Returns the text, the lines removed as footnote blocks and the words
    removed by category: the reference marks count as footnotes, the trailer
    as contacts, and the reflow's dropped number lines and rejoined
    hyphenations as furniture."""
    text, footnote_lines, removed = strip_crs_page_furniture(text, title)
    unmarked = _REF_MARK_RE.sub("", text)
    trimmed = _trim_crs_trailer(unmarked)
    reflowed = ac.reflow_hard_wraps(trimmed)
    removed["footnotes"] += _words(text) - _words(unmarked)
    removed["contacts"] = _words(unmarked) - _words(trimmed)
    removed["furniture"] += _words(trimmed) - _words(reflowed)
    return reflowed, footnote_lines, removed


def extract_one(
    item: ItemMeta,
    options: ProcessOptions,
    fetcher: ac.Fetcher,
) -> tuple[str, str, str, _dt.date | None]:
    """Fetch one report's HTML and return (body_text, title, author, date).

    Returns ``("", "", "", None)`` to signal a silent skip (the caller
    treats an empty body as a parse-error skip). The body selector falls
    through ``DEFAULT_CONTENT_SELECTORS`` to ``<body>`` so the extractor
    degrades gracefully when CRS HTML structure shifts.
    """
    if not item.locator:
        return "", "", "", None
    result = fetcher.fetch(item.locator)
    if not result.ok or not result.text:
        return "", "", "", None

    selectors: list[str | None] = []
    if options.content_selector:
        selectors.append(options.content_selector)
    selectors.extend(DEFAULT_CONTENT_SELECTORS)
    selectors.append(None)  # final fallback: whole <body>
    named = [s for s in selectors if s]
    prepared = _prepare_report_html(result.text, named)

    body_text = ""
    html_title = None
    for sel in selectors:
        text, title_candidate = ac.html_to_text(
            prepared,
            content_selector=sel,
            strip_selectors=DEFAULT_STRIP_SELECTORS,
        )
        if html_title is None:
            html_title = title_candidate
        if text and len(text) > 200:
            body_text = text
            break

    running_title = item.title or html_title or ""
    cleaned, item.footnote_lines_dropped, removed = _clean_report_text(
        body_text, running_title,
    )
    item.over_cleaned = ac.over_cleaning(
        body_text, cleaned, body=_REF_MARK_RE.sub("", body_text), removed=removed,
    )
    item.cleaning = ac.cleaning_record(body_text, cleaned, removed)
    title = item.title or html_title or "untitled"
    return cleaned, title, options.author or CRS_AUTHOR, item.date


# ---- Per-report processing ----------------------------------------


def process_one_item(
    item: ItemMeta,
    body_text: str,
    title: str,
    author: str,
    date: _dt.date | None,
    *,
    options: ProcessOptions,
    summary: ac.RunSummary,
) -> Optional[ac.AcquiredPiece]:
    """Extract -> preprocess -> length-gate -> hash -> dedupe -> piece.

    Returns the piece on success, ``None`` on skip; mutates ``summary``.
    """
    if item.over_cleaned:
        summary.skipped_parse_error += 1
        summary.log_skip(reason="over-cleaned", url=item.locator, detail=item.over_cleaned)
        return None
    if not body_text or len(body_text.strip()) < 200:
        summary.skipped_parse_error += 1
        summary.log_skip(
            reason="empty-body", url=item.locator,
            detail=f"len={len(body_text)}",
        )
        return None

    cleaned, prep_meta = ac.preprocess_text(
        body_text,
        rules=options.strip_rules,
        allow_non_prose=options.allow_non_prose,
        strip_aggressive=options.strip_aggressive,
    )
    if not cleaned or len(cleaned.strip()) < 200:
        summary.skipped_parse_error += 1
        summary.log_skip(
            reason="empty-after-preprocess", url=item.locator,
            detail=f"raw={len(body_text)} clean={len(cleaned)}",
        )
        return None

    # CRS-specific length gate: drop snapshots below the argument-depth
    # floor. Data tables were removed before extraction, so it counts prose.
    word_count = len(re.findall(r"\S+", cleaned))
    if word_count < options.min_words:
        summary.skipped_filtered += 1
        summary.log_skip(
            reason="below-min-words", url=item.locator,
            detail=f"words={word_count} < {options.min_words}",
        )
        return None

    piece = ac.AcquiredPiece(
        title=title,
        author=author or CRS_AUTHOR,
        persona=options.persona,
        register=options.register,
        date_written=date,
        source_url=item.locator,
        cleaned_text=cleaned,
        raw_byte_length=len(body_text.encode("utf-8")),
        preprocessing_meta=prep_meta,
        acquired_via=options.acquired_via,
        consent_status=options.consent_status,
        era=options.era,
        register_match=options.register_match,
        topic_match=options.topic_match,
        impostor_for=list(options.impostor_for),
    )

    existing = ac.content_hash_already_present(
        piece.content_hash, options.output_dir, cleaning_policy=ac.CLEANING_POLICY,
    )
    if existing is not None:
        summary.skipped_duplicate += 1
        summary.log_skip(
            reason="duplicate-hash", url=item.locator, detail=str(existing),
        )
        sys.stderr.write(
            f"  duplicate hash; skipping {item.locator} "
            f"(matches {existing.name})\n"
        )
        return None

    summary.record_strip_meta(prep_meta)
    summary.total_cleaned_words += piece.word_count
    return piece


def emit_piece(
    piece: ac.AcquiredPiece,
    *,
    options: ProcessOptions,
    summary: ac.RunSummary,
    footnote_lines_dropped: int = 0,
    cleaning: dict[str, Any] | None = None,
) -> None:
    """Write piece + sidecar + manifest entry. No-op for dry-run."""
    if options.dry_run:
        sys.stderr.write(
            f"  [dry-run] would write {piece.filename_stem()} "
            f"({piece.word_count} words)\n"
        )
        summary.acquired += 1
        return
    extra_meta: dict[str, Any] = {
        "paragraph_qc": ac.paragraph_qc(piece.cleaned_text),
        "footnote_lines_dropped": footnote_lines_dropped,
    }
    if cleaning is not None:
        extra_meta["cleaning"] = cleaning
    text_path, _meta_path = ac.write_piece(
        piece, output_dir=options.output_dir,
        scraper_version=SCRAPER_VERSION,
        extra_meta=extra_meta,
    )
    entry = ac.compose_manifest_entry(
        piece, text_path=text_path,
        manifest_relative_to=options.manifest_path.parent,
        language_status=options.language_status,
    )
    # A report fetched again because its earlier text failed its hash
    # replaces that copy's manifest row instead of adding a second one.
    ac.replace_manifest_entry(options.manifest_path, entry)
    summary.acquired += 1
    sys.stderr.write(
        f"  acquired {text_path.name} ({piece.word_count} words)\n"
    )


def _restore_refusal(options: ProcessOptions, text: str) -> str | None:
    """Why this run's word floor refuses a stored report's text, or None.

    The legacy route's other gates (report type, missing HTML, date window)
    run on the reports.csv row before a stored report is considered.
    """
    words = len(re.findall(r"\S+", text))
    if words < options.min_words:
        return f"below-min-words: words={words} < {options.min_words}"
    return None


def _spread_by_year(items: list[ItemMeta], try_item) -> None:
    """Offer candidates one publication year at a time until the cap.

    Each round gives every year (ascending; undated last) one acquisition:
    the year's queue is consumed until ``try_item`` returns True or the
    queue empties. Within a year the order is a stable hash of the report
    number, so a capped run does not cluster in December. ``try_item``
    returns None when the run's cap is reached.
    """
    def order_key(it: ItemMeta) -> str:
        return hashlib.sha256((it.number or it.locator).encode("utf-8")).hexdigest()

    by_year: dict[int | None, list[ItemMeta]] = {}
    for it in items:
        by_year.setdefault(it.date.year if it.date else None, []).append(it)
    years = sorted(y for y in by_year if y is not None)
    if None in by_year:
        years.append(None)
    queues = [sorted(by_year[y], key=order_key) for y in years]
    while any(queues):
        for queue in queues:
            while queue:
                outcome = try_item(queue.pop(0))
                if outcome is None:
                    return
                if outcome:
                    break



# ---- Opt-in historical candidate discovery -----------------------

HISTORICAL_RECEIPT_SCHEMA = "everycrsreport-historical-receipt/v1"
HISTORICAL_ORDER = "normalized-report-id-lexical/v1"
_HISTORICAL_STATUS_CATEGORY = {
    "written": "acquired",
    "would_write": "acquired",
    "duplicate-hash": "skipped_duplicate",
    "metadata-redirected": "skipped_network_error",
    "metadata-fetch-failed": "skipped_network_error",
    "html-redirected": "skipped_network_error",
    "html-fetch-failed": "skipped_network_error",
    "malformed-metadata-json": "skipped_parse_error",
    "nonobject-metadata-root": "skipped_parse_error",
    "mismatched-report-id": "skipped_parse_error",
    "missing-versions": "skipped_parse_error",
    "no-dated-versions": "skipped_parse_error",
    "malformed-version": "skipped_parse_error",
    "ambiguous-version-date": "skipped_parse_error",
    "invalid-selected-version-id": "skipped_parse_error",
    "ambiguous-version-identity": "skipped_parse_error",
    "ambiguous-same-date-versions": "skipped_parse_error",
    "invalid-selected-formats": "skipped_parse_error",
    "invalid-html-locator": "skipped_parse_error",
    "empty-body": "skipped_parse_error",
    "empty-after-preprocess": "skipped_parse_error",
    "extract-error": "skipped_parse_error",
    "write-error": "skipped_parse_error",
    "report-processing-error": "skipped_parse_error",
    "absent-from-index": "skipped_filtered",
    "ambiguous-index-locator": "skipped_filtered",
    "invalid-metadata-locator": "skipped_filtered",
    "future-only": "skipped_filtered",
    "before-since": "skipped_filtered",
    "missing-version-title": "skipped_filtered",
    "no-html": "skipped_filtered",
    "ambiguous-html": "skipped_filtered",
    "below-min-words": "skipped_filtered",
}


def _record_historical_terminal(summary: ac.RunSummary, number: str, status: str) -> None:
    """Count and log a single report disposition exactly once."""
    category = _HISTORICAL_STATUS_CATEGORY[status]
    if category != "acquired":
        setattr(summary, category, getattr(summary, category) + 1)
        summary.log_skip(reason=status, url=number)


_REPORT_ID_RE = re.compile(r"^[A-Z0-9]+(?:-[A-Z0-9]+)*$")
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_VERSION_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2})?$")
_HISTORICAL_STRIP_SELECTORS = (
    "nav", ".site-header", ".site-footer", ".breadcrumb",
)


def _historical_invalid(reason: str) -> None:
    sys.stderr.write(f"historical CRS: {reason}\n")
    raise SystemExit(2)


def _strict_day(value: str | None) -> _dt.date | None:
    if not isinstance(value, str) or not _DAY_RE.fullmatch(value):
        return None
    try:
        return _dt.date.fromisoformat(value)
    except ValueError:
        return None


def _version_day(value: Any) -> _dt.date | None:
    if not isinstance(value, str) or not _VERSION_DATE_RE.fullmatch(value):
        return None
    try:
        if len(value) == 10:
            return _dt.date.fromisoformat(value)
        return _dt.datetime.fromisoformat(value).date()
    except ValueError:
        return None


def _report_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper()
    return normalized if len(normalized) <= 64 and _REPORT_ID_RE.fullmatch(normalized) else None


def _decoded_sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_provider_url(base: str, locator: Any, prefix: str, suffix: str) -> str | None:
    if not isinstance(locator, str) or not locator.strip():
        return None
    raw = locator.strip()
    if "\\" in raw or any(ord(c) < 32 for c in raw):
        return None
    try:
        parsed_raw = urllib.parse.urlsplit(raw)
        if parsed_raw.query or parsed_raw.fragment:
            return None
        decoded = urllib.parse.unquote(raw)
        if "%" in decoded or "\\" in decoded:
            return None
        url = urllib.parse.urljoin(base, raw)
        base_parts = urllib.parse.urlsplit(base)
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or (
        parts.scheme, parts.netloc.lower()
    ) != (base_parts.scheme, base_parts.netloc.lower()):
        return None
    path = urllib.parse.unquote(parts.path)
    if not path.startswith("/" + prefix + "/") or not path.endswith(suffix):
        return None
    if any(part in ("", ".", "..") for part in path.split("/")[2:]):
        return None
    return url


def _write_new_receipt(path: Path, receipt: dict[str, Any]) -> None:
    """Publish a complete private receipt without overwriting an old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, temp_name = tempfile.mkstemp(prefix=".crs-receipt-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        # Hard-link creation fails if path already exists and publishes
        # the fully-written bytes in one filesystem operation.
        os.link(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


def _historical_params(args: argparse.Namespace, index_sha: str, targets: list[str] | None) -> dict[str, Any]:
    return {
        "index_url": args.reports_csv_url,
        "index_sha256_decoded_text": index_sha,
        "target_ids": targets,
        "since": args.since,
        "until": args.until,
        "ordering": HISTORICAL_ORDER,
    }


def _historical_failure(
    out: Path, summary: ac.RunSummary, *,
    stage: str, reason: str, index_sha: str | None = None,
) -> int:
    receipt = {
        "schema": HISTORICAL_RECEIPT_SCHEMA,
        "kind": "failure",
        "failure_stage": stage,
        "failure_reason": reason,
        "index_sha256_decoded_text": index_sha,
        "selection": None,
        "selection_fingerprint": None,
        "total_in_scope": None,
        "batch_start_ordinal": None,
        "batch_end_ordinal": None,
        "batch_attempted": 0,
        "status_rows": [],
        "remaining_after_batch": None,
        "last_attempted_id": None,
        "next_cursor": None,
        "batch_complete": False,
        "scope_exhausted": False,
        "files_written": 0,
        "summary": summary.to_dict(),
    }
    _write_new_receipt(out, receipt)
    sys.stderr.write(f"historical CRS {stage}: {reason}\n")
    return 1


def _validated_prior(
    prior: dict[str, Any], worklist: list[str], selection: dict[str, Any],
    fingerprint: str, after: str,
) -> int:
    """Return next ordinal only for a typed, contiguous previous batch."""
    if type(prior) is not dict or prior.get("schema") != HISTORICAL_RECEIPT_SCHEMA or prior.get("kind") != "bounded_batch":
        raise ValueError("invalid-resume-receipt-kind")
    if prior.get("selection") != selection or prior.get("selection_fingerprint") != fingerprint:
        raise ValueError("changed-resume-selection")
    total = len(worklist)
    start, end, count = (prior.get(k) for k in (
        "batch_start_ordinal", "batch_end_ordinal", "batch_attempted",
    ))
    if any(type(x) is not int for x in (start, end, count)):
        raise ValueError("invalid-resume-count-types")
    rows = prior.get("status_rows")
    if type(rows) is not list or count != len(rows) or count < 1:
        raise ValueError("invalid-resume-status-count")
    if not 0 <= start <= end < total or count != end - start + 1:
        raise ValueError("invalid-resume-range")
    if type(prior.get("total_in_scope")) is not int or prior["total_in_scope"] != total:
        raise ValueError("invalid-resume-total")
    if type(prior.get("remaining_after_batch")) is not int or prior["remaining_after_batch"] != total - end - 1:
        raise ValueError("invalid-resume-remaining")
    if type(prior.get("batch_complete")) is not bool or prior["batch_complete"] is not True:
        raise ValueError("invalid-resume-batch-complete")
    if type(prior.get("scope_exhausted")) is not bool or prior["scope_exhausted"] != (end == total - 1):
        raise ValueError("invalid-resume-scope")
    if prior.get("last_attempted_id") != worklist[end] or prior.get("next_cursor") != worklist[end] or after != worklist[end]:
        raise ValueError("invalid-resume-cursor")
    if any(type(row) is not dict or type(row.get("id")) is not str or
           type(row.get("status")) is not str or not row["status"]
           for row in rows):
        raise ValueError("invalid-resume-status-row")
    if [row["id"] for row in rows] != worklist[start:end + 1]:
        raise ValueError("noncontiguous-resume-statuses")
    statuses = [row["status"] for row in rows]
    if any(status not in _HISTORICAL_STATUS_CATEGORY for status in statuses):
        raise ValueError("invalid-resume-terminal-status")
    predecessor = prior.get("predecessor_receipt_sha256")
    if start == 0:
        if predecessor is not None:
            raise ValueError("invalid-initial-predecessor")
    elif type(predecessor) is not str or not re.fullmatch(r"[0-9a-fA-F]{64}", predecessor):
        raise ValueError("invalid-resume-predecessor-hash")
    written = statuses.count("written")
    if type(prior.get("files_written")) is not int or prior["files_written"] != written:
        raise ValueError("invalid-resume-files-written")
    summary = prior.get("summary")
    if type(summary) is not dict or summary.get("draft_manifest_path", object()) is not None:
        raise ValueError("invalid-resume-summary")
    expected_counts = {
        "acquired": sum(_HISTORICAL_STATUS_CATEGORY[x] == "acquired" for x in statuses),
        "skipped_duplicate": sum(_HISTORICAL_STATUS_CATEGORY[x] == "skipped_duplicate" for x in statuses),
        "skipped_network_error": sum(_HISTORICAL_STATUS_CATEGORY[x] == "skipped_network_error" for x in statuses),
        "skipped_parse_error": sum(_HISTORICAL_STATUS_CATEGORY[x] == "skipped_parse_error" for x in statuses),
        "skipped_filtered": sum(_HISTORICAL_STATUS_CATEGORY[x] == "skipped_filtered" for x in statuses),
        "skipped_paid": 0,
        "skipped_robots": 0,
    }
    if any(type(summary.get(key)) is not int or summary[key] != value
           for key, value in expected_counts.items()):
        raise ValueError("invalid-resume-summary-counts")
    expected_skips = [
        (row["id"], row["status"]) for row in rows
        if _HISTORICAL_STATUS_CATEGORY[row["status"]] != "acquired"
    ]
    skip_log = summary.get("skip_log")
    if type(skip_log) is not list or len(skip_log) != len(expected_skips):
        raise ValueError("invalid-resume-skip-log")
    if any(type(log) is not dict or type(log.get("reason")) is not str or
           type(log.get("url")) is not str or
           (log["url"], log["reason"]) != expected
           for log, expected in zip(skip_log, expected_skips)):
        raise ValueError("invalid-resume-skip-log")
    if type(prior.get("index_sha256_decoded_text")) is not str or prior["index_sha256_decoded_text"] != selection["index_sha256_decoded_text"]:
        raise ValueError("invalid-resume-index")
    return end + 1


def _historical_index(csv_url: str, text: str) -> dict[str, str | None]:
    reader = csv.DictReader(io.StringIO(text))
    fields = list(reader.fieldnames or [])
    number_col = _resolve_column(fields, CSV_NUMBER_COLS)
    url_col = _resolve_column(fields, ("url", "metadataurl", "metadata_url"))
    if not number_col or not url_col:
        raise ValueError("missing-number-or-metadata-url-column")
    found: dict[str, str | None] = {}
    for row in reader:
        if not isinstance(row, dict):
            raise ValueError("malformed-index-row")
        number = _report_id(row.get(number_col))
        if number is None:
            raise ValueError("invalid-index-report-number")
        locator = row.get(url_col)
        if not isinstance(locator, str):
            locator = None
        if number in found and found[number] != locator:
            found[number] = None
        elif number not in found:
            found[number] = locator
    return found


def _historical_select(
    csv_url: str, number: str, locator: Any, until: _dt.date,
    since: _dt.date | None, fetcher: ac.Fetcher,
) -> tuple[dict[str, Any] | None, str]:
    metadata_url = _safe_provider_url(csv_url, locator, "reports", ".json")
    if not metadata_url:
        return None, "invalid-metadata-locator"
    fetched = fetcher.fetch(metadata_url)
    if fetched.final_url and fetched.final_url != metadata_url:
        return None, "metadata-redirected"
    if not fetched.ok or not fetched.text:
        return None, "metadata-fetch-failed"
    try:
        data = json.loads(fetched.text)
    except ValueError:
        return None, "malformed-metadata-json"
    if type(data) is not dict:
        return None, "nonobject-metadata-root"
    if _report_id(data.get("id")) != number:
        return None, "mismatched-report-id"
    versions = data.get("versions")
    if type(versions) is not list:
        return None, "missing-versions"
    if not versions:
        return None, "no-dated-versions"
    dated: list[tuple[_dt.date, dict[str, Any]]] = []
    for version in versions:
        if type(version) is not dict:
            return None, "malformed-version"
        day = _version_day(version.get("date"))
        if day is None:
            return None, "ambiguous-version-date"
        dated.append((day, version))
    eligible = [(day, version) for day, version in dated if day <= until]
    if not eligible:
        return None, "future-only"
    selected_day = max(day for day, _ in eligible)
    if since and selected_day < since:
        return None, "before-since"
    selected_versions = [v for day, v in eligible if day == selected_day]
    identities: dict[tuple[str, str], str] = {}
    for version in selected_versions:
        vid = version.get("id")
        if type(vid) is int:
            key = ("int", str(vid))
        elif type(vid) is str and vid.strip():
            key = ("str", vid.strip())
        else:
            return None, "invalid-selected-version-id"
        encoded = json.dumps(version, sort_keys=True)
        if key in identities and identities[key] != encoded:
            return None, "ambiguous-version-identity"
        identities[key] = encoded
    if len(identities) != 1:
        return None, "ambiguous-same-date-versions"
    version = selected_versions[0]
    vid = version["id"]
    title = version.get("title")
    if not isinstance(title, str) or not title.strip():
        return None, "missing-version-title"
    formats = version.get("formats")
    if type(formats) is not list:
        return None, "invalid-selected-formats"
    html_urls: dict[str, str] = {}
    for fmt in formats:
        if type(fmt) is not dict or type(fmt.get("format")) is not str:
            return None, "invalid-selected-formats"
        if fmt["format"].upper() != "HTML":
            continue
        filename = fmt.get("filename")
        url = _safe_provider_url(csv_url, filename, "files", ".html")
        if url is None:
            return None, "invalid-html-locator"
        html_urls[url] = filename
    if not html_urls:
        return None, "no-html"
    if len(html_urls) != 1:
        return None, "ambiguous-html"
    html_url, filename = next(iter(html_urls.items()))
    return {
        "report_number": number,
        "provider_version_id": vid,
        "provider_version_id_type": type(vid).__name__,
        "provider_version_date": version["date"],
        "date": selected_day,
        "title": title.strip(),
        "provider_metadata_url": metadata_url,
        "provider_html_filename": filename,
        "html_url": html_url,
        "metadata_decoded_text_sha256": _decoded_sha(fetched.text),
    }, "selected"


def _historical_extract(html: str) -> tuple[str, bool, str]:
    from bs4 import BeautifulSoup  # type: ignore
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    for tag in soup.select("script, style, noscript, form, iframe"):
        tag.decompose()
    for sel in _HISTORICAL_STRIP_SELECTORS:
        for tag in soup.select(sel):
            tag.decompose()
    # Report appendices and footnotes may be siblings of article/main.
    # Historical mode retains the visible body after confirmed site chrome.
    container = soup.body or soup
    nontext = bool(container.select("img, svg, canvas, figure"))
    body = ac.normalize_extracted_whitespace(container.get_text("\n"))
    return body, nontext, title


def _historical_process(
    descriptor: dict[str, Any], args: argparse.Namespace,
    options: ProcessOptions, summary: ac.RunSummary, fetcher: ac.Fetcher,
) -> str:
    url = descriptor["html_url"]
    fetched = fetcher.fetch(url)
    if fetched.final_url and fetched.final_url != url:
        return "html-redirected"
    if not fetched.ok or not fetched.text:
        return "html-fetch-failed"
    try:
        body, nontext, _html_title = _historical_extract(fetched.text)
        if len(body) < 200:
            raise ValueError("empty-body")
        cleaned, prep_meta = ac.preprocess_text(
            body, rules="", allow_non_prose=options.allow_non_prose,
            strip_aggressive=False,
        )
        if len(cleaned) < 200:
            raise ValueError("empty-after-preprocess")
    except Exception as exc:
        return str(exc) if isinstance(exc, ValueError) and str(exc) in (
            "empty-body", "empty-after-preprocess",
        ) else "extract-error"
    word_count = len(re.findall(r"\S+", cleaned))
    if word_count < options.min_words:
        return "below-min-words"
    piece = ac.AcquiredPiece(
        title=descriptor["title"], author=options.author or CRS_AUTHOR,
        persona=options.persona, register=options.register,
        date_written=descriptor["date"], source_url=url,
        cleaned_text=cleaned, raw_byte_length=len(body.encode("utf-8")),
        preprocessing_meta=prep_meta, acquired_via=options.acquired_via,
        consent_status=options.consent_status, era=options.era,
        register_match=options.register_match, topic_match=options.topic_match,
        impostor_for=list(options.impostor_for),
    )
    if ac.content_hash_already_present(piece.content_hash, options.output_dir):
        return "duplicate-hash"
    if options.dry_run:
        summary.acquired += 1
        return "would_write"
    author_match = re.search(
        r"(?im)^\s*(?:Author Information|Author Contact Information|Contacts?)\s*$",
        body,
    )
    author_block = body[author_match.start():author_match.start() + 1200] if author_match else ""
    if re.search(r"\b(?:author|analyst)\s+redacted\b", author_block or body, re.I):
        byline_status = "provider_redacted"
    elif author_match:
        byline_status = "source_block_unreviewed"
    else:
        byline_status = "unresolved"
    extra = {
        "author_block_body_char_offset": author_match.start() if author_match else None,
        "author_block_visible_text_sha256": _decoded_sha(author_block) if author_block else None,
        "author_block_hash_semantics": "up to 1200 characters from extracted visible body",
        "report_number": descriptor["report_number"],
        "provider_version_id": descriptor["provider_version_id"],
        "provider_version_id_type": descriptor["provider_version_id_type"],
        "provider_version_date": descriptor["provider_version_date"],
        "provider_metadata_url": descriptor["provider_metadata_url"],
        "provider_html_filename": descriptor["provider_html_filename"],
        "selection_mode": "latest_eligible_historical_version",
        "byline_status": byline_status,
        "extraction_completeness_status": (
            "visible_text_with_nontext_uncertainty" if nontext
            else "recoverable_visible_text_unreviewed"
        ),
        "rights_review_status": "pending_document_level_third_party_review",
        "paragraph_segmentation_status": "unreviewed",
        "metadata_decoded_text_sha256": descriptor["metadata_decoded_text_sha256"],
        "html_decoded_text_sha256": _decoded_sha(fetched.text),
        "source_snapshots_retained": False,
        "source_hash_semantics": "decoded FetchResult.text encoded as UTF-8; operator receipt only",
    }
    try:
        ac.write_piece(piece, output_dir=options.output_dir,
                       scraper_version=SCRAPER_VERSION, extra_meta=extra)
    except OSError:
        return "write-error"
    summary.acquired += 1
    summary.total_cleaned_words += piece.word_count
    summary.record_strip_meta(prep_meta)
    return "written"


def run_historical(args: argparse.Namespace, fetcher: ac.Fetcher | None = None) -> int:
    """Candidate-only finite historical-version batch; legacy run is separate."""
    until = _strict_day(getattr(args, "until", None))
    since = _strict_day(args.since) if args.since else None
    limit = getattr(args, "metadata_limit", None)
    out_value = getattr(args, "out", None)
    if until is None or (args.since and since is None) or (since and since > until):
        _historical_invalid("invalid-date-window")
    if type(limit) is not int or limit <= 0:
        _historical_invalid("invalid-metadata-limit")
    if type(args.max_items) is not int or args.max_items < limit:
        _historical_invalid("max-items-below-metadata-limit")
    if not out_value or args.emit_manifest or args.allow_public_output or args.strip_aggressive or args.strip_rules or args.content_selector:
        _historical_invalid("invalid-historical-output-or-stripping")
    if getattr(args, "spread_years", False) or getattr(args, "include_report_type", None):
        _historical_invalid("legacy-only-selection-option")
    target_input = getattr(args, "report_number", None) or []
    targets: list[str] = []
    for raw in target_input:
        number = _report_id(raw)
        if number is None or number in targets:
            _historical_invalid("invalid-or-duplicate-report-number")
        targets.append(number)
    targets = sorted(targets)
    out = Path(out_value).expanduser().resolve()
    resume_value = getattr(args, "resume_receipt", None)
    after_raw = getattr(args, "after_report_number", None)
    expected_sha = getattr(args, "expected_index_sha256", None)
    if (after_raw is None) != (resume_value is None) or (after_raw is None) != (expected_sha is None):
        _historical_invalid("incomplete-resume-options")
    after = _report_id(after_raw) if after_raw is not None else None
    if after_raw is not None and (after is None or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha or "")):
        _historical_invalid("invalid-resume-cursor-or-hash")
    if out.exists():
        _historical_invalid("receipt-output-already-exists")
    prior_path = Path(resume_value).expanduser().resolve() if resume_value else None
    if prior_path == out:
        _historical_invalid("resume-receipt-output-equality")
    options = parse_options(args)
    private_paths = [out, options.output_dir]
    if prior_path:
        private_paths.append(prior_path)
    ac.check_output_privacy(private_paths, allow_public=False, tool=TOOL_NAME)
    prior = None
    prior_bytes = None
    if prior_path:
        try:
            prior_bytes = prior_path.read_bytes()
            prior = json.loads(prior_bytes)
        except (OSError, ValueError) as exc:
            _historical_invalid(f"unreadable-resume-receipt:{type(exc).__name__}")
        if type(prior) is not dict or prior.get("schema") != HISTORICAL_RECEIPT_SCHEMA or prior.get("kind") != "bounded_batch":
            _historical_invalid("invalid-resume-receipt-kind")
    if fetcher is None:
        fetcher = ac.make_requests_fetcher(
            version=SCRAPER_VERSION, rate_limit_seconds=args.rate_limit,
            user_agent=getattr(args, "user_agent", None) or None,
        )
    summary = ac.RunSummary(draft_manifest_path=None, output_dir=str(options.output_dir))
    index_result = fetcher.fetch(args.reports_csv_url)
    if index_result.final_url and index_result.final_url != args.reports_csv_url:
        return _historical_failure(out, summary, stage="index-fetch", reason="index-redirected")
    if not index_result.ok or not index_result.text:
        return _historical_failure(out, summary, stage="index-fetch", reason="index-fetch-failed")
    index_sha = _decoded_sha(index_result.text)
    try:
        index = _historical_index(args.reports_csv_url, index_result.text)
    except (ValueError, csv.Error) as exc:
        return _historical_failure(out, summary, stage="index-parse", reason=str(exc), index_sha=index_sha)
    worklist = targets if targets else sorted(index)
    if not worklist:
        return _historical_failure(out, summary, stage="index-parse", reason="empty-report-frame", index_sha=index_sha)
    selection = _historical_params(args, index_sha, targets or None)
    fingerprint = _decoded_sha(json.dumps(selection, sort_keys=True, separators=(",", ":")))
    start = 0
    if prior is not None:
        if expected_sha.lower() != index_sha:
            return _historical_failure(out, summary, stage="resume", reason="changed-index", index_sha=index_sha)
        try:
            start = _validated_prior(prior, worklist, selection, fingerprint, after)
        except ValueError as exc:
            return _historical_failure(out, summary, stage="resume", reason=str(exc), index_sha=index_sha)
        if start >= len(worklist):
            return _historical_failure(out, summary, stage="resume", reason="scope-exhausted", index_sha=index_sha)
    batch = worklist[start:start + limit]
    rows: list[dict[str, str]] = []
    for number in batch:
        if number not in index:
            status = "absent-from-index"
        elif index[number] is None:
            status = "ambiguous-index-locator"
        else:
            try:
                descriptor, status = _historical_select(
                    args.reports_csv_url, number, index[number], until, since, fetcher,
                )
                if descriptor is not None:
                    status = _historical_process(descriptor, args, options, summary, fetcher)
            except Exception:
                status = "report-processing-error"
        _record_historical_terminal(summary, number, status)
        rows.append({"id": number, "status": status})
    end = start + len(batch) - 1
    remaining = len(worklist) - start - len(batch)
    receipt = {
        "schema": HISTORICAL_RECEIPT_SCHEMA,
        "kind": "bounded_batch",
        "index_sha256_decoded_text": index_sha,
        "selection": selection,
        "selection_fingerprint": fingerprint,
        "predecessor_receipt_sha256": hashlib.sha256(prior_bytes).hexdigest() if prior_bytes else None,
        "total_in_scope": len(worklist),
        "batch_start_ordinal": start,
        "batch_end_ordinal": end,
        "batch_attempted": len(batch),
        "status_rows": rows,
        "remaining_after_batch": remaining,
        "last_attempted_id": batch[-1] if batch else None,
        "next_cursor": batch[-1] if batch else None,
        "batch_complete": True,
        "scope_exhausted": remaining == 0,
        "files_written": sum(row["status"] == "written" for row in rows),
        "summary": summary.to_dict(),
    }
    _write_new_receipt(out, receipt)
    sys.stderr.write(summary.render_stderr())
    if summary.acquired == 0 and not args.allow_empty and not any(
        row["status"] == "duplicate-hash" for row in rows
    ):
        return 1
    return 0

# ---- CLI ----------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=TOOL_NAME,
        description=(
            "Acquire Congressional Research Service reports from "
            "EveryCRSReport.com into the impostor pool (the policy_brief "
            "population baseline). See internal/SPEC_acquire_distant_genre.md."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "reports_csv_url", nargs="?", default=DEFAULT_REPORTS_CSV_URL,
        help=(
            "URL of the EveryCRSReport bulk index CSV "
            f"(default: {DEFAULT_REPORTS_CSV_URL})."
        ),
    )

    # Persona / impostor metadata.
    p.add_argument("--persona", default="crs",
                   help="Persona slug for emitted entries (default: crs).")
    p.add_argument("--author", default=CRS_AUTHOR,
                   help="Author display name (default: Congressional "
                        "Research Service).")
    p.add_argument("--impostor-for", nargs="+", required=True,
                   help=("Persona slug(s) this impostor pool serves "
                         "(required; the schema rejects empty)."))
    p.add_argument("--register", required=True,
                   help="Manifest register; use policy_brief for CRS.")
    p.add_argument("--register-match",
                   choices=["high", "medium", "low"], default="high",
                   help="Register-match closeness for the impostor target.")
    p.add_argument("--topic-match",
                   choices=["high", "medium", "low"], default="medium",
                   help="Topical-match closeness for the impostor target.")
    p.add_argument("--consent-status", required=True,
                   choices=[
                       "public_record", "cc_licensed", "fair_use_research",
                       "author_consent", "undocumented",
                   ],
                   help="Consent / legal posture (use public_record for CRS).")
    p.add_argument("--era",
                   choices=[
                       "pre_chatgpt", "pre_ai_widespread",
                       "post_ai_widespread", "undated",
                   ],
                   default="pre_chatgpt",
                   help="Era classification of the acquired prose.")

    # Applies to ordinary manifest emission; historical mode remains candidate-only.
    p.add_argument(
        "--language-status",
        choices=[
            "native", "non_native_advanced", "non_native_intermediate",
            "learner", "unknown",
        ],
        default="unknown",
        help=(
            "Author language status relative to the text language (default: "
            "unknown). Every non-unknown value is a batch-wide operator "
            "assertion requiring evidence for every affected record; English "
            "text, institutional source, dates, and metadata custody do not "
            "establish native status."
        ),
    )

    # Date window + caps.
    p.add_argument("--since", help="Inclusive lower-bound date (YYYY-MM-DD).")
    p.add_argument("--until", help="Inclusive upper-bound date (YYYY-MM-DD).")
    p.add_argument("--historical-versions", action="store_true",
                   help="Select dated per-report versions in finite candidate-only batches.")
    p.add_argument("--report-number", action="append",
                   help="Optional report number filter in historical mode (repeatable).")
    p.add_argument("--metadata-limit", type=int,
                   help="Required positive metadata-decision cap for historical mode.")
    p.add_argument("--after-report-number",
                   help="Exclusive cursor from a prior historical receipt.")
    p.add_argument("--expected-index-sha256",
                   help="Expected decoded CSV text SHA-256 on resume.")
    p.add_argument("--resume-receipt",
                   help="Prior private bounded-batch receipt on resume.")
    p.add_argument("--max-items", type=int, default=400,
                   help="Maximum number of reports to acquire (default: 400).")
    p.add_argument("--min-words", type=int, default=1500,
                   help="Drop reports whose cleaned prose (table words "
                        "excluded) is below this word count (default: 1500).")
    p.add_argument("--include-report-type", action="append", default=[],
                   choices=list(SHORT_FORM_REPORT_TYPES),
                   help="Admit a short-form CRS product type that is excluded "
                        "by default (repeatable): in_focus (IF), insight (IN), "
                        "legal_sidebar (LSB). Legacy route only.")
    p.add_argument("--spread-years", action="store_true",
                   help="Share --max-items evenly across the publication years "
                        "in the window instead of walking reports.csv "
                        "newest-first. Legacy route only; reads the whole "
                        "index before fetching any report.")

    # Output paths.
    p.add_argument("--output-dir",
                   help=("Where to write .txt and .meta.json files. Defaults "
                         "to <baselines>/impostors/<register>/<persona>/."))
    p.add_argument("--emit-manifest",
                   help=("Where to write draft manifest JSONL. Defaults to "
                         "<output-dir>/draft_manifest.jsonl."))
    p.add_argument("--out", help="Write summary report here (JSON).")

    # Behavior.
    p.add_argument("--content-selector",
                   help="Legacy body override; historical mode rejects narrowing selectors.")
    p.add_argument("--rate-limit", type=float, default=2.0,
                   help="Seconds between same-host requests (default: 2.0).")
    ac.add_user_agent_arg(p)
    p.add_argument("--dry-run", action="store_true",
                   help="Inventory what would be acquired without writing.")
    ac.add_allow_empty_arg(p)
    p.add_argument("--allow-public-output", action="store_true",
                   help=("Allow writing outside ai-prose-baselines-private/. "
                         "Acquired prose is corpus-baseline input; only use "
                         "for non-personal corpora."))

    # Preprocessing pass-throughs.
    p.add_argument("--allow-non-prose", action="store_true",
                   help="Skip preprocessing's corpus-hygiene gate.")
    p.add_argument("--strip-rules",
                   help=("Comma-separated subset of preprocessing rules to "
                         "apply. Default: all standard rules."))
    p.add_argument("--strip-aggressive", action="store_true",
                   help="Also apply aggressive (link/citation) strip rules.")

    return p


def parse_options(args: argparse.Namespace) -> ProcessOptions:
    if args.output_dir:
        output_dir = Path(args.output_dir).expanduser()
    else:
        output_dir = ac.default_output_dir(
            register=args.register, author_slug=args.persona,
        )
    if args.emit_manifest:
        manifest_path = Path(args.emit_manifest).expanduser()
    else:
        manifest_path = output_dir / "draft_manifest.jsonl"

    acquired_via = f"acquire_everycrsreport_{_dt.date.today().isoformat()}"

    return ProcessOptions(
        persona=args.persona,
        author=args.author,
        impostor_for=list(args.impostor_for or []),
        register=args.register,
        register_match=args.register_match,
        topic_match=args.topic_match,
        consent_status=args.consent_status,
        era=args.era,
        since=ac.parse_iso_date(args.since) if args.since else None,
        until=ac.parse_iso_date(args.until) if args.until else None,
        output_dir=output_dir,
        manifest_path=manifest_path,
        max_items=args.max_items,
        min_words=args.min_words,
        dry_run=args.dry_run,
        allow_non_prose=args.allow_non_prose,
        strip_rules=args.strip_rules,
        strip_aggressive=args.strip_aggressive,
        acquired_via=acquired_via,
        content_selector=args.content_selector,
        language_status=getattr(args, "language_status", "unknown"),
        excluded_report_types=frozenset(SHORT_FORM_REPORT_TYPES) - set(
            getattr(args, "include_report_type", None) or []
        ),
        spread_years=bool(getattr(args, "spread_years", False)),
    )


def run(args: argparse.Namespace, fetcher: ac.Fetcher | None = None) -> int:
    """Top-level acquisition driver. Returns the shell exit code."""
    if getattr(args, "historical_versions", False):
        return run_historical(args, fetcher)
    if args.since and not ac.parse_iso_date(args.since):
        sys.stderr.write(f"  warning: could not parse --since={args.since}\n")
    if args.until and not ac.parse_iso_date(args.until):
        sys.stderr.write(f"  warning: could not parse --until={args.until}\n")

    options = parse_options(args)

    # Privacy guard up front: output dir, manifest, and summary report
    # all have to live under a private root unless --allow-public-output.
    paths_to_check = [options.output_dir, options.manifest_path]
    if args.out:
        paths_to_check.append(Path(args.out).expanduser())
    ac.check_output_privacy(
        paths_to_check, allow_public=args.allow_public_output, tool=TOOL_NAME,
    )

    if fetcher is None:
        fetcher = ac.make_requests_fetcher(
            version=SCRAPER_VERSION,
            rate_limit_seconds=args.rate_limit,
            user_agent=getattr(args, "user_agent", None) or None,
        )

    summary = ac.RunSummary(
        draft_manifest_path=str(options.manifest_path) if not args.dry_run else None,
        output_dir=str(options.output_dir),
    )

    sys.stderr.write(
        f"Acquiring CRS reports from {args.reports_csv_url} into "
        f"{options.output_dir}\n"
        f"Persona: {options.persona} (impostor_for: {options.impostor_for})\n"
    )

    def admissible(item: ItemMeta) -> bool:
        """Cheap pre-fetch filters (report type, missing HTML); logs skips."""
        kind = report_type(item.number)
        if kind in options.excluded_report_types:
            summary.skipped_filtered += 1
            summary.log_skip(
                reason="report-type-excluded",
                url=item.locator or item.number, detail=kind,
            )
            return False
        if not item.locator:
            summary.skipped_filtered += 1
            summary.log_skip(
                reason="no-html", url=item.title or item.number, detail="",
            )
            return False
        return True

    def try_item(item: ItemMeta) -> bool | None:
        """Acquire one admissible item; None once the cap is reached."""
        if summary.acquired >= options.max_items:
            return None
        # The same report written by an earlier scraper version hashes
        # differently; it is still the same document, so skip it unfetched,
        # once its manifest entry is there too. A copy written before the
        # over-cleaning guard is fetched again so the guard checks it.
        existing = ac.source_url_already_present(
            item.locator, options.output_dir, cleaning_policy=ac.CLEANING_POLICY,
        )
        if existing is not None:
            restored = not options.dry_run and ac.restore_manifest_entry(
                existing, options.manifest_path,
                persona=options.persona, register=options.register,
                consent_status=options.consent_status, era=options.era,
                register_match=options.register_match, topic_match=options.topic_match,
                impostor_for=options.impostor_for, acquired_via=options.acquired_via,
                language_status=options.language_status,
                refuse=lambda _meta, text: _restore_refusal(options, text),
            )
            if isinstance(restored, str):
                summary.skipped_filtered += 1
                summary.log_skip(
                    reason="restore-refused", url=item.locator,
                    detail=f"{existing}: {restored}",
                )
                return False
            if restored:
                sys.stderr.write(f"  restored manifest entry for {existing.name}\n")
            summary.skipped_duplicate += 1
            summary.log_skip(
                reason="duplicate-source", url=item.locator,
                detail=str(existing) + ("; manifest entry restored" if restored else ""),
            )
            return False
        try:
            body_text, title, author, date = extract_one(
                item, options, fetcher,
            )
        except Exception as exc:
            summary.skipped_parse_error += 1
            summary.log_skip(
                reason="extract-error", url=item.locator,
                detail=f"{type(exc).__name__}: {exc}",
            )
            return False
        piece = process_one_item(
            item, body_text, title, author, date,
            options=options, summary=summary,
        )
        if piece is None:
            return False
        emit_piece(
            piece, options=options, summary=summary,
            footnote_lines_dropped=item.footnote_lines_dropped,
            cleaning=item.cleaning,
        )
        return True

    discovered = discover_items(args.reports_csv_url, options, fetcher)
    if options.spread_years:
        _spread_by_year([it for it in discovered if admissible(it)], try_item)
    else:
        for item in discovered:
            if summary.acquired >= options.max_items:
                break
            if admissible(item):
                try_item(item)

    sys.stderr.write("\n" + summary.render_stderr())
    if args.out:
        out_path = Path(args.out).expanduser()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(summary.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if ac.report_over_cleaned(summary, "report"):
        return 1
    if summary.acquired == 0 and not args.allow_empty and not any(
        s.get("reason") in ("duplicate-hash", "duplicate-source")
        for s in summary.skip_log
    ):
        # Zero acquired with no duplicate skip seen: nothing matched the
        # source/filters (a likely misconfiguration), not a dedupe-only rerun.
        sys.stderr.write(
            "No reports acquired and nothing matched the source/filters. "
            "Verify the reports.csv URL, the date window, and (with --dry-run) "
            "the body selector; pass --allow-empty to allow an empty run.\n"
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
