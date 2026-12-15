#!/usr/bin/env python3
"""Regression tests for acquire_govinfo_gaoreports.py (fixtures only, no network).

The GovInfo API is mocked with ``acquisition_core.FixtureFetcher``; every
fixture is synthetic prose built in this file, keyed by URLs produced by the
module's own URL helpers so the map cannot drift from what discovery requests.

Fixture archive (window 2003-01-01..2004-12-31, two year windows):

  2003 page 1  GAO-03-101 report (pre-wrapped HTM with page furniture)
               GAO-03-102T testimony (number) / GAO-03-103R correspondence
               B-290001 legal decision            -> excluded, never fetched
  2003 page 2  GAO-03-104 short report            -> below the word floor
  (nextPage)   GAO-03-105 summary title is a statement for the record
               GAO-03-106 second full report
  2004         GAO-04-201 text rendition missing  -> PDF fallback
               GAO-04-202 summary missing         -> granule HTM route
               T-GGD-04-9 old-style testimony     -> excluded
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path

from conftest import make_fixture_fetcher, read_manifest  # noqa: E402

import pytest  # type: ignore

bs4 = pytest.importorskip("bs4")
pytest.importorskip("lxml")
pytest.importorskip("pypdf")

import acquisition_core as ac  # type: ignore  # noqa: E402
import acquire_govinfo_gaoreports as gao  # type: ignore  # noqa: E402
import manifest_validator as mv  # type: ignore  # noqa: E402

KEY = "TESTKEY-0123456789"
API = gao.GOVINFO_API_BASE


@pytest.fixture(autouse=True)
def _api_key(monkeypatch):
    monkeypatch.setenv(gao.API_KEY_ENV, KEY)


# ------------------- Synthetic fixture builders -------------------


def _paragraphs(topic: str, n: int) -> list[str]:
    paras = []
    for k in range(n):
        paras.append(
            f"The {topic} program has expanded in each of the last {k + 3} fiscal "
            f"years, and the agency has not measured whether its {topic} grants "
            f"reach the intended recipients in section {k}. Officials told us that "
            f"regional offices review each {topic} application against criteria "
            f"that differ by region, which makes outcomes difficult to compare "
            f"across offices and years. We recommend that the agency adopt a "
            f"common measure for {topic} outcomes and report it to the Congress."
        )
    return paras


def _wrapped_report(number: str, title: str, topic: str, n: int) -> str:
    """Hard-wrapped GAO-style text with letterhead, folios and running heads."""
    lines = [
        "United States Government Accountability Office", "GAO", "",
        "Report to Congressional Requesters", "", number, "",
    ]
    for i, para in enumerate(_paragraphs(topic, n), start=1):
        lines.extend(textwrap.wrap(para, 68))
        lines.append("")
        if i % 2 == 0:
            lines.extend([f"Page {i // 2}          {number} {title}", "\f"
                          + f"{number} {title}", ""])
    lines.extend(["[End of section]", "", "GAO's Mission",
                  "The Government Accountability Office exists to support the Congress."])
    return "\n".join(lines)


def _pre_html(text: str) -> str:
    return f"<html><body><pre>{text}</pre></body></html>"


def _make_pdf(lines: list[str]) -> bytes:
    """A minimal one-page PDF whose text layer holds ``lines``."""
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    content = "BT /F1 10 Tf 40 760 Td 12 TL " + " ".join(
        f"({esc(line)}) '" for line in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n"
            f"{xref}\n%%EOF\n").encode()
    return out


def _json(url: str, obj) -> ac.FetchResult:
    return ac.FetchResult(url=url, status=200, text=json.dumps(obj), final_url=url)


def _text(url: str, text: str) -> ac.FetchResult:
    return ac.FetchResult(url=url, status=200, text=text, final_url=url)


def _pkg(number: str, date: str, title: str) -> dict:
    return {"packageId": f"GAOREPORTS-{number}", "dateIssued": date, "title": title}


def _links(pid: str) -> dict:
    return {"txtLink": f"{API}/packages/{pid}/htm", "pdfLink": f"{API}/packages/{pid}/pdf"}


NEXT_2003 = (f"{API}/published/2003-01-01/2003-12-31?offsetMark=NEXT&pageSize=100"
             f"&collection=GAOREPORTS&api_key=ECHOED-KEY")


def fixture_url_map() -> dict:
    k = lambda url: gao._keyed(url, KEY)  # noqa: E731
    m: dict = {}
    p2003 = k(gao._published_url("2003-01-01", "2003-12-31"))
    m[p2003] = _json(p2003, {"packages": [
        _pkg("GAO-03-101", "2003-03-14", "Widget Grants: Agency Should Measure Outcomes"),
        _pkg("GAO-03-102T", "2003-04-01", "Widget Grants: Observations"),
        _pkg("GAO-03-103R", "2003-04-02", "Widget Grant Data"),
        _pkg("B-290001", "2003-04-03", "Widget Agency--Availability of Appropriations"),
    ], "nextPage": NEXT_2003})
    m[k(NEXT_2003)] = _json(k(NEXT_2003), {"packages": [
        _pkg("GAO-03-104", "2003-05-01", "Gadget Fees: Brief Overview"),
        _pkg("GAO-03-105", "2003-06-01", "Widget Oversight Issues"),
        _pkg("GAO-03-106", "2003-09-30", "Sprocket Loans: Better Data Needed"),
    ], "nextPage": None})
    p2004 = k(gao._published_url("2004-01-01", "2004-12-31"))
    m[p2004] = _json(p2004, {"packages": [
        _pkg("GAO-04-201", "2004-02-10", "Gizmo Audits: Controls Are Weak"),
        _pkg("GAO-04-202", "2004-08-20", "Doohickey Contracts: Oversight Gaps"),
        _pkg("T-GGD-04-9", "2004-09-01", "Doohickey Contracts: Statement"),
    ], "nextPage": None})

    def summary(pid: str, body: dict) -> None:
        url = k(gao._summary_url(pid))
        m[url] = _json(url, body)

    pid = "GAOREPORTS-GAO-03-101"
    summary(pid, {"title": "Widget Grants: Agency Should Measure Outcomes", "download": _links(pid)})
    url = k(f"{API}/packages/{pid}/htm")
    m[url] = _text(url, _pre_html(_wrapped_report("GAO-03-101", "Widget Grants", "widget", 6)))

    pid = "GAOREPORTS-GAO-03-104"
    summary(pid, {"title": "Gadget Fees: Brief Overview", "download": _links(pid)})
    url = k(f"{API}/packages/{pid}/htm")
    m[url] = _text(url, _pre_html(_wrapped_report("GAO-03-104", "Gadget Fees", "gadget", 1)))

    pid = "GAOREPORTS-GAO-03-105"
    summary(pid, {"title": "Statement for the Record: Widget Oversight", "download": _links(pid)})

    pid = "GAOREPORTS-GAO-03-106"
    summary(pid, {"title": "Sprocket Loans: Better Data Needed", "download": _links(pid)})
    url = k(f"{API}/packages/{pid}/htm")
    m[url] = _text(url, _pre_html(_wrapped_report("GAO-03-106", "Sprocket Loans", "sprocket", 6)))

    # 2004: text rendition unmapped (404) -> the PDF text layer is used.
    pid = "GAOREPORTS-GAO-04-201"
    summary(pid, {"title": "Gizmo Audits: Controls Are Weak", "download": _links(pid)})
    pdf_lines = ["GAO-04-201 Gizmo Audits"]
    for para in _paragraphs("gizmo", 6):
        pdf_lines.extend(textwrap.wrap(para, 80) + [""])
    pdf_lines += ["Page 2", "GAO-04-201 Gizmo Audits"]
    url = k(f"{API}/packages/{pid}/pdf")
    m[url] = _text(url, _make_pdf(pdf_lines).decode("latin-1"))

    # 2004: no summary -> granules -> granule HTM.
    pid = "GAOREPORTS-GAO-04-202"
    url = k(gao._granules_url(pid))
    m[url] = _json(url, {"granules": [{"granuleId": pid}], "nextPage": None})
    url = k(gao._granule_content_url(pid, pid))
    m[url] = _text(url, _pre_html(_wrapped_report("GAO-04-202", "Doohickey Contracts", "doohickey", 6)))
    return m


def make_fetcher(url_map: dict | None = None, cls=None) -> ac.FixtureFetcher:
    return make_fixture_fetcher(cls or ac.FixtureFetcher, None, fixture_url_map, url_map)


def make_args(**overrides) -> argparse.Namespace:
    args = gao.build_arg_parser().parse_args(
        ["--impostor-for", "argscope_policy_analysis",
         "--since", "2003-01-01", "--until", "2004-12-31",
         "--min-words", "150", "--rate-limit", "0"]
    )
    for name, value in overrides.items():
        setattr(args, name, value)
    return args


def private_dir(tmp_path: Path, name: str = "gao") -> Path:
    return tmp_path / "ai-prose-baselines-private" / "impostors" / "policy_analysis" / name


def run_into(output_dir: Path, fetcher=None, **overrides) -> int:
    args = make_args(output_dir=str(output_dir), **overrides)
    return gao.run(args, fetcher=fetcher or make_fetcher())


# ------------------- Product filter --------------------------------


@pytest.mark.parametrize("numbers,title,kind", [
    (["GAO-08-1081"], "Defense Acquisitions: Better Outcomes", "report"),
    (["HEHS-96-12"], "Medicare: Payment Issues", "report"),
    (["GAO-08-889SP"], "Highlights of a Forum", "report"),
    (["GAO-08-123T"], "Defense Acquisitions", "testimony"),
    (["T-RCED-96-12"], "Superfund", "testimony"),
    (["GAO-T-NSIAD-98-12"], "Army Readiness", "testimony"),
    (["GAO-08-1048R"], "Census Data", "correspondence"),
    (["GAO/HEHS-96-12R"], "Medicaid Data", "correspondence"),
    (["B-310145"], "Agency--Use of Funds", "legal_decision"),
    (["OGC-98-5"], "Major Rule Report", "legal_decision"),
    (["GAO-05-1"], "Testimony before the Committee on Finance", "testimony"),
    (["GAO-05-2"], "Decision of the Comptroller General", "legal_decision"),
])
def test_classify_product(numbers, title, kind):
    assert gao.classify_product(numbers, title).kind == kind


# ------------------- Cleaning and reflow --------------------------


def test_clean_drops_furniture_and_reflows_across_page_break():
    raw = "\n".join([
        "United States Government Accountability Office", "GAO", "GAO-05-1234", "",
        "B-300123", "",
        "The agency reviews each application",
        "against a formula and reports the",
        "result to headquarters each quarter.", "",
        "     Funding grew in every year we reviewed, and the cost-",
        "effective use of funds was not measured by the regional offices,",
        "which report to",
        "",
        "Page 3                          GAO-05-1234 Widget Grants",
        "\fGAO-05-1234 Widget Grants", "",
        "headquarters only when asked.", "",
        "[See PDF for image]", "",
        "====================================================== Chapter 2", "",
        "Page iv", "GAO-05-1234 Widget Grants",
    ])
    result = gao.clean_gao_text(raw, ["GAO-05-1234"])
    paras = result.text.split("\n\n")
    assert paras == [
        "The agency reviews each application against a formula and reports "
        "the result to headquarters each quarter.",
        "Funding grew in every year we reviewed, and the cost-effective use of "
        "funds was not measured by the regional offices, which report to "
        "headquarters only when asked.",
        "Chapter 2",
    ]


def _highlights_doc(highlight_text: str, letter_text: str, end_heading: str = "Letter") -> str:
    lines = ["Highlights of GAO-06-77, a report to the Chairman", "",
             *textwrap.wrap(highlight_text, 66), ""]
    if end_heading:
        lines += [end_heading, ""]
    lines += [*textwrap.wrap(letter_text, 66), ""]
    lines += [*textwrap.wrap(" ".join(_paragraphs("widget", 4)), 66)]
    return "\n".join(lines)


def test_highlights_page_dropped_only_when_it_duplicates_the_report():
    summary_text = ("Why GAO Did This Study. The widget program has grown quickly "
                    "and the agency has not measured whether grants reach rural "
                    "recipients. What GAO Recommends. GAO recommends that the "
                    "agency adopt a common outcome measure.")
    letter = ("Results in Brief. The widget program has grown quickly and the agency "
              "has not measured whether grants reach rural recipients. We recommend "
              "that the agency adopt a common outcome measure.")
    dup = gao.clean_gao_text(_highlights_doc(summary_text, letter), ["GAO-06-77"])
    assert dup.stats["highlights_status"] == "dropped_duplicate"
    assert "Why GAO Did This Study" not in dup.text
    assert "Results in Brief" in dup.text

    unrelated = ("Why GAO Did This Study. Ferry schedules on the northern route "
                 "changed twice, and tolls for commercial vessels doubled.")
    kept = gao.clean_gao_text(_highlights_doc(unrelated, letter), ["GAO-06-77"])
    assert kept.stats["highlights_status"] == "retained_not_duplicate"
    assert "Ferry schedules" in kept.text

    unbounded = gao.clean_gao_text(_highlights_doc(summary_text, letter, end_heading=""),
                                   ["GAO-06-77"])
    assert unbounded.stats["highlights_status"] == "unbounded_retained"
    assert "Why GAO Did This Study" in unbounded.text


def test_contents_copyright_and_back_matter_removed():
    body = textwrap.wrap(" ".join(_paragraphs("sprocket", 5)), 66)
    raw = "\n".join([
        "Contents", "", "Letter                     1",
        "Results in Brief           3", "Appendix I  Scope         20", "",
        "Letter", "", *body, "",
        "This is a work of the U.S. government and is not subject to copyright",
        "protection in the United States. It may be reproduced without further",
        "permission.", "",
        "GAO's Mission", "The Government Accountability Office exists to support",
        "the Congress in meeting its constitutional responsibilities.",
    ])
    result = gao.clean_gao_text(raw, ["GAO-07-9"])
    assert result.stats["contents_status"] == "dropped"
    assert result.stats["trailer_trimmed"] is True
    assert result.stats["copyright_notice_dropped"] == 1
    for gone in ("Appendix I", "not subject to copyright", "GAO's Mission",
                 "constitutional responsibilities"):
        assert gone not in result.text
    assert result.text.startswith("Letter\n\nThe sprocket program")


def test_gao_o_bullets_stay_separate_list_items():
    """GAO's "o" bullets break like glyph bullets, even after a line ending
    in "and", and table rows are not glued onto the last item."""
    raw = "\n".join([
        "We found that the agency:",
        "o  did not track grant outcomes",
        "   in any region; and",
        "o  did not verify recipient data.", "",
        "Region        Grants     Amount",
        "North            12      $4.1M",
        "South             9      $2.7M",
    ])
    paras = gao.clean_gao_text(raw, []).text.split("\n\n")
    assert paras[:3] == [
        "We found that the agency:",
        "• did not track grant outcomes in any region; and",
        "• did not verify recipient data.",
    ]
    assert "North 12 $4.1M" in paras


def test_structured_html_keeps_one_paragraph_per_block():
    """Short HTML paragraphs would read as hard-wrapped lines of one
    paragraph; the rendition's ``wrapped=False`` keeps them apart."""
    blocks = ["The agency did not measure outcomes in any region.",
              "Officials said the regional data were incomplete.",
              "We recommend a common outcome measure."]
    html = "<html><body>" + "".join(f"<p>{b}</p>" for b in blocks) + "</body></html>"
    text, wrapped = gao.rendition_text(html)
    assert wrapped is False
    assert gao.clean_gao_text(text, [], wrapped=wrapped).text.split("\n\n") == blocks


# ------------------- URLs and key handling ------------------------


def test_published_url_is_date_only_and_key_free():
    url = gao._published_url(gao._govinfo_date(gao._dt.date(2003, 1, 2)), "2003-12-31")
    assert "/published/2003-01-02/2003-12-31?" in url
    assert "collection=GAOREPORTS" in url and "api_key" not in url


def test_key_never_printed_stored_or_sent_off_host(tmp_path, capsys):
    """The key reaches only api.govinfo.gov request URLs. It is masked even
    when the fetch layer prints a full keyed URL (as the shared requests
    fetcher does on a network error), and never lands in output files."""

    class NoisyFetcher(ac.FixtureFetcher):
        def _do_fetch(self, url):
            sys.stderr.write(f"  network error: {url}: simulated\n")
            return super()._do_fetch(url)

    mapping = fixture_url_map()
    pid = "GAOREPORTS-GAO-03-106"
    off_host = "https://mirror.example.org/gao/GAO-03-106.htm"
    mapping[gao._keyed(gao._summary_url(pid), KEY)] = _json(
        "s", {"title": "Sprocket Loans", "download": {"txtLink": off_host}})
    fetcher = make_fetcher(mapping, cls=NoisyFetcher)
    out = private_dir(tmp_path)
    report = out / "summary.json"
    assert run_into(out, fetcher=fetcher, out=str(report)) == 0

    err = capsys.readouterr().err
    assert "network error: https://api.govinfo.gov" in err
    assert KEY not in err and "ECHOED-KEY" not in err
    for url in fetcher.fetched_urls:
        assert url.startswith(API + "/")
        assert f"api_key={KEY}" in url and "ECHOED-KEY" not in url
    assert not any("mirror.example.org" in u for u in fetcher.fetched_urls)
    for path in out.rglob("*"):
        if path.is_file():
            assert KEY not in path.read_text(encoding="utf-8", errors="replace")


# ------------------- End to end -----------------------------------


def test_end_to_end_manifest_sidecars_and_routes(tmp_path):
    out = private_dir(tmp_path)
    report = out / "summary.json"
    fetcher = make_fetcher()
    assert run_into(out, fetcher=fetcher, out=str(report)) == 0

    entries = read_manifest(out / "draft_manifest.jsonl")
    assert sorted(e["source_id"] for e in entries) == [
        "GAOREPORTS-GAO-03-101", "GAOREPORTS-GAO-03-106",
        "GAOREPORTS-GAO-04-201", "GAOREPORTS-GAO-04-202",
    ]
    for e in entries:
        assert e["register"] == "policy_analysis"
        assert e["source"] == "gao"
        assert e["persona"] == "gao"
        assert e["era"] == "pre_chatgpt"
        assert e["consent_status"] == "public_record"
        assert e["corpus_role"] == "impostor"
        assert e["impostor_for"] == ["argscope_policy_analysis"]
        assert e["language_status"] == "unknown"
    authors = {e["source_id"]: e["author"] for e in entries}
    assert authors["GAOREPORTS-GAO-03-101"] == "U.S. General Accounting Office"
    assert authors["GAOREPORTS-GAO-04-202"] == "U.S. Government Accountability Office"

    metas = {json.loads(p.read_text(encoding="utf-8"))["govinfo_package_id"]:
             json.loads(p.read_text(encoding="utf-8")) for p in out.glob("*.meta.json")}
    assert metas["GAOREPORTS-GAO-03-101"]["rendition"] == "htm"
    assert metas["GAOREPORTS-GAO-04-201"]["rendition"] == "pdf"
    assert metas["GAOREPORTS-GAO-04-201"]["rendition_fallback_reason"]
    assert metas["GAOREPORTS-GAO-04-202"]["source_url"] == gao._granule_content_url(
        "GAOREPORTS-GAO-04-202", "GAOREPORTS-GAO-04-202")
    for meta in metas.values():
        assert meta["gao_product_type"] == "report"
        assert "?" not in meta["source_url"]
        qc = meta["paragraph_qc"]
        assert qc["without_terminal_punctuation"] == 0
        if meta["rendition"] != "pdf":
            # Six body paragraphs survive the page breaks. (The PDF text
            # layer has no blank lines, so near-full-width paragraph ends
            # merge there; ``longest_paragraph_words`` shows it.)
            assert qc["paragraphs"] >= 6
    for txt in out.glob("*.txt"):
        text = txt.read_text(encoding="utf-8")
        assert ac.html_text_is_clean(text)
        for furniture in ("Page 1", "GAO-03-", "GAO-04-", "[End of section]",
                          "GAO's Mission", "\f"):
            assert furniture not in text

    skips = {(s["reason"], s["url"].split("/")[-2]) for s in
             json.loads(report.read_text(encoding="utf-8"))["skip_log"]}
    assert ("excluded-testimony", "GAOREPORTS-GAO-03-102T") in skips
    assert ("excluded-correspondence", "GAOREPORTS-GAO-03-103R") in skips
    assert ("excluded-legal_decision", "GAOREPORTS-B-290001") in skips
    assert ("excluded-testimony", "GAOREPORTS-GAO-03-105") in skips
    assert ("excluded-testimony", "GAOREPORTS-T-GGD-04-9") in skips
    assert any(r == "below-min-words" for r, _ in skips)
    # Listing-level exclusions are decided without fetching the package.
    for pid in ("GAO-03-102T", "GAO-03-103R", "B-290001", "T-GGD-04-9"):
        assert not any(f"GAOREPORTS-{pid}/" in u for u in fetcher.fetched_urls)


def test_per_year_cap_spreads_selection_across_years(tmp_path):
    out = private_dir(tmp_path)
    assert run_into(out, max_items=2) == 0
    years = sorted(e["date_written"][:4] for e in read_manifest(out / "draft_manifest.jsonl"))
    assert years == ["2003", "2004"]


def test_resume_skips_done_and_ledgered_packages(tmp_path):
    out = private_dir(tmp_path)
    assert run_into(out, max_items=2) == 0          # one report per year
    second = make_fetcher()
    assert run_into(out, fetcher=second, max_items=4) == 0
    entries = read_manifest(out / "draft_manifest.jsonl")
    assert len(entries) == 4 and len({e["source_id"] for e in entries}) == 4
    first_ids = ("GAO-03-101", "GAO-04-201")
    assert not any(f"GAOREPORTS-{p}/htm" in u or f"GAOREPORTS-{p}/pdf" in u
                   for p in first_ids for u in second.fetched_urls)

    # The short report was refused under these parameters: a rerun does not
    # refetch it, but a changed word floor does.
    third = make_fetcher()
    run_into(out, fetcher=third, max_items=10, allow_empty=True)
    assert not any("GAOREPORTS-GAO-03-104/" in u for u in third.fetched_urls)
    fourth = make_fetcher()
    run_into(out, fetcher=fourth, max_items=10, min_words=20)
    assert any("GAOREPORTS-GAO-03-104/htm" in u for u in fourth.fetched_urls)


def test_lost_manifest_row_is_repaired_without_refetch(tmp_path):
    out = private_dir(tmp_path)
    assert run_into(out, max_items=2) == 0
    manifest = out / "draft_manifest.jsonl"
    rows = manifest.read_text(encoding="utf-8").splitlines()
    manifest.write_text(rows[0] + "\n", encoding="utf-8")   # simulate a kill
    fetcher = make_fetcher()
    assert run_into(out, fetcher=fetcher, max_items=2) == 0
    assert len(read_manifest(manifest)) == 2
    assert not any(u.endswith(("/htm", "/pdf")) or "/htm?" in u or "/pdf?" in u
                   for u in fetcher.fetched_urls)


def test_dry_run_writes_nothing(tmp_path):
    out = private_dir(tmp_path)
    assert run_into(out, dry_run=True) == 0
    assert not out.exists() or not any(out.iterdir())


# ------------------- Guards ---------------------------------------


def test_privacy_guard_refuses_public_output(tmp_path):
    with pytest.raises(SystemExit) as exc:
        run_into(tmp_path / "public")
    assert exc.value.code == 2


@pytest.mark.parametrize("overrides", [
    {"until": "2023-01-01"},                 # past the pre_chatgpt cutoff
    {"since": "2003-01-01T00:00:00Z"},       # not date-only
    {"since": "2005-01-01"},                 # since after until
])
def test_invalid_window_exits_2(tmp_path, overrides):
    with pytest.raises(SystemExit) as exc:
        run_into(private_dir(tmp_path), **overrides)
    assert exc.value.code == 2


def test_zero_output_fails_unless_allowed(tmp_path):
    out = private_dir(tmp_path)
    assert run_into(out, min_words=100000) == 1
    assert run_into(out, min_words=100000, allow_empty=True) == 0


def test_cli_defaults_and_required_flag():
    with pytest.raises(SystemExit):
        gao.build_arg_parser().parse_args([])
    args = gao.build_arg_parser().parse_args(["--impostor-for", "x"])
    assert (args.register, args.persona, args.consent_status, args.era) == (
        "policy_analysis", "gao", "public_record", "pre_chatgpt")
    assert (args.since, args.until) == ("1990-01-01", "2008-12-31")
    assert "--api-key" not in gao.build_arg_parser().format_help()


def test_emitted_manifest_validates(tmp_path):
    out = private_dir(tmp_path)
    assert run_into(out) == 0
    manifest = out / "draft_manifest.jsonl"
    (out / "baseline.txt").write_text("Baseline prose. " * 100, encoding="utf-8")
    with manifest.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "id": "baseline", "path": "baseline.txt", "author": "Operator",
            "persona": "argscope_policy_analysis", "register": "policy_analysis",
            "ai_status": "pre_ai_human", "language_status": "native",
            "use": ["baseline", "voice_profile"], "split": "baseline",
            "privacy": "private", "corpus_role": "identity_baseline",
            "era": "pre_chatgpt",
        }) + "\n")
    report = mv.validate_manifest(manifest)
    errors = [i for i in report["issues"] if i.get("severity") == "error"]
    assert errors == []
    # policy_analysis is not yet in ALLOWED_REGISTER (its registration needs
    # the register_taxonomy pins too): the only tolerated warnings are that
    # register warning.
    others = [i for i in report["issues"] if i.get("severity") == "warning"
              and i.get("field") != "register"]
    assert others == []
