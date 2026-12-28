#!/usr/bin/env python3
"""Regression tests for acquire_openalex_core.py.

Mocks both APIs with `acquisition_core.FixtureFetcher`. Fixtures under
``scripts/test_data/acquire_openalex_core_fixture/``:

  * openalex_works.json — 4 works (all with DOIs): d1/d2 have CORE full
    text, d3 is absent from CORE, d4's CORE full text is too short.
  * core_d1..d4.json     — the per-DOI CORE responses (d3 = empty results).

Invariants: OpenAlex cursor pagination; DOI parse; the CORE-by-DOI full-text
join; the no-fulltext skip; the min-words gate (d4 dropped); the impostor
schema with register scholarly_article; dedupe; the privacy guard; argparse;
the CORE api_key added only at the fetch boundary (never in the stored
source_url); and a manifest-validator integration.

No third-party deps: OpenAlex/CORE responses are JSON and CORE fullText is
plain text, so this suite runs without bs4/requests.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.parse
from pathlib import Path
from conftest import make_fixture_fetcher, read_manifest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

try:
    import pytest  # type: ignore
except ImportError:  # pragma: no cover
    pytest = None

_ok = True
_reason = ""
try:
    import acquisition_core as ac  # type: ignore
    import acquire_openalex_core as oc  # type: ignore
    import manifest_validator as mv  # type: ignore
except ImportError as _e:  # pragma: no cover
    _ok = False
    _reason = str(_e)

if pytest is not None and not _ok:
    pytestmark = pytest.mark.skip(reason=_reason)


FIXTURE_DIR = ROOT / "test_data" / "acquire_openalex_core_fixture"
KEY = "TESTKEY"
DOIS = ["10.1234/d1", "10.1234/d2", "10.1234/d3", "10.1234/d4"]


if pytest is not None:
    @pytest.fixture(autouse=True)
    def _no_host_openalex_key(monkeypatch):
        """Keep a real OPENALEX_API_KEY in the host env out of every test."""
        monkeypatch.delenv("OPENALEX_API_KEY", raising=False)


# ------------------- Helpers -------------------------------------


def make_args(**overrides) -> argparse.Namespace:
    base = dict(
        api_key=KEY,
        openalex_filter=oc.DEFAULT_OPENALEX_FILTER,
        empirical_shape="skip",
        persona="scholar",
        author="",
        impostor_for=["argscope_scholarly_article"],
        register="scholarly_article",
        register_match="high",
        topic_match="medium",
        consent_status="cc_licensed",
        era="pre_chatgpt",
        since="2000-01-01",
        until="2021-12-31",
        max_items=500,
        min_words=300,
        output_dir=None,
        emit_manifest=None,
        out=None,
        rate_limit=0.0,
        user_agent=None,
        dry_run=False,
        allow_public_output=True,
        allow_empty=False,
        allow_non_prose=False,
        strip_rules=None,
        strip_aggressive=False,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


def _filter_str() -> str:
    return (
        f"{oc.DEFAULT_OPENALEX_FILTER}"
        ",from_publication_date:2000-01-01,to_publication_date:2021-12-31"
    )


def fixture_url_map() -> dict:
    m = {
        oc._openalex_works_url(_filter_str(), cursor="*"): "openalex_works.json",
    }
    for doi in DOIS:
        keyed = oc._add_query(oc._core_doi_search_url(doi), api_key=KEY)
        m[keyed] = f"core_{doi.split('/')[-1]}.json"
    return m


def make_fetcher(url_map: dict | None = None) -> ac.FixtureFetcher:
    return make_fixture_fetcher(ac.FixtureFetcher, FIXTURE_DIR, fixture_url_map, url_map)


# ------------------- Unit helpers --------------------------------


def test_add_query_overrides_without_dup():
    u = oc._add_query("https://x.test/a?b=1", api_key="K")
    u2 = oc._add_query(u, api_key="K2")
    assert u2.count("api_key=") == 1 and "api_key=K2" in u2


def test_bare_doi():
    assert oc._bare_doi("https://doi.org/10.1/x") == "10.1/x"
    assert oc._bare_doi("http://doi.org/10.1/x") == "10.1/x"
    assert oc._bare_doi("doi:10.1/x") == "10.1/x"
    assert oc._bare_doi("10.1/x") == "10.1/x"
    assert oc._bare_doi("") == ""


@pytest.mark.parametrize("year, era", [
    (2021, "pre_chatgpt"), (2022, "undated"), (2024, "undated"),
])
def test_year_only_work_is_labeled_only_when_the_year_fits_one_era(year, era):
    date = oc._work_date({"publication_year": year})
    assert oc.el.resolve_era(date, None) == era


def test_first_author_and_date():
    work = {
        "authorships": [{"author": {"display_name": "Jane Scholar"}}],
        "publication_date": "2018-05-10", "publication_year": 2018,
    }
    assert oc._first_author(work) == "Jane Scholar"
    assert oc._work_date(work) == dt.date(2018, 5, 10)
    # Year-only fallback.
    assert oc._work_date({"publication_year": 2015}) == dt.date(2015, 1, 1)
    assert oc._first_author({}) == "Unknown"


def test_core_doi_search_url_is_key_free():
    u = oc._core_doi_search_url("10.1234/d1")
    assert "api_key" not in u
    assert "doi" in u and "d1" in u


def test_iter_openalex_follows_cursor():
    f = "x"
    page1_url = oc._openalex_works_url(f, cursor="*")
    page2_url = oc._openalex_works_url(f, cursor="CUR2")
    p1 = ac.FetchResult(
        url=page1_url, status=200, final_url=page1_url,
        text=json.dumps({"results": [{"id": "W1"}], "meta": {"next_cursor": "CUR2"}}),
    )
    p2 = ac.FetchResult(
        url=page2_url, status=200, final_url=page2_url,
        text=json.dumps({"results": [{"id": "W2"}], "meta": {"next_cursor": None}}),
    )
    fetcher = ac.FixtureFetcher(
        url_map={page1_url: p1, page2_url: p2},
        rate_limit_seconds=0.0, respect_robots=False,
    )
    ids = [w["id"] for w in oc._iter_openalex(f, fetcher)]
    assert ids == ["W1", "W2"]


# ------------------- Discovery + extraction ----------------------


def test_discover_yields_candidates():
    options = oc.parse_options(make_args())
    items = list(oc.discover_items(options, make_fetcher()))
    assert len(items) == 4
    d1 = [it for it in items if it.doi == "10.1234/d1"][0]
    assert d1.title == "On the Justification of Legal Norms"
    assert d1.author == "Jane Scholar"
    assert d1.date == dt.date(2018, 5, 10)
    # Stored locator is the clean DOI URL (no credential).
    assert d1.locator == "https://doi.org/10.1234/d1"
    assert "api_key" not in d1.locator


def test_extract_one_core_join():
    options = oc.parse_options(make_args())
    fetcher = make_fetcher()
    d1 = oc.ItemMeta(locator="https://doi.org/10.1234/d1", title="T",
                     date=dt.date(2018, 5, 10), doi="10.1234/d1", author="Jane Scholar")
    body, title, author, date = oc.extract_one(d1, options, fetcher)
    assert "legal norms" in body.lower()
    assert author == "Jane Scholar"
    # d3 has no CORE record → empty body (skip signal).
    d3 = oc.ItemMeta(locator="https://doi.org/10.1234/d3", doi="10.1234/d3")
    assert oc.extract_one(d3, options, fetcher)[0] == ""


# ------------------- End-to-end ----------------------------------


def test_end_to_end(tmp_path):
    """d1 + d2 acquired; d3 skipped (no CORE fulltext); d4 dropped (short)."""
    output_dir = tmp_path / "ai-prose-baselines-private" / "impostors" / \
        "scholarly_article" / "scholar"
    manifest_path = output_dir / "draft_manifest.jsonl"
    args = make_args(output_dir=str(output_dir), emit_manifest=str(manifest_path))
    rc = oc.run(args, fetcher=make_fetcher())
    assert rc == 0

    txt_files = sorted(output_dir.glob("*.txt"))
    assert len(txt_files) == 2, \
        f"Expected 2 acquired articles, got {[f.name for f in txt_files]}"

    entries = read_manifest(manifest_path)
    assert len(entries) == 2
    assert {e["author"] for e in entries} == {"Jane Scholar", "Robert Theorist"}
    for e in entries:
        assert e["corpus_role"] == "impostor"
        assert e["register"] == "scholarly_article"
        assert e["consent_status"] == "cc_licensed"
        assert e["impostor_for"] == ["argscope_scholarly_article"]
        assert e["acquired_via"].startswith("acquire_openalex_core_")
        assert e["persona"] == "scholar"
        # The CORE api_key must not leak into the stored source.
        assert "api_key" not in e.get("source", "")
        assert KEY not in e.get("source", "")
    assert len({e["content_hash"] for e in entries}) == 2


def test_min_words_gate_high_drops_all(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "hi"
    args = make_args(
        output_dir=str(output_dir),
        emit_manifest=str(output_dir / "draft.jsonl"),
        min_words=100000,
    )
    oc.run(args, fetcher=make_fetcher())
    assert not output_dir.exists() or not list(output_dir.glob("*.txt"))


def test_zero_output_exit_code(tmp_path):
    """A zero-output run that isn't a dedupe-only rerun fails (rc=1) unless
    --allow-empty; a dedupe-only rerun exits 0."""
    base = tmp_path / "ai-prose-baselines-private"
    ze = dict(output_dir=str(base / "ze"),
              emit_manifest=str(base / "ze" / "d.jsonl"), min_words=100000)
    assert oc.run(make_args(**ze), fetcher=make_fetcher()) == 1
    assert oc.run(make_args(allow_empty=True, **ze), fetcher=make_fetcher()) == 0
    od = dict(output_dir=str(base / "do"),
              emit_manifest=str(base / "do" / "d.jsonl"))
    assert oc.run(make_args(**od), fetcher=make_fetcher()) == 0   # first acquires
    assert oc.run(make_args(**od), fetcher=make_fetcher()) == 0   # rerun: any dupe


def test_short_article_dropped(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "sh"
    manifest_path = output_dir / "draft.jsonl"
    args = make_args(output_dir=str(output_dir), emit_manifest=str(manifest_path))
    oc.run(args, fetcher=make_fetcher())
    entries = read_manifest(manifest_path)
    # d4 ("A Short Research Note") is below the floor.
    assert not any("Short Research Note" in (e.get("source") or "") for e in entries)
    assert not any("d4" in (e.get("source") or "") for e in entries)


def test_author_override(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "ov"
    manifest_path = output_dir / "draft.jsonl"
    args = make_args(
        output_dir=str(output_dir), emit_manifest=str(manifest_path),
        author="Scholarly Article Pool",
    )
    oc.run(args, fetcher=make_fetcher())
    entries = read_manifest(manifest_path)
    assert entries and all(e["author"] == "Scholarly Article Pool" for e in entries)


def test_dedupe(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "dd"
    manifest_path = output_dir / "draft.jsonl"
    args = make_args(output_dir=str(output_dir), emit_manifest=str(manifest_path))
    oc.run(args, fetcher=make_fetcher())
    first = len(list(output_dir.glob("*.txt")))
    assert first == 2
    oc.run(args, fetcher=make_fetcher())
    assert len(list(output_dir.glob("*.txt"))) == first
    assert len(read_manifest(manifest_path)) == 2


def test_dry_run_writes_nothing(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "dry"
    args = make_args(
        output_dir=str(output_dir),
        emit_manifest=str(output_dir / "draft.jsonl"),
        dry_run=True,
    )
    rc = oc.run(args, fetcher=make_fetcher())
    assert rc == 0
    assert not output_dir.exists() or not list(output_dir.glob("*.txt"))


# ------------------- api_key handling ----------------------------


def test_core_key_default_empty(monkeypatch):
    monkeypatch.delenv("CORE_API_KEY", raising=False)
    assert oc.parse_options(make_args(api_key=None)).core_api_key == ""


def test_core_key_from_env(monkeypatch):
    monkeypatch.setenv("CORE_API_KEY", "ENVKEY")
    assert oc.parse_options(make_args(api_key=None)).core_api_key == "ENVKEY"


def test_core_key_added_at_fetch_only():
    """The CORE fetch carries the key; OpenAlex (keyless) does not, and the
    key never appears in a stored locator."""
    options = oc.parse_options(make_args(api_key="SECRET"))
    fetcher = make_fetcher({})  # empty map → 404s, but record URLs
    with pytest.raises(oc.DiscoveryStopped):  # OpenAlex only; the 404 stops it
        list(oc.discover_items(options, fetcher))
    assert fetcher.fetched_urls
    assert all("api_key" not in u for u in fetcher.fetched_urls), \
        "OpenAlex discovery is keyless"
    # Now the CORE fetch must carry the key.
    f2 = make_fetcher({})
    oc._core_fulltext("10.1/x", options, f2)
    assert any("api_key=SECRET" in u for u in f2.fetched_urls)


# ------------------- Privacy + argparse + validator --------------


def test_privacy_guard_refuses_non_private(tmp_path):
    public_dir = tmp_path / "public_oops"
    args = make_args(
        output_dir=str(public_dir),
        emit_manifest=str(public_dir / "draft.jsonl"),
        allow_public_output=False,
    )
    if pytest is not None:
        with pytest.raises(SystemExit) as exc:
            oc.run(args, fetcher=make_fetcher())
        assert exc.value.code == 2
    else:
        try:
            oc.run(args, fetcher=make_fetcher())
            assert False
        except SystemExit as e:
            assert e.code == 2


def test_argparse_rejects_missing_required():
    parser = oc.build_arg_parser()
    for argv in (
        ["--register", "scholarly_article", "--consent-status", "cc_licensed"],
        ["--impostor-for", "x", "--consent-status", "cc_licensed"],
        ["--impostor-for", "x", "--register", "scholarly_article"],
    ):
        if pytest is not None:
            with pytest.raises(SystemExit):
                parser.parse_args(argv)
        else:
            try:
                parser.parse_args(argv)
                assert False
            except SystemExit:
                pass


def test_cli_help_lists_flags():
    help_text = oc.build_arg_parser().format_help()
    for flag in (
        "--api-key", "--openalex-filter", "--persona", "--impostor-for",
        "--register", "--consent-status", "--since", "--until",
        "--max-items", "--min-words", "--dry-run", "--allow-public-output",
        "--empirical-shape",
    ):
        assert flag in help_text, f"--help missing {flag}"


def test_emitted_manifest_validates_with_scholarly_article(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "vt"
    manifest_path = output_dir / "draft.jsonl"
    args = make_args(output_dir=str(output_dir), emit_manifest=str(manifest_path))
    oc.run(args, fetcher=make_fetcher())

    baseline_text = output_dir / "fake_baseline.txt"
    baseline_text.write_text("Baseline prose. " * 100, encoding="utf-8")
    baseline_entry = {
        "id": "fake_baseline", "path": "fake_baseline.txt",
        "author": "Operator", "persona": "argscope_scholarly_article",
        "register": "scholarly_article", "ai_status": "pre_ai_human",
        "language_status": "native", "use": ["baseline", "voice_profile"],
        "split": "baseline", "privacy": "private",
        "corpus_role": "identity_baseline", "era": "pre_chatgpt",
    }
    with manifest_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(baseline_entry, sort_keys=True) + "\n")

    report = mv.validate_manifest(manifest_path)
    errors = [i for i in report["issues"] if i.get("severity") == "error"]
    assert errors == [], f"Manifest should validate without errors: {errors}"
    unknown_register = [
        i for i in report["issues"]
        if "register" in i.get("message", "").lower()
        and "scholarly_article" in i.get("message", "")
    ]
    assert unknown_register == [], \
        f"scholarly_article should be a known register: {unknown_register}"


# ------------------- VP-ARC2 smoke-test regressions ----------------


def _core_url(doi: str, key: str = KEY) -> str:
    return oc._add_query(oc._core_doi_search_url(doi), api_key=key)


class _SequenceFetcher(ac.FixtureFetcher):
    """FixtureFetcher that serves queued responses for a URL first."""

    def __init__(self, url_map, sequences=None):
        super().__init__(url_map, fixture_dir=FIXTURE_DIR,
                         rate_limit_seconds=0.0, respect_robots=False)
        self.sequences = {k: list(v) for k, v in (sequences or {}).items()}

    def _do_fetch(self, url):
        if self.sequences.get(url):
            self.fetched_urls.append(url)
            return self.sequences[url].pop(0)
        return super()._do_fetch(url)


def _status(url: str, code: int, text: str = "") -> "ac.FetchResult":
    return ac.FetchResult(url=url, status=code, text=text, final_url=url)


def _run(tmp_path, name, fetcher, **overrides):
    output_dir = tmp_path / "ai-prose-baselines-private" / name
    out = tmp_path / f"{name}.json"
    args = make_args(**{
        "output_dir": str(output_dir), "emit_manifest": str(output_dir / "d.jsonl"),
        "out": str(out), **overrides,
    })
    rc = oc.run(args, fetcher=fetcher)
    summary = json.loads(out.read_text(encoding="utf-8")) if out.exists() else None
    return rc, summary, output_dir


def test_no_core_key_stops_before_any_request(tmp_path, monkeypatch, capsys):
    """Smoke: keyless, the acquirer warned and then paged OpenAlex silently
    until stopped by hand."""
    monkeypatch.delenv("CORE_API_KEY", raising=False)
    fetcher = make_fetcher()
    rc, summary, _ = _run(tmp_path, "nokey", fetcher, api_key=None)
    assert rc == 2
    assert fetcher.fetched_urls == []
    assert summary is None
    assert "no CORE api key" in capsys.readouterr().err


def test_core_429_backs_off_on_same_doi_then_stops(tmp_path, monkeypatch):
    """Smoke: CORE answered HTTP 429 after the first call and the acquirer
    silently counted it as no-fulltext."""
    url_map = fixture_url_map()
    for doi in DOIS:
        url_map[_core_url(doi)] = _status(_core_url(doi), 429)
    fetcher = _SequenceFetcher(url_map)
    sleeps = []
    monkeypatch.setattr(oc.time, "sleep", sleeps.append)
    monkeypatch.setattr(oc, "CORE_BACKOFF_SECONDS", 1.5)
    monkeypatch.setattr(oc, "CORE_MAX_429", 3)
    rc, summary, out_dir = _run(tmp_path, "429", fetcher)
    assert rc == 1
    assert sleeps == [1.5, 3.0]
    core_calls = [u for u in fetcher.fetched_urls if "core.ac.uk" in u]
    assert core_calls == [_core_url(DOIS[0])] * 3
    assert [s["reason"] for s in summary["skip_log"]] == ["core-rate-limited"]
    assert summary["skipped_network_error"] == 1
    assert not out_dir.exists() or not list(out_dir.glob("*.txt"))


def test_core_429_retry_succeeds_and_resets_backoff(tmp_path, monkeypatch):
    first = _core_url(DOIS[0])
    second = _core_url(DOIS[1])
    fetcher = _SequenceFetcher(fixture_url_map(), sequences={
        first: [_status(first, 429)], second: [_status(second, 429)],
    })
    sleeps = []
    monkeypatch.setattr(oc.time, "sleep", sleeps.append)
    monkeypatch.setattr(oc, "CORE_BACKOFF_SECONDS", 2.0)
    monkeypatch.setattr(oc, "CORE_MAX_429", 2)
    rc, summary, out_dir = _run(tmp_path, "retry", fetcher)
    assert rc == 0
    assert sleeps == [2.0, 2.0]  # the success in between reset the count
    assert len(list(out_dir.glob("*.txt"))) == 2
    assert not any(s["reason"] == "core-rate-limited" for s in summary["skip_log"])


def test_core_public_placeholder_is_its_own_skip_reason(tmp_path):
    placeholder = json.dumps({"results": [{"fullText": "Not available for public API users."}]})
    url_map = fixture_url_map()
    url_map[_core_url(DOIS[0])] = _status(_core_url(DOIS[0]), 200, placeholder)
    rc, summary, _ = _run(tmp_path, "placeholder", make_fetcher(url_map))
    assert rc == 0
    reasons = {s["url"]: s["reason"] for s in summary["skip_log"]}
    assert reasons["https://doi.org/10.1234/d1"] == "core-public-placeholder"
    assert reasons["https://doi.org/10.1234/d3"] == "no-fulltext"


def test_repeated_placeholders_stop_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "CORE_PLACEHOLDER_STOP", 2)
    placeholder = json.dumps({"results": [{"fullText": "Not available for public API users."}]})
    url_map = fixture_url_map()
    for doi in DOIS:
        url_map[_core_url(doi)] = _status(_core_url(doi), 200, placeholder)
    fetcher = make_fetcher(url_map)
    rc, summary, _ = _run(tmp_path, "placeholders", fetcher)
    assert rc == 1
    assert [s["reason"] for s in summary["skip_log"]] == ["core-public-placeholder"] * 2
    assert sum("core.ac.uk" in u for u in fetcher.fetched_urls) == 2


def test_openalex_key_from_env_sent_at_fetch_and_never_printed(
    tmp_path, monkeypatch, capsys,
):
    oa_key = "OA-SECRET-123"
    core_key = "CORE-SECRET-456"
    monkeypatch.setenv("OPENALEX_API_KEY", oa_key)
    page = oc._add_query(
        oc._openalex_works_url(_filter_str(), cursor="*"), api_key=oa_key,
    )
    url_map = {page: "openalex_works.json"}
    for doi in DOIS:
        url_map[_core_url(doi, core_key)] = f"core_{doi.split('/')[-1]}.json"
    failed = _core_url(DOIS[2], core_key)
    url_map[failed] = _status(failed, 0)
    fetcher = make_fetcher(url_map)
    rc, summary, out_dir = _run(tmp_path, "oakey", fetcher, api_key=core_key)
    assert rc == 0
    assert page in fetcher.fetched_urls and failed in fetcher.fetched_urls
    err = capsys.readouterr().err
    for secret in (oa_key, core_key):
        assert secret not in err
        assert secret not in json.dumps(summary)
        assert all(secret not in e.get("source", "")
                   for e in read_manifest(out_dir / "d.jsonl"))


def test_openalex_key_not_printed_when_the_keyed_page_fails(
    tmp_path, monkeypatch, capsys,
):
    """The stop line names the failed page, never the keyed URL."""
    oa_key = "OA-SECRET-789"
    monkeypatch.setenv("OPENALEX_API_KEY", oa_key)
    page = oc._add_query(
        oc._openalex_works_url(_filter_str(), cursor="*"), api_key=oa_key,
    )
    fetcher = make_fetcher({page: _status(page, 0)})
    rc, summary, _ = _run(tmp_path, "oapage", fetcher)
    assert fetcher.fetched_urls == [page]
    err = capsys.readouterr().err
    assert oa_key not in err
    assert oa_key not in json.dumps(summary)
    # Discovery ended on a failed page: an incomplete run, not an empty one.
    assert rc == 1
    assert "Stopped early: OpenAlex returned HTTP 0 on page 1" in err


def test_openalex_429_mid_discovery_is_an_incomplete_run(tmp_path, capsys):
    """Review: OpenAlex 429 on page 2 exited 0 with the window unexhausted."""
    first = oc._openalex_works_url(_filter_str(), cursor="*")
    second = oc._openalex_works_url(_filter_str(), cursor="NEXT")
    page_one = json.loads((FIXTURE_DIR / "openalex_works.json").read_text(encoding="utf-8"))
    page_one["meta"]["next_cursor"] = "NEXT"
    url_map = fixture_url_map()
    url_map[first] = _status(first, 200, json.dumps(page_one))
    url_map[second] = _status(second, 429)
    rc, summary, out_dir = _run(tmp_path, "oa429", make_fetcher(url_map))
    assert rc == 1
    assert len(list(out_dir.glob("*.txt"))) == 2   # page 1 was still acquired
    assert summary["acquired"] == 2
    assert "OpenAlex returned HTTP 429 on page 2" in capsys.readouterr().err


@pytest.mark.parametrize("code", [401, 403])
def test_core_refusing_the_key_stops_with_exit_2(tmp_path, code):
    """Review: a revoked key answered 401/403 for every DOI, each logged as
    no-fulltext, and the run walked the whole window."""
    url_map = fixture_url_map()
    for doi in DOIS:
        url_map[_core_url(doi)] = _status(_core_url(doi), code)
    fetcher = make_fetcher(url_map)
    rc, summary, _ = _run(tmp_path, f"auth{code}", fetcher)
    assert rc == 2
    assert sum("core.ac.uk" in u for u in fetcher.fetched_urls) == 1
    assert [s["reason"] for s in summary["skip_log"]] == ["core-auth-failed"]
    assert summary["skipped_network_error"] == 1


def test_core_outage_is_a_network_error_with_a_consecutive_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "CORE_UNAVAILABLE_STOP", 3)
    url_map = fixture_url_map()
    for doi, code in zip(DOIS, (503, 0, 502, 500)):
        url_map[_core_url(doi)] = _status(_core_url(doi), code)
    fetcher = make_fetcher(url_map)
    rc, summary, _ = _run(tmp_path, "outage", fetcher)
    assert rc == 1
    assert [s["reason"] for s in summary["skip_log"]] == ["core-unavailable"] * 3
    assert summary["skipped_network_error"] == 3
    assert summary["skipped_filtered"] == 0   # not counted as no-fulltext
    assert sum("core.ac.uk" in u for u in fetcher.fetched_urls) == 3


def test_a_no_record_answer_does_not_reset_the_placeholder_stop(tmp_path, monkeypatch):
    """Review: placeholder, no-record, placeholder, ... never stopped."""
    monkeypatch.setattr(oc, "CORE_PLACEHOLDER_STOP", 2)
    placeholder = json.dumps({"results": [{"fullText": "Not available for public API users."}]})
    empty = json.dumps({"results": []})
    url_map = fixture_url_map()
    for doi, body in zip(DOIS, (placeholder, empty, placeholder, placeholder)):
        url_map[_core_url(doi)] = _status(_core_url(doi), 200, body)
    rc, summary, _ = _run(tmp_path, "alternate", make_fetcher(url_map))
    assert rc == 1
    assert [s["reason"] for s in summary["skip_log"]] == [
        "core-public-placeholder", "no-fulltext", "core-public-placeholder",
    ]


def test_sidecar_records_the_openalex_selection(tmp_path):
    rc, _summary, out_dir = _run(tmp_path, "selection", make_fetcher())
    assert rc == 0
    sidecars = [json.loads(p.read_text(encoding="utf-8")) for p in out_dir.glob("*.meta.json")]
    assert len(sidecars) == 2
    for meta in sidecars:
        assert meta["scraper_version"] == oc.SCRAPER_VERSION
        assert meta["openalex_selection"] == {
            "filter": _filter_str(),
            "empirical_shape": "skip",
        }
        assert KEY not in json.dumps(meta)


# ------------------- VP-ARC2 pass 2: argumentative filter + screen --------

REQUIRED_ARGV = [
    "--impostor-for", "argscope_scholarly_article",
    "--register", "scholarly_article", "--consent-status", "cc_licensed",
]


def _cli_options(*extra: str):
    return oc.parse_options(oc.build_arg_parser().parse_args(REQUIRED_ARGV + list(extra)))


def _filter_terms(filter_str: str) -> dict:
    """OpenAlex filter string -> {key: set of OR-ed values}."""
    terms = {}
    for part in filter_str.split(","):
        key, _, value = part.partition(":")
        assert key not in terms, f"duplicate filter key {key}"
        terms[key] = set(value.split("|"))
    return terms


def _sent_filter(options) -> dict:
    """The filter the first OpenAlex request actually carries."""
    fetcher = make_fetcher({})
    with pytest.raises(oc.DiscoveryStopped):  # the empty map 404s page 1
        list(oc.discover_items(options, fetcher))
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(fetcher.fetched_urls[0]).query))
    return _filter_terms(query["filter"])


def test_default_filter_is_the_argumentative_one():
    terms = _sent_filter(_cli_options())
    assert terms.pop("primary_topic.subfield.id") == {
        "1202", "1205", "1207", "1208", "1211", "1212",
        "3308", "3316", "3320", "3321",
    }
    assert terms == {
        "type": {"article"},
        "language": {"en"},
        "is_oa": {"true"},
        "open_access.any_repository_has_fulltext": {"true"},
        "best_oa_location.license": {"cc-by", "cc-by-sa", "cc-by-nc", "cc-by-nc-sa"},
        "is_retracted": {"false"},
        "from_publication_date": {oc.DEFAULT_SINCE},
        "to_publication_date": {"2022-10-31"},
    }


def test_until_defaults_to_the_human_text_cutoff():
    assert _cli_options().until == dt.date(2022, 10, 31)
    assert _cli_options("--until", "2019-06-30").until == dt.date(2019, 6, 30)


def test_explicit_filter_replaces_the_default_but_keeps_its_date():
    terms = _sent_filter(_cli_options("--openalex-filter", "primary_topic.subfield.id:1211"))
    assert terms == {
        "primary_topic.subfield.id": {"1211"},
        "from_publication_date": {oc.DEFAULT_SINCE},
        "to_publication_date": {"2022-10-31"},
    }


def _words(n: int, seed: str = "argument") -> str:
    return " ".join(f"{seed}{i % 50}" for i in range(n))


EMPIRICAL_BY_HEADINGS = "\n".join([
    "Abstract", _words(150),
    "1. Introduction", _words(400),
    "2. Methods", _words(300),
    "2.1 Participants", _words(200),
    "2.2 Statistical analysis:", _words(200),
    "3. Results", _words(400),
    "4. Discussion", _words(300),
])

EMPIRICAL_BY_STATISTICS = " ".join(
    f"{_words(60)} The effect held (p < 0.01; 95% CI [0.2, 0.9]) and the contrast did not (p = .34)."
    for _ in range(10)
)

PHILOSOPHY_WITH_ONE_STATISTIC = "\n".join([
    "1. Introduction",
    "My method in this paper is conceptual: I argue that consent cannot carry the weight "
    "contract theories place on it. " + _words(600),
    "2. The Argument from Tacit Consent", _words(800),
    "3. Objections and Replies", _words(800),
    "4. Conclusion", _words(300),
    "Notes",
    "1 One survey found that most respondents endorsed tacit consent "
    "(62%, p < .05, 95% CI 58-66), but nothing here depends on that result.",
])


def test_empirical_shape_screen_counts_headings_and_statistics():
    by_headings = oc.empirical_shape(EMPIRICAL_BY_HEADINGS)
    assert by_headings.headings == ["methods", "participants", "results", "statistical analysis"]
    assert by_headings.is_empirical

    by_stats = oc.empirical_shape(EMPIRICAL_BY_STATISTICS)
    assert by_stats.headings == []
    assert (by_stats.p_values, by_stats.intervals) == (20, 10)
    assert by_stats.is_empirical


def test_empirical_shape_keeps_a_philosophy_paper_with_one_footnoted_statistic():
    shape = oc.empirical_shape(PHILOSOPHY_WITH_ONE_STATISTIC)
    assert shape.headings == []
    assert (shape.p_values, shape.intervals) == (1, 1)
    assert not shape.is_empirical


KANT_WITH_CI = " ".join(
    f"{_words(40)} The CI demands that the maxim be universalizable, and the "
    f"CI does not yield to the hypothetical imperative in case {i}."
    for i in range(12)
)

CONTEXTUAL_INTEGRITY = " ".join(
    f"{_words(40)} Under CI, a flow is appropriate when it matches the norms "
    f"of its context (CI, section {i}), so CI explains the harm."
    for i in range(12)
)

FORMAL_EPISTEMOLOGY = " ".join(
    f"{_words(40)} Suppose her credence is p = .5 and, after the evidence, "
    f"p = .8; conditionalization fixes the step from p = .5 in case {i}."
    for i in range(10)
)


@pytest.mark.parametrize("text", [KANT_WITH_CI, CONTEXTUAL_INTEGRITY, FORMAL_EPISTEMOLOGY],
                         ids=["kant-ci", "contextual-integrity", "credences"])
def test_empirical_shape_keeps_argued_papers_that_use_ci_or_p(text):
    """Review: these three were skipped as empirical-shape."""
    shape = oc.empirical_shape(text)
    assert shape.intervals == 0 or shape.p_values == 0
    assert shape.test_stats == 0
    assert not shape.is_empirical, shape.detail()


def test_empirical_shape_p_values_with_a_test_statistic_are_empirical():
    text = " ".join(
        f"{_words(60)} Scores differed, t(48) = 2.{i}, p < .05, across groups."
        for i in range(8)
    )
    shape = oc.empirical_shape(text)
    assert (shape.p_values, shape.intervals, shape.test_stats) == (8, 0, 8)
    assert shape.is_empirical


FORMAL_CHANCES = " ".join(
    f"{_words(40)} Let the chances be p = .5, q = .3, r = .2 in case {i}."
    for i in range(10)
)

CREDENCES_AND_ONE_RATE = FORMAL_EPISTEMOLOGY + " Inflation ran at r = 2 percent."


@pytest.mark.parametrize("text", [FORMAL_CHANCES, CREDENCES_AND_ONE_RATE],
                         ids=["p-q-r-chances", "one-r-rate"])
def test_empirical_shape_keeps_formal_papers_with_a_bare_r(text):
    """Second review, finding 4: one "r =" anywhere corroborated a run of
    probability assignments, so these formal papers were skipped."""
    shape = oc.empirical_shape(text)
    assert shape.test_stats == 0
    assert not shape.is_empirical, shape.detail()


REGRESSION_STAR_NOTES = " ".join(
    f"{_words(400)} Table {i}. Note: *p < 0.1; **p < 0.05; ***p < 0.01."
    for i in range(6)
)

REGRESSION_COEFFICIENTS = " ".join(
    f"{_words(60)} Turnout rose with trust (b = 0.13, SE = 0.02, p < .01) in model {i}."
    for i in range(12)
)

APA_CORRELATIONS = " ".join(
    f"{_words(60)} Trust tracked turnout, r(48) = .3{i}, p < .001, in wave {i}."
    for i in range(8)
)


@pytest.mark.parametrize("text", [REGRESSION_STAR_NOTES, REGRESSION_COEFFICIENTS,
                                  APA_CORRELATIONS],
                         ids=["star-notes", "b-se", "r-with-p"])
def test_empirical_shape_skips_regression_and_correlation_reports(text):
    """Second review, finding 4: star-note p-values and b/SE reporting had
    no recognized test statistic, so regression papers passed the screen."""
    shape = oc.empirical_shape(text)
    assert shape.test_stats >= oc.EMPIRICAL_TEST_STATS_MIN
    assert shape.is_empirical, shape.detail()


def _core_text_map(text: str) -> dict:
    url_map = fixture_url_map()
    body = json.dumps({"results": [{"fullText": text}]})
    url_map[_core_url(DOIS[0])] = _status(_core_url(DOIS[0]), 200, body)
    return url_map


def test_empirical_paper_is_skipped_with_counts_and_kept_on_override(tmp_path):
    rc, summary, out_dir = _run(
        tmp_path, "emp", make_fetcher(_core_text_map(EMPIRICAL_BY_HEADINGS)),
    )
    assert rc == 0
    skip = [s for s in summary["skip_log"] if s["reason"] == "empirical-shape"]
    assert [s["url"] for s in skip] == ["https://doi.org/10.1234/d1"]
    assert skip[0]["detail"].startswith(
        "headings=4[methods,participants,results,statistical analysis] p_values=0"
    )
    assert summary["skipped_filtered"] == 3   # d3 no-fulltext, d4 short, d1
    assert len(list(out_dir.glob("*.txt"))) == 1

    rc, summary, out_dir = _run(
        tmp_path, "emp-keep", make_fetcher(_core_text_map(EMPIRICAL_BY_HEADINGS)),
        empirical_shape="keep",
    )
    assert rc == 0
    assert not any(s["reason"] == "empirical-shape" for s in summary["skip_log"])
    assert len(list(out_dir.glob("*.txt"))) == 2


def test_philosophy_paper_with_one_statistic_is_acquired(tmp_path):
    rc, summary, out_dir = _run(
        tmp_path, "phil", make_fetcher(_core_text_map(PHILOSOPHY_WITH_ONE_STATISTIC)),
    )
    assert rc == 0
    assert not any(s["reason"] == "empirical-shape" for s in summary["skip_log"])
    assert len(list(out_dir.glob("*.txt"))) == 2


# ------------------- #902 review: dates, envelopes, keys, the cap ---------


def _two_pages(second_page: "ac.FetchResult | None" = None, first_results=None):
    """Fixture URL map whose first OpenAlex page points at a second one."""
    first = oc._openalex_works_url(_filter_str(), cursor="*")
    second = oc._openalex_works_url(_filter_str(), cursor="NEXT")
    page_one = json.loads((FIXTURE_DIR / "openalex_works.json").read_text(encoding="utf-8"))
    if first_results is not None:
        page_one["results"] = page_one["results"][:first_results]
    page_one["meta"]["next_cursor"] = "NEXT"
    url_map = fixture_url_map()
    url_map[first] = _status(first, 200, json.dumps(page_one))
    url_map[second] = second_page or _status(second, 429)
    return url_map, second


@pytest.mark.parametrize("value,shown", [("2012-02-31", "2012-02-31"), ("", "''")],
                         ids=["impossible", "empty"])
@pytest.mark.parametrize("flag", ["since", "until"])
def test_an_invalid_date_stops_the_run_before_any_request(tmp_path, capsys, flag, value, shown):
    """#902 review, P2: --until 2012-02-31 did not parse, so the window fell
    back to the default and the filter sent ended 2022-10-31. Confirmation
    review, P2: an explicitly empty --until did the same."""
    fetcher = make_fetcher()
    rc, summary, _ = _run(tmp_path, f"bad-{flag}", fetcher, **{flag: value})
    assert rc == 2
    assert fetcher.fetched_urls == []
    assert summary is None
    assert f"--{flag} {shown} is not a valid date" in capsys.readouterr().err


@pytest.mark.parametrize("body", [{"error": "listing failed"}, ["not", "an", "object"]],
                         ids=["error-object", "json-list"])
def test_an_openalex_page_without_a_results_list_is_an_incomplete_run(tmp_path, capsys, body):
    """#902 review, P2: a 200 answer with no results list ended discovery as
    though the window were exhausted, and the run exited 0."""
    second = oc._openalex_works_url(_filter_str(), cursor="NEXT")
    url_map, _ = _two_pages(_status(second, 200, json.dumps(body)))
    rc, summary, _ = _run(tmp_path, "envelope", make_fetcher(url_map))
    assert rc == 1
    assert summary["acquired"] == 2
    assert "OpenAlex page 2 had no results list" in capsys.readouterr().err


def test_an_extract_exception_stores_only_its_class(tmp_path):
    """#902 review, P2: an exception whose message quoted the keyed CORE URL
    put the key in the saved summary's skip_log detail."""

    class RaisingFetcher(ac.FixtureFetcher):
        def _do_fetch(self, url):
            if "core.ac.uk" in url:
                raise RuntimeError(f"transport failed for {url}")
            return super()._do_fetch(url)

    fetcher = RaisingFetcher(fixture_url_map(), fixture_dir=FIXTURE_DIR,
                             rate_limit_seconds=0.0, respect_robots=False)
    _rc, summary, _ = _run(tmp_path, "raising", fetcher)
    assert [(s["reason"], s["detail"]) for s in summary["skip_log"]] == [
        ("extract-error", "RuntimeError"),
    ] * len(DOIS)
    assert KEY not in json.dumps(summary)


def test_reaching_the_cap_does_not_fetch_another_page(tmp_path):
    """#902 review, shared pagination defect: the cap was checked only after
    the next item was drawn, so a run that reached --max-items on a page's
    last work fetched the next page, and its failure made the finished run
    exit 1."""
    url_map, second = _two_pages(first_results=2)   # d1 and d2 both acquire
    fetcher = make_fetcher(url_map)
    rc, summary, _ = _run(tmp_path, "cap", fetcher, max_items=2)
    assert rc == 0
    assert summary["acquired"] == 2
    assert second not in fetcher.fetched_urls


if __name__ == "__main__":
    if pytest is None:
        sys.stderr.write("pytest not installed; cannot run tests.\n")
        sys.exit(2)
    sys.exit(pytest.main([__file__, "-v"]))
