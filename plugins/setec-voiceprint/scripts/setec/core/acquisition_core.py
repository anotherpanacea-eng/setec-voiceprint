"""acquisition_core.py — shared helpers for corpus acquisition.

The acquisition scripts (`acquire_blog.py`, future `acquire_magazine.py`,
and `pdf_extract.py`) share a common pipeline:

  fetch → extract plain text → preprocess (corpus hygiene) → hash →
    deduplicate → write `.txt` + `.meta.json` → emit draft manifest entry.

This module factors out the parts that don't vary by source: slug rules,
content hashing, date-to-era mapping, stable private identifier redaction,
the output-path convention, the fetcher protocol that tests can substitute,
the per-file write, the manifest entry composer, and the run-summary
aggregator. Acquisition scripts import these helpers instead of reimplementing
them, keeping per-script code focused on source-specific extraction (Substack
selectors vs. WordPress selectors vs. PDF text-layer extraction).

Privacy: all output paths are checked against the marker-based
`ai-prose-baselines-private` rule that voice-profile tools already use
(`voice_profile.is_private_output_path`, mirrored in
`voice_drift_tracker._check_output_privacy`). Impostor text is voice-
cloning input from someone else's prose; it is never published or
distributed. The acquisition pipeline writes only into a private path
unless the user explicitly opts out with `--allow-public-output`.

Network behavior: the `Fetcher` class is the only place HTTP happens.
Tests inject a `FixtureFetcher` that maps URLs to local fixture files,
so the acquisition scripts can be exercised end-to-end without network
access. Production runs construct a `RequestsFetcher` that honors
`robots.txt`, applies a per-host rate limit, and identifies itself
with a SETEC user-agent header.
"""

# Moved verbatim from setec.surfaces.acquisition_core (CB-5). That surface
# re-exports every name here as the same object and keeps TASK_SURFACE and
# pdf_text_from_bytes (which imports the pdf_extract surface).

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.robotparser
import uuid
from dataclasses import dataclass, field, asdict
from setec.core import acquisition_primitives as _acq_primitives
from setec.core import atomic_publish as _private_publish
from setec.core.atomic_publish import PRIVATE_DIRECTORY_MODE, PRIVATE_FILE_MODE
from setec.paths import scripts_dir
from pathlib import Path
from typing import Any, Callable, Iterable, Optional


# Default User-Agent advertised to upstream sites. Identifies the
# framework + a stable contact route so site operators can correlate
# traffic and reach out if our scraping bothers them.
DEFAULT_USER_AGENT = (
    "setec-voiceprint/{version} (+https://github.com/anotherpanacea-eng/"
    "setec-voiceprint)"
)


# Marker directory name for the private-safe path check. Owned by
# `setec.core.acquisition_primitives` (L1) and re-exported here so this
# surface's existing callers are unaffected; see that module for why.
PRIVATE_DIR_NAME = _acq_primitives.PRIVATE_DIR_NAME


# Default base directory for acquired text. Resolved through the
# `SETEC_BASELINES_DIR` env var if set, else falls back to a sibling
# of the repo (the documented standard layout).
DEFAULT_BASELINES_ENV = "SETEC_BASELINES_DIR"


DEFAULT_BASELINES_FALLBACK = (
    Path.home() / "Library" / "CloudStorage" / "Dropbox" / "80-89 Projects"
    / "82 Stylometry" / "ai-prose-baselines-private"
)


def _filesystem_path(path: Path) -> Path | str:
    """Return an OS-call path, adding extended-length syntax on Windows.

    A UUID temp sibling can cross ``MAX_PATH`` even when the final path does
    not. Keep caller-facing ``Path`` values ordinary, do not resolve links,
    and leave POSIX calls on their existing path objects.
    """
    if os.name != "nt":
        return path
    absolute = os.path.abspath(os.fspath(path))
    if absolute.startswith("\\\\?\\"):
        return absolute
    if absolute.startswith("\\\\"):
        return "\\\\?\\UNC\\" + absolute[2:]
    return "\\\\?\\" + absolute


_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


_SLUG_TRIM_RE = re.compile(r"^-+|-+$")


def slugify(text: str, *, max_length: int = 80) -> str:
    """Filename-safe slug: ASCII-folded, lowercase, hyphenated.

    Unicode is normalized to NFKD then encoded as ASCII (with
    non-encodable characters dropped) so European diacritics and
    smart quotes don't leak into filenames. The result is bounded
    to ``max_length`` to keep paths well under typical filesystem
    limits even after parent directories are prepended.

    Empty results (text that was all punctuation or non-ASCII)
    return ``"untitled"`` rather than an empty string so callers
    don't accidentally write to a directory-named file.
    """
    if not text:
        return "untitled"
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    lowered = folded.lower()
    slug = _SLUG_NON_ALNUM_RE.sub("-", lowered)
    slug = _SLUG_TRIM_RE.sub("", slug)
    if not slug:
        return "untitled"
    if len(slug) > max_length:
        # Trim at a word boundary if possible.
        slug = slug[:max_length].rsplit("-", 1)[0] or slug[:max_length]
    return slug


def author_to_persona_slug(author: str, *, suffix: str = "personal") -> str:
    """Generate a deterministic persona slug from an author's name.

    Rule: ``lastname_firstname_<suffix>`` for two-or-more-token names,
    ``<single>_<suffix>`` for one-token names. Unicode is normalized
    to ASCII; punctuation stripped; tokens joined on underscore.

    The spec calls this out for `acquire_magazine.py`'s
    ``--persona-from-author`` mode but the rule is generic enough to
    factor here. Tests pin the slug for stability across runs.
    """
    folded = unicodedata.normalize("NFKD", author or "")
    folded = folded.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9\s-]", " ", folded).strip()
    parts = [p for p in re.split(r"[\s-]+", cleaned) if p]
    if not parts:
        return f"unknown_{suffix}"
    if len(parts) == 1:
        return f"{parts[0].lower()}_{suffix}"
    last = parts[-1].lower()
    first = "_".join(p.lower() for p in parts[:-1])
    return f"{last}_{first}_{suffix}"


compute_content_hash = _acq_primitives.compute_content_hash


_ISO_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?$")


def parse_iso_date(text: str | None) -> _dt.date | None:
    """Parse an ISO partial date (`YYYY`, `YYYY-MM`, or `YYYY-MM-DD`).

    Returns ``None`` for null/empty/unparseable input rather than
    raising — acquisition data is messy and a malformed date should
    skip a single entry's date filter rather than abort the run.

    Bare-year and year-month strings are anchored to January 1 / day 1
    so callers can compare with ``<=`` / ``>=`` against a window.
    """
    if not text:
        return None
    text = str(text).strip()
    m = _ISO_DATE_RE.match(text)
    if not m:
        # Try python-dateutil if installed for non-ISO feed formats.
        try:
            from dateutil import parser as _du_parser  # type: ignore
        except ImportError:
            return None
        try:
            parsed = _du_parser.parse(text, default=_dt.datetime(1970, 1, 1))
        except (ValueError, OverflowError):
            return None
        return parsed.date()
    year = int(m.group(1))
    month = int(m.group(2)) if m.group(2) else 1
    day = int(m.group(3)) if m.group(3) else 1
    try:
        return _dt.date(year, month, day)
    except ValueError:
        return None


def era_from_date(date: _dt.date | None) -> str:
    """Map an acquisition date onto the manifest's coarse AI-era bands."""
    if date is None:
        return "undated"
    if date < _dt.date(2022, 11, 1):
        return "pre_chatgpt"
    if date < _dt.date(2024, 7, 1):
        return "pre_ai_widespread"
    return "post_ai_widespread"


class StableRedactionMap:
    """Persist raw identifiers behind stable sequential private labels.

    The persisted JSON map is the only place raw recipient/contact identifiers
    live.  Callers select the public label prefix and key normalization rule;
    ``reuse_gaps`` preserves source-specific numbering contracts.
    """

    def __init__(
        self,
        path: Path,
        *,
        label_prefix: str,
        normalize_key: Callable[[str], str] | None = None,
        display_names: dict[str, str] | None = None,
        reuse_gaps: bool = True,
        map_name: str | None = None,
        error_factory: Callable[[str], Exception] = ValueError,
    ) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", label_prefix):
            raise ValueError("label_prefix must be a lowercase identifier")
        self.path = path
        self.label_prefix = label_prefix
        self._normalize_key = normalize_key or (lambda value: value)
        self._reuse_gaps = reuse_gaps
        self._map_name = map_name or f"{label_prefix} map"
        self._error_factory = error_factory
        self._map: dict[str, str] = {}
        self._display_names = {
            self._normalize_key(key): value
            for key, value in (display_names or {}).items()
        }

        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                self._fail(f"could not read {self._map_name} {path}: {exc}")
            label_re = re.compile(rf"{re.escape(label_prefix)}_[0-9]+")
            if not isinstance(loaded, dict) or not all(
                isinstance(key, str)
                and isinstance(label, str)
                and label_re.fullmatch(label)
                for key, label in loaded.items()
            ):
                self._fail(
                    f"{self._map_name} {path} must be a JSON object mapping "
                    f"strings to {label_prefix}_NN labels."
                )
            normalized = {
                self._normalize_key(key): label for key, label in loaded.items()
            }
            if len(normalized) != len(loaded):
                self._fail(
                    f"{self._map_name} {path} contains duplicate normalized keys."
                )
            if len(set(normalized.values())) != len(normalized):
                self._fail(
                    f"{self._map_name} {path} reuses a {label_prefix}_NN label."
                )
            self._map = normalized

    def _fail(self, message: str) -> None:
        raise self._error_factory(message)

    def _used_numbers(self) -> set[int]:
        prefix = f"{self.label_prefix}_"
        return {
            int(label.removeprefix(prefix)) for label in self._map.values()
        }

    def _next_unused(self) -> str:
        used = self._used_numbers()
        if self._reuse_gaps:
            number = 1
            while number in used:
                number += 1
        else:
            number = max(used, default=0) + 1
        return f"{self.label_prefix}_{number:02d}"

    def ensure_all(self, identifiers: Iterable[str]) -> None:
        """Assign missing identifiers deterministically in normalized order."""
        normalized = {self._normalize_key(value) for value in identifiers}
        for identifier in sorted(normalized):
            if identifier not in self._map:
                self._map[identifier] = self._next_unused()

    def stable_id(self, identifier: str) -> str:
        normalized = self._normalize_key(identifier)
        if normalized not in self._map:
            self.ensure_all([normalized])
        return self._map[normalized]

    def display(self, identifier: str) -> str:
        normalized = self._normalize_key(identifier)
        stable = self.stable_id(normalized)
        return self._display_names.get(normalized, stable)

    def entry_count(self) -> int:
        """Number of raw->label assignments currently held.

        A durability-conscious caller compares this across pieces to detect when
        a new label appeared and the map must be re-persisted before the next
        dependent record commits.  Kept as an explicit method (not ``__len__``)
        so the object's truthiness is unchanged for existing callers.
        """
        return len(self._map)

    def save(self, *, fsync: bool = False) -> None:
        """Persist the raw->label map to ``self.path`` atomically.

        The default (``fsync=False``) preserves the historical, non-durable write
        byte-for-byte — including platform newline translation — for every
        existing caller.  ``fsync=True`` makes the write crash-durable: it writes
        an exact-byte (LF) payload to a uniquely-named temp, flushes it to disk,
        reads it back and verifies it before the atomic ``os.replace``.  A caller
        that treats a manifest row as its commit marker (e.g.
        ``acquire_gmail_sent``) uses ``fsync=True`` so the label map is on disk
        before it commits any row that references those labels.
        """
        _private_mkdir(self.path.parent)
        payload = json.dumps(self._map, indent=2, sort_keys=True) + "\n"
        if not fsync:
            tmp = self.path.with_name(self.path.name + ".tmp")
            with _open_private(tmp, os.O_TRUNC, encoding="utf-8") as fh:
                fh.write(payload)
            tmp.replace(self.path)
            return
        tmp = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with _open_private(tmp, os.O_EXCL, encoding="utf-8", newline="") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            if tmp.read_text(encoding="utf-8") != payload:
                raise OSError(
                    f"{self._map_name} read-back mismatch for {self.path}"
                )
            os.replace(tmp, self.path)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


def _private_mkdir(directory: Path) -> None:
    """Create any missing directories owner-only (0700) whatever the umask.

    Existing directories are never hardened. POSIX retains its pathname
    behavior; native Windows creation refuses indirect ancestor nodes.
    """
    missing = []
    current = Path(directory)
    while not current.exists():
        missing.append(current)
        current = current.parent
    for path in reversed(missing):
        try:
            if os.name == "nt":
                _private_publish.create_private_directory(path)
            else:
                os.mkdir(path, PRIVATE_DIRECTORY_MODE)
        except FileExistsError:
            continue
        if os.name == "posix":
            os.chmod(path, PRIVATE_DIRECTORY_MODE)


def _open_private(path, flag: int, *, binary: bool = False, **text_kwargs):
    """Open ``path`` for writing, creating it owner-only (0600) whatever the umask.

    Acquired text, sidecars, manifests and redaction maps are private corpus
    material; with the usual umask 022 a plain open would leave them
    world-readable, and the Gmail pipeline then refuses its own artifacts.
    """
    if os.name == "nt":
        fd = _private_publish.open_private_descriptor(path, os.O_WRONLY | os.O_CREAT | flag)
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | flag, PRIVATE_FILE_MODE)
    if os.name == "posix":
        try:
            os.fchmod(fd, PRIVATE_FILE_MODE)
        except BaseException:
            os.close(fd)
            raise
    # fdopen owns the descriptor from here, closing it itself if it fails.
    mode = ("a" if flag & os.O_APPEND else "w") + ("b" if binary else "")
    return os.fdopen(fd, mode, **text_kwargs)


is_private_safe_path = _acq_primitives.is_private_safe_path


check_output_privacy = _acq_primitives.check_output_privacy


add_allow_empty_arg = _acq_primitives.add_allow_empty_arg


def resolve_baselines_dir(env_var: str = DEFAULT_BASELINES_ENV) -> Path:
    """Return the configured baselines root.

    Order of resolution:
      1. ``$SETEC_BASELINES_DIR`` if set.
      2. Sibling ``ai-prose-baselines-private`` next to the repo, if
         it exists.
      3. ``DEFAULT_BASELINES_FALLBACK``.

    Acquisition output goes under ``<baselines>/impostors/<register>/
    <author_slug>/`` by default; the per-script ``--output-dir`` flag
    overrides.
    """
    import os
    env_val = os.environ.get(env_var)
    if env_val:
        return Path(env_val).expanduser()
    # Preserve the legacy scripts-root depth in dev, marketplace installs
    # and copied plugins; the sibling lives next to that root.
    repo_root = scripts_dir().parents[2]
    sibling = repo_root.parent / PRIVATE_DIR_NAME
    if sibling.exists():
        return sibling
    return DEFAULT_BASELINES_FALLBACK


def default_output_dir(
    register: str, author_slug: str, *, base: Path | None = None,
) -> Path:
    """Default output directory: ``<base>/impostors/<register>/<slug>/``."""
    base = base or resolve_baselines_dir()
    return base / "impostors" / register / author_slug


@dataclass
class FetchResult:
    """Outcome of a single fetch.

    ``status`` mirrors HTTP status codes (200 OK, 404 Not Found, 0 for
    network errors). ``text`` carries the response body decoded as
    UTF-8 with replacement; ``content_type`` is the response's
    ``Content-Type`` header verbatim or ``""`` when unavailable.
    """
    url: str
    status: int
    text: str
    content_type: str = ""
    final_url: str = ""

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300


class Fetcher:
    """Abstract HTTP fetcher.

    Subclasses implement ``_do_fetch(url)``; the base class layers on
    rate limiting, robots.txt enforcement, and book-keeping. Tests use
    `FixtureFetcher`; production scripts use `RequestsFetcher`.

    Why an abstraction: the spec requires fixture-backed CI tests
    that don't depend on network access. Without a swappable fetcher,
    tests would have to monkey-patch ``requests.get`` and ``feedparser
    .parse`` in ways that are brittle across Python versions and
    library updates. With this abstraction, each acquisition script
    accepts an optional ``fetcher`` argument that defaults to
    `RequestsFetcher` and is overridden in tests.
    """

    def __init__(
        self,
        *,
        rate_limit_seconds: float = 2.0,
        user_agent: str = "",
        respect_robots: bool = True,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.rate_limit_seconds = max(0.0, rate_limit_seconds)
        self.user_agent = user_agent or DEFAULT_USER_AGENT
        self.respect_robots = respect_robots
        # Extra request headers (e.g. ``Authorization: Token …``) for
        # APIs that require header auth. Kept on the fetcher (not in the
        # URL) so a credential never lands in a stored source_url.
        # Production (`RequestsFetcher`) merges these into each GET;
        # `FixtureFetcher` ignores them (it maps by URL).
        self.extra_headers = dict(extra_headers or {})
        self._last_fetch_per_host: dict[str, float] = {}
        self._robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.fetch_count = 0

    def fetch(self, url: str) -> FetchResult:
        """Fetch a URL with rate limiting and robots.txt enforcement."""
        if self.respect_robots and not self._robots_allows(url):
            return FetchResult(
                url=url, status=403, text="",
                content_type="text/plain",
                final_url=url,
            )
        self._wait_for_rate_limit(url)
        result = self._do_fetch(url)
        self._record_fetch(url)
        self.fetch_count += 1
        return result

    def _do_fetch(self, url: str) -> FetchResult:  # pragma: no cover
        raise NotImplementedError

    def fetch_bytes(self, url: str) -> bytes | None:
        """Fetch raw bytes (for binary payloads like PDFs).

        Same rate-limit + robots enforcement as ``fetch``; returns the
        response body as bytes, or ``None`` on a robots block / network
        error / non-2xx. Used by the PDF acquisition path
        (``pdf_text_from_bytes``).
        """
        if self.respect_robots and not self._robots_allows(url):
            return None
        self._wait_for_rate_limit(url)
        data = self._do_fetch_bytes(url)
        self._record_fetch(url)
        self.fetch_count += 1
        return data

    def _do_fetch_bytes(self, url: str) -> bytes | None:  # pragma: no cover
        raise NotImplementedError

    def _wait_for_rate_limit(self, url: str) -> None:
        host = urllib.parse.urlparse(url).netloc
        last = self._last_fetch_per_host.get(host)
        if last is None or self.rate_limit_seconds <= 0:
            return
        elapsed = time.monotonic() - last
        if elapsed < self.rate_limit_seconds:
            time.sleep(self.rate_limit_seconds - elapsed)

    def _record_fetch(self, url: str) -> None:
        host = urllib.parse.urlparse(url).netloc
        self._last_fetch_per_host[host] = time.monotonic()

    def _robots_allows(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        host_key = f"{parsed.scheme}://{parsed.netloc}"
        rp = self._robots_cache.get(host_key)
        if rp is None and host_key not in self._robots_cache:
            rp = self._load_robots(host_key)
            self._robots_cache[host_key] = rp
        if rp is None:
            # No robots.txt or fetch failed → allow (fail-open is the
            # robots.txt convention; a missing robots.txt is not a
            # restriction).
            return True
        # `urllib.robotparser.can_fetch` already implements the
        # user-agent matching algorithm: if the named UA matches a
        # specific block, those rules apply; if not, it falls back
        # to the ``*`` block. The previous implementation OR-ed an
        # explicit ``*`` check on top, which let a site's
        # specific-disallow rule for our UA be overridden by an open
        # ``*`` block (we'd proceed even though the site asked us
        # specifically to stay out). One call is the correct
        # behavior — and it honors a UA-specific opt-out.
        return rp.can_fetch(self.user_agent, url)

    def _load_robots(
        self, host_key: str,
    ) -> urllib.robotparser.RobotFileParser | None:
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(f"{host_key}/robots.txt")
        result = self._do_fetch(f"{host_key}/robots.txt")
        if not result.ok or not result.text:
            return None
        # urllib.robotparser parses from a list of lines.
        rp.parse(result.text.splitlines())
        return rp


class FixtureFetcher(Fetcher):
    """Test fetcher backed by a URL→fixture mapping.

    Tests construct one of these with a dict mapping URLs to fixture
    file paths (or directly to FetchResult objects), then pass it to
    the acquisition script's main routine. Unmapped URLs return a 404,
    which lets tests assert that the script handles missing pages
    gracefully without raising.
    """

    def __init__(
        self,
        url_map: dict[str, str | FetchResult | Path],
        *,
        fixture_dir: Path | None = None,
        rate_limit_seconds: float = 0.0,
        respect_robots: bool = False,
    ) -> None:
        super().__init__(
            rate_limit_seconds=rate_limit_seconds,
            respect_robots=respect_robots,
        )
        self.url_map = url_map
        self.fixture_dir = fixture_dir
        self.fetched_urls: list[str] = []

    def _do_fetch(self, url: str) -> FetchResult:
        self.fetched_urls.append(url)
        target = self.url_map.get(url)
        if target is None:
            return FetchResult(url=url, status=404, text="", final_url=url)
        if isinstance(target, FetchResult):
            return target
        # Path or string path to a fixture file.
        path = Path(target)
        if self.fixture_dir is not None and not path.is_absolute():
            path = self.fixture_dir / path
        if not path.is_file():
            return FetchResult(url=url, status=404, text="", final_url=url)
        text = path.read_text(encoding="utf-8")
        # Infer content-type from extension.
        ext = path.suffix.lower()
        content_type = {
            ".xml": "application/xml",
            ".rss": "application/rss+xml",
            ".atom": "application/atom+xml",
            ".html": "text/html",
            ".htm": "text/html",
            ".txt": "text/plain",
            ".json": "application/json",
        }.get(ext, "application/octet-stream")
        return FetchResult(
            url=url, status=200, text=text,
            content_type=content_type, final_url=url,
        )

    def _do_fetch_bytes(self, url: str) -> bytes | None:
        self.fetched_urls.append(url)
        target = self.url_map.get(url)
        if target is None:
            return None
        if isinstance(target, FetchResult):
            return target.text.encode("utf-8")
        path = Path(target)
        if self.fixture_dir is not None and not path.is_absolute():
            path = self.fixture_dir / path
        if not path.is_file():
            return None
        return path.read_bytes()


_QUERY_IN_TEXT_RE = re.compile(r"\?[^\s'\"<>)\]]*")


def url_without_query(url: str) -> str:
    """``url`` with its query string and fragment dropped, for log lines and
    stored locators.

    Keyed APIs (CORE, OpenAlex, GovInfo) carry the key as a query parameter,
    so a printed query string would put the key in the operator's terminal.
    """
    try:
        return urllib.parse.urlsplit(url)._replace(query="", fragment="").geturl()
    except ValueError:
        return _QUERY_IN_TEXT_RE.sub("", url)


def _network_error_line(url: str, exc: BaseException) -> str:
    """The stderr line for a failed request, with no query string anywhere.

    ``requests`` exception messages quote the request path with its query
    ("Max retries exceeded with url: /v3/search?...&api_key=..."), so the
    message is scrubbed as well as the URL.
    """
    message = _QUERY_IN_TEXT_RE.sub("?[query removed]", str(exc))
    return f"  network error: {url_without_query(url)}: {type(exc).__name__}: {message}\n"


def make_requests_fetcher(
    *,
    version: str = "0.0.0",
    rate_limit_seconds: float = 2.0,
    timeout: float = 30.0,
    user_agent: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> Fetcher:
    """Construct a production fetcher backed by the `requests` library.

    Imported lazily so scripts and tests that don't actually fetch
    over the network can run without `requests` installed.

    ``user_agent`` overrides the default SETEC-identifying string;
    pass ``None`` (the default) to use ``DEFAULT_USER_AGENT.format(
    version=version)``. The chosen value is what the fetcher
    advertises both on outgoing HTTP requests AND when consulting
    robots.txt — both checks must agree, so the user-agent threading
    is end-to-end.

    ``extra_headers`` are merged into every GET (e.g. ``{"Authorization":
    "Token <key>"}`` for header-auth APIs like CourtListener). Keeping the
    credential in a header — never in the URL — means it cannot leak into a
    stored ``source_url``.
    """
    try:
        import requests  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "requests is not installed. Install acquisition dependencies "
            "with: pip install -r requirements-acquisition.txt"
        ) from e

    if not user_agent:
        user_agent = DEFAULT_USER_AGENT.format(version=version)

    class RequestsFetcher(Fetcher):
        def _do_fetch(self, url: str) -> FetchResult:
            try:
                resp = requests.get(
                    url,
                    headers={"User-Agent": self.user_agent, **self.extra_headers},
                    timeout=timeout,
                    allow_redirects=True,
                )
            except Exception as exc:
                sys.stderr.write(_network_error_line(url, exc))
                return FetchResult(
                    url=url, status=0, text="", final_url=url,
                )
            try:
                # Force UTF-8 with replacement to avoid surprises on
                # latin-1 default decoding.
                if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
                    resp.encoding = resp.apparent_encoding or "utf-8"
                text = resp.text
            except UnicodeDecodeError:
                text = resp.content.decode("utf-8", errors="replace")
            return FetchResult(
                url=url,
                status=resp.status_code,
                text=text,
                content_type=resp.headers.get("Content-Type", ""),
                final_url=resp.url,
            )

        def _do_fetch_bytes(self, url: str) -> bytes | None:
            try:
                resp = requests.get(
                    url,
                    headers={"User-Agent": self.user_agent, **self.extra_headers},
                    timeout=timeout,
                    allow_redirects=True,
                )
            except Exception as exc:
                sys.stderr.write(_network_error_line(url, exc))
                return None
            if not (200 <= resp.status_code < 300):
                return None
            return resp.content

    return RequestsFetcher(
        rate_limit_seconds=rate_limit_seconds,
        user_agent=user_agent,
        respect_robots=True,
        extra_headers=extra_headers,
    )


def preprocess_text(
    text: str,
    *,
    rules: str | Iterable[str] | None = None,
    allow_non_prose: bool = False,
    strip_aggressive: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Run text through ``scripts/preprocessing.py`` corpus-hygiene gate.

    Acquisition scripts pipe extracted text through this so impostor
    entries are subject to the same content-level guards as identity
    baselines. Returns ``(cleaned_text, metadata)``; metadata is the
    same shape ``preprocessing.strip_non_prose`` returns.
    """
    # Imported lazily so that test code paths that don't exercise
    # preprocessing don't depend on this module's full surface.
    sys.path.insert(0, str(scripts_dir()))
    try:
        import preprocessing  # type: ignore
    finally:
        sys.path.pop(0)
    return preprocessing.strip_non_prose(
        text,
        rules=rules,
        allow_non_prose=allow_non_prose,
        strip_aggressive=strip_aggressive,
    )


@dataclass
class AcquiredPiece:
    """One acquired text artifact, ready for write + manifest emission.

    Holds the cleaned text and all the metadata the manifest entry
    will carry. Acquisition scripts construct one of these per fetched
    piece and pass it to ``write_piece`` for atomic on-disk emission.
    """
    title: str
    author: str
    persona: str
    register: str
    date_written: _dt.date | None
    source_url: str
    cleaned_text: str
    raw_byte_length: int
    preprocessing_meta: dict[str, Any]
    acquired_via: str
    consent_status: str
    era: str
    register_match: str = "high"
    topic_match: str = "medium"
    impostor_for: list[str] = field(default_factory=list)
    notes: str = ""

    @property
    def content_hash(self) -> str:
        return compute_content_hash(self.cleaned_text)

    @property
    def word_count(self) -> int:
        return len(re.findall(r"\S+", self.cleaned_text))

    def filename_stem(self) -> str:
        if self.date_written:
            date_part = self.date_written.isoformat()
        else:
            date_part = "undated"
        return f"{date_part}_{slugify(self.title)}"


@dataclass
class RunSummary:
    """Aggregate statistics for an acquisition run.

    Acquisition scripts mutate one of these as they go and print it on
    stderr at the end. The shape is stable across acquisition modes so
    downstream tooling (a future cross-script dashboard) can parse the
    same JSON.
    """
    acquired: int = 0
    skipped_paid: int = 0
    skipped_duplicate: int = 0
    skipped_parse_error: int = 0
    skipped_network_error: int = 0
    skipped_filtered: int = 0
    skipped_robots: int = 0
    total_cleaned_words: int = 0
    per_rule_strips: dict[str, int] = field(default_factory=dict)
    skip_log: list[dict[str, str]] = field(default_factory=list)
    draft_manifest_path: Optional[str] = None
    output_dir: Optional[str] = None

    def record_strip_meta(self, meta: dict[str, Any]) -> None:
        for rule, count in (meta.get("tokens_stripped_by_rule") or {}).items():
            self.per_rule_strips[rule] = (
                self.per_rule_strips.get(rule, 0) + int(count)
            )

    def log_skip(self, *, reason: str, url: str, detail: str = "") -> None:
        self.skip_log.append({"reason": reason, "url": url, "detail": detail})

    def render_stderr(self) -> str:
        lines = [
            f"Acquired: {self.acquired} files",
            f"Skipped (paid-only): {self.skipped_paid}",
            f"Skipped (duplicate): {self.skipped_duplicate}",
            f"Skipped (parse error): {self.skipped_parse_error}",
            f"Skipped (network error): {self.skipped_network_error}",
            f"Skipped (filter): {self.skipped_filtered}",
            f"Skipped (robots): {self.skipped_robots}",
            f"Total cleaned words: {self.total_cleaned_words:,}",
        ]
        if self.draft_manifest_path:
            lines.append(f"Draft manifest written to: {self.draft_manifest_path}")
        if self.per_rule_strips:
            strip_str = ", ".join(
                f"{k}={v}" for k, v in sorted(self.per_rule_strips.items())
            )
            lines.append(f"Per-rule preprocessing strips: {strip_str}")
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


def _unique_stem(piece: AcquiredPiece, output_dir: Path) -> str:
    """Return a collision-free filename stem for ``piece`` in ``output_dir``.

    Content-identical pieces are filtered upstream (via
    ``content_hash_already_present``), so an existing ``<stem>.txt`` here means a
    *different* piece already claimed that stem — e.g. a long title truncated by
    ``slugify`` past a chapter suffix, or two untitled pieces. Disambiguate
    deterministically with a short content-hash suffix rather than silently
    overwrite the earlier file.
    """
    base = piece.filename_stem()
    if not (output_dir / f"{base}.txt").exists():
        return base
    # content_hash is "sha256:<hexdigest>"; take 8 hex chars (no ':' — keep the
    # stem filesystem-safe, incl. Windows).
    suffix = piece.content_hash.split(":")[-1][:8]
    candidate = f"{base}-{suffix}"
    n = 2
    while (output_dir / f"{candidate}.txt").exists():
        candidate = f"{base}-{suffix}-{n}"
        n += 1
    return candidate


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    """Publish ``data`` to ``path`` atomically (unique temp + fsync + replace).

    A kill before the ``os.replace`` leaves either the previous file (or none)
    plus an inert, uniquely-named ``*.tmp`` sibling — never a truncated target.
    The temp name ends in ``.tmp`` so a reconciliation sweep (``*.tmp`` glob)
    can collect a leftover after a crash.  Same-directory temp keeps the rename
    on one volume, which is what makes it atomic on both POSIX and NTFS.
    """
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    tmp_fs = _filesystem_path(tmp)
    final_fs = _filesystem_path(path)
    try:
        with _open_private(tmp_fs, os.O_EXCL, binary=True) as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_fs, final_fs)
    finally:
        try:
            if os.path.exists(tmp_fs):
                os.unlink(tmp_fs)
        except OSError:
            pass


def _write_text_atomic(path: Path, text: str) -> None:
    """UTF-8 text form of :func:`_write_bytes_atomic` (used for the sidecar)."""
    _write_bytes_atomic(path, text.encode("utf-8"))


def write_piece(
    piece: AcquiredPiece,
    *,
    output_dir: Path,
    scraper_version: str,
    extra_meta: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    """Write one acquired piece to disk.

    Produces:
      - ``<output_dir>/<YYYY-MM-DD>_<title-slug>.txt``  (cleaned text)
      - ``<output_dir>/<YYYY-MM-DD>_<title-slug>.meta.json`` (sidecar)

    Returns the (text_path, meta_path) tuple. Content-level dedup is the
    caller's job (``content_hash_already_present``); this function additionally
    guards against *stem* collisions — two different-content pieces whose
    ``filename_stem()`` slugs coincide — by appending a short content-hash
    suffix, so the second piece never silently clobbers the first.

    Both files are published atomically (unique temp + fsync + ``os.replace``),
    so a kill mid-write can never leave a truncated ``.txt`` or ``.meta.json``.
    The final bytes are identical to a plain in-place write, so callers that do
    not pass ``extra_meta`` get byte-for-byte unchanged output.

    ``extra_meta`` (default ``None``) merges caller-supplied keys into the
    sidecar dict *before* the single atomic sidecar write.  A source that needs
    private locators in the sidecar (e.g. ``acquire_gmail_sent``) passes them
    here so the sidecar is never persisted in a locator-less intermediate
    state — there is no second rewrite to be interrupted between.
    """
    _private_mkdir(output_dir)
    stem = _unique_stem(piece, output_dir)
    text_path = output_dir / f"{stem}.txt"
    meta_path = output_dir / f"{stem}.meta.json"
    # The content hash is over the UTF-8 bytes of ``cleaned_text``.  Write those
    # exact bytes so Windows universal-newline translation cannot change LF to
    # CRLF (or pre-existing CRLF to CR-CR-LF) after the hash was computed.
    _write_bytes_atomic(text_path, piece.cleaned_text.encode("utf-8"))
    meta = {
        "source_url": piece.source_url,
        "title": piece.title,
        "author": piece.author,
        "date_written": piece.date_written.isoformat() if piece.date_written else None,
        "raw_byte_length": piece.raw_byte_length,
        "content_hash": piece.content_hash,
        "word_count": piece.word_count,
        "acquired_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
        "scraper": piece.acquired_via,
        "scraper_version": scraper_version,
        "preprocessing": piece.preprocessing_meta,
    }
    if extra_meta:
        meta.update(extra_meta)
    _write_text_atomic(
        meta_path, json.dumps(meta, indent=2, sort_keys=True) + "\n",
    )
    return text_path, meta_path


def _has_cleaning_record(meta: dict[str, Any], cleaning_policy: str | None) -> bool:
    """Whether a sidecar records the cleaning guard's result under
    ``cleaning_policy`` (``cleaning_record``); always true when no policy is
    asked for."""
    if cleaning_policy is None:
        return True
    record = meta.get("cleaning")
    return isinstance(record, dict) and record.get("policy") == cleaning_policy


def content_hash_already_present(
    content_hash: str, output_dir: Path, *, cleaning_policy: str | None = None,
) -> Path | None:
    """Scan ``output_dir`` for an existing ``.meta.json`` whose paired
    ``.txt`` *currently* hashes to ``content_hash``. Returns the
    matching meta path, or ``None`` if not found. With
    ``cleaning_policy``, a sidecar without the cleaning guard's record under
    that policy does not count (see ``source_url_already_present``).

    The sidecar's recorded ``content_hash`` is a hint, not proof:
    nothing re-verifies it against the paired ``.txt`` after
    acquisition (``manifest_validator`` checks that the field is
    *present*, never that its *value* still matches the bytes on disk).
    So a ``.txt`` edited in place — without touching its
    ``.meta.json`` — leaves a stale recorded hash. Trusting it would
    let this dedup gate drop a genuinely-new piece as "already present"
    even though the corpus no longer holds those bytes. Guard against
    that by recomputing the hash from the paired ``.txt``'s current
    bytes before honoring a match (recompute, don't trust). The sole
    compatibility exception is old Windows text-mode output whose exact
    CRLF bytes normalize to the logical-LF hash recorded by its sidecar.

    v1 dedupes within the target output directory only. Manifest-wide
    dedupe is a follow-up — for now, two impostor pools targeting the
    same author should share the same output directory.
    """
    if not output_dir.exists():
        return None
    for meta_file in output_dir.glob("*.meta.json"):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        # The recorded hash matching is not enough: the paired .txt's
        # current bytes must hash to it too. A missing, unreadable or edited
        # .txt is not a duplicate (fail open: the caller re-acquires).
        if (
            isinstance(data, dict)
            and data.get("content_hash") == content_hash
            and _has_cleaning_record(data, cleaning_policy)
            and _stored_text(meta_file, content_hash) is not None
        ):
            return meta_file
    return None


def _paired_text(meta_file: Path) -> Path:
    """The ``.txt`` written beside ``meta_file`` by ``write_piece``."""
    return meta_file.parent / (meta_file.name[: -len(".meta.json")] + ".txt")


def _stored_text(meta_file: Path, content_hash: str) -> str | None:
    """The text of ``meta_file``'s paired ``.txt`` if its current bytes hash
    to ``content_hash``; ``None`` when it is missing, unreadable or changed."""
    try:
        stored_bytes = _paired_text(meta_file).read_bytes()
        stored_text = stored_bytes.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if compute_content_hash(stored_text) == content_hash:
        return stored_text
    # Compatibility for artifacts written by the old Windows text-mode
    # writer: metadata hashed the logical LF text, then ``write_text``
    # translated LF to CRLF on disk.  The former ``read_text`` dedupe path
    # reversed that translation through universal-newline handling.  Keep
    # recognizing only that narrow legacy representation; new writes are
    # still verified against their exact UTF-8 bytes above.  Lone CR is not
    # a Windows newline translation and therefore fails open for reacquire.
    newline_remainder = stored_bytes.replace(b"\r\n", b"")
    if (
        b"\r\n" in stored_bytes
        and b"\r" not in newline_remainder
        and b"\n" not in newline_remainder
    ):
        legacy_lf_text = stored_bytes.replace(b"\r\n", b"\n").decode("utf-8")
        if compute_content_hash(legacy_lf_text) == content_hash:
            return legacy_lf_text
    return None


def source_url_already_present(
    source_url: str, output_dir: Path, *, cleaning_policy: str | None = None,
) -> Path | None:
    """Return a ``.meta.json`` in ``output_dir`` already recording ``source_url``.

    The content-hash gate cannot see a document acquired by an earlier
    scraper version whose cleaning differs: the same source hashes
    differently, so a rerun into the same directory would write it twice.
    Acquirers whose ``source_url`` names one document call this before
    fetching it, so a rerun neither refetches nor rewrites the document. A
    sidecar counts only while its paired ``.txt`` still hashes to the
    sidecar's own ``content_hash`` (as in ``content_hash_already_present``),
    so a missing, empty or edited text is fetched again. With
    ``cleaning_policy`` (acquirers held to the over-cleaning guard), it also
    counts only when it records the guard's result under that policy: a
    copy acquired before the guard, or under an older policy, is fetched and
    cleaned again so the guard checks it. Before skipping the document, call
    ``restore_manifest_entry`` so its manifest entry is there too.
    """
    if not source_url or not output_dir.exists():
        return None
    for meta_file in output_dir.glob("*.meta.json"):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or data.get("source_url") != source_url:
            continue
        if not _has_cleaning_record(data, cleaning_policy):
            continue
        recorded = data.get("content_hash")
        if isinstance(recorded, str) and _stored_text(meta_file, recorded) is not None:
            return meta_file
    return None


def _manifest_row(line: bytes) -> dict[str, Any] | None:
    """One JSONL manifest line as a dict, or ``None`` if it is not one."""
    try:
        row = json.loads(line)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return row if isinstance(row, dict) else None


def _row_target(manifest_path: Path, row: dict[str, Any]) -> Path | None:
    """The file a manifest row's ``path`` names, read the way
    ``compose_manifest_entry`` writes it: absolute, or relative to the
    manifest's directory."""
    raw = row.get("path")
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw)
    return path if path.is_absolute() else manifest_path.parent / path


def _same_file(a: Path | None, b: Path) -> bool:
    """Whether ``a`` and ``b`` are one existing file or directory."""
    try:
        return a is not None and os.path.samefile(a, b)
    except OSError:
        return False


def _manifest_lists(
    manifest_path: Path, text_path: Path, source: str, content_hash: str,
) -> bool:
    """Whether a parseable manifest row records this very copy: its
    ``source``, its ``content_hash`` and a ``path`` naming ``text_path``.
    The hash alone is not enough: a row for an earlier, damaged copy of the
    same document carries the same hash but points at the damaged file."""
    try:
        raw = manifest_path.read_bytes()
    except FileNotFoundError:
        return False
    for line in raw.splitlines():
        row = _manifest_row(line)
        if (
            row is not None
            and row.get("source") == source
            and row.get("content_hash") == content_hash
            and _same_file(_row_target(manifest_path, row), text_path)
        ):
            return True
    return False


def end_manifest_on_newline(manifest_path: Path) -> None:
    """Make the manifest end on a newline before an append.

    Only an unterminated final line can be an interrupted append: it is
    dropped unless it parses, when it only lacked its newline. A complete
    malformed line is left for the manifest validator to report. A resumable
    acquirer that appends its own entries calls this once before the first.
    """
    try:
        data = manifest_path.read_bytes()
    except FileNotFoundError:
        return
    if not data or data.endswith(b"\n"):
        return
    head, newline, tail = data.rpartition(b"\n")
    try:
        json.loads(tail.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        data = head + newline
    else:
        data += b"\n"
    _write_bytes_atomic(manifest_path, data)


def restore_manifest_entry(
    meta_file: Path,
    manifest_path: Path,
    *,
    persona: str,
    register: str,
    consent_status: str,
    era: str,
    register_match: str = "high",
    topic_match: str = "medium",
    impostor_for: list[str] | None = None,
    acquired_via: str = "",
    language_status: str = "native",
    refuse: Callable[[dict[str, Any], str], str | None] | None = None,
) -> bool | str:
    """Write back the manifest entry of an already-acquired piece if missing.

    An acquirer that skips a document already in the output directory
    (``source_url_already_present``) calls this first, so a run killed
    between ``write_piece`` and ``append_manifest_entry``, a torn final line
    or a lost manifest is repaired instead of reported complete. The entry
    is rebuilt from the sidecar (title, author, date, source, and its
    ``scraper`` as ``acquired_via``) and the verified ``.txt``, with the
    run's persona, register and impostor fields; ``acquired_via`` is used
    only for a sidecar without ``scraper``. The entry counts as present only
    when a row names this copy: its source, its ``content_hash`` and a path
    to this very ``.txt`` (a row for an earlier, damaged copy of the same
    document has the same hash but another path). A restored entry replaces
    such rows (``replace_manifest_entry``).

    The entry pairs stored facts with this run's assertions, so the run's
    own admission checks must pass first: ``refuse`` gets the sidecar and
    the verified text and returns why fresh acquisition under this run's
    options would not have written the piece, or ``None``. A refused entry
    is not written and the reason is returned. Otherwise returns True when
    an entry was written, False when it was already there or the stored
    piece cannot be read.
    """
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    recorded = meta.get("content_hash") if isinstance(meta, dict) else None
    text = _stored_text(meta_file, recorded) if isinstance(recorded, str) else None
    text_path = _paired_text(meta_file)
    if text is None or _manifest_lists(
        manifest_path, text_path, str(meta.get("source_url") or ""), recorded,
    ):
        return False
    refusal = refuse(meta, text) if refuse is not None else None
    if refusal:
        return refusal
    piece = AcquiredPiece(
        title=str(meta.get("title") or ""),
        author=str(meta.get("author") or ""),
        persona=persona,
        register=register,
        date_written=parse_iso_date(meta.get("date_written")),
        source_url=str(meta.get("source_url") or ""),
        cleaned_text=text,
        # Only the fields a manifest entry carries matter here.
        raw_byte_length=0,
        preprocessing_meta={},
        acquired_via=str(meta.get("scraper") or acquired_via),
        consent_status=consent_status,
        era=era,
        register_match=register_match,
        topic_match=topic_match,
        impostor_for=list(impostor_for or []),
    )
    entry = compose_manifest_entry(
        piece, text_path=text_path,
        manifest_relative_to=manifest_path.parent,
        language_status=language_status,
    )
    replace_manifest_entry(manifest_path, entry)
    return True


def compose_manifest_entry(
    piece: AcquiredPiece,
    *,
    text_path: Path,
    manifest_relative_to: Path,
    use: list[str] | None = None,
    privacy: str = "private",
    split: str = "baseline",
    corpus_role: str | None = "impostor",
    ai_status: str = "pre_ai_human",
    language_status: str = "native",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose one draft manifest entry from an `AcquiredPiece`.

    The entry conforms to ``references/manifest-schema.md`` for
    impostor-corpus entries:
      - ``corpus_role: "impostor"``
      - ``use: ["voice_impostor"]``
      - ``split: "baseline"`` (reference pool, not identity baseline)
      - ``privacy: "private"``
      - all five impostor required fields present
      - ``content_hash`` populated

    For a non-impostor (test/drift) bucket, pass ``corpus_role=None``
    alongside ``use``/``split``/``ai_status`` overrides: the
    ``corpus_role`` field is then omitted entirely and the five
    impostor-only fields are not emitted, matching the hand-curated
    drift entries (e.g. ``wordpress_archive_post2022_uncertain/``).

    ``manifest_relative_to`` is the directory the manifest will live
    in; the entry's ``path`` is computed relative to that directory
    when possible (and absolute otherwise).
    """
    use = use or ["voice_impostor"]
    rel_path: str
    try:
        rel_path = str(text_path.resolve().relative_to(
            manifest_relative_to.resolve()
        ))
    except ValueError:
        rel_path = str(text_path.resolve())
    entry: dict[str, Any] = {
        "id": text_path.stem,
        "path": rel_path,
        "author": piece.author,
        "persona": piece.persona,
        "register": piece.register,
        "date_written": piece.date_written.isoformat() if piece.date_written else None,
        "ai_status": ai_status,
        "language_status": language_status,
        "word_count": piece.word_count,
        "use": list(use),
        "split": split,
        "privacy": privacy,
        "content_hash": piece.content_hash,
        "source": piece.source_url,
    }
    # Drop None values so the validator's "unknown enum" warnings
    # don't fire for date_written: null on undated entries.
    if entry["date_written"] is None:
        del entry["date_written"]
    # corpus_role is optional in the schema; emit it only when set so a
    # test/drift entry (corpus_role=None) carries no role field at all.
    if corpus_role is not None:
        entry["corpus_role"] = corpus_role
    # Impostor-required fields. Always emit for impostor entries; the
    # validator errors on missing ones.
    if corpus_role == "impostor":
        entry["impostor_for"] = list(piece.impostor_for)
        entry["register_match"] = piece.register_match
        entry["topic_match"] = piece.topic_match
        entry["consent_status"] = piece.consent_status
        entry["era"] = piece.era
        entry["acquired_via"] = piece.acquired_via
    if piece.notes:
        entry["notes"] = piece.notes
    if extra:
        entry.update(extra)
    return entry


def append_manifest_entry(
    manifest_path: Path, entry: dict[str, Any], *, fsync: bool = False,
) -> None:
    """Append one JSON entry as a JSONL line to ``manifest_path``.

    Creates the file (and parent directories) if it doesn't exist.
    Each entry is on its own line, newline-terminated, sorted-key
    serialized for stable diffs.

    ``fsync`` (default ``False``) additionally flushes the OS buffer to disk
    after the append.  A crash-resumable caller that treats the manifest row as
    its single commit marker passes ``fsync=True`` so a completed row survives a
    power loss; other callers keep the previous, unflushed behavior unchanged.
    Append mode means only the trailing line can ever be torn by a mid-write
    kill, which a startup tail-repair can drop.
    """
    _private_mkdir(manifest_path.parent)
    line = json.dumps(entry, sort_keys=True, ensure_ascii=False)
    with _open_private(manifest_path, os.O_APPEND, encoding="utf-8") as f:
        f.write(line + "\n")
        if fsync:
            f.flush()
            os.fsync(f.fileno())


def replace_manifest_entry(manifest_path: Path, entry: dict[str, Any]) -> None:
    """Append ``entry`` as its output directory's only row for its ``source``.

    For acquirers that keep one copy of a document per output directory
    (``source_url_already_present``). A row for the same source whose text
    sits in the entry's directory names an earlier copy there, found damaged
    (empty, edited or missing) or unverified and acquired again, so it is
    dropped rather than left pointing at the wrong text; a torn final line
    goes too. A row for the same source in another output directory (a
    manifest shared by several runs) is another acquisition and is kept. A
    kept row with the entry's ``id`` is an identity conflict: both rows are
    kept and the conflict is written to stderr. Every other line is kept
    byte for byte, and the earlier copy's files are left in place.
    """
    end_manifest_on_newline(manifest_path)
    source = entry.get("source")
    target = _row_target(manifest_path, entry)
    try:
        lines = manifest_path.read_bytes().splitlines(keepends=True)
    except FileNotFoundError:
        lines = []
    kept: list[bytes] = []
    conflicts: list[dict[str, Any]] = []
    for line in lines:
        row = _manifest_row(line)
        row_target = _row_target(manifest_path, row) if row is not None else None
        if (
            source and row_target is not None and target is not None
            and row.get("source") == source
            and _same_file(row_target.parent, target.parent)
        ):
            continue
        kept.append(line)
        if row is not None and row.get("id") == entry.get("id"):
            conflicts.append(row)
    if len(kept) != len(lines):
        _write_bytes_atomic(manifest_path, b"".join(kept))
    append_manifest_entry(manifest_path, entry)
    for row in conflicts:
        sys.stderr.write(
            f"  manifest conflict: id {entry.get('id')} is also the row for "
            f"{row.get('path')}; both rows kept\n"
        )


def normalize_extracted_whitespace(text: str) -> str:
    """Collapse whitespace in text pulled out of HTML; keep paragraph breaks.

    Shared by html_to_text, the trafilatura path and the CRS historical
    extractor so this whitespace tail cannot drift between them.
    """
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def html_to_text(
    html: str,
    *,
    content_selector: str | None = None,
    strip_selectors: Iterable[str] = (),
) -> tuple[str, str | None]:
    """Extract plain text from an HTML document.

    Pipeline:
      1. Parse with BeautifulSoup (lxml backend, which is required).
      2. Drop noise elements globally: ``<script>``, ``<style>``,
         ``<noscript>``, ``<svg>``, ``<form>``, ``<nav>``, ``<aside>``,
         ``<footer>``, anything in ``strip_selectors``.
      3. If ``content_selector`` is set and matches, restrict to that
         subtree; else use the document body.
      4. Convert to text with ``.get_text(separator='\\n')`` and
         normalize whitespace.

    Returns ``(text, title)`` where ``title`` is the HTML ``<title>``
    if present (used as a fallback when site-specific title selectors
    don't match).
    """
    try:
        from bs4 import BeautifulSoup  # type: ignore
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "beautifulsoup4 is not installed. Install acquisition "
            "dependencies with: "
            "pip install -r requirements-acquisition.txt"
        ) from e

    # lxml only (pinned in requirements-acquisition.txt). The old html.parser
    # fallback produced different text on malformed markup, so the stored
    # text and content hash depended on whether lxml happened to be installed.
    soup = BeautifulSoup(html, "lxml")

    title = None
    if soup.title and soup.title.string:
        title = soup.title.string.strip()

    # Globally drop noise.
    for tag_name in (
        "script", "style", "noscript", "svg", "form", "nav",
        "aside", "footer", "iframe",
    ):
        for tag in soup.find_all(tag_name):
            tag.decompose()
    for sel in strip_selectors:
        for tag in soup.select(sel):
            tag.decompose()

    # Restrict to content_selector if it matches.
    container = None
    if content_selector:
        try:
            container = soup.select_one(content_selector)
        except Exception:
            container = None
    if container is None:
        container = soup.body or soup

    text = container.get_text(separator="\n")
    return normalize_extracted_whitespace(text), title


def _prestrip_html(html: str, strip_selectors: Iterable[str]) -> str:
    """Drop caller-named noise subtrees from ``html`` before extraction.

    trafilatura's readability heuristics are strong on generic boilerplate
    (nav / footer / global chrome) but can miss *site-specific* apparatus a
    maintainer has already pinned in ``strip_selectors`` — e.g. a Substack
    ``.comments`` / ``.subscription-widget`` block that sits inside the main
    ``<article>`` and reads as body text. Pre-stripping those exact subtrees
    hands trafilatura an already-de-chromed document, so the primary path
    keeps the site-specific cleanliness the selector-based fallback had.

    Best-effort: if bs4 is unavailable or a selector fails, return ``html``
    unchanged (trafilatura still runs on the raw document). A missing lxml
    parser raises ``bs4.FeatureNotFound``.
    """
    if not strip_selectors:
        return html
    try:
        from bs4 import BeautifulSoup  # type: ignore
    except Exception:
        return html
    # lxml is required (requirements-acquisition.txt): a missing parser must
    # fail loudly, not silently skip the strip.
    soup = BeautifulSoup(html, "lxml")
    try:
        for sel in strip_selectors:
            for tag in soup.select(sel):
                tag.decompose()
        return str(soup)
    except Exception:
        return html


def _trafilatura_extract(
    html: str,
    *,
    favor_recall: bool = True,
    strip_selectors: Iterable[str] = (),
) -> tuple[str, str | None] | None:
    """Extract main-content text + title with trafilatura, or ``None``.

    Returns ``(text, title)`` when trafilatura is installed AND returns a
    non-empty main-content body; returns ``None`` in every other case
    (trafilatura absent, extraction found nothing, or it raised). The
    ``None`` sentinel is what tells :func:`extract_main_content` to fall
    back to the BeautifulSoup path — trafilatura is an *upgrade*, never a
    hard dependency, so a miss must degrade silently rather than raise.

    trafilatura's model-free readability heuristics (boilerplate removal,
    comment/nav/footer stripping, main-article detection) replace the
    hand-maintained ``strip_selectors`` + ``content_selector`` guesswork
    for the common case; any ``strip_selectors`` the caller does pass are
    pre-stripped (:func:`_prestrip_html`) so site-specific apparatus inside
    the main article is dropped before trafilatura sees it.

    Imported lazily so base ``import acquisition_core`` stays pure — no
    acquisition run that doesn't extract HTML pays the import cost, and
    the module imports cleanly with trafilatura absent.
    """
    try:
        import trafilatura  # type: ignore
        from trafilatura.metadata import extract_metadata  # type: ignore
    except Exception:
        return None
    prepared = _prestrip_html(html, strip_selectors)
    try:
        text = trafilatura.extract(
            prepared,
            favor_recall=favor_recall,
            include_comments=False,
            include_tables=False,
            no_fallback=False,
            output_format="txt",
        )
    except Exception:
        return None
    if not text or not text.strip():
        return None
    title: str | None = None
    try:
        meta = extract_metadata(html)
        if meta is not None and getattr(meta, "title", None):
            title = str(meta.title).strip() or None
    except Exception:
        title = None
    return normalize_extracted_whitespace(text), title


def extract_main_content(
    html: str,
    *,
    content_selector: str | None = None,
    strip_selectors: Iterable[str] = (),
    prefer_trafilatura: bool = True,
) -> tuple[str, str | None]:
    """Primary HTML→text extraction: trafilatura first, BeautifulSoup fallback.

    Returns ``(text, title)`` — the same contract as :func:`html_to_text`,
    so acquisition scripts can call this in place of ``html_to_text``
    without changing how they consume the result.

    Path:
      1. **trafilatura** (when installed and ``prefer_trafilatura``): its
         readability heuristics strip boilerplate/nav/comments and isolate
         the main article body. This is the "single biggest acquisition
         upgrade" — it replaces per-site ``content_selector`` /
         ``strip_selectors`` tuning for the common case.
      2. **BeautifulSoup fallback** (:func:`html_to_text`): used when
         trafilatura is absent, is disabled, or returns nothing. The
         caller's ``content_selector`` + ``strip_selectors`` still drive
         this path, so site-specific extraction is never lost.

    Fail-soft is the whole point: a trafilatura miss (empty body on an
    unusual page, or the package simply not installed) transparently
    degrades to the existing extractor rather than dropping the piece.
    """
    if prefer_trafilatura:
        primary = _trafilatura_extract(html, strip_selectors=strip_selectors)
        if primary is not None:
            text, title = primary
            if text:
                # If trafilatura found no title, let the BeautifulSoup
                # <title> sniff fill it (cheap, and some feeds rely on it).
                if title is None:
                    try:
                        _, bs_title = html_to_text(
                            html,
                            content_selector=content_selector,
                            strip_selectors=strip_selectors,
                        )
                        title = bs_title
                    except Exception:
                        title = None
                return text, title
    return html_to_text(
        html,
        content_selector=content_selector,
        strip_selectors=strip_selectors,
    )


def html_text_is_clean(text: str) -> bool:
    """Sanity check: the cleaned text must not still contain raw HTML.

    Used in tests to assert that extraction is working. False if the
    text contains anything that looks like an HTML tag, a script
    block, or stray sidebar boilerplate.
    """
    if "<script" in text.lower() or "<style" in text.lower():
        return False
    # A bare ``<word>`` or ``</word>`` pattern surviving extraction
    # means the parser didn't drop the tag. Allow ``< ``, ``< 5``,
    # ``<="..."`` etc. — those are real prose.
    if re.search(r"</?[a-zA-Z][a-zA-Z0-9]*[\s/>]", text):
        return False
    return True


# ---- Hard-wrap reflow (PDF-derived text) ------------------------------
#
# Shared by the acquirers whose source text comes out of a PDF: the legacy
# EveryCRSReport HTML and the Mirrulations pdfminer text. Stdlib only.

# A line ends a sentence: terminal punctuation, optionally closed by quotes or
# brackets, optionally followed by a 1-3 digit footnote marker glued to it
# ("concedes.12", "rule.”7"). The marker form needs a letter or closer before
# the punctuation, so "a rate of 1.5" is not read as a sentence end.
_TERMINAL_END_RE = re.compile(
    r"(?:[.!?:;][\"'”’)\]]*"
    r"|(?<=[A-Za-z\"'”’)\]])[.!?][\"'”’)\]]*\d{1,3})$"
)
# A line that stops mid-sentence: a trailing comma or a lowercase function
# word. Case-sensitive, so "Portland, OR" and "Exhibit A" do not match.
_CONNECTOR_WORD_END_RE = re.compile(
    r"\b(?:a|an|and|are|as|at|be|between|but|by|for|from|in|into|is|"
    r"its|nor|of|on|or|over|than|that|the|their|these|this|to|under|was|"
    r"were|which|who|with)$"
)
_CONNECTOR_END_RE = re.compile(r",$|" + _CONNECTOR_WORD_END_RE.pattern)
_LIST_ITEM_RE = re.compile(
    r"^(?:[•▪◦●·*–—-]\s|\(?\d{1,2}[.)]\s|\([a-z]{1,3}\)\s)"
)
# Glyph bullets are unambiguous; "(ii)", "1." or a dash can also open a
# wrapped line in the middle of a sentence.
_BULLET_GLYPH_RE = re.compile(r"^[•▪◦●]\s")
# A line holding only a page number ("7", "Page 7", "7 of 12", "- 7 -") or a
# footnote-reference marker split out of its sentence.
_BARE_NUMBER_LINE_RE = re.compile(
    r"^(?:(?:page\s+)?\d{1,3}(?:\s+of\s+\d{1,3})?|-\s*\d{1,3}\s*-)$", re.IGNORECASE,
)
_HEADING_MAX_WORDS = 12
# Above this 80th-percentile line length the text is not hard-wrapped (each
# line is already a paragraph), so a newline after a sentence is a break.
_UNWRAPPED_LINE_CHARS = 160


def _looks_like_heading(line: str, next_line: str | None, max_chars: float) -> bool:
    """Short, capitalised, unpunctuated, and not followed by a lowercase run-on."""
    if _TERMINAL_END_RE.search(line) or _CONNECTOR_END_RE.search(line):
        return False
    if len(line.split()) > _HEADING_MAX_WORDS or len(line) >= max_chars:
        return False
    if not (line[0].isupper() or line[0].isdigit()):
        return False
    return next_line is None or not next_line[0].islower()


def _heading_block(current: list[str], next_line: str, max_chars: float) -> bool:
    """The lines gathered so far form a heading (possibly wrapped over lines)."""
    if any(len(line) >= max_chars for line in current):
        return False
    return _looks_like_heading(" ".join(current), next_line, float("inf"))


def reflow_hard_wraps(text: str) -> str:
    """Join hard-wrapped lines into paragraphs, one blank line between them.

    A blank line is a paragraph break unless the text plainly runs on across
    it: the line before does not end a sentence and the line after starts in
    lowercase, or the line before ends in a lowercase function word ("the",
    "of") or a hyphen before a lowercase continuation.

    Within a run of lines (no blank between), a line joins the previous one
    when the previous line stops mid-sentence: no terminal punctuation, a
    trailing comma or function word, or a hyphen. A break is kept before a
    list item that follows a sentence end (or a list), before a heading-like
    line (short, capitalised, no terminal punctuation), and after a heading,
    including a heading wrapped over two lines. A sentence end breaks
    when its line is visibly short of the wrap width (a paragraph's last
    line) or far longer than it (a line that was never wrapped).
    Punctuation followed by a 1-3 digit footnote marker counts as a
    sentence end.

    Text that is not hard-wrapped (80th-percentile line length above
    ``_UNWRAPPED_LINE_CHARS``) already has one paragraph per line, so every
    newline is treated as a blank line. So is a newline on either side of a
    single line longer than ``_UNWRAPPED_LINE_CHARS`` (an HTML block beside
    many short table cells or list items, which pull the wrap-width
    estimate down). Lines holding only a page number or footnote marker
    are dropped.
    """
    # Each entry: the line and the longest run of blank lines before it (a
    # dropped page-number line does not add the blank lines on its two
    # sides together).
    counted: list[tuple[str, int]] = []
    blanks = run = 0
    for raw in text.splitlines():
        line = " ".join(raw.split())
        if not line:
            run += 1
            blanks = max(blanks, run)
            continue
        run = 0
        if _BARE_NUMBER_LINE_RE.match(line):
            continue
        counted.append((line, blanks))
        blanks = 0
    if not counted:
        return ""
    widths = sorted(len(line) for line, _ in counted if len(line.split()) >= 4)
    wrap_width = widths[int(0.8 * (len(widths) - 1))] if widths else 0
    hard_wrapped = 0 < wrap_width <= _UNWRAPPED_LINE_CHARS
    max_heading_chars = 0.85 * wrap_width if hard_wrapped else float("inf")
    # Double-spaced text (pdfminer output puts a blank line after every
    # printed line) carries no paragraph signal in a single blank line, so
    # only a run of two or more blank lines counts as a gap there.
    gap_blanks = 2 if hard_wrapped and _double_spaced(counted) else 1
    entries = [(line, n >= gap_blanks) for line, n in counted]

    def runs_on_across_gap(prev: str, line: str, nxt: str | None, current: list[str]) -> bool:
        if _CONNECTOR_WORD_END_RE.search(prev):
            return True
        if _TERMINAL_END_RE.search(prev):
            return False
        if len(current) == 1 and _seam_interrupter(prev) and (
            prev.isupper() or _title_case(prev)
        ):
            # A running head or classification line alone above the gap.
            return False
        if line[0].islower():
            return True
        # A sentence cut by a page break whose next page opens with a
        # capital, a bracket, a figure or a quote: the text before the break
        # is prose stopped on a lowercase word, and the line after it is
        # neither a heading, a list item nor a footnote.
        # The last line before the break is a full printed line, not a
        # table cell or a short label.
        return (len(prev.split()) >= _CUT_LINE_MIN_WORDS
                and _cut_mid_sentence(" ".join(current)) and _resumes_prose(line)
                and not _looks_like_heading(line, nxt, max_heading_chars))

    def continues(current: list[str], line: str, nxt: str | None, gap_before: bool) -> bool:
        prev = current[-1]
        if _LIST_ITEM_RE.match(line) and (
            gap_before or _BULLET_GLYPH_RE.match(line)
            or _TERMINAL_END_RE.search(prev) or _LIST_ITEM_RE.match(current[0])
        ):
            return False
        if gap_before:
            return runs_on_across_gap(prev, line, nxt, current)
        if _CONNECTOR_END_RE.search(prev):
            return True
        if _heading_block(current, line, max_heading_chars):
            return False
        if _looks_like_heading(line, nxt, max_heading_chars):
            return False
        if not _TERMINAL_END_RE.search(prev):
            return True
        return 0.7 * wrap_width <= len(prev) <= 1.5 * wrap_width

    paragraphs: list[str] = []
    current: list[str] = []
    for i, (line, gap_before) in enumerate(entries):
        nxt = entries[i + 1][0] if i + 1 < len(entries) else None
        if current and continues(
            current, line, nxt,
            gap_before or not hard_wrapped
            or max(len(current[-1]), len(line)) > _UNWRAPPED_LINE_CHARS,
        ):
            prev = current[-1]
            if prev.endswith("-") and not prev.endswith(" -") and line[0].islower():
                current[-1] = prev + line
            else:
                current.append(line)
            continue
        if current:
            paragraphs.append(" ".join(current))
        current = [line]
    paragraphs.append(" ".join(current))
    return "\n\n".join(_repair_page_seams(paragraphs))


# A footnote at the foot of a PDF page: "12 See ...", "7IRS identified ...",
# "Id." or "Ibid.". Only read as one between the two halves of a cut sentence.
_FOOTNOTE_PARAGRAPH_RE = re.compile(
    r"^(?:\d{1,3}\s?[A-Z\"“'(]|(?:Id|Ibid)\.)"
)
# The most paragraphs (footnotes, running heads, stray glyphs) that may sit
# between the two halves of a sentence cut at a page break.
_MAX_SEAM_INTERRUPTERS = 12
# A page-foot line that is not prose: few words, no terminal punctuation.
_SEAM_FURNITURE_MAX_WORDS = 10
# The fewest words before a cut that read as running prose, not a label.
_CUT_MIN_WORDS = 12
# The fewest words on the printed line just above a page break it bridges.
_CUT_LINE_MIN_WORDS = 8


def _double_spaced(counted: list[tuple[str, int]]) -> bool:
    """Every printed line is its own blank-separated block, and most of
    those blocks stop mid-sentence: double-spaced hard-wrapped text, not
    one paragraph per block."""
    if len(counted) < 8:
        return False
    single = sum(1 for _line, n in counted[1:] if n == 1)
    if single < 0.75 * (len(counted) - 1):
        return False
    open_ended = sum(1 for line, _n in counted if not _TERMINAL_END_RE.search(line))
    return open_ended >= 0.4 * len(counted)


def _title_case(text: str) -> bool:
    long_words = [w for w in text.split() if len(w) >= 4 and w.isalpha()]
    return bool(long_words) and 2 * sum(w[0].isupper() for w in long_words) > len(long_words)


def _cut_mid_sentence(paragraph: str) -> bool:
    """Running prose that stops on a lowercase word or a comma: the first
    half of a sentence a page break cut, not a heading or a label."""
    words = paragraph.split()
    if len(words) < _CUT_MIN_WORDS or _TERMINAL_END_RE.search(paragraph):
        return False
    if _title_case(paragraph) or _LIST_ITEM_RE.match(paragraph):
        return False
    last = words[-1]
    return last.endswith(",") or last[0].islower()


def _resumes_prose(paragraph: str) -> bool:
    """A paragraph that can carry on a cut sentence: not a list item, not a
    footnote, and opening with a letter, bracket, figure, currency sign or
    quote."""
    if _LIST_ITEM_RE.match(paragraph) or _FOOTNOTE_PARAGRAPH_RE.match(paragraph):
        return False
    return bool(re.match(r"[A-Za-z(\[$\"“'‘0-9]", paragraph))


def _seam_interrupter(paragraph: str) -> bool:
    """A footnote, or short unpunctuated page furniture (a running head, a
    classification line, a stray glyph), lying inside a cut sentence. A list
    item is the author's text, so it ends the scan."""
    if _FOOTNOTE_PARAGRAPH_RE.match(paragraph):
        return True
    if _LIST_ITEM_RE.match(paragraph):
        return False
    words = paragraph.split()
    return len(words) <= _SEAM_FURNITURE_MAX_WORDS and not _TERMINAL_END_RE.search(paragraph)


def _repair_page_seams(paragraphs: list[str]) -> list[str]:
    """Rejoin a sentence that a page break cut, when footnotes or page
    furniture sit between its halves.

    A paragraph cut mid-sentence (``_cut_mid_sentence``) followed by one to
    ``_MAX_SEAM_INTERRUPTERS`` interrupters (``_seam_interrupter``) and then
    a paragraph that resumes prose is joined to that paragraph; the
    interrupters follow the joined paragraph, in order. A resumption that
    opens in uppercase must not look like a heading. Nothing is removed.
    """
    out = list(paragraphs)
    i = 0
    while i < len(out) - 2:
        if not _cut_mid_sentence(out[i]):
            i += 1
            continue
        j = i + 1
        while (j < len(out) and j - i - 1 < _MAX_SEAM_INTERRUPTERS
               and _seam_interrupter(out[j])):
            j += 1
        if j == i + 1 or j >= len(out) or not _resumes_prose(out[j]):
            i += 1
            continue
        nxt = out[j + 1] if j + 1 < len(out) else None
        resume = out[j]
        if not resume[0].islower() and _looks_like_heading(resume, nxt, float("inf")):
            i += 1
            continue
        joined = out[i] + " " + resume
        out[i:j + 1] = [joined] + out[i + 1:j]
        # The joined paragraph may itself stop mid-sentence at the next page.
    return out


def _qc_heading(paragraph: str) -> bool:
    """A heading for QC: heading-shaped, and either at most three words or
    title case (most words of four or more letters capitalised). A short
    sentence-case fragment such as "The rule was proposed in 2019 and then"
    is a split paragraph, not a heading."""
    if not _looks_like_heading(paragraph, None, float("inf")):
        return False
    words = paragraph.split()
    if len(words) <= 3:
        return True
    long_words = [w for w in words if len(w) >= 4 and w.isalpha()]
    return bool(long_words) and 2 * sum(w[0].isupper() for w in long_words) > len(long_words)


def paragraph_qc(text: str) -> dict[str, int]:
    """Paragraph counts for the run plan's reflow QC.

    ``without_terminal_punctuation`` counts body paragraphs that do not end a
    sentence (a sign of a paragraph split mid-sentence); headings (short or
    title-case, unpunctuated), list items and non-prose lines (``non_prose``:
    contents entries, letterhead and address or contact lines, memo and
    email header lines, signatures and sign-offs, lines with no words) are counted separately and excluded
    from it. ``body_paragraphs`` is what is left, the denominator of the
    unterminated share. A very large ``longest_paragraph_words`` is the sign
    of the opposite failure, real paragraphs merged into one.
    """
    paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]
    headings = list_items = non_prose = unterminated = 0
    for p in paragraphs:
        if _qc_non_prose(p):
            non_prose += 1
        elif _qc_heading(p):
            headings += 1
        elif _LIST_ITEM_RE.match(p):
            list_items += 1
        elif not _TERMINAL_END_RE.search(p):
            unterminated += 1
    return {
        "paragraphs": len(paragraphs),
        "headings": headings,
        "list_items": list_items,
        "non_prose": non_prose,
        "body_paragraphs": len(paragraphs) - headings - list_items - non_prose,
        "without_terminal_punctuation": unterminated,
        "longest_paragraph_words": max((len(p.split()) for p in paragraphs), default=0),
    }


# Paragraph QC: lines that are not prose, so an unpunctuated one is no sign
# of a bad reflow.
_QC_CONTENTS_RE = re.compile(r"(?:\.\s?){5,}|…{2,}")
_QC_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_QC_PHONE_RE = re.compile(r"\(\d{3}\)\s*\d{3}[-.\s]\d{4}\b|\b\d{3}[-.]\d{3}[-.]\d{4}\b")
_QC_URL_ONLY_RE = re.compile(r"^(?:<?(?:https?://|www\.)\S+>?\s*)+$", re.IGNORECASE)
_QC_ADDRESS_RE = re.compile(
    r"\b[A-Z]{2},?\s+\d{5}(?:-\d{4})?\b"
    r"|\b(?:Street|St\.|Avenue|Ave\.?|Boulevard|Blvd\.?|Road|Rd\.|Suite|Ste\.|Floor"
    r"|Drive|Dr\.|Lane|Ln\.|Parkway|Pkwy\.?|P\.?\s?O\.?\s+Box)(?:\s|,|$)"
)
_QC_HEADER_LINE_RE = re.compile(
    r"^(?:From|Sent|To|Cc|Bcc|Subject|Date|Attachments|Re|Memorandum (?:to|for))\s*:",
    re.IGNORECASE,
)
_QC_SIGNOFF_RE = re.compile(
    r"^(?:Sincerely|Respectfully(?: submitted| yours)?|Regards|Best regards|Kind regards"
    r"|Very truly yours|Yours truly|Cordially|Thank you)\b[\s\w,.'-]{0,80}$",
    re.IGNORECASE,
)
# Address, contact and signature blocks are short; a long paragraph that
# happens to cite a street or a phone number is still prose.
_QC_BLOCK_MAX_WORDS = 25


def _qc_non_prose(paragraph: str) -> bool:
    if not re.search(r"[A-Za-z]{2}", paragraph):
        return True
    if _QC_CONTENTS_RE.search(paragraph) or _QC_URL_ONLY_RE.match(paragraph):
        return True
    if len(paragraph.split()) > _QC_BLOCK_MAX_WORDS:
        return False
    return bool(
        _QC_EMAIL_RE.search(paragraph) or _QC_PHONE_RE.search(paragraph)
        or _QC_ADDRESS_RE.search(paragraph) or _QC_SIGNOFF_RE.match(paragraph)
        or _QC_HEADER_LINE_RE.match(paragraph)
    )


# ---- Over-cleaning guard ----------------------------------------------

# The largest share of a document's extracted words that its source cleaner
# (page furniture, footnote blocks, trailers, appendices, letters, reflow)
# may remove. A cleaner that removes more, or leaves no words, has more
# likely cut body prose than found that much furniture, so the document is
# refused. The shared preprocessing gate is not counted; it reports its own
# strip counts.
MAX_CLEANING_LOSS = 0.4

# A paragraph of at least this many words is substantive; a heading, list
# item, caption, contents line or address line is not.
SUBSTANTIVE_PARAGRAPH_WORDS = 40

# Consecutive words a cleaned paragraph shares with the body to count as
# coming from it.
_TRACE_WORDS = 8

# The categories an acquirer reports its cleaner's removals under; "back
# matter" includes agency letters.
CLEANING_CATEGORIES = (
    "cover", "contents", "contacts", "back_matter", "footnotes", "furniture",
)

# The guard's rules (MAX_CLEANING_LOSS and the body check), named in each
# sidecar's ``cleaning`` record. Change it when a rule changes: a stored copy
# recorded under another policy is then fetched and checked again
# (``source_url_already_present``).
CLEANING_POLICY = "cleaning-guard/1"


def _paragraphs(text: str) -> list[list[str]]:
    return [p.split() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _by_category(removed: dict[str, int]) -> dict[str, int]:
    """``removed`` in ``CLEANING_CATEGORIES`` order; an unknown name raises."""
    unknown = sorted(set(removed) - set(CLEANING_CATEGORIES))
    if unknown:
        raise ValueError(f"unknown cleaning categories: {unknown}")
    return {name: removed[name] for name in CLEANING_CATEGORIES if name in removed}


def _body_survives(body: str, cleaned: str) -> bool:
    """Whether a substantive paragraph of ``body`` survives in ``cleaned``.

    True when the body has no substantive paragraph to lose. A cleaned
    paragraph comes from the body when at least half of its runs of
    ``_TRACE_WORDS`` words occur there, so a retained appendix does not
    stand in for a lost main body. The body is reflowed first, as the
    cleaned text was, so a rejoined hyphenation still matches.
    """
    body = reflow_hard_wraps(body)
    if all(len(p) < SUBSTANTIVE_PARAGRAPH_WORDS for p in _paragraphs(body)):
        return True
    words = body.split()
    runs = {tuple(words[i:i + _TRACE_WORDS]) for i in range(len(words) - _TRACE_WORDS + 1)}
    for paragraph in _paragraphs(cleaned):
        if len(paragraph) < SUBSTANTIVE_PARAGRAPH_WORDS:
            continue
        own = [tuple(paragraph[i:i + _TRACE_WORDS])
               for i in range(len(paragraph) - _TRACE_WORDS + 1)]
        if 2 * sum(run in runs for run in own) >= len(own):
            return True
    return False


def over_cleaning(
    extracted: str, cleaned: str, *,
    body: str | None = None, removed: dict[str, int] | None = None,
) -> str | None:
    """Why ``cleaned`` cannot stand for ``extracted``, or ``None``.

    Counts whitespace-separated words, so a reflow that only re-spaces the
    text removes nothing. Returns a short detail when cleaning left no words
    of a non-empty extraction, or removed more than ``MAX_CLEANING_LOSS`` of
    them. Given ``body``, the extracted text before the back matter, it also
    refuses when no substantive paragraph of the body survives though the
    body had one: a document can keep a long appendix while losing its main
    body, which a share of words cannot show. ``removed``, the words removed
    by category, is added to the detail. The acquirer skips the document as
    ``over-cleaned`` with that detail and ends the run with a non-zero exit.
    """
    before = len(re.findall(r"\S+", extracted))
    after = len(re.findall(r"\S+", cleaned))
    if not before:
        return None
    categories = ", ".join(
        f"{name} {words}" for name, words in _by_category(removed or {}).items() if words
    )
    categories = f" ({categories})" if categories else ""
    if not after:
        return f"cleaning left no text of {before} extracted words{categories}"
    loss = f"cleaning removed {before - after} of {before} extracted words{categories}"
    if before - after > MAX_CLEANING_LOSS * before:
        return f"{loss}, more than {MAX_CLEANING_LOSS:.0%}"
    if body is not None and not _body_survives(body, cleaned):
        return f"{loss} and left no substantive paragraph of the report body"
    return None


def cleaning_record(extracted: str, cleaned: str, removed: dict[str, int]) -> dict[str, Any]:
    """The sidecar's ``cleaning`` record for a document the guard passed.

    Names the guard's policy and gives the words before and after the source
    cleaner and the words it removed by category (``CLEANING_CATEGORIES``),
    so an operator can see which cleaner took what.
    """
    return {
        "policy": CLEANING_POLICY,
        "extracted_words": len(re.findall(r"\S+", extracted)),
        "cleaned_words": len(re.findall(r"\S+", cleaned)),
        "removed_words": _by_category(removed),
    }


def report_over_cleaned(summary: RunSummary, noun: str) -> int:
    """Name every document the guard refused, with its loss, on stderr.

    The run's own output, so it holds whether or not a summary file was
    written. Returns how many were refused; the acquirer then exits 1.
    """
    refused = [s for s in summary.skip_log if s.get("reason") == "over-cleaned"]
    if refused:
        sys.stderr.write(f"{len(refused)} {noun}(s) refused as over-cleaned:\n")
        for skip in refused:
            sys.stderr.write(
                f"  {url_without_query(str(skip.get('url') or ''))}: {skip.get('detail')}\n"
            )
    return len(refused)


def add_user_agent_arg(parser: argparse.ArgumentParser) -> None:
    """Register the shared ``--user-agent`` flag.

    Byte-identical across the 8 network-bound acquirers that expose it;
    extracting it keeps the override consistent without changing the
    flag's name, behavior, or help text.
    """
    parser.add_argument("--user-agent",
                        help="Override the User-Agent header.")
