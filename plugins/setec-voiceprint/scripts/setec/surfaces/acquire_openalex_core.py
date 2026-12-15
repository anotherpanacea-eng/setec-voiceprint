#!/usr/bin/env python3
"""acquire_openalex_core.py — academic scholarly articles (OpenAlex + CORE).

Two-stage acquirer for the ``scholarly_article`` population baseline. The
academic genre's crux is the discipline filter — argumentative disciplines
(law, philosophy, social science, policy) over STEM lab reports, which are
not argument-shaped. So:

  Stage 1 (OpenAlex, keyless): the precise filter — discipline (primary
    topic subfield), open-access, publication-date window, not-retracted,
    type article, language — yielding candidate works with DOIs. The
    filter comes from a named ``--preset`` (default ``argumentative``, the
    argscope_scholarly_article pool; ``social-sciences-domain`` is the
    pre-VP-ARC2 filter) unless ``--openalex-filter`` replaces it.
  Stage 2 (CORE, keyed): deliver the extracted ``fullText`` by DOI. CORE
    fullText is plain text, so there is no PDF/OCR and no HTML parsing.
  Screen: a fetched text whose shape is an empirical report (two or more
    Methods/Results-type headings, or a dense run of p-values and
    confidence intervals backed by three test statistics or by both kinds) is
    skipped as ``empirical-shape`` with its counts; ``--empirical-shape
    keep`` turns the screen off. The screen applies under either preset.

The sidecar's ``openalex_selection`` records the preset, whether
``--openalex-filter`` replaced it, the exact filter sent (with the date
window) and the screen mode.

Works that OpenAlex surfaces but CORE has no full text for are skipped
(``no-fulltext``). CORE's keyless placeholder text ("Not available for
public API users.") is skipped as ``core-public-placeholder``, and the run
stops after ``CORE_PLACEHOLDER_STOP`` of them without real full text in
between. An HTTP 429 from CORE is retried for the same DOI after an
exponential backoff (``--core-backoff-seconds``, doubling); after
``--core-max-429`` consecutive 429s the DOI is skipped as
``core-rate-limited`` and the run stops with exit 1. HTTP 401/403 from
CORE (``core-auth-failed``) stops the run with exit 2. A network error or
HTTP 5xx is ``core-unavailable``, and ``CORE_UNAVAILABLE_STOP`` of them in a
row stop the run with exit 1. If an OpenAlex page fails (for example HTTP
429 once the keyless daily budget is spent), discovery stops and the run
exits 1 so the window is not mistaken for exhausted. The discipline filter is OpenAlex's — a wrong filter
ingests STEM, so the operator owns ``--openalex-filter`` and should verify
hit counts and CORE coverage with ``--dry-run`` before a bulk pull
(see references/acquire-corpus-pattern.md).

CORE requires an api.core.ac.uk key: ``--api-key`` else ``$CORE_API_KEY``.
Without one the run stops before any request (exit 2), because nothing
could be acquired. OpenAlex takes an optional key from
``$OPENALEX_API_KEY`` only (no flag, so it stays out of shell history),
sent as the documented ``api_key`` query parameter. Both keys are added
only at the fetch boundary; the stored ``source_url`` is the clean DOI
URL, so a credential never lands in the corpus manifest, and both are
redacted from anything this run writes to stderr or the summary.

Privacy: output goes under ``ai-prose-baselines-private/impostors/
<register>/<persona>/`` and the privacy guard refuses paths outside any
directory named ``ai-prose-baselines-private``.

Usage:

    python3 scripts/acquire_openalex_core.py \\
        --api-key "$CORE_API_KEY" \\
        --persona scholar \\
        --impostor-for argscope_scholarly_article \\
        --register scholarly_article \\
        --consent-status cc_licensed \\
        --era pre_chatgpt \\
        --preset argumentative \\
        --since 2010-01-01 \\
        --min-words 3000 --max-items 500

(``--until`` defaults to the preset's cutoff: 2022-11-30 for
``argumentative``.)

See ``internal/SPEC_acquire_openalex_core.md`` for design context.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import contextlib
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional


from setec.core import acquisition_core as ac  # noqa: E402

TASK_SURFACE = "voice_coherence_acquisition"
TOOL_NAME = "acquire_openalex_core"
# 1.1: the sidecar records the OpenAlex selection (preset, filter, screen).
# The emitted text is unchanged from 1.0.
SCRAPER_VERSION = "1.1"

OPENALEX_BASE = "https://api.openalex.org"
CORE_BASE = "https://api.core.ac.uk/v3"
DEFAULT_SINCE = "2000-01-01"
# The human-text cutoff: the last day of the manifest's pre_chatgpt era
# (acquisition_core.era_from_date), one month before ChatGPT's public release
# on 2022-11-30. OpenAlex stores a year-only date as January 1, so a 2022
# work with no month can still fall inside the window.
DEFAULT_UNTIL = "2022-10-31"
LEGACY_UNTIL = "2021-12-31"
PAGE_SIZE = 100
MAX_PAGES = 10000
OPENALEX_KEY_ENV = "OPENALEX_API_KEY"
DEFAULT_CORE_BACKOFF_SECONDS = 30.0
DEFAULT_CORE_MAX_429 = 3
# Consecutive keyless-placeholder responses before the run stops: the key in
# use evidently does not unlock full text, so nothing will be acquired. Only
# real full text resets the count (a no-record answer does not).
CORE_PLACEHOLDER_STOP = 10
# Consecutive CORE network errors or HTTP 5xx responses before the run stops.
CORE_UNAVAILABLE_STOP = 5
_CORE_PLACEHOLDER_RE = re.compile(r"not available for public api users", re.IGNORECASE)

# OpenAlex filters. The date window is appended from --since/--until.
#
# The license term is load-bearing for consent labeling: bare ``is_oa:true``
# also admits bronze OA (free to read, NO license) and green repository
# copies, which must not be labeled ``cc_licensed``. Widen a filter beyond CC
# licenses only with ``--consent-status fair_use_research``. Brittle by nature
# (taxonomy ids can drift); the operator verifies hit counts in --dry-run.
_CC_LICENSE_TERM = "best_oa_location.license:cc-by|cc-by-sa|cc-by-nc|cc-by-nc-sa"

# OpenAlex primary-topic subfields (ASJC-derived ids) where argument, not
# reported measurement, is the main mode: philosophy, law, political science
# and public policy, history, and humanities essays. Being an allow-list, it
# leaves out every medical, health, psychology and business subfield.
# Also left out on purpose: Economics and Econometrics (2002), because theory
# and econometrics share one subfield and an OpenAlex filter cannot OR a
# topic with a subfield; and Sociology and Political Science (3312), which
# mixes political theory with survey sociology.
ARGUMENTATIVE_SUBFIELDS: dict[int, str] = {
    1202: "History",
    1205: "Classics",
    1207: "History and Philosophy of Science",
    1208: "Literature and Literary Theory",
    1211: "Philosophy",
    1212: "Religious studies",
    3308: "Law",
    3316: "Cultural Studies",
    3320: "Political Science and International Relations",
    3321: "Public Administration",
}

# ``argumentative``: English-language journal articles (``type:article``
# excludes the separate review, editorial, letter, erratum, paratext and
# dataset types) whose primary topic is in an argumentative subfield, that
# are OA under a CC license, and that have an OA copy in a repository, the
# copies CORE harvests and serves as fullText.
ARGUMENTATIVE_FILTER = ",".join([
    "primary_topic.subfield.id:" + "|".join(str(i) for i in ARGUMENTATIVE_SUBFIELDS),
    "type:article",
    "language:en",
    "is_oa:true",
    "open_access.any_repository_has_fulltext:true",
    _CC_LICENSE_TERM,
    "is_retracted:false",
])

# ``social-sciences-domain``: the filter used before VP-ARC2 (the whole Social
# Sciences domain, id 2, which includes empirical psychology, business and
# economics).
LEGACY_OPENALEX_FILTER = (
    "primary_topic.domain.id:2,is_oa:true,"
    f"{_CC_LICENSE_TERM},"
    "type:article,is_retracted:false"
)


@dataclass(frozen=True)
class Preset:
    openalex_filter: str
    until: str


PRESETS: dict[str, Preset] = {
    "argumentative": Preset(ARGUMENTATIVE_FILTER, DEFAULT_UNTIL),
    "social-sciences-domain": Preset(LEGACY_OPENALEX_FILTER, LEGACY_UNTIL),
}
# The default serves the argscope_scholarly_article impostor role, the pool
# this acquirer builds.
DEFAULT_PRESET = "argumentative"
DEFAULT_OPENALEX_FILTER = PRESETS[DEFAULT_PRESET].openalex_filter

# ---- Empirical-shape screen ----------------------------------------
#
# A cheap check on the fetched text: an empirical report is skipped even when
# its subfield is argumentative. It is skipped when it has at least
# EMPIRICAL_HEADING_MIN distinct Methods/Results-type section headings, or at
# least EMPIRICAL_STATS_MIN p-values and confidence intervals at a density of
# at least EMPIRICAL_STATS_PER_1K per 1,000 words, provided the statistics
# include both kinds or at least EMPIRICAL_TEST_STATS_MIN test statistics.
# A test statistic is t(df) =, F(a, b) =, chi-square, beta =, odds ratio,
# SD =, a regression coefficient or standard error (b = 0.13, SE = 0.02,
# "standard error"), or a significance-star legend ("***p < 0.01"). A z = or
# r = counts only when a p-value follows it in the same clause
# ("r = .32, p < .001"), because in a formal paper "r = .2" is as often a
# probability or a rate. A single reported statistic in an argued paper
# passes, and so does a formal paper whose only "statistics" are
# probability assignments such as "p = .5, q = .3, r = .2".
EMPIRICAL_HEADING_MIN = 2
EMPIRICAL_STATS_MIN = 5
EMPIRICAL_STATS_PER_1K = 1.0
EMPIRICAL_TEST_STATS_MIN = 3
_EMPIRICAL_HEADINGS = frozenset({
    "method", "methods", "materials and methods", "methods and materials",
    "data and methods", "subjects and methods", "participants",
    "statistical analysis", "statistical analyses", "data analysis",
    "data collection", "study design", "experimental design",
    "research design", "measures", "results", "results and discussion",
})
# Section numbering before a heading: "2", "2.", "2.1", "II.", "B.".
_HEADING_NUMBER_RE = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.|[A-Z]\.)\s+")
_P_VALUE_RE = re.compile(r"(?<![\w.])p\s*(?:<=|>=|[<>=≤≥])\s*0?\.\d", re.IGNORECASE)
# "CI" or "confidence interval" counts only beside a number: "95% CI",
# "CI [0.2, 0.9]", "CI: 1.1-2.3", "95% confidence interval". A bare "CI" is
# as often the categorical imperative or contextual integrity.
_CI_RE = re.compile(
    r"\d\s*%\s*(?:CI\b|confidence intervals?\b)"
    r"|\bCI\b\s*[:=,]?\s*[\[(]?\s*[-−]?\d"
    r"|\bconfidence intervals?\b\s*(?:of|was|were|is|=|:)?\s*[\[(]?\s*[-−]?\d",
    re.IGNORECASE,
)
_TEST_STATISTIC_RE = re.compile(
    r"(?<![\w.])(?:t|F)\s*\(\s*\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)?\s*\)\s*=\s*[-−]?\d"
    r"|χ2|χ²|\bchi[- ]square\b"
    r"|(?<![\w.])(?:β|SD|OR)\s*=\s*[-−]?\.?\d"
    # Regression coefficient / standard error with a decimal value.
    r"|(?<![\w.])(?:b|SE)\s*=\s*[-−]?\d*\.\d"
    r"|\b[Ss]tandard errors?\b"
    # A significance-star legend: "*p < .05", "***p<0.01".
    r"|\*\s*p\s*(?:<=|[<≤])\s*0?\.\d"
    # z / r (optionally with df) only when a p-value follows in the clause.
    r"|(?<![\w.])(?:z|r)(?:\s*\(\s*\d+\s*\))?\s*=\s*[-−]?\d*\.?\d+\s*[,;(]\s*"
    r"p\s*(?:<=|>=|[<>=≤≥])\s*0?\.\d",
)


@dataclass
class ItemMeta:
    """One candidate work discovered via OpenAlex."""
    locator: str          # DOI URL (stored source; credential-free)
    title: str = ""
    date: _dt.date | None = None
    doi: str = ""         # bare DOI for the CORE join
    author: str = "Unknown"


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
    since: _dt.date | None
    until: _dt.date | None
    openalex_filter: str
    core_api_key: str
    output_dir: Path
    manifest_path: Path
    max_items: int
    min_words: int
    dry_run: bool
    allow_non_prose: bool
    strip_rules: str | None
    strip_aggressive: bool
    acquired_via: str
    openalex_api_key: str = ""
    core_backoff_seconds: float = DEFAULT_CORE_BACKOFF_SECONDS
    core_max_429: int = DEFAULT_CORE_MAX_429
    preset: str = DEFAULT_PRESET
    empirical_shape: str = "skip"   # "skip" | "keep"
    # True when --openalex-filter replaced the preset's filter.
    filter_overridden: bool = False


class CoreSkip(Exception):
    """CORE answered, but not with usable full text (a fixed reason code)."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


# ---- Secret redaction ---------------------------------------------


def _redact(text: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        if secret:
            for form in {secret, urllib.parse.quote_plus(secret), urllib.parse.quote(secret, safe="")}:
                text = text.replace(form, "[REDACTED]")
    return text


class _RedactingStream:
    """Stream proxy that masks secrets in everything written through it.

    The shared fetcher prints the full request URL on a network error, and
    the URL carries the api_key query parameter.
    """

    def __init__(self, stream: Any, secrets: list[str]) -> None:
        self._stream = stream
        self._secrets = secrets

    def write(self, text: str) -> int:
        return self._stream.write(_redact(text, self._secrets))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


@contextlib.contextmanager
def _stderr_redacting(secrets: list[str]) -> Iterator[None]:
    original = sys.stderr
    sys.stderr = _RedactingStream(original, [s for s in secrets if s])
    try:
        yield
    finally:
        sys.stderr = original


# ---- URL + parse helpers ------------------------------------------


def _add_query(url: str, **params: Any) -> str:
    """Return ``url`` with ``params`` set (existing kept, duplicates overwritten)."""
    parts = urllib.parse.urlparse(url)
    q = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    q.update({k: str(v) for k, v in params.items()})
    return urllib.parse.urlunparse(parts._replace(query=urllib.parse.urlencode(q)))


def _bare_doi(doi: str) -> str:
    """Strip the doi.org prefix → bare DOI for the CORE query."""
    d = (doi or "").strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if d.lower().startswith(prefix):
            d = d[len(prefix):]
            break
    return d.strip()


def _first_author(work: dict[str, Any]) -> str:
    auths = work.get("authorships") or []
    if auths:
        name = ((auths[0].get("author") or {}).get("display_name") or "").strip()
        if name:
            return name
    return "Unknown"


def _work_date(work: dict[str, Any]) -> _dt.date | None:
    d = ac.parse_iso_date(work.get("publication_date"))
    if d is None and work.get("publication_year"):
        d = ac.parse_iso_date(str(work.get("publication_year")))
    return d


def _openalex_works_url(
    filter_str: str, *, per_page: int = PAGE_SIZE, cursor: str = "*",
) -> str:
    return _add_query(
        f"{OPENALEX_BASE}/works",
        filter=filter_str, per_page=per_page, cursor=cursor,
    )


def _core_doi_search_url(doi: str) -> str:
    """CORE search-by-DOI URL, KEY-FREE (the api_key is added at fetch time)."""
    return _add_query(f"{CORE_BASE}/search/works", q=f'doi:"{doi}"', limit=1)


# ---- Stage 1: OpenAlex discovery ----------------------------------


@dataclass
class DiscoveryStatus:
    """Why OpenAlex discovery ended early; empty when it ran to the end."""
    stopped: str = ""


def _iter_openalex(
    filter_str: str, fetcher: ac.Fetcher, api_key: str = "",
    status: DiscoveryStatus | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield OpenAlex works, following cursor pagination, bounded by MAX_PAGES.

    A non-empty ``api_key`` is added as the ``api_key`` query parameter at
    the fetch boundary only. A failed or unparseable page ends discovery and
    is recorded in ``status`` so the caller can report an incomplete run.
    """
    cursor: str | None = "*"
    pages = 0
    while cursor and pages < MAX_PAGES:
        url = _openalex_works_url(filter_str, cursor=cursor)
        if api_key:
            url = _add_query(url, api_key=api_key)
        result = fetcher.fetch(url)
        if not result.ok or not result.text:
            # Say why discovery ended (e.g. 429 once the keyless daily budget
            # is spent); the URL is not printed because it may carry the key.
            reason = f"OpenAlex returned HTTP {result.status} on page {pages + 1}"
            sys.stderr.write(f"  {reason}; discovery stopped.\n")
            if status is not None:
                status.stopped = reason
            return
        try:
            data = json.loads(result.text)
        except json.JSONDecodeError:
            reason = f"OpenAlex page {pages + 1} was not valid JSON"
            sys.stderr.write(f"  {reason}; discovery stopped.\n")
            if status is not None:
                status.stopped = reason
            return
        results = data.get("results") or []
        for work in results:
            yield work
        # Stop on an empty page even if a cursor is echoed, to avoid loops.
        if not results:
            return
        cursor = (data.get("meta") or {}).get("next_cursor")
        pages += 1


def windowed_filter(options: ProcessOptions) -> str:
    """The exact OpenAlex filter sent: the selection plus the date window."""
    since = options.since or ac.parse_iso_date(DEFAULT_SINCE)
    until = options.until or ac.parse_iso_date(PRESETS[options.preset].until)
    return (
        f"{options.openalex_filter}"
        f",from_publication_date:{since.isoformat()}"
        f",to_publication_date:{until.isoformat()}"
    )


def discover_items(
    options: ProcessOptions, fetcher: ac.Fetcher,
    status: DiscoveryStatus | None = None,
) -> Iterable[ItemMeta]:
    """Iterate OpenAlex works under the discipline/OA/year filter; yield the
    ones that carry a DOI (required for the CORE full-text join)."""
    filter_str = windowed_filter(options)
    for work in _iter_openalex(
        filter_str, fetcher, options.openalex_api_key, status,
    ):
        doi = _bare_doi(work.get("doi") or "")
        if not doi:
            continue  # no DOI → can't join to CORE
        title = (work.get("title") or work.get("display_name") or "").strip()
        yield ItemMeta(
            locator=f"https://doi.org/{doi}",
            title=title,
            date=_work_date(work),
            doi=doi,
            author=_first_author(work),
        )


# ---- Stage 2: CORE full text --------------------------------------


def _core_fulltext(
    doi: str, options: ProcessOptions, fetcher: ac.Fetcher,
) -> str | None:
    """Fetch the CORE record for ``doi`` and return its fullText, or None.

    The api_key is added here, at the fetch boundary, so it never enters a
    stored URL. Raises ``CoreSkip`` with ``core-rate-limited`` on HTTP 429,
    ``core-auth-failed`` on 401/403 (a bad or revoked key, or a robots
    refusal), ``core-unavailable`` on a network error (status 0) or 5xx, and
    ``core-public-placeholder`` when fullText is CORE's keyless placeholder
    rather than the article. Any other non-2xx answer is "no record".
    """
    if not doi:
        return None
    url = _add_query(_core_doi_search_url(doi), api_key=options.core_api_key)
    result = fetcher.fetch(url)
    if result.status == 429:
        raise CoreSkip("core-rate-limited")
    if result.status in (401, 403):
        raise CoreSkip("core-auth-failed")
    if result.status == 0 or result.status >= 500:
        raise CoreSkip("core-unavailable")
    if not result.ok or not result.text:
        return None
    try:
        data = json.loads(result.text)
    except json.JSONDecodeError:
        return None
    results = data.get("results") or []
    if not results:
        return None
    full_text = results[0].get("fullText")
    if not isinstance(full_text, str) or not full_text.strip():
        return None
    if len(full_text.strip()) < 200 and _CORE_PLACEHOLDER_RE.search(full_text):
        raise CoreSkip("core-public-placeholder")
    return full_text


def extract_one(
    item: ItemMeta, options: ProcessOptions, fetcher: ac.Fetcher,
) -> tuple[str, str, str, _dt.date | None]:
    """Resolve one work's full text via CORE. Returns ``("", …)`` to skip
    (CORE has no record / no fullText for this DOI); raises ``CoreSkip``
    for a rate limit or the keyless placeholder."""
    full_text = _core_fulltext(item.doi, options, fetcher)
    if not full_text:
        return "", "", "", None
    return full_text, item.title, options.author or item.author, item.date


# ---- Empirical-shape screen ---------------------------------------


@dataclass
class ShapeCounts:
    """What the empirical-shape screen counted in one text."""
    headings: list[str]
    p_values: int
    intervals: int
    words: int
    test_stats: int = 0

    @property
    def stats(self) -> int:
        return self.p_values + self.intervals

    @property
    def stats_per_1k(self) -> float:
        return 1000.0 * self.stats / self.words if self.words else 0.0

    @property
    def is_empirical(self) -> bool:
        if len(self.headings) >= EMPIRICAL_HEADING_MIN:
            return True
        corroborated = (
            self.test_stats >= EMPIRICAL_TEST_STATS_MIN
            or (self.p_values > 0 and self.intervals > 0)
        )
        return (
            corroborated
            and self.stats >= EMPIRICAL_STATS_MIN
            and self.stats_per_1k >= EMPIRICAL_STATS_PER_1K
        )

    def detail(self) -> str:
        return (
            f"headings={len(self.headings)}"
            f"[{','.join(self.headings)}] "
            f"p_values={self.p_values} intervals={self.intervals} "
            f"test_stats={self.test_stats} "
            f"stats_per_1k_words={self.stats_per_1k:.2f} words={self.words}"
        )


def empirical_shape(text: str) -> ShapeCounts:
    """Count Methods/Results-type headings and p-values / confidence intervals.

    A heading is a whole line (after any section number and a trailing colon
    or period) that names an empirical-report section.
    """
    headings: set[str] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or len(line) > 60:
            continue
        label = _HEADING_NUMBER_RE.sub("", line).rstrip(":.").strip()
        label = re.sub(r"\s+", " ", label).lower()
        if label in _EMPIRICAL_HEADINGS:
            headings.add(label)
    return ShapeCounts(
        headings=sorted(headings),
        p_values=len(_P_VALUE_RE.findall(text)),
        intervals=len(_CI_RE.findall(text)),
        words=len(re.findall(r"\S+", text)),
        test_stats=len(_TEST_STATISTIC_RE.findall(text)),
    )


# ---- Per-article processing ---------------------------------------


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
    """Preprocess -> length-gate -> empirical-shape screen -> hash -> dedupe
    -> piece. Mutates summary.

    An empty body is recorded as ``no-fulltext`` (CORE had no usable text)
    rather than the generic empty-body reason."""
    if not body_text or len(body_text.strip()) < 200:
        summary.skipped_filtered += 1
        summary.log_skip(
            reason="no-fulltext", url=item.locator,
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

    word_count = len(re.findall(r"\S+", cleaned))
    if word_count < options.min_words:
        summary.skipped_filtered += 1
        summary.log_skip(
            reason="below-min-words", url=item.locator,
            detail=f"words={word_count} < {options.min_words}",
        )
        return None

    if options.empirical_shape == "skip":
        # Screened on the raw text, where section headings are still lines.
        shape = empirical_shape(body_text)
        if shape.is_empirical:
            summary.skipped_filtered += 1
            summary.log_skip(
                reason="empirical-shape", url=item.locator,
                detail=shape.detail(),
            )
            return None

    piece = ac.AcquiredPiece(
        title=title or "untitled",
        author=author or "Unknown",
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
        piece.content_hash, options.output_dir,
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


def selection_record(options: ProcessOptions) -> dict[str, Any]:
    """The OpenAlex selection behind a run, for the sidecar (no credentials)."""
    return {
        "preset": options.preset,
        "filter_overridden": options.filter_overridden,
        "filter": windowed_filter(options),
        "empirical_shape": options.empirical_shape,
    }


def emit_piece(
    piece: ac.AcquiredPiece, *, options: ProcessOptions, summary: ac.RunSummary,
) -> None:
    """Write piece + sidecar + manifest entry. No-op for dry-run.

    The sidecar's ``openalex_selection`` records how the work was chosen, so
    pools built under different presets or filters can be told apart.
    """
    if options.dry_run:
        sys.stderr.write(
            f"  [dry-run] would write {piece.filename_stem()} "
            f"({piece.word_count} words)\n"
        )
        summary.acquired += 1
        return
    text_path, _meta_path = ac.write_piece(
        piece, output_dir=options.output_dir, scraper_version=SCRAPER_VERSION,
        extra_meta={"openalex_selection": selection_record(options)},
    )
    entry = ac.compose_manifest_entry(
        piece, text_path=text_path,
        manifest_relative_to=options.manifest_path.parent,
    )
    ac.append_manifest_entry(options.manifest_path, entry)
    summary.acquired += 1
    sys.stderr.write(
        f"  acquired {text_path.name} ({piece.word_count} words)\n"
    )


# ---- CLI ----------------------------------------------------------


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=TOOL_NAME,
        description=(
            "Acquire academic scholarly articles via OpenAlex (discipline/OA "
            "filter) + CORE (full text) into the impostor pool (the "
            "scholarly_article population baseline). See "
            "internal/SPEC_acquire_openalex_core.md."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--api-key", default=None,
                   help="CORE (api.core.ac.uk) key. Defaults to $CORE_API_KEY. "
                        "Required: without a key the run stops before any "
                        "request. The optional OpenAlex key is read from "
                        f"${OPENALEX_KEY_ENV} only.")
    p.add_argument("--core-backoff-seconds", type=float,
                   default=DEFAULT_CORE_BACKOFF_SECONDS,
                   help="First wait after a CORE HTTP 429, doubled on each "
                        "consecutive 429 (default: "
                        f"{DEFAULT_CORE_BACKOFF_SECONDS:g}).")
    p.add_argument("--core-max-429", type=int, default=DEFAULT_CORE_MAX_429,
                   help="Stop the run after this many consecutive CORE HTTP "
                        f"429 responses (default: {DEFAULT_CORE_MAX_429}).")
    p.add_argument("--preset", choices=sorted(PRESETS), default=DEFAULT_PRESET,
                   help="Named OpenAlex discovery filter and --until default "
                        f"(default: {DEFAULT_PRESET}). 'argumentative': "
                        "English CC-licensed articles in philosophy, law, "
                        "political science, public administration, history "
                        "and humanities subfields, with a repository full-text "
                        f"copy, until {DEFAULT_UNTIL}. 'social-sciences-domain': "
                        "the earlier whole-Social-Sciences-domain filter, "
                        f"until {LEGACY_UNTIL}. The empirical-shape screen "
                        "applies under either preset; add --empirical-shape "
                        "keep to reproduce a pre-VP-ARC2 pool exactly. The "
                        "sidecar records the preset and filter used.")
    p.add_argument("--openalex-filter", default=None,
                   help="OpenAlex filter string that replaces the preset's "
                        "(the date window is still appended from "
                        "--since/--until). Verify hit counts with --dry-run.")
    p.add_argument("--empirical-shape", choices=["skip", "keep"],
                   default="skip",
                   help="'skip' (default) drops a fetched text shaped like an "
                        "empirical report: two or more Methods/Results-type "
                        "headings, or dense p-values and confidence "
                        "intervals (logged as empirical-shape with counts). "
                        "'keep' turns the screen off.")

    # Persona / impostor metadata.
    p.add_argument("--persona", default="scholar",
                   help="Persona slug for emitted entries (default: scholar).")
    p.add_argument("--author", default="",
                   help="Author display name override. Default: the first "
                        "author from OpenAlex.")
    p.add_argument("--impostor-for", nargs="+", required=True,
                   help=("Persona slug(s) this impostor pool serves "
                         "(required; the schema rejects empty)."))
    p.add_argument("--register", required=True,
                   help="Manifest register; use scholarly_article.")
    p.add_argument("--register-match",
                   choices=["high", "medium", "low"], default="high")
    p.add_argument("--topic-match",
                   choices=["high", "medium", "low"], default="medium")
    p.add_argument("--consent-status", required=True,
                   choices=[
                       "public_record", "cc_licensed", "fair_use_research",
                       "author_consent", "undocumented",
                   ],
                   help="Consent / legal posture. cc_licensed matches the "
                        "default filter's CC-license constraint; if you widen "
                        "--openalex-filter beyond CC licenses (e.g. bare "
                        "is_oa:true admits unlicensed bronze OA), use "
                        "fair_use_research instead.")
    p.add_argument("--era",
                   choices=[
                       "pre_chatgpt", "pre_ai_widespread",
                       "post_ai_widespread", "undated",
                   ],
                   default="pre_chatgpt")

    # Date window + caps.
    p.add_argument("--since", default=DEFAULT_SINCE,
                   help=f"Inclusive lower-bound date (default: {DEFAULT_SINCE}).")
    p.add_argument("--until", default=None,
                   help="Inclusive upper-bound date (default: the preset's; "
                        f"{DEFAULT_UNTIL} for {DEFAULT_PRESET}).")
    p.add_argument("--max-items", type=int, default=500,
                   help="Maximum articles to acquire (default: 500).")
    p.add_argument("--min-words", type=int, default=3000,
                   help="Drop articles below this cleaned word count "
                        "(default: 3000; academic articles run long).")

    # Output paths.
    p.add_argument("--output-dir",
                   help=("Where to write .txt and .meta.json files. Defaults "
                         "to <baselines>/impostors/<register>/<persona>/."))
    p.add_argument("--emit-manifest",
                   help=("Where to write draft manifest JSONL. Defaults to "
                         "<output-dir>/draft_manifest.jsonl."))
    p.add_argument("--out", help="Write summary report here (JSON).")

    # Behavior.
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
                   help=("Comma-separated subset of preprocessing rules. "
                         "Default: all standard rules."))
    p.add_argument("--strip-aggressive", action="store_true",
                   help="Also apply aggressive (link/citation) strip rules.")

    return p


def parse_options(args: argparse.Namespace) -> ProcessOptions:
    core_api_key = args.api_key or os.environ.get("CORE_API_KEY") or ""
    preset = PRESETS[args.preset]
    until = args.until or preset.until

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

    acquired_via = f"acquire_openalex_core_{_dt.date.today().isoformat()}"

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
        until=ac.parse_iso_date(until),
        openalex_filter=args.openalex_filter or preset.openalex_filter,
        core_api_key=core_api_key,
        output_dir=output_dir,
        manifest_path=manifest_path,
        max_items=args.max_items,
        min_words=args.min_words,
        dry_run=args.dry_run,
        allow_non_prose=args.allow_non_prose,
        strip_rules=args.strip_rules,
        strip_aggressive=args.strip_aggressive,
        acquired_via=acquired_via,
        openalex_api_key=os.environ.get(OPENALEX_KEY_ENV, "").strip(),
        core_backoff_seconds=max(0.0, float(getattr(
            args, "core_backoff_seconds", DEFAULT_CORE_BACKOFF_SECONDS,
        ))),
        core_max_429=max(1, int(getattr(args, "core_max_429", DEFAULT_CORE_MAX_429))),
        preset=args.preset,
        empirical_shape=args.empirical_shape,
        filter_overridden=bool(args.openalex_filter)
        and args.openalex_filter != preset.openalex_filter,
    )


def run(args: argparse.Namespace, fetcher: ac.Fetcher | None = None) -> int:
    """Top-level acquisition driver. Returns the shell exit code."""
    options = parse_options(args)

    paths_to_check = [options.output_dir, options.manifest_path]
    if args.out:
        paths_to_check.append(Path(args.out).expanduser())
    ac.check_output_privacy(
        paths_to_check, allow_public=args.allow_public_output, tool=TOOL_NAME,
    )

    if not options.core_api_key:
        sys.stderr.write(
            "error: no CORE api key (--api-key or $CORE_API_KEY). CORE "
            "returns only a placeholder and then HTTP 429 without one, so "
            "nothing could be acquired. Stopping before any request.\n"
        )
        return 2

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
    secrets = [options.core_api_key, options.openalex_api_key]

    sys.stderr.write(
        f"Acquiring scholarly articles ({options.since}..{options.until}) "
        f"into {options.output_dir}\n"
        f"OpenAlex preset: {options.preset}"
        f"{' (filter replaced by --openalex-filter)' if options.filter_overridden else ''}\n"
        f"OpenAlex filter: {options.openalex_filter}\n"
        f"Empirical-shape screen: {options.empirical_shape}\n"
        f"OpenAlex api key: {'set' if options.openalex_api_key else 'not set'}"
        f" (${OPENALEX_KEY_ENV})\n"
        f"Persona: {options.persona} (impostor_for: {options.impostor_for})\n"
    )

    consecutive_429 = 0
    consecutive_placeholder = 0
    consecutive_unavailable = 0
    stop_reason = ""
    stop_code = 1
    discovery = DiscoveryStatus()

    def fetch_with_backoff(item: ItemMeta) -> tuple[str, str, str, _dt.date | None] | None:
        """extract_one, retrying the same DOI after a backoff on HTTP 429.

        Returns None (after logging the skip) when the item is skipped.
        """
        nonlocal consecutive_429, consecutive_placeholder, consecutive_unavailable
        nonlocal stop_reason, stop_code
        while True:
            try:
                extracted = extract_one(item, options, fetcher)
            except CoreSkip as skip:
                if skip.reason == "core-auth-failed":
                    summary.skipped_network_error += 1
                    summary.log_skip(reason=skip.reason, url=item.locator)
                    stop_reason = (
                        "CORE refused the request (HTTP 401/403): check that "
                        "the CORE key is valid and that robots.txt allows the "
                        "API host"
                    )
                    stop_code = 2
                    return None
                if skip.reason == "core-unavailable":
                    consecutive_429 = 0
                    consecutive_unavailable += 1
                    summary.skipped_network_error += 1
                    summary.log_skip(reason=skip.reason, url=item.locator)
                    if consecutive_unavailable >= CORE_UNAVAILABLE_STOP:
                        stop_reason = (
                            f"CORE was unreachable or answered HTTP 5xx "
                            f"{consecutive_unavailable} times in a row"
                        )
                    return None
                if skip.reason == "core-rate-limited":
                    consecutive_unavailable = 0
                    consecutive_429 += 1
                    if consecutive_429 >= options.core_max_429:
                        summary.skipped_network_error += 1
                        summary.log_skip(
                            reason=skip.reason, url=item.locator,
                            detail=f"{consecutive_429} consecutive HTTP 429",
                        )
                        stop_reason = (
                            f"CORE returned HTTP 429 {consecutive_429} times "
                            "in a row"
                        )
                        return None
                    delay = options.core_backoff_seconds * 2 ** (consecutive_429 - 1)
                    sys.stderr.write(
                        f"  CORE rate limited (HTTP 429); backing off "
                        f"{delay:g}s before retrying {item.locator}\n"
                    )
                    time.sleep(delay)
                    continue
                consecutive_429 = 0
                consecutive_unavailable = 0
                consecutive_placeholder += 1
                summary.skipped_filtered += 1
                summary.log_skip(reason=skip.reason, url=item.locator)
                if consecutive_placeholder >= CORE_PLACEHOLDER_STOP:
                    stop_reason = (
                        f"CORE returned its public-API placeholder instead of "
                        f"full text {consecutive_placeholder} times in a row "
                        "(check that the key grants full-text access)"
                    )
                return None
            except Exception as exc:
                summary.skipped_parse_error += 1
                summary.log_skip(
                    reason="extract-error", url=item.locator,
                    detail=_redact(f"{type(exc).__name__}: {exc}", secrets),
                )
                return None
            consecutive_429 = 0
            consecutive_unavailable = 0
            if extracted[0]:
                # Only real full text shows the key works; a no-record
                # answer between placeholders does not.
                consecutive_placeholder = 0
            return extracted

    with _stderr_redacting(secrets):
        for item in discover_items(options, fetcher, discovery):
            if summary.acquired >= options.max_items or stop_reason:
                break
            extracted = fetch_with_backoff(item)
            if extracted is None:
                continue
            body_text, title, author, date = extracted
            piece = process_one_item(
                item, body_text, title, author, date,
                options=options, summary=summary,
            )
            if piece is not None:
                emit_piece(piece, options=options, summary=summary)

    if not stop_reason and discovery.stopped:
        # Discovery ended on a failed page, so the window is not exhausted.
        stop_reason = f"{discovery.stopped}; discovery did not reach the end"
    if stop_reason:
        sys.stderr.write(f"Stopped early: {stop_reason}.\n")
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
        # treat the window as exhausted. Re-running resumes via dedupe. A
        # refused key is a configuration error (2), like a missing one.
        return stop_code
    if summary.acquired == 0 and not args.allow_empty and not any(
        s.get("reason") == "duplicate-hash" for s in summary.skip_log
    ):
        # Zero acquired with no duplicate-hash skip seen: nothing matched the
        # source/filters (a likely misconfiguration), not a dedupe-only rerun.
        sys.stderr.write(
            "No articles acquired and nothing matched the source/filters. "
            "Verify the CORE api key, the OpenAlex filter (--dry-run shows hit "
            "counts), and CORE full-text coverage; pass --allow-empty to allow "
            "an empty run.\n"
        )
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
