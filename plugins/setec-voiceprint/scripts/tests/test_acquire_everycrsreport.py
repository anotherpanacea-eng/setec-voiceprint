#!/usr/bin/env python3
"""Regression tests for acquire_everycrsreport.py.

Strategy mirrors test_acquire_blog.py: mock the network with
`acquisition_core.FixtureFetcher`, which maps URLs to local fixtures
under ``scripts/test_data/acquire_everycrsreport_fixture/``. The fixture
``reports.csv`` covers the cases the spec calls out:

  * R1, R2 — admissible long reports (in window, above the word floor).
  * IF1     — a too-short "In Focus" snapshot (below the word floor).
  * R3      — an HTML-missing / PDF-only row (skipped: no-html).
  * R4      — an out-of-window (2024) row (filtered at discovery).

Invariants exercised: CSV parse + tolerant column resolution; the
date-window filter; HTML -> clean text with chrome / masthead / contact
trailer removed; the ``--min-words`` length gate; the impostor manifest
schema (corpus_role, use, register, era, consent_status, content_hash,
acquired_via); content-hash dedupe; the privacy guard; argparse
required-flag rejection; and a manifest-validator integration that
confirms the new ``policy_brief`` register validates clean.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from conftest import read_manifest  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

try:
    import pytest  # type: ignore
except ImportError:  # pragma: no cover
    pytest = None

# bs4 and lxml are required by the CRS html_to_text path;
# csv is stdlib. Skip cleanly when acquisition deps are absent.
_acq_deps_available = True
_skip_reason = ""
try:
    import bs4  # type: ignore  # noqa: F401
    import lxml  # type: ignore  # noqa: F401
except ImportError as _e:
    _acq_deps_available = False
    _skip_reason = (
        f"acquisition deps missing ({_e}); install with "
        "`pip install -r requirements-acquisition.txt`"
    )

if _acq_deps_available:
    import acquisition_core as ac  # type: ignore
    import acquire_everycrsreport as ev  # type: ignore
    import manifest_validator as mv  # type: ignore

if pytest is not None and not _acq_deps_available:
    pytestmark = pytest.mark.skip(reason=_skip_reason)


FIXTURE_DIR = ROOT / "test_data" / "acquire_everycrsreport_fixture"
# Literal (not ev.DEFAULT_REPORTS_CSV_URL) so module import doesn't touch
# `ev` before the deps-available guard — test_argparse_accepts_when_provided
# asserts the two agree.
CSV_URL = "https://www.everycrsreport.com/reports.csv"
BASE = "https://www.everycrsreport.com"

# URL -> fixture mapping. The HTML URLs are what _html_url() builds by
# urljoin-ing the bare filenames in reports.csv against CSV_URL.
FIXTURE_URLS = {
    CSV_URL: "reports.csv",
    f"{BASE}/R1.html": "R1.html",
    f"{BASE}/R2.html": "R2.html",
    f"{BASE}/IF1.html": "IF1.html",
    f"{BASE}/R4.html": "R4.html",
}


# ------------------- Helpers -------------------------------------


def make_args(**overrides) -> argparse.Namespace:
    """Default Namespace matching ev.build_arg_parser."""
    base = dict(
        reports_csv_url=CSV_URL,
        persona="crs",
        author=ev.CRS_AUTHOR,
        impostor_for=["argscope_policy_brief"],
        register="policy_brief",
        register_match="high",
        topic_match="medium",
        consent_status="public_record",
        era="pre_chatgpt",
        since="2010-01-01",
        until="2021-12-31",
        max_items=400,
        min_words=300,
        output_dir=None,
        emit_manifest=None,
        out=None,
        content_selector=None,
        rate_limit=0.0,
        user_agent=None,
        dry_run=False,
        allow_public_output=True,  # tests write into tmp dirs
        allow_empty=False,
        allow_non_prose=False,
        strip_rules=None,
        strip_aggressive=False,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


def make_fetcher(url_map: dict | None = None) -> ac.FixtureFetcher:
    return ac.FixtureFetcher(
        url_map=dict(url_map if url_map is not None else FIXTURE_URLS),
        fixture_dir=FIXTURE_DIR,
        rate_limit_seconds=0.0,
        respect_robots=False,
    )


# ------------------- Unit: column resolution ---------------------


def test_resolve_column_case_insensitive():
    fields = ["Number", "Title", "latestPubDate", "latestHTML"]
    assert ev._resolve_column(fields, ev.CSV_TITLE_COLS) == "Title"
    assert ev._resolve_column(fields, ev.CSV_HTML_COLS) == "latestHTML"
    assert ev._resolve_column(fields, ev.CSV_DATE_COLS) == "latestPubDate"
    assert ev._resolve_column(fields, ("missing",)) is None


def test_html_url_builder():
    # Bare filename resolves against the CSV's directory.
    assert ev._html_url(CSV_URL, "R1.html") == f"{BASE}/R1.html"
    # Full URLs pass through unchanged.
    assert ev._html_url(CSV_URL, "https://x.test/y.html") == "https://x.test/y.html"
    # Empty value yields empty string (the no-html sentinel).
    assert ev._html_url(CSV_URL, "") == ""
    assert ev._html_url(CSV_URL, "   ") == ""


# ------------------- Unit: discover_items ------------------------


def test_discover_items_window_and_no_html():
    """Discovery yields in-window rows, filters the 2024 row, and
    surfaces the PDF-only row with an empty locator (the no-html
    sentinel the driver logs)."""
    options = ev.parse_options(make_args())
    items = list(ev.discover_items(CSV_URL, options, make_fetcher()))
    titles = {it.title for it in items}
    # R4 (2024) is filtered by the date window.
    assert not any("Outside the Window" in t for t in titles)
    # R1, R2, IF1, R3 are all in-window and yielded.
    assert "Federal Widget Policy: Analysis and Options" in titles
    assert "Interstate Data Flows and Regulatory Tradeoffs" in titles
    # The PDF-only row (R3) is yielded with an empty locator.
    r3 = [it for it in items if it.title == "Legacy PDF-Only Report"]
    assert len(r3) == 1 and r3[0].locator == ""
    # In-window HTML rows carry an absolute URL + parsed date.
    r1 = [it for it in items if it.number == "R1"][0]
    assert r1.locator == f"{BASE}/R1.html"
    assert r1.date == dt.date(2018, 5, 10)


def test_discover_raises_on_unknown_schema():
    """A reports.csv missing the title/HTML columns fails loudly."""
    bad = ac.FetchResult(
        url=CSV_URL, status=200, text="foo,bar\n1,2\n",
        content_type="text/csv", final_url=CSV_URL,
    )
    fetcher = ac.FixtureFetcher(
        url_map={CSV_URL: bad}, rate_limit_seconds=0.0, respect_robots=False,
    )
    options = ev.parse_options(make_args())
    if pytest is not None:
        with pytest.raises(ValueError):
            list(ev.discover_items(CSV_URL, options, fetcher))
    else:
        try:
            list(ev.discover_items(CSV_URL, options, fetcher))
            assert False, "expected ValueError on unknown schema"
        except ValueError:
            pass


# ------------------- Unit: trailer trim --------------------------


def test_trim_crs_trailer_trims_only_late_heading():
    body = ("Substantive argument paragraph. " * 60).strip()
    text = body + "\nAuthor Information\nZZCONTACTZZ contact line."
    trimmed = ev._trim_crs_trailer(text)
    assert "ZZCONTACTZZ" not in trimmed
    assert "Author Information" not in trimmed
    assert trimmed.startswith("Substantive argument")


def test_trim_crs_trailer_preserves_early_heading():
    # A "Contacts" heading near the very top (before 80%) is preserved —
    # we don't want to truncate a mid-document section.
    text = "Contacts\n" + ("Body sentence here. " * 200).strip()
    assert ev._trim_crs_trailer(text) == text


# ------------------- Unit: extract_one ---------------------------


def test_extract_one_clean_body():
    options = ev.parse_options(make_args())
    item = ev.ItemMeta(
        locator=f"{BASE}/R1.html",
        title="Federal Widget Policy: Analysis and Options",
        date=dt.date(2018, 5, 10),
    )
    body, title, author, date = ev.extract_one(item, options, make_fetcher())
    assert ac.html_text_is_clean(body)
    assert author == ev.CRS_AUTHOR
    assert title == "Federal Widget Policy: Analysis and Options"
    # Site chrome, cover masthead, and the contact trailer are gone.
    assert "EveryCRSReport navigation" not in body
    assert "MASTHEAD_TOKEN" not in body
    assert "ZZCONTACTZZ" not in body
    assert "Site footer" not in body
    # Substantive argument survives.
    assert "widget" in body.lower()


# ------------------- End-to-end ----------------------------------


def test_end_to_end(tmp_path):
    """Full run: R1 + R2 acquired; IF1 dropped (too short); R3 skipped
    (no html); R4 filtered (out of window). Manifest carries the
    impostor schema with register policy_brief."""
    output_dir = tmp_path / "ai-prose-baselines-private" / "impostors" / \
        "policy_brief" / "crs"
    manifest_path = output_dir / "draft_manifest.jsonl"
    args = make_args(
        output_dir=str(output_dir),
        emit_manifest=str(manifest_path),
    )
    rc = ev.run(args, fetcher=make_fetcher())
    assert rc == 0

    txt_files = sorted(output_dir.glob("*.txt"))
    meta_files = sorted(output_dir.glob("*.meta.json"))
    assert len(txt_files) == 2, \
        f"Expected 2 acquired reports, got {[f.name for f in txt_files]}"
    assert len(meta_files) == 2

    for txt in txt_files:
        body = txt.read_text(encoding="utf-8")
        assert ac.html_text_is_clean(body)
        assert "MASTHEAD_TOKEN" not in body
        assert "ZZCONTACTZZ" not in body

    entries = read_manifest(manifest_path)
    assert len(entries) == 2
    for e in entries:
        assert e["corpus_role"] == "impostor"
        assert e["use"] == ["voice_impostor"]
        assert e["split"] == "baseline"
        assert e["privacy"] == "private"
        assert e["register"] == "policy_brief"
        assert e["era"] == "pre_chatgpt"
        assert e["consent_status"] == "public_record"
        assert e["impostor_for"] == ["argscope_policy_brief"]
        assert e["acquired_via"].startswith("acquire_everycrsreport_")
        assert e["content_hash"].startswith("sha256:")
        assert e["author"] == ev.CRS_AUTHOR
        assert e["persona"] == "crs"

    # Unique hashes (R1 != R2; dedupe didn't false-fire).
    assert len({e["content_hash"] for e in entries}) == 2

    # Meta sidecars carry preprocessing + scraper provenance.
    for meta_file in meta_files:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        assert "preprocessing" in meta
        assert meta["scraper"].startswith("acquire_everycrsreport_")
        assert meta["scraper_version"] == ev.SCRAPER_VERSION
        assert meta["paragraph_qc"]["paragraphs"] >= 1


def test_min_words_gate_drops_everything_when_high(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "hi"
    args = make_args(
        output_dir=str(output_dir),
        emit_manifest=str(output_dir / "draft.jsonl"),
        min_words=100000,
    )
    ev.run(args, fetcher=make_fetcher())
    assert not output_dir.exists() or not list(output_dir.glob("*.txt"))


def test_zero_output_exit_code(tmp_path):
    """A zero-output run that isn't a dedupe-only rerun fails (rc=1) unless
    --allow-empty; a dedupe-only rerun exits 0."""
    base = tmp_path / "ai-prose-baselines-private"
    # Everything below the floor → nothing acquired, no dupes → failure.
    ze = dict(output_dir=str(base / "ze"),
              emit_manifest=str(base / "ze" / "d.jsonl"), min_words=100000)
    assert ev.run(make_args(**ze), fetcher=make_fetcher()) == 1
    assert ev.run(make_args(allow_empty=True, **ze), fetcher=make_fetcher()) == 0
    # Dedupe-only rerun is a valid empty result → 0.
    od = dict(output_dir=str(base / "do"),
              emit_manifest=str(base / "do" / "d.jsonl"), min_words=300)
    assert ev.run(make_args(**od), fetcher=make_fetcher()) == 0   # first acquires
    assert ev.run(make_args(**od), fetcher=make_fetcher()) == 0   # rerun: all dupe


def test_in_focus_dropped_below_floor(tmp_path):
    """The IF1 'In Focus' snapshot is below the default-ish floor and
    must not be acquired even when R1/R2 are."""
    output_dir = tmp_path / "ai-prose-baselines-private" / "if"
    manifest_path = output_dir / "draft.jsonl"
    args = make_args(
        output_dir=str(output_dir),
        emit_manifest=str(manifest_path),
        min_words=300,
    )
    ev.run(args, fetcher=make_fetcher())
    entries = read_manifest(manifest_path)
    assert not any("Focus" in (e.get("source") or "") for e in entries)
    assert not any("IF1" in f.name for f in output_dir.glob("*.txt"))


def test_dedupe_within_output_dir(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "dd"
    manifest_path = output_dir / "draft.jsonl"
    args = make_args(
        output_dir=str(output_dir), emit_manifest=str(manifest_path),
    )
    ev.run(args, fetcher=make_fetcher())
    first = len(list(output_dir.glob("*.txt")))
    assert first == 2
    ev.run(args, fetcher=make_fetcher())
    assert len(list(output_dir.glob("*.txt"))) == first
    assert len(read_manifest(manifest_path)) == 2


def test_dry_run_writes_nothing(tmp_path):
    output_dir = tmp_path / "ai-prose-baselines-private" / "dry"
    args = make_args(
        output_dir=str(output_dir),
        emit_manifest=str(output_dir / "draft.jsonl"),
        dry_run=True,
    )
    rc = ev.run(args, fetcher=make_fetcher())
    assert rc == 0
    assert not output_dir.exists() or not list(output_dir.glob("*.txt"))
    assert not (output_dir / "draft.jsonl").exists()


# ------------------- Privacy guard -------------------------------


def test_privacy_guard_refuses_non_private(tmp_path):
    public_dir = tmp_path / "public_oops"
    args = make_args(
        output_dir=str(public_dir),
        emit_manifest=str(public_dir / "draft.jsonl"),
        allow_public_output=False,
    )
    if pytest is not None:
        with pytest.raises(SystemExit) as exc:
            ev.run(args, fetcher=make_fetcher())
        assert exc.value.code == 2
    else:
        try:
            ev.run(args, fetcher=make_fetcher())
            assert False, "expected SystemExit(2)"
        except SystemExit as e:
            assert e.code == 2
    assert not public_dir.exists() or not list(public_dir.glob("*.txt"))


# ------------------- argparse rejection --------------------------


def test_argparse_rejects_missing_required():
    parser = ev.build_arg_parser()
    for argv in (
        # missing --impostor-for
        ["--register", "policy_brief", "--consent-status", "public_record"],
        # missing --register
        ["--impostor-for", "x", "--consent-status", "public_record"],
        # missing --consent-status
        ["--impostor-for", "x", "--register", "policy_brief"],
    ):
        if pytest is not None:
            with pytest.raises(SystemExit):
                parser.parse_args(argv)
        else:
            try:
                parser.parse_args(argv)
                assert False, f"argparse should reject {argv}"
            except SystemExit:
                pass


def test_argparse_accepts_when_provided():
    parser = ev.build_arg_parser()
    args = parser.parse_args([
        "--impostor-for", "argscope_policy_brief",
        "--register", "policy_brief",
        "--consent-status", "public_record",
    ])
    assert args.impostor_for == ["argscope_policy_brief"]
    assert args.register == "policy_brief"
    # Positional defaults to the public reports.csv URL.
    assert args.reports_csv_url == ev.DEFAULT_REPORTS_CSV_URL


def test_cli_help_lists_flags():
    parser = ev.build_arg_parser()
    help_text = parser.format_help()
    for flag in (
        "--persona", "--impostor-for", "--register", "--consent-status",
        "--era", "--since", "--until", "--max-items", "--min-words",
        "--dry-run", "--emit-manifest", "--out", "--allow-public-output",
        "--allow-non-prose", "--strip-rules", "--strip-aggressive",
        "--language-status",
    ):
        assert flag in help_text, f"--help missing {flag}"


# ------------------- Manifest-validator integration --------------


def test_emitted_manifest_validates_with_policy_brief_register(tmp_path):
    """The draft manifest validates clean — no errors and, with the
    policy_brief register added to ALLOWED_REGISTER, no unknown-register
    warning — when augmented with an identity_baseline naming the
    impostor's target persona."""
    output_dir = tmp_path / "ai-prose-baselines-private" / "vt"
    manifest_path = output_dir / "draft.jsonl"
    args = make_args(
        output_dir=str(output_dir), emit_manifest=str(manifest_path),
    )
    rc = ev.run(args, fetcher=make_fetcher())
    assert rc == 0

    # Identity baseline so the impostor persona-reference + register
    # cross-checks have a target.
    baseline_text = output_dir / "fake_baseline.txt"
    baseline_text.write_text("Baseline prose. " * 100, encoding="utf-8")
    baseline_entry = {
        "id": "fake_baseline",
        "path": "fake_baseline.txt",
        "author": "Operator",
        "persona": "argscope_policy_brief",
        "register": "policy_brief",
        "ai_status": "pre_ai_human",
        "language_status": "native",
        "use": ["baseline", "voice_profile"],
        "split": "baseline",
        "privacy": "private",
        "corpus_role": "identity_baseline",
        "era": "pre_chatgpt",
    }
    with manifest_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(baseline_entry, sort_keys=True) + "\n")

    report = mv.validate_manifest(manifest_path)
    errors = [i for i in report["issues"] if i.get("severity") == "error"]
    assert errors == [], f"Manifest should validate without errors: {errors}"
    # policy_brief is a known register now → no unknown-register warning.
    unknown_register = [
        i for i in report["issues"]
        if "register" in i.get("message", "").lower()
        and "policy_brief" in i.get("message", "")
    ]
    assert unknown_register == [], \
        f"policy_brief should be a known register: {unknown_register}"



def test_historical_selects_old_version_from_updated_index(tmp_path):
    """Historical discovery uses per-report versions even when CSV latest is new."""
    private = tmp_path / "ai-prose-baselines-private"
    parser = ev.build_arg_parser()
    args = parser.parse_args([
        CSV_URL, "--impostor-for", "synthetic_target",
        "--register", "policy_brief", "--consent-status", "public_record",
        "--historical-versions", "--language-status", "native",
        "--until", "2021-12-31",
        "--metadata-limit", "1", "--min-words", "20",
        "--output-dir", str(private / "candidates"),
        "--out", str(private / "receipt.json"),
    ])
    html = "<html><body><article><div class='summary-box'>Summary retained.</div>" + (
        "<p>Substantive synthetic policy analysis and citation.</p>" * 20
    ) + "<h2>Author Information</h2><p>Analyst Example</p></article></body></html>"
    fixtures = {
        CSV_URL: ac.FetchResult(CSV_URL, 200,
            "number,url,latestPubDate,title,latestHTML\n"
            "RTEST,reports/RTEST.json,2025-01-01,New title,files/new.html\n"),
        f"{BASE}/reports/RTEST.json": ac.FetchResult(
            f"{BASE}/reports/RTEST.json", 200,
            json.dumps({"id": "RTEST", "versions": [
                {"id": 11, "date": "2025-01-01T00:00:00",
                 "title": "New title", "formats": [{"format": "HTML", "filename": "files/new.html"}]},
                {"id": 7, "date": "2020-06-01T00:00:00",
                 "title": "Old title", "formats": [{"format": "HTML", "filename": "files/old.html"}]},
            ]})),
        f"{BASE}/files/old.html": ac.FetchResult(f"{BASE}/files/old.html", 200, html),
    }
    fetcher = ac.FixtureFetcher(fixtures, rate_limit_seconds=0, respect_robots=False)
    assert ev.run(args, fetcher=fetcher) == 0
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["kind"] == "bounded_batch"
    assert receipt["batch_attempted"] == 1
    assert receipt["summary"]["draft_manifest_path"] is None
    assert "language_status" not in receipt
    assert not list(private.rglob("*.jsonl"))
    sidecar_path = next((private / "candidates").glob("*.meta.json"))
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    assert "language_status" not in sidecar
    texts = list((private / "candidates").glob("*.txt"))
    assert len(texts) == 1
    assert "Summary retained." in texts[0].read_text(encoding="utf-8")


def _historical_args(private, **overrides):
    base = dict(
        historical_versions=True, metadata_limit=1, report_number=None,
        after_report_number=None, expected_index_sha256=None,
        resume_receipt=None, until="2021-12-31", since=None,
        max_items=400, min_words=20, allow_public_output=False,
        emit_manifest=None, output_dir=str(private / "candidates"),
        out=str(private / "receipt.json"),
    )
    base.update(overrides)
    return make_args(**base)


def _inline_fetcher(index_text, metadata=None, html=None):
    urls = {CSV_URL: ac.FetchResult(CSV_URL, 200, index_text)}
    for number, document in (metadata or {}).items():
        url = f"{BASE}/reports/{number}.json"
        urls[url] = ac.FetchResult(url, 200, json.dumps(document))
    for filename, body in (html or {}).items():
        url = f"{BASE}/files/{filename}"
        urls[url] = ac.FetchResult(url, 200, body)
    return ac.FixtureFetcher(urls, rate_limit_seconds=0, respect_robots=False)


def _index(*numbers):
    return "number,url,latestPubDate,title,latestHTML\n" + "".join(
        f"{n},reports/{n}.json,2025-01-01,Current,files/current.html\n"
        for n in numbers
    )


def _version(day="2020-01-01T00:00:00", version_id=1, filename="old.html"):
    return {"id": version_id, "date": day, "title": "Historical synthetic report",
            "formats": [{"format": "HTML", "filename": f"files/{filename}"}]}


def _long_html():
    return ("<html><body><article><div class='summary-box'>Summary retained.</div>"
            "<table><tr><td>Table source note retained.</td></tr></table>"
            + "<p>Substantive synthetic policy analysis and citation.</p>" * 20
            + "<h2>Appendix</h2><p>Appendix retained.</p>"
            + "<h2>Author Information</h2><p>Analyst Example</p>"
            + "</article></body></html>")


def test_historical_resume_counts_missing_target_in_second_batch(tmp_path):
    import hashlib
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA", "RC")
    targets = ["RA", "RB", "RC"]
    fetcher = _inline_fetcher(index, {
        "RA": {"id": "RA", "versions": [_version(filename="a.html")]},
        "RC": {"id": "RC", "versions": [_version(filename="c.html")]},
    }, {"a.html": _long_html(), "c.html": _long_html().replace("citation", "footnote")})
    first = private / "first.json"
    second = private / "second.json"
    third = private / "third.json"
    args1 = _historical_args(private, report_number=targets, out=str(first))
    assert ev.run(args1, fetcher=fetcher) == 0
    r1 = json.loads(first.read_text(encoding="utf-8"))
    assert r1["status_rows"] == [{"id": "RA", "status": "written"}]
    assert (r1["batch_start_ordinal"], r1["remaining_after_batch"], r1["next_cursor"]) == (0, 2, "RA")
    digest = hashlib.sha256(index.encode("utf-8")).hexdigest()
    args2 = _historical_args(private, report_number=targets, out=str(second),
                             after_report_number="RA", expected_index_sha256=digest,
                             resume_receipt=str(first), allow_empty=True)
    assert ev.run(args2, fetcher=fetcher) == 0
    r2 = json.loads(second.read_text(encoding="utf-8"))
    assert r2["status_rows"] == [{"id": "RB", "status": "absent-from-index"}]
    assert (r2["batch_start_ordinal"], r2["remaining_after_batch"], r2["next_cursor"]) == (1, 1, "RB")
    args3 = _historical_args(private, report_number=targets, out=str(third),
                             after_report_number="RB", expected_index_sha256=digest,
                             resume_receipt=str(second))
    assert ev.run(args3, fetcher=fetcher) == 0
    r3 = json.loads(third.read_text(encoding="utf-8"))
    assert r3["status_rows"] == [{"id": "RC", "status": "written"}]
    assert r3["scope_exhausted"] is True
    assert r3["predecessor_receipt_sha256"] == hashlib.sha256(second.read_bytes()).hexdigest()


def test_historical_index_failure_receipts_cannot_resume(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    for name, fetcher in (
        ("fetch", _inline_fetcher("")),
        ("schema", _inline_fetcher("foo,bar\n1,2\n")),
    ):
        out = private / f"{name}.json"
        args = _historical_args(private, out=str(out))
        assert ev.run(args, fetcher=fetcher) == 1
        receipt = json.loads(out.read_text(encoding="utf-8"))
        assert receipt["kind"] == "failure"
        assert receipt["batch_attempted"] == 0
        assert receipt["status_rows"] == []
        assert receipt["total_in_scope"] is None
        assert receipt["summary"]["draft_manifest_path"] is None
        # A failure envelope is never a continuation authority.
        import hashlib
        index = _index("RA")
        resume = _historical_args(
            private, out=str(private / f"{name}-resume.json"),
            after_report_number="RA", expected_index_sha256=hashlib.sha256(index.encode()).hexdigest(),
            resume_receipt=str(out),
        )
        with pytest.raises(SystemExit):
            ev.run(resume, fetcher=_inline_fetcher(index))


def test_historical_same_date_and_pdf_only_are_dispositions(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA", "RB")
    documents = {
        "RA": {"id": "RA", "versions": [_version(version_id=1), _version(version_id=2)]},
        "RB": {"id": "RB", "versions": [
            _version(day="2020-01-01", filename="older.html"),
            {"id": 9, "date": "2021-01-01T00:00:00", "title": "PDF only",
             "formats": [{"format": "PDF", "filename": "files/newer.pdf"}]},
        ]},
    }
    args = _historical_args(private, metadata_limit=2, allow_empty=True)
    assert ev.run(args, fetcher=_inline_fetcher(index, documents)) == 0
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["status_rows"] == [
        {"id": "RA", "status": "ambiguous-same-date-versions"},
        {"id": "RB", "status": "no-html"},
    ]
    assert receipt["files_written"] == 0
    assert not list((private / "candidates").glob("*.txt"))


def test_historical_zero_output_and_dry_run_receipts(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA")
    metadata = {"RA": {"id": "RA", "versions": [_version()]}}
    no_html = _historical_args(private)
    assert ev.run(no_html, fetcher=_inline_fetcher(index, metadata)) == 1
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["batch_complete"] is True
    assert receipt["status_rows"][0]["status"] == "html-fetch-failed"
    dry = _historical_args(private, dry_run=True, out=str(private / "dry.json"))
    assert ev.run(dry, fetcher=_inline_fetcher(index, metadata, {"old.html": _long_html()})) == 0
    dry_receipt = json.loads((private / "dry.json").read_text(encoding="utf-8"))
    assert dry_receipt["status_rows"][0]["status"] == "would_write"
    assert dry_receipt["files_written"] == 0
    assert not list((private / "candidates").glob("*.txt"))


def test_historical_preflight_refuses_manifest_and_overwrite(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    out = private / "receipt.json"
    out.parent.mkdir(parents=True)
    out.write_text("sentinel", encoding="utf-8")
    for overrides in (
        {"out": str(out)},
        {"out": str(private / "other.json"), "emit_manifest": str(private / "draft.jsonl")},
        {"out": str(private / "other.json"), "max_items": 0},
    ):
        with pytest.raises(SystemExit):
            ev.run(_historical_args(private, **overrides),
                   fetcher=_inline_fetcher(_index("RA")))
    assert out.read_text(encoding="utf-8") == "sentinel"
    assert not (private / "other.json").exists()


def test_historical_sidecar_binds_decoded_sources_and_retains_author(tmp_path):
    import hashlib
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA")
    metadata = {"id": "RA", "versions": [_version(version_id=23)]}
    html = _long_html()
    assert ev.run(_historical_args(private), fetcher=_inline_fetcher(
        index, {"RA": metadata}, {"old.html": html},
    )) == 0
    sidecars = list((private / "candidates").glob("*.meta.json"))
    assert len(sidecars) == 1
    meta = json.loads(sidecars[0].read_text(encoding="utf-8"))
    assert meta["provider_version_id"] == 23
    assert meta["provider_version_id_type"] == "int"
    assert meta["provider_version_date"] == "2020-01-01T00:00:00"
    assert meta["source_url"] == f"{BASE}/files/old.html"
    assert meta["byline_status"] == "source_block_unreviewed"
    assert type(meta["author_block_body_char_offset"]) is int
    assert len(meta["author_block_visible_text_sha256"]) == 64
    assert meta["rights_review_status"] == "pending_document_level_third_party_review"
    assert meta["source_snapshots_retained"] is False
    assert meta["html_decoded_text_sha256"] == hashlib.sha256(html.encode()).hexdigest()
    assert meta["metadata_decoded_text_sha256"] == hashlib.sha256(json.dumps(metadata).encode()).hexdigest()
    body = next((private / "candidates").glob("*.txt")).read_text(encoding="utf-8")
    assert "Summary retained." in body
    assert "Table source note retained." in body
    assert "Appendix retained." in body
    assert "Analyst Example" in body
    assert not list(private.rglob("draft_manifest.jsonl"))


@pytest.mark.parametrize("versions,expected", [
    ([_version(day="2020-13-01")], "ambiguous-version-date"),
    ([_version(day="2020-01-01T00:00:00Z")], "ambiguous-version-date"),
    ([_version(day="2020-01-01", version_id=True)], "invalid-selected-version-id"),
    ([{"id": 1, "date": "2020-01-01", "title": "PDF only",
       "formats": [{"format": "PDF", "filename": "files/a.pdf"}]}], "no-html"),
    ([_version(filename="../escape.html")], "invalid-html-locator"),
    ([_version(), {"id": 2, "date": "2025-01-01", "title": "Future", "formats": {"bad": True}}], "html-fetch-failed"),
])
def test_historical_malformed_and_selected_format_rules(tmp_path, versions, expected):
    private = tmp_path / "ai-prose-baselines-private"
    fetcher = _inline_fetcher(_index("RA"), {"RA": {"id": "RA", "versions": versions}})
    assert ev.run(_historical_args(private, allow_empty=True), fetcher=fetcher) == 0
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["status_rows"] == [{"id": "RA", "status": expected}]


def test_historical_resume_refuses_forged_prior_without_metadata_fetch(tmp_path):
    import hashlib
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA", "RB")
    first = private / "first.json"
    args1 = _historical_args(private, out=str(first), allow_empty=True)
    assert ev.run(args1, fetcher=_inline_fetcher(index)) == 0
    forged = json.loads(first.read_text(encoding="utf-8"))
    forged["batch_attempted"] = 2
    first.write_text(json.dumps(forged), encoding="utf-8")
    second = private / "second.json"
    fetcher = _inline_fetcher(index)
    args2 = _historical_args(
        private, out=str(second), after_report_number="RA",
        expected_index_sha256=hashlib.sha256(index.encode()).hexdigest(),
        resume_receipt=str(first), allow_empty=True,
    )
    assert ev.run(args2, fetcher=fetcher) == 1
    assert fetcher.fetched_urls == [CSV_URL]
    failure = json.loads(second.read_text(encoding="utf-8"))
    assert failure["kind"] == "failure"
    assert failure["batch_attempted"] == 0
    assert failure["total_in_scope"] is None
    assert first.read_text(encoding="utf-8") == json.dumps(forged)


def test_historical_changed_index_refuses_resume(tmp_path):
    import hashlib
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA", "RB")
    first = private / "first.json"
    assert ev.run(_historical_args(private, out=str(first), allow_empty=True),
                  fetcher=_inline_fetcher(index)) == 0
    modified = _index("RA", "RB", "RC")
    fetcher = _inline_fetcher(modified)
    second = private / "second.json"
    args = _historical_args(
        private, out=str(second), after_report_number="RA",
        expected_index_sha256=hashlib.sha256(index.encode()).hexdigest(),
        resume_receipt=str(first), allow_empty=True,
    )
    assert ev.run(args, fetcher=fetcher) == 1
    assert fetcher.fetched_urls == [CSV_URL]
    assert json.loads(second.read_text(encoding="utf-8"))["kind"] == "failure"


@pytest.mark.parametrize("number", ["00-000", "00-000X"])
def test_historical_legacy_digit_leading_id_index_and_metadata(tmp_path, number):
    """Synthetic legacy ID forms must survive both index and metadata lookup."""
    private = tmp_path / "ai-prose-baselines-private"
    index = _index(number)
    fetcher = _inline_fetcher(
        index,
        {number: {"id": number, "versions": [_version()]}},
        {"old.html": _long_html()},
    )
    assert ev.run(_historical_args(private), fetcher=fetcher) == 0
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["status_rows"] == [{"id": number, "status": "written"}]
    assert f"{BASE}/reports/{number}.json" in fetcher.fetched_urls


def test_historical_refuses_redirected_index_source(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    redirected = ac.FetchResult(
        CSV_URL, 200, _index("RA"), final_url="https://other.example/reports.csv",
    )
    fetcher = ac.FixtureFetcher(
        {CSV_URL: redirected}, rate_limit_seconds=0, respect_robots=False,
    )
    assert ev.run(_historical_args(private), fetcher=fetcher) == 1
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["kind"] == "failure"
    assert receipt["failure_reason"] == "index-redirected"
    assert receipt["total_in_scope"] is None
    assert fetcher.fetched_urls == [CSV_URL]


def test_review_regression_historical_preserves_sibling_report_sections(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    html = ("<html><body><article>" + "<p>Substantive synthetic analysis.</p>" * 20
            + "</article><section class='footnotes'>Footnote citation retained.</section>"
            + "<section class='appendix'>Appendix data retained.</section></body></html>")
    assert ev.run(_historical_args(private), fetcher=_inline_fetcher(
        _index("RA"), {"RA": {"id": "RA", "versions": [_version()]}},
        {"old.html": html},
    )) == 0
    text = next((private / "candidates").glob("*.txt")).read_text(encoding="utf-8")
    assert "Footnote citation retained." in text
    assert "Appendix data retained." in text


def test_review_regression_historical_refuses_content_selector_before_fetch(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    fetcher = _inline_fetcher(_index("RA"))
    with pytest.raises(SystemExit):
        ev.run(_historical_args(private, content_selector="article"), fetcher=fetcher)
    assert fetcher.fetched_urls == []


@pytest.mark.parametrize("tamper", ["status", "files", "acquired"])
def test_review_regression_resume_rejects_impossible_receipt(tmp_path, tamper):
    import hashlib
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA", "RB")
    first = private / "first.json"
    assert ev.run(_historical_args(private, out=str(first), allow_empty=True),
                  fetcher=_inline_fetcher(index)) == 0
    receipt = json.loads(first.read_text(encoding="utf-8"))
    if tamper == "status":
        receipt["status_rows"][0]["status"] = "made-up-terminal"
    elif tamper == "files":
        receipt["files_written"] = 999
    else:
        receipt["summary"]["acquired"] = 999
    first.write_text(json.dumps(receipt), encoding="utf-8")
    fetcher = _inline_fetcher(index)
    second = private / "second.json"
    args = _historical_args(
        private, out=str(second), after_report_number="RA",
        expected_index_sha256=hashlib.sha256(index.encode()).hexdigest(),
        resume_receipt=str(first), allow_empty=True,
    )
    assert ev.run(args, fetcher=fetcher) == 1
    assert fetcher.fetched_urls == [CSV_URL]
    assert json.loads(second.read_text(encoding="utf-8"))["kind"] == "failure"


def test_review_regression_resume_requires_noninitial_predecessor_hash(tmp_path):
    import hashlib
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA", "RB", "RC")
    first = private / "first.json"
    second = private / "second.json"
    assert ev.run(_historical_args(private, out=str(first), allow_empty=True),
                  fetcher=_inline_fetcher(index)) == 0
    digest = hashlib.sha256(index.encode()).hexdigest()
    assert ev.run(_historical_args(private, out=str(second), allow_empty=True,
                  after_report_number="RA", expected_index_sha256=digest,
                  resume_receipt=str(first)), fetcher=_inline_fetcher(index)) == 0
    forged = json.loads(second.read_text(encoding="utf-8"))
    forged["predecessor_receipt_sha256"] = None
    second.write_text(json.dumps(forged), encoding="utf-8")
    third = private / "third.json"
    fetcher = _inline_fetcher(index)
    args = _historical_args(private, out=str(third), allow_empty=True,
                            after_report_number="RB", expected_index_sha256=digest,
                            resume_receipt=str(second))
    assert ev.run(args, fetcher=fetcher) == 1
    assert fetcher.fetched_urls == [CSV_URL]
    assert json.loads(third.read_text(encoding="utf-8"))["kind"] == "failure"


def test_review_regression_malformed_csv_writes_failure_receipt(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    malformed = "number,url\nRA," + "x" * 132000 + "\n"
    fetcher = _inline_fetcher(malformed)
    assert ev.run(_historical_args(private), fetcher=fetcher) == 1
    assert fetcher.fetched_urls == [CSV_URL]
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["kind"] == "failure"
    assert receipt["batch_attempted"] == 0


def test_review_regression_exhausted_resume_refuses_new_batch(tmp_path):
    import hashlib
    private = tmp_path / "ai-prose-baselines-private"
    index = _index("RA")
    first = private / "first.json"
    assert ev.run(_historical_args(private, out=str(first), allow_empty=True),
                  fetcher=_inline_fetcher(index)) == 0
    second = private / "second.json"
    args = _historical_args(
        private, out=str(second), allow_empty=True,
        after_report_number="RA",
        expected_index_sha256=hashlib.sha256(index.encode()).hexdigest(),
        resume_receipt=str(first),
    )
    assert ev.run(args, fetcher=_inline_fetcher(index)) == 1
    assert json.loads(second.read_text(encoding="utf-8"))["kind"] == "failure"


def test_review_regression_malformed_authority_gets_locator_status(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    malformed = ("number,url,latestPubDate,title,latestHTML\n"
                 "RA,https://[bad/reports/RA.json,2025-01-01,Current,files/x.html\n")
    assert ev.run(_historical_args(private, allow_empty=True),
                  fetcher=_inline_fetcher(malformed)) == 0
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["status_rows"] == [{"id": "RA", "status": "invalid-metadata-locator"}]


def test_review_regression_one_status_one_summary_skip(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    assert ev.run(_historical_args(private, allow_empty=True),
                  fetcher=_inline_fetcher(
                      _index("RA"), {"RA": {"id": "RA", "versions": [_version()]}},
                  )) == 0
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["status_rows"] == [{"id": "RA", "status": "html-fetch-failed"}]
    summary = receipt["summary"]
    assert summary["skipped_network_error"] == 1
    assert summary["skipped_filtered"] == 0
    assert len(summary["skip_log"]) == 1


def test_review_regression_empty_index_frame_has_no_invalid_batch(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    index = "number,url,latestPubDate,title,latestHTML\n"
    fetcher = _inline_fetcher(index)
    assert ev.run(_historical_args(private, allow_empty=True), fetcher=fetcher) == 1
    receipt = json.loads((private / "receipt.json").read_text(encoding="utf-8"))
    assert receipt["kind"] == "failure"
    assert receipt["batch_attempted"] == 0
    assert receipt["failure_reason"] == "empty-report-frame"
    assert fetcher.fetched_urls == [CSV_URL]

@pytest.mark.parametrize(
    "status",
    ["unknown", "native", "non_native_advanced",
     "non_native_intermediate", "learner"],
)
def test_language_status_manifest_and_text_conservation(tmp_path, status):
    def acquire(name, requested):
        output_dir = tmp_path / "ai-prose-baselines-private" / name
        args = make_args(
            output_dir=str(output_dir),
            emit_manifest=str(output_dir / "draft.jsonl"),
            **({"language_status": requested} if requested is not None else {}),
        )
        assert ev.run(args, fetcher=make_fetcher()) == 0
        entries = sorted(read_manifest(output_dir / "draft.jsonl"), key=lambda e: e["id"])
        texts = {p.name: p.read_bytes() for p in output_dir.glob("*.txt")}
        return entries, texts

    baseline_entries, baseline_texts = acquire("baseline", None)
    selected_entries, selected_texts = acquire("selected", status)
    assert len(baseline_entries) == len(selected_entries) == 2
    assert baseline_texts == selected_texts
    assert all(e["language_status"] == "unknown" for e in baseline_entries)
    assert all(e["language_status"] == status for e in selected_entries)
    for baseline, selected in zip(baseline_entries, selected_entries):
        assert {k: v for k, v in baseline.items() if k != "language_status"} == {
            k: v for k, v in selected.items() if k != "language_status"
        }


def test_language_status_omitted_namespace_and_options_default():
    parsed = ev.parse_options(make_args())
    assert parsed.language_status == "unknown"
    assert ev.ProcessOptions(**{
        key: value for key, value in vars(parsed).items()
        if key != "language_status"
    }).language_status == "unknown"
    assert ev.parse_options(make_args(language_status="learner")).language_status == "learner"
    assert ev.build_arg_parser().parse_args([
        "--impostor-for", "x", "--register", "policy_brief",
        "--consent-status", "public_record",
    ]).language_status == "unknown"


def test_invalid_language_status_cli_rejects_before_run(tmp_path, monkeypatch):
    output_dir = tmp_path / "ai-prose-baselines-private" / "invalid"
    def unexpected_run(*_args, **_kwargs):
        pytest.fail("invalid CLI value must be rejected before acquisition")
    monkeypatch.setattr(ev, "run", unexpected_run)
    with pytest.raises(SystemExit) as exc:
        ev.main([
            "--impostor-for", "x", "--register", "policy_brief",
            "--consent-status", "public_record", "--output-dir", str(output_dir),
            "--language-status", "unsupported",
        ])
    assert exc.value.code == 2
    assert not output_dir.exists()


# ------------------- VP-ARC2 smoke-test regressions ----------------


def _legacy_fetcher(rows, pages):
    """reports.csv rows (number, date, title) + {number: html} pages."""
    csv_text = "number,url,latestPubDate,title,latestHTML\n" + "".join(
        f"{n},reports/{n}.json,{d},{t},{n}.html\n" for n, d, t in rows
    )
    urls = {CSV_URL: ac.FetchResult(CSV_URL, 200, csv_text, final_url=CSV_URL)}
    for number, html in pages.items():
        url = f"{BASE}/{number}.html"
        urls[url] = ac.FetchResult(url, 200, html, final_url=url)
    return ac.FixtureFetcher(urls, rate_limit_seconds=0, respect_robots=False)


def _report_html(body: str) -> str:
    return f"<html><body><div id='report'>{body}</div></body></html>"


def _prose(tag: str, sentences: int) -> str:
    return " ".join(
        f"The {tag} analysis weighs option {i} against the statutory baseline."
        for i in range(sentences)
    )


def _summary(tmp_path, name, fetcher, **overrides):
    output_dir = tmp_path / "ai-prose-baselines-private" / name
    out = tmp_path / f"{name}_summary.json"
    args = make_args(
        output_dir=str(output_dir), emit_manifest=str(output_dir / "d.jsonl"),
        out=str(out), **overrides,
    )
    rc = ev.run(args, fetcher=fetcher)
    return rc, json.loads(out.read_text(encoding="utf-8")), output_dir


@pytest.mark.parametrize("number,kind", [
    ("IF11998", "in_focus"), ("IN11234", "insight"),
    ("LSB10123", "legal_sidebar"), ("R45678", "report"),
    ("RL33456", "report"), ("RS21000", "report"), ("98-123", "report"),
])
def test_report_type_from_number(number, kind):
    assert ev.report_type(number) == kind


def test_short_form_types_excluded_before_fetch_unless_included(tmp_path):
    """Smoke: an In Focus two-pager passed the floor on table text. Short
    forms are now skipped by type without fetching their HTML."""
    fetcher = make_fetcher()
    rc, summary, _out_dir = _summary(tmp_path, "types", fetcher)
    assert rc == 0
    assert f"{BASE}/IF1.html" not in fetcher.fetched_urls
    skips = [s for s in summary["skip_log"] if s["reason"] == "report-type-excluded"]
    assert [(s["url"], s["detail"]) for s in skips] == [
        (f"{BASE}/IF1.html", "in_focus"),
    ]
    fetcher = make_fetcher()
    _rc, summary, _ = _summary(
        tmp_path, "types3", fetcher, include_report_type=["in_focus"],
    )
    assert f"{BASE}/IF1.html" in fetcher.fetched_urls
    assert not any(s["reason"] == "report-type-excluded" for s in summary["skip_log"])


def test_missing_number_column_warns_that_type_filtering_is_off(capsys):
    """Third review, finding 4: with no number column every row read as a
    full report, so short forms were admitted without a word."""
    csv_text = "title,latestPubDate,latestHTML\nWidgets in Focus,2020-01-15,IF1.html\n"
    fetcher = ac.FixtureFetcher(
        {CSV_URL: ac.FetchResult(CSV_URL, 200, csv_text, final_url=CSV_URL)},
        rate_limit_seconds=0, respect_robots=False,
    )
    items = list(ev.discover_items(CSV_URL, ev.parse_options(make_args()), fetcher))
    assert [it.number for it in items] == [""]
    assert "report-type filtering is off" in capsys.readouterr().err


def test_table_words_do_not_carry_report_over_floor(tmp_path):
    """Smoke: an In Focus two-pager passed the floor on table text. Data
    tables are not prose, so they are dropped from the text as well."""
    cells = "".join(f"<tr><td>Tariff line {i}</td><td>2.5 percent ad valorem</td></tr>"
                    for i in range(80))
    short = _report_html(f"<p>{_prose('tabled', 12)}</p><table>{cells}</table>")
    long = _report_html(f"<p>{_prose('plain', 40)}</p><table>{cells}</table>")
    fetcher = _legacy_fetcher(
        [("R10", "2020-02-01", "Tabled"), ("R11", "2020-03-01", "Plain")],
        {"R10": short, "R11": long},
    )
    rc, summary, out_dir = _summary(tmp_path, "tables", fetcher, min_words=300)
    assert rc == 0
    [txt] = out_dir.glob("*.txt")
    assert "plain" in txt.name
    text = txt.read_text(encoding="utf-8")
    assert "plain analysis" in text and "Tariff line" not in text
    [skip] = [s for s in summary["skip_log"] if s["reason"] == "below-min-words"]
    assert skip["url"] == f"{BASE}/R10.html"


def test_reflow_joins_pdf_wraps_and_drops_page_furniture():
    """Smoke: PDF-derived HTML had hard wraps, blank lines mid-sentence,
    'link to page N' runs and a repeated CRS footer. Paragraph breaks,
    headings and list items survive."""
    html = _report_html(
        "<p>Background</p>"
        "<p>Congress enacted the widget program in 1998, and the</p>"
        "<p>program has since been reauthorized twice. See <a>link to page 4</a>"
        "<a>link to page 7</a> for the funding history.</p>"
        "<p>3</p><p>Congressional Research Service</p>"
        "<p>The Congressional Budget Office estimates that the reauthorization</p>"
        "<p>would cost $3 billion over</p>\n\n<p>ten years.</p>"
        "<p>Congressional Research Service 4</p>"
        "<p>Options for Congress</p>"
        "<p>Congress could take several approaches:</p>"
        "<p>• extend the program as enacted;</p>"
        "<p>• narrow the eligibility rules.</p>"
        "<p>Each option carries tradeoffs that this report reviews in turn.</p>"
    )
    # The fixture really has a blank line mid-sentence (review finding 10).
    raw, _ = ac.html_to_text(html)
    assert "would cost $3 billion over\n\nten years." in raw
    fetcher = _legacy_fetcher([("R12", "2020-01-01", "Widgets")], {"R12": html})
    item = ev.ItemMeta(locator=f"{BASE}/R12.html", title="Widgets", number="R12")
    body, *_ = ev.extract_one(item, ev.parse_options(make_args()), fetcher)
    assert body.split("\n\n") == [
        "Background",
        "Congress enacted the widget program in 1998, and the program has "
        "since been reauthorized twice. See for the funding history.",
        "The Congressional Budget Office estimates that the reauthorization "
        "would cost $3 billion over ten years.",
        "Options for Congress",
        "Congress could take several approaches:",
        "• extend the program as enacted;",
        "• narrow the eligibility rules.",
        "Each option carries tradeoffs that this report reviews in turn.",
    ]


def test_reflow_keeps_sentence_end_breaks_in_hard_wrapped_text():
    """In hard-wrapped text with no blank lines, a full-width line that ends
    a sentence is a wrap; a visibly short one ends the paragraph."""
    text = (
        "The agency proposed the rule in 2019 after a long review period.\n"
        "Commenters raised three objections to the proposed cost estimates\n"
        "and the schedule.\n"
        "A second paragraph begins here and continues past the wrap width\n"
        "to its end.\n"
    )
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        "The agency proposed the rule in 2019 after a long review period. "
        "Commenters raised three objections to the proposed cost estimates "
        "and the schedule.",
        "A second paragraph begins here and continues past the wrap width "
        "to its end.",
    ]


def test_true_html_report_keeps_inline_words_and_footnoted_paragraphs():
    """Review finding 2 (R41153 shape): html_to_text put every inline element
    on its own line, so footnote links split paragraphs and inline numbers,
    subscripts and linked text were dropped as furniture."""
    sentence = "The committee weighed the statutory baseline against the options. "
    paragraphs = [
        "Section 202 regulates CO<sub>2</sub> from new vehicles, and cloture "
        "needs <b>60</b> votes." + '<a href="#_ftn1" name="_ftnref1"><sup>1</sup></a> '
        + sentence * 3,
        'The <a href="https://crsreports.congress.gov">Congressional Research '
        'Service</a> prepared this analysis.<sup><a href="#fn2">2</a></sup> '
        + sentence * 3,
        "See <i>Chevron U.S.A. v. NRDC</i>, which the memorandum concedes."
        "<sup>3</sup> " + sentence * 3,
    ]
    html = _report_html("".join(f"<p>{p}</p>" for p in paragraphs))
    fetcher = _legacy_fetcher([("R41153", "2020-01-01", "Inline")], {"R41153": html})
    item = ev.ItemMeta(locator=f"{BASE}/R41153.html", title="Inline", number="R41153")
    body, *_ = ev.extract_one(item, ev.parse_options(make_args()), fetcher)
    got = body.split("\n\n")
    assert len(got) == 3
    assert got[0].startswith(
        "Section 202 regulates CO2 from new vehicles, and cloture needs 60 votes. The"
    )
    assert got[1].startswith(
        "The Congressional Research Service prepared this analysis. The committee"
    )
    assert got[2].startswith(
        "See Chevron U.S.A. v. NRDC, which the memorandum concedes. The committee"
    )


def _sup(n: int) -> str:
    """What the HTML pass leaves in the text for a superscript reference
    (``_REF_MARK``), the furniture pass's only evidence for a footnote."""
    return f"{n}"


_PDF_PAGES = (
    "Introduction\n"
    "Artificial intelligence is a rapidly growing field of technology with potentially\n"
    "significant implications for national security. As such, the Department of Defense is\n"
    f"developing AI applications for a range of military functions.{_sup(12)} Congress has\n"
    "responded with hearings and a series of statutory reporting requirements, and the\n"
    "12 See, for example, Department of Defense, Summary of the 2018 Department of\n"
    "Defense Artificial Intelligence Strategy, February 2019.\n"
    "13 Ibid., p. 4.\n"
    "Congressional Research Service\n"
    "\n"
    "7\n"
    "\n"
    "link to page 2 Artificial Intelligence and National Security\n"
    "\n"
    "annual defense authorization acts now direct the Department to report on its AI\n"
    f"programs.{_sup(13)} Some analysts argue that the pace of adoption is too slow for\n"
    "competitive purposes, given the investment that other nations have made.\n"
    "Congressional Research Service\n"
    "\n"
    "8\n"
    "\n"
    "Artificial Intelligence and National Security\n"
    "\n"
    "Military AI Applications\n"
    "The Department is integrating AI into intelligence, surveillance, and\n"
    "reconnaissance operations across the services and the combatant commands.\n"
)


def test_pdf_page_breaks_drop_footnotes_and_running_header():
    """Review finding 3 (R45178 shape): the running header and the page's
    footnote block were joined into body paragraphs."""
    body, *_ = ev._clean_report_text(_PDF_PAGES, "Artificial Intelligence and National Security")
    assert body.split("\n\n") == [
        "Introduction",
        "Artificial intelligence is a rapidly growing field of technology with "
        "potentially significant implications for national security. As such, the "
        "Department of Defense is developing AI applications for a range of military "
        "functions. Congress has responded with hearings and a series of statutory "
        "reporting requirements, and the annual defense authorization acts now direct "
        "the Department to report on its AI programs. Some analysts argue that the "
        "pace of adoption is too slow for competitive purposes, given the investment "
        "that other nations have made.",
        "Military AI Applications",
        "The Department is integrating AI into intelligence, surveillance, and "
        "reconnaissance operations across the services and the combatant commands.",
    ]
    qc = ac.paragraph_qc(body)
    assert (qc["headings"], qc["without_terminal_punctuation"]) == (2, 0)


def test_numbered_body_line_above_a_footer_is_kept_without_a_marker():
    """A page-final body line that opens with a number is not a footnote
    unless the body cites it with a superscript reference."""
    text = (
        "The program covers several groups of agencies and has grown each year.\n"
        "50 States participate in the program as of the most recent report.\n"
        "Congressional Research Service\n7\n"
        "the program continues.\n"
    )
    assert "50 States participate" in ev._clean_report_text(text, "")[0]


def test_a_footnote_cited_on_an_earlier_page_does_not_take_a_body_line():
    """Third review, finding 2: page 7 cites and prints footnote 12. Page 8
    has no footnotes, but one of its body lines wraps before "12 States".
    The marker search reached back to page 7, so the end of page 8 was cut
    as a footnote block."""
    text = (
        f"The statute was adopted after a long debate over the model law.{_sup(12)} Congress\n"
        "then turned to the question of implementation by the several States.\n"
        "12 See the uniform act, section 4.\n"
        "Congressional Research Service\n7\n"
        "Most of the remaining provisions were adopted unchanged, and by 2019 a total of\n"
        "12 States had adopted it in full while others adopted parts of it.\n"
        "The next section turns to the enforcement record.\n"
        "Congressional Research Service\n8\n"
        "Enforcement varied considerably across the States.\n"
    )
    body, dropped, _removed = ev._clean_report_text(text, "")
    assert "a total of 12 States had adopted it in full" in body
    assert "The next section turns to the enforcement record." in body
    assert "See the uniform act" not in body
    assert dropped == 1


def test_a_numbered_body_line_above_a_cited_footnote_is_kept():
    """#902 review, P1: the countdown took the wrapped body line "12 States"
    for footnote 12 above footnote 13, and the marker for 13 then validated
    the whole block, so both body lines below it were cut. The earliest cut
    needs a marker for its own number."""
    text = (
        f"The statute was adopted after a long debate over the model law.{_sup(13)} "
        "By 2019 a total of\n"
        "12 States had adopted it in full while others adopted parts of it.\n"
        "The next section turns to the enforcement record.\n"
        "13 See the report.\n"
        "Congressional Research Service\n7\n"
        "Enforcement varied considerably across the States.\n"
    )
    body, dropped, _removed = ev._clean_report_text(text, "")
    assert "a total of 12 States had adopted it in full" in body
    assert "The next section turns to the enforcement record." in body
    assert "See the report" not in body
    assert dropped == 1


def test_a_linked_reference_still_drops_its_footnote_and_cross_links_stay():
    """#902 review, P1: the HTML pass removed a linked superscript reference
    before the same-page marker check, so its footnote stayed in the text;
    and an href merely containing "#" removed a numeric cross-document link."""
    html = _report_html(
        "<p>The committee weighed the statutory baseline, which the memorandum "
        'concedes.<sup><a href="#fn13">13</a></sup> Under section '
        '<a href="law.html#section123">123</a> the agency reports each year.</p>'
        "<p>13 See the report.</p>"
        "<p>Congressional Research Service</p><p>7</p>"
        f"<p>{_prose('enforcement', 6)}</p>"
    )
    fetcher = _legacy_fetcher([("R42", "2020-01-01", "Linked")], {"R42": html})
    item = ev.ItemMeta(locator=f"{BASE}/R42.html", title="Linked", number="R42")
    body, *_ = ev.extract_one(item, ev.parse_options(make_args()), fetcher)
    assert body.split("\n\n")[0] == (
        "The committee weighed the statutory baseline, which the memorandum "
        "concedes. Under section 123 the agency reports each year."
    )
    assert "See the report" not in body
    assert item.footnote_lines_dropped == 1


def test_a_same_page_section_link_is_not_footnote_evidence(tmp_path):
    """Confirmation review, P1: every numeric same-page link counted as a
    footnote reference, so "section <a href='#section12'>12</a>" lost its
    number and validated "12 States ..." below it as footnote 12. Both body
    lines above the footer were deleted, though the page has no footnote."""
    html = _report_html(
        f"<p>{_prose('section', 6)}</p>"
        '<p>Under section <a href="#section12">12</a> the program expanded to</p>'
        "<p>12 States in the first year.</p>"
        "<p>Congress also increased funding.</p>"
        "<p>Congressional Research Service</p><p>7</p>"
        f"<p>{_prose('enforcement', 6)}</p>"
    )
    fetcher = _legacy_fetcher([("R43", "2020-01-01", "Sections")], {"R43": html})
    rc, summary, out_dir = _summary(tmp_path, "section-link", fetcher, min_words=50)
    assert rc == 0, summary["skip_log"]
    text = next(out_dir.glob("*.txt")).read_text(encoding="utf-8")
    assert "Under section 12 the program expanded to 12 States in the first year." in text
    assert "Congress also increased funding." in text
    meta = json.loads(next(out_dir.glob("*.meta.json")).read_text(encoding="utf-8"))
    assert meta["footnote_lines_dropped"] == 0


@pytest.mark.parametrize("evidence", [
    "The audit results are in table II.12 and reflect current data.",
    "The audit applied 29 C.F.R. 1910.12 to each of the records.",
    'The audit applied the Act,<a href="#act12">12</a> as the agency reads it.',
    "The memorandum weighs the options before Congress and concedes.12",
], ids=["hierarchical", "regulation", "unwrapped-anchor", "glued"])
def test_a_number_in_plain_text_is_not_footnote_evidence(tmp_path, evidence):
    """Confirmation review, P1: an unwrapped section link put "12 States" at
    the start of a line, "table II.12" passed as its footnote reference, and
    both sentences below it were cut as footnote 12 with exit 0. A number in
    plain text, glued or not, and an unwrapped link are no evidence now:
    only a superscript reference is."""
    html = _report_html(
        f"<p>{_prose('audit', 90)}</p>"
        f"<p>{evidence}</p>"
        "<p>Of the jurisdictions submitting records,</p>"
        '<p><a href="#states">12</a> States reported material discrepancies.</p>'
        "<p>We found that the agency did not investigate these reports.</p>"
        "<p>Congressional Research Service</p><p>7</p>"
        f"<p>{_prose('enforcement', 90)}</p>"
    )
    fetcher = _legacy_fetcher([("R44", "2020-01-01", "Audit")], {"R44": html})
    rc, summary, out_dir = _summary(tmp_path, "plain-evidence", fetcher, min_words=500)
    assert rc == 0, summary["skip_log"]
    text = next(out_dir.glob("*.txt")).read_text(encoding="utf-8")
    assert "12 States reported material discrepancies." in text
    assert "We found that the agency did not investigate these reports." in text
    meta = json.loads(next(out_dir.glob("*.meta.json")).read_text(encoding="utf-8"))
    assert meta["footnote_lines_dropped"] == 0


@pytest.mark.parametrize("inline", [
    '<a href="#section12">12</a>', "<b>12</b>", '<a href="#section12">\n12\n</a>',
], ids=["link", "bold", "newlines-inside"])
def test_a_number_in_inline_html_stays_on_its_line_across_source_newlines(inline):
    """Confirmation review: a section link set between source newlines came
    out of the HTML alone on its line, and the reflow dropped it as a page
    number ("section of the act")."""
    html = _report_html(
        f"<p>{_prose('section', 6)}</p>"
        f"<p>The requirement appears in section\n{inline}\nof the act and "
        "applies to every agency.</p>"
    )
    fetcher = _legacy_fetcher([("R45", "2020-01-01", "Inline")], {"R45": html})
    item = ev.ItemMeta(locator=f"{BASE}/R45.html", title="Inline", number="R45")
    body, *_ = ev.extract_one(item, ev.parse_options(make_args()), fetcher)
    assert "The requirement appears in section 12 of the act and applies to every agency." in body


_FOOTNOTE_HEAVY_PAGE = (
    "The memorandum weighs the statutory baseline against the options before\n"
    "Congress and concedes.<sup>1</sup> The agency has since reviewed the program twice\n"
    "and reported on the results to the committees of jurisdiction each year,\n"
    "as the statute requires, and it found no reason to change course.<sup>2</sup>\n"
) + "".join(
    f"{n} See Department of Defense, Annual Report on the Program, volume {n}, which\n"
    "reviews the statutory baseline, the options before Congress and the\n"
    "agency's reporting record across the full period under review.\n"
    for n in (1, 2, 3)
) + "Congressional Research Service\n7\n"


@pytest.mark.parametrize("page,detail", [
    (_FOOTNOTE_HEAVY_PAGE, "cleaning removed"),
    ("Congressional Research Service 7\n" * 10, "cleaning left no text"),
], ids=["most-words-removed", "nothing-left"])
def test_an_over_cleaned_report_is_refused_and_the_run_exits_1(tmp_path, page, detail):
    """Over-cleaning guard: cleaning that removes more than 40% of a report's
    extracted words, or leaves none, is more likely to have cut prose than to
    have found that much furniture. The report is skipped as over-cleaned,
    the others are still written, and the run exits 1."""
    pages = {
        "R50": _report_html("<p>" + page.replace("\n", "<br>") + "</p>"),
        "R51": _report_html(f"<p>{_prose('kept', 20)}</p>"),
    }
    fetcher = _legacy_fetcher(
        [("R50", "2020-02-01", "Overcleaned"), ("R51", "2020-03-01", "Kept")], pages,
    )
    rc, summary, out_dir = _summary(tmp_path, "guard", fetcher, min_words=30)
    assert rc == 1
    [skip] = [s for s in summary["skip_log"] if s["url"] == f"{BASE}/R50.html"]
    assert skip["reason"] == "over-cleaned"
    assert skip["detail"].startswith(detail)
    assert [p.name for p in out_dir.glob("*.txt")] == ["2020-03-01_kept.txt"]
    assert len(read_manifest(out_dir / "d.jsonl")) == 1


def test_a_report_that_loses_its_only_body_paragraph_is_refused_under_40_percent(tmp_path):
    """The brief: refuse a report whose main body disappears, alongside the
    40% share. Here the footnote cut takes the page's one substantive
    paragraph, which opens with the number of a cited footnote; 35% of the
    words go and only list items are left."""
    items = "".join(
        f"• Option {i} would extend the program to another group of agencies.\n"
        for i in range(1, 21)
    ).replace("agencies.\n", "agencies.<sup>3</sup>\n", 1)
    paragraph = "3 Congress directed the agency to report on the program each year, and\n" + "".join(
        f"the agency has done so in report {i} with the results the statute requires\n"
        for i in range(8)
    )
    page = items + paragraph + "Congressional Research Service\n7\n"
    fetcher = _legacy_fetcher([("R53", "2020-02-01", "Bodyless")],
                              {"R53": _report_html("<p>" + page.replace("\n", "<br>") + "</p>")})
    rc, summary, out_dir = _summary(tmp_path, "bodyless", fetcher, min_words=100)
    assert rc == 1
    [skip] = summary["skip_log"]
    assert (skip["reason"], skip["detail"]) == ("over-cleaned", (
        "cleaning removed 129 of 369 extracted words (footnotes 125, furniture 4) "
        "and left no substantive paragraph of the report body"
    ))
    assert not list(out_dir.glob("*.txt"))


@pytest.mark.parametrize("above,numbered", [
    # Second review, finding 3: "2.5" read as a glued marker for 5.
    ("The fee rose by 2.5 percent in the second year of the program.",
     "5 U.S.C. §552, which sets a twenty-day deadline, applies to the"),
    ("The program cost $1.50 billion in its first year of operation.",
     "50 States participate in the program as of the most recent report."),
    ("Appropriations for FY10 rose above the prior baseline level.",
     "10 Agencies reported the change in their budget justifications."),
    ("The audit results are in table II.12 and reflect current data.",
     "12 States reported material discrepancies to the agency in that year."),
    ("The rule cross-references 29 C.F.R. 1910.12 for construction work.",
     "12 Employers reported injuries under that standard in the first year."),
])
def test_numbers_in_body_text_are_not_footnote_markers(above, numbered):
    """A decimal, a dollar amount, a number glued to letters or a section
    number is not a footnote-reference marker, so the numbered body line
    below it and the rest of its page stay, and nothing is counted as a
    dropped footnote."""
    text = (
        f"{above}\nRequests are governed by the statute, and\n{numbered}\n"
        "procedures in question.\nCongressional Research Service\n7\n"
        "The agency missed the deadline in most cases.\n"
    )
    body, dropped, _removed = ev._clean_report_text(text, "")
    assert numbered in body
    assert "procedures in question." in body
    assert dropped == 0


def test_sidecar_records_dropped_footnote_lines_and_words_by_category(tmp_path):
    """The footnote cut is the one furniture removal that could take body
    text, so the sidecar records how many lines it removed, and the
    ``cleaning`` record gives the words each cleaner removed (the brief:
    record the words removed by category)."""
    page = (
        "Prepared for Members and Committees of Congress\n"
        "The Department of Defense is developing AI applications for a range "
        "of military functions.<sup>12</sup> Congress has\nresponded with hearings and "
        "a series of statutory reporting requirements, and the\n"
        "12 See, for example, Department of Defense, Summary of the 2018 "
        "Strategy.\n13 Ibid., p. 4.\nCongressional Research Service\n\n7\n\n"
        "annual defense authorization acts now direct the Department to "
        "report on its AI\nprograms.<sup>13</sup> " + _prose("footnoted", 12) + "\n"
        "Author Contact Information\nPat Example, Analyst in Defense Policy\n"
    )
    html = _report_html("<p>" + page.replace("\n", "<br>") + "</p>")
    fetcher = _legacy_fetcher([("R40", "2020-02-01", "Footnotes")], {"R40": html})
    rc, summary, out_dir = _summary(tmp_path, "fn", fetcher, min_words=50)
    assert rc == 0, summary["skip_log"]
    (meta_path,) = out_dir.glob("*.meta.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["footnote_lines_dropped"] == 2
    text = next(out_dir.glob("*.txt")).read_text(encoding="utf-8")
    assert "Ibid." not in text and "AI programs. The footnoted analysis" in text
    removed = {"cover": 7, "footnotes": 16, "contacts": 9, "furniture": 4}
    assert meta["cleaning"] == {
        "policy": ac.CLEANING_POLICY,
        "extracted_words": meta["cleaning"]["cleaned_words"] + sum(removed.values()),
        "cleaned_words": meta["cleaning"]["cleaned_words"],
        "removed_words": removed,
    }


def _prose_words(tag: str, n: int) -> str:
    return " ".join(f"{tag}{i % 40}" for i in range(n)) + "."


@pytest.mark.parametrize("shape", ["integer-table", "trailer-table", "layout-table"])
def test_prose_floor_counts_table_words_once(tmp_path, shape):
    """Review finding 5: table words were counted in the raw HTML and
    subtracted from a count taken after cleaning had already dropped them."""
    prose = "".join(f"<p>{_prose_words('argued', 100)}</p>" for _ in range(6))
    if shape == "integer-table":
        cells = "".join(f"<tr>{'<td>7</td>' * 10}</tr>" for _ in range(40))
        body = prose + f"<table>{cells}</table>"
    elif shape == "trailer-table":
        cells = "".join(f"<tr><td>{i}</td><td>x</td></tr>" for i in range(100))
        body = prose + f"<p>Author Contact Information</p><table>{cells}</table>"
    else:
        body = f"<table><tr><td>{prose}</td></tr></table>"
    fetcher = _legacy_fetcher([("R20", "2020-02-01", "Floor")], {"R20": _report_html(body)})
    rc, summary, out_dir = _summary(tmp_path, shape, fetcher, min_words=500)
    assert rc == 0, summary["skip_log"]
    [txt] = out_dir.glob("*.txt")
    # With the author table under it dropped, the trailer heading is the
    # last line and is still trimmed.
    assert "Author Contact Information" not in txt.read_text(encoding="utf-8")


def test_rerun_after_a_scraper_version_change_skips_the_same_source(tmp_path):
    """Review finding 12: a rerun into a directory holding older-version
    output wrote every report again, because its text hashes differently."""
    fetcher = _legacy_fetcher(
        [("R30", "2020-02-01", "Rerun")],
        {"R30": _report_html(f"<p>{_prose('rerun', 40)}</p>")},
    )
    output_dir = tmp_path / "ai-prose-baselines-private" / "rerun"
    output_dir.mkdir(parents=True)
    older = _prose("older", 12) + "\n"  # an older cleaning, above the floor
    (output_dir / "2020-02-01_rerun.txt").write_bytes(older.encode("utf-8"))
    (output_dir / "2020-02-01_rerun.meta.json").write_text(
        json.dumps({"source_url": f"{BASE}/R30.html", "scraper_version": "1.1",
                    "content_hash": ac.compute_content_hash(older),
                    # Written under the current over-cleaning guard.
                    "cleaning": {"policy": ac.CLEANING_POLICY}}),
        encoding="utf-8",
    )
    rc, summary, out_dir = _summary(tmp_path, "rerun", fetcher, min_words=100)
    assert rc == 0
    assert [s["reason"] for s in summary["skip_log"]
            if s["url"] == f"{BASE}/R30.html"] == ["duplicate-source"]
    assert summary["skipped_duplicate"] == 1
    assert len(list(out_dir.glob("*.txt"))) == 1
    # Third review, cut 6: the skip needs only the URL, so the report is
    # not fetched (a rerun of 400 reports made 400 rate-limited fetches).
    assert f"{BASE}/R30.html" not in fetcher.fetched_urls


@pytest.mark.parametrize("damage", ["manifest-deleted", "manifest-torn", "text-emptied"])
def test_rerun_does_not_skip_a_source_whose_output_is_incomplete(tmp_path, damage):
    """#902 review, P1: a rerun skipped a report as duplicate-source when its
    text file was empty or its manifest entry was gone, and exited 0. An
    emptied text is fetched again; a lost or torn manifest entry is written
    back from the sidecar before the skip."""
    rows = [("R31", "2020-02-01", "Restore")]
    pages = {"R31": _report_html(f"<p>{_prose('restore', 40)}</p>")}
    rc, _first, out_dir = _summary(tmp_path, "restore", _legacy_fetcher(rows, pages),
                                   min_words=100)
    assert rc == 0
    manifest = out_dir / "d.jsonl"
    original = manifest.read_bytes()
    if damage == "manifest-deleted":
        manifest.unlink()
    elif damage == "manifest-torn":
        manifest.write_bytes(original[: len(original) // 2])
    else:
        next(out_dir.glob("*.txt")).write_bytes(b"")
    fetcher = _legacy_fetcher(rows, pages)
    rc, summary, _ = _summary(tmp_path, "restore", fetcher, min_words=100)
    assert rc == 0
    if damage == "text-emptied":
        assert summary["acquired"] == 1
        assert f"{BASE}/R31.html" in fetcher.fetched_urls
    else:
        assert [s["reason"] for s in summary["skip_log"]] == ["duplicate-source"]
        assert f"{BASE}/R31.html" not in fetcher.fetched_urls
        assert manifest.read_bytes() == original
    # Confirmation review, P1: the refetch appended a second row and left the
    # first pointing at the emptied file. Recovery leaves one valid entry.
    [row] = read_manifest(manifest)
    stored = (manifest.parent / row["path"]).read_bytes().decode("utf-8")
    assert ac.compute_content_hash(stored) == row["content_hash"]


def test_a_lost_entry_is_not_restored_below_the_runs_floor(tmp_path):
    """Confirmation review, P1: restoration wrote a stored report's entry
    without the admission checks of fresh acquisition. A rerun with a
    higher --min-words now refuses the entry instead."""
    rows = [("R32", "2020-02-01", "Floor")]
    pages = {"R32": _report_html(f"<p>{_prose('floor', 40)}</p>")}
    rc, _first, out_dir = _summary(tmp_path, "floor", _legacy_fetcher(rows, pages),
                                   min_words=100)
    assert rc == 0
    (out_dir / "d.jsonl").unlink()
    fetcher = _legacy_fetcher(rows, pages)
    rc, summary, _ = _summary(tmp_path, "floor", fetcher, min_words=1000)
    assert rc == 1
    [skip] = summary["skip_log"]
    assert skip["reason"] == "restore-refused"
    assert skip["detail"].endswith(": below-min-words: words=400 < 1000")
    assert not (out_dir / "d.jsonl").exists()
    assert f"{BASE}/R32.html" not in fetcher.fetched_urls


class _Killed(BaseException):
    """A kill between writing a copy and replacing its manifest row."""


def test_an_interrupted_refetch_is_finished_on_the_next_run(tmp_path, monkeypatch):
    """Confirmation review, P1: a refetch of an emptied text was killed after
    the new copy was written and before its manifest row replaced the old
    one. The old row's hash matched the new copy, so the next run took the
    entry as present: exit 0, no fetch, and the only row named the
    zero-byte file. The row must name the verified copy itself."""
    rows = [("R33", "2020-02-01", "Interrupted")]
    pages = {"R33": _report_html(f"<p>{_prose('interrupted', 40)}</p>")}
    rc, _first, out_dir = _summary(tmp_path, "interrupted", _legacy_fetcher(rows, pages),
                                   min_words=100)
    assert rc == 0
    next(out_dir.glob("*.txt")).write_bytes(b"")

    def killed(*_args, **_kwargs):
        raise _Killed

    with monkeypatch.context() as m:
        m.setattr(ev.ac, "replace_manifest_entry", killed)
        with pytest.raises(_Killed):
            _summary(tmp_path, "interrupted", _legacy_fetcher(rows, pages), min_words=100)
    fetcher = _legacy_fetcher(rows, pages)
    rc, summary, _ = _summary(tmp_path, "interrupted", fetcher, min_words=100)
    assert rc == 0
    assert [s["reason"] for s in summary["skip_log"]] == ["duplicate-source"]
    assert f"{BASE}/R33.html" not in fetcher.fetched_urls
    manifest = out_dir / "d.jsonl"
    [row] = read_manifest(manifest)
    stored = (manifest.parent / row["path"]).read_bytes().decode("utf-8")
    assert stored and ac.compute_content_hash(stored) == row["content_hash"]


@pytest.mark.parametrize("titles", [("Shared", "Shared revised"), ("Shared", "Shared")],
                         ids=["distinct-ids", "same-id"])
def test_a_shared_manifest_keeps_each_output_directorys_row(tmp_path, capsys, titles):
    """Confirmation review, P1: writing a report's row removed every row with
    its source, including the valid row another output directory had written
    to the same --emit-manifest. Only a row for this directory is replaced;
    a kept row with the same id is reported as a conflict."""
    private = tmp_path / "ai-prose-baselines-private"
    manifest = private / "shared.jsonl"
    for name, title in zip(("first", "second"), titles):
        fetcher = _legacy_fetcher([("R34", "2020-02-01", title)],
                                  {"R34": _report_html(f"<p>{_prose(name, 40)}</p>")})
        args = make_args(output_dir=str(private / name), emit_manifest=str(manifest),
                         persona=f"crs-{name}", min_words=100)
        assert ev.run(args, fetcher=fetcher) == 0
    rows = read_manifest(manifest)
    assert [r["persona"] for r in rows] == ["crs-first", "crs-second"]
    for row in rows:
        stored = (manifest.parent / row["path"]).read_bytes().decode("utf-8")
        assert ac.compute_content_hash(stored) == row["content_hash"]
    conflict = "manifest conflict: id 2020-02-01_shared is also the row for"
    assert (conflict in capsys.readouterr().err) == (titles[0] == titles[1])


def test_a_refused_report_is_named_with_its_loss_without_a_summary_file(tmp_path, capsys):
    """Confirmation review: without --out the run printed only a count of
    refused reports and pointed to a skip log it had not written. Each
    refused report is now named on stderr with its loss by category."""
    page = _FOOTNOTE_HEAVY_PAGE.replace("\n", "<br>")
    fetcher = _legacy_fetcher([("R50", "2020-02-01", "Overcleaned")],
                              {"R50": _report_html(f"<p>{page}</p>")})
    output_dir = tmp_path / "ai-prose-baselines-private" / "no-out"
    args = make_args(output_dir=str(output_dir), emit_manifest=str(output_dir / "d.jsonl"),
                     min_words=30)
    assert ev.run(args, fetcher=fetcher) == 1
    err = capsys.readouterr().err
    assert (
        "1 report(s) refused as over-cleaned:\n"
        f"  {BASE}/R50.html: cleaning removed 100 of 145 extracted words "
        "(footnotes 96, furniture 4), more than 40%\n"
    ) in err
    assert "skip log" not in err


@pytest.mark.parametrize("case", ["refused", "refused-manifest-deleted", "passes"])
def test_a_copy_acquired_before_the_guard_is_checked_again(tmp_path, monkeypatch, case):
    """Confirmation review: a report acquired before the over-cleaning guard
    was skipped unfetched on rerun with exit 0, and with its manifest
    deleted its entry was restored with exit 0, though fresh acquisition
    refuses it. A sidecar without the guard's record is fetched and checked
    again: refused, it exits 1 and its entry is not restored; passing, its
    row is replaced by the checked copy's."""
    page = (_FOOTNOTE_HEAVY_PAGE.replace("\n", "<br>") if case != "passes"
            else _prose("checked", 40))
    rows = [("R52", "2020-02-01", "Preguard")]
    pages = {"R52": _report_html(f"<p>{page}</p>")}
    with monkeypatch.context() as m:
        m.setattr(ev.ac, "over_cleaning", lambda *_a, **_k: None)  # before the guard
        rc, _first, out_dir = _summary(tmp_path, "preguard", _legacy_fetcher(rows, pages),
                                       min_words=30)
    assert rc == 0
    [meta_path] = out_dir.glob("*.meta.json")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta.pop("cleaning", None)  # a sidecar written before the guard has no record
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    manifest = out_dir / "d.jsonl"
    if case == "refused-manifest-deleted":
        manifest.unlink()
    before = manifest.read_bytes() if manifest.exists() else None
    fetcher = _legacy_fetcher(rows, pages)
    rc, summary, _ = _summary(tmp_path, "preguard", fetcher, min_words=30)
    assert f"{BASE}/R52.html" in fetcher.fetched_urls
    if case != "passes":
        assert rc == 1
        assert [s["reason"] for s in summary["skip_log"]] == ["over-cleaned"]
        assert (manifest.read_bytes() if manifest.exists() else None) == before
        return
    assert rc == 0 and summary["acquired"] == 1
    [row] = read_manifest(manifest)
    checked = json.loads((out_dir / (Path(row["path"]).stem + ".meta.json")).read_text(
        encoding="utf-8"))
    assert checked["cleaning"]["policy"] == ac.CLEANING_POLICY


def test_spread_years_shares_cap_across_years(tmp_path):
    """Smoke: a capped legacy run walked reports.csv newest-first and
    clustered in the final year."""
    rows, pages = [], {}
    for year in (2021, 2020, 2019):  # reports.csv order: newest first
        for k in range(3):
            number = f"R{year}{k}"
            rows.append((number, f"{year}-0{k + 4}-01", f"Report {number}"))
            pages[number] = _report_html(f"<p>{_prose(number, 6)}</p>")

    def years(name, **overrides):
        _rc, _summary_doc, out_dir = _summary(
            tmp_path, name, _legacy_fetcher(rows, pages),
            min_words=20, max_items=3, **overrides,
        )
        return sorted(p.name[:4] for p in out_dir.glob("*.txt"))

    assert years("newest") == ["2021", "2021", "2021"]
    assert years("spread", spread_years=True) == ["2019", "2020", "2021"]


def test_historical_mode_rejects_legacy_only_selection_options(tmp_path):
    private = tmp_path / "ai-prose-baselines-private"
    for extra in ({"spread_years": True}, {"include_report_type": ["insight"]}):
        with pytest.raises(SystemExit) as exc:
            ev.run(_historical_args(private, **extra), fetcher=make_fetcher({}))
        assert exc.value.code == 2


if __name__ == "__main__":
    if pytest is None:
        sys.stderr.write("pytest not installed; cannot run tests.\n")
        sys.exit(2)
    sys.exit(pytest.main([__file__, "-v"]))
