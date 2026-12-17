#!/usr/bin/env python3
"""Regression tests for acquire_govinfo_gaoreports.py (fixtures only, no network).

The GovInfo API is mocked with ``acquisition_core.FixtureFetcher``; the API
fixtures are synthetic prose built in this file, keyed by URLs produced by the
module's own URL helpers so the map cannot drift from what discovery requests.
The cleaning tests also read trimmed live renditions from ``fixtures/gao/``.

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


def _method_paragraphs(n: int) -> list[str]:
    """Methodology-appendix prose that shares no eight-word run with
    ``_paragraphs``, so the guard cannot trace it to the letter."""
    return [
        f"To address objective {k + 1}, we reviewed {k + 12} case files drawn at "
        "random from each regional office, interviewed the program managers who "
        "score the applications, and compared the scores they reported with the "
        "scores in the files. We traced a sample of entries to source documents "
        "and found the data sufficiently reliable for our purposes, and we "
        "conducted the audit in accordance with generally accepted government "
        "auditing standards."
        for k in range(n)
    ]


def _wrap(paragraphs: list[str]) -> list[str]:
    """Hard-wrapped lines, a blank line after each paragraph."""
    return [line for para in paragraphs for line in textwrap.wrap(para, 66) + [""]]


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


def _emitted(output_dir: Path, package_id: str) -> tuple[str, dict]:
    """The text and sidecar written for one package."""
    for meta_path in output_dir.glob("*.meta.json"):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta["govinfo_package_id"] == package_id:
            text = meta_path.with_name(meta_path.name[: -len(".meta.json")] + ".txt")
            return text.read_text(encoding="utf-8"), meta
    raise AssertionError(f"{package_id} was not written")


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
    # Joint-division numbers repeat the division prefix.
    (["GGD-AIMD-98-42R"], "Year 2000 Computing", "correspondence"),
    (["AIMD-GGD-98-12T"], "Year 2000 Computing", "testimony"),
    (["NSIAD-93-295BR"], "Army Training", "briefing_report"),
    (["RCED-94-13FS"], "Superfund Sites", "fact_sheet"),
    (["HEHS-97-74"], "Welfare Reform: States' Early Experiences", "report"),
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
    # The rule line's outline tag ("Chapter 2") is a position marker, not text.
    assert paras == [
        "The agency reviews each application against a formula and reports "
        "the result to headquarters each quarter.",
        "Funding grew in every year we reviewed, and the cost-effective use of "
        "funds was not measured by the regional offices, which report to "
        "headquarters only when asked.",
    ]


# ------------------- Live-format fixtures --------------------------
#
# Trimmed copies of two live GovInfo renditions (see fixtures/gao/README.md).
# Staff names, emails and phone numbers are placeholders there, so a
# surviving placeholder means staff contact text survived cleaning.

FIXTURES = Path(__file__).parent / "fixtures" / "gao"
_NOT_BODY = (
    "[NAME]", "[PHONE]", "[EMAIL]", "Indexing Terms", "REPORTNUM", "ASCII",
    "Pursuant to a congressional request", "COVER", "ABBREV", "Chapter 0",
    "Appendix XIII", "End of document", "GAO's Mission", "Order by Mail",
    "Sincerely", "Associate Director", "Income Security Issues", "AFDC - Aid", "Contents", "Letter 1", "Briefing Slides", "Disability Insurance",
    "not subject to copyright", "Washington, DC 20548", "BIBLIOGRAPHY",
    "Welfare Realities", "RELATED GAO PRODUCTS", "GAO/HEHS-95-28",
    "Report to the Ranking Minority Member", "Report to Congressional Committees",
    "Staff Acknowledgments", "please call me", "please contact me",
)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_live_1990s_format_keeps_only_report_text():
    """HEHS-97-74 (1997): headings sit above tagged rule lines. The review
    found the abstract, notice box, rule tags, cover, abbreviations, staff
    contacts and back matter all surviving, about 430 of 1,330 words."""
    result = gao.clean_gao_text(_fixture("GAOREPORTS-HEHS-97-74.trimmed.txt"),
                                ["HEHS-97-74"])
    stats = result.stats
    assert stats["front_matter_status"] == "dropped_through_box"
    assert stats["sections_dropped"] == [
        "cover", "abbreviations", "gao contacts and staff acknowledgments",
        "bibliography", "related gao products",
    ]
    assert stats["contact_paragraphs_dropped"] == 1
    assert stats["signature_lines_dropped"] == 4
    for junk in _NOT_BODY:
        assert junk not in result.text, junk
    paras = result.text.split("\n\n")
    assert paras[0] == "Letter"
    assert "Dear Senator Moynihan:" in paras
    letter, summary, purpose, body1, background, body2 = paras[-6:]
    assert letter.startswith("This report, prepared at your request")
    assert letter.endswith("implementing these provisions.")
    assert (summary, purpose, background) == ("EXECUTIVE SUMMARY", "PURPOSE", "BACKGROUND")
    assert body1.startswith("The Personal Responsibility and Work Opportunity")
    assert body1.endswith("or after a certain time period.")
    assert body2.startswith("Since its inception in 1935")
    assert body2.endswith("HHS had federal oversight responsibility.")


def test_live_2000s_format_keeps_only_report_text():
    """GAO-05-248 (2005): "Contents" lists "Letter 1" (never a bare
    "Letter"), and back-matter headings share a line with their text."""
    result = gao.clean_gao_text(_fixture("GAOREPORTS-GAO-05-248.trimmed.txt"),
                                ["GAO-05-248"])
    stats = result.stats
    assert stats["front_matter_status"] == "dropped_through_box"
    assert stats["contents_status"] == "dropped"
    assert stats["cover_lines_dropped"] > 0
    assert stats["abbreviation_lines_dropped"] == 5
    assert stats["trailer_trimmed"] is True
    assert stats["sections_dropped"] == [
        "appendix ii: comments from the social security administration",
        "appendix iii: gao contacts and staff acknowledgments",
    ]
    assert stats["copyright_notice_dropped"] == 1
    assert stats["contact_paragraphs_dropped"] == 1
    assert stats["signature_lines_dropped"] == 2
    for junk in _NOT_BODY + ("SOCIAL SECURITY", "Better Planning Could Make",
                             "Copies of this report", "Income Security",
                             "Comments from"):
        assert junk not in result.text, junk
    paras = result.text.split("\n\n")
    assert paras[0] == "March 2, 2005"
    assert paras[-3].startswith("The Social Security Administration (SSA) manages")
    assert paras[-2] == "In summary, we found:"
    assert paras[-1].startswith("• SSA has made progress")
    assert paras[-1].endswith("assessments of its program's performance.")


@pytest.mark.parametrize("name,number", [
    ("GAOREPORTS-HEHS-97-74.trimmed.txt", "HEHS-97-74"),
    ("GAOREPORTS-GAO-05-248.trimmed.txt", "GAO-05-248"),
])
def test_words_removed_are_counted_by_category(name, number):
    """Brief: record the words each cleaner removes, by category, so an
    over-cleaned report shows which cleaner took what. The categories
    account for every word removed. Neither live text has a superscript, so
    no footnote goes (the 2005 report's "2004.2" stays)."""
    raw = _fixture(name)
    result = gao.clean_gao_text(raw, [number])
    assert set(result.removed) == set(ac.CLEANING_CATEGORIES)
    assert {k for k, words in result.removed.items() if words} == {
        "cover", "contents", "contacts", "back_matter", "furniture"}
    assert sum(result.removed.values()) == len(raw.split()) - len(result.text.split())


def test_body_paragraph_with_a_question_is_not_a_contact_block():
    """Only the letter's "questions ... call me" close, or a phone number or
    email address, marks a contact paragraph; the next short block is dropped
    as a signature only after that close."""
    raw = "\n".join([
        "Officials raised questions about the report's sampling method, and",
        "we revised the method before issuing the report.", "",
        "Results in Brief", "",
        "The agency did not measure outcomes in any region.",
    ])
    result = gao.clean_gao_text(raw, [])
    assert result.stats["contact_paragraphs_dropped"] == 0
    assert result.stats["signature_lines_dropped"] == 0
    assert "Results in Brief" in result.text.split("\n\n")


def test_contact_close_in_pdf_text_drops_its_lines_not_the_page():
    """Review: pypdf text has no blank lines, so the page holding the
    letter's close was one "paragraph" and went whole (317 words in, 0 out).
    The fixtures hold [PHONE], so no test had a real phone number."""
    close = ("If you or your staff have any questions about this report, please "
             "contact me at (202) 512-7215. Other contacts are listed in appendix II.")
    lines = [line for para in _paragraphs("widget", 4) + [close]
             for line in textwrap.wrap(para, 80)]
    result = gao.clean_gao_text(gao.pdf_text(_make_pdf(lines)), ["GAO-05-1"])
    assert "512-7215" not in result.text and "contact me" not in result.text
    for k in range(4):
        assert f"intended recipients in section {k}." in result.text
    assert result.stats["contact_paragraphs_dropped"] == 0
    assert result.stats["contact_lines_dropped"] == 2


def test_contact_paragraphs_in_structured_html_go_alone():
    """Review: structured HTML reached the contact rule one paragraph per
    line with no blank lines, so one hotline number emptied the whole report
    (0 words, empty-body)."""
    paras = _paragraphs("gadget", 6)
    contacts = ["Fraud may be reported to the agency hotline at 1-800-424-5454.",
                "Questions may be sent to oversight@example.org at any time."]
    html = "<html><body>" + "".join(
        f"<p>{p}</p>" for p in paras[:3] + contacts + paras[3:]) + "</body></html>"
    text, wrapped = gao.rendition_text(html)
    result = gao.clean_gao_text(text, [], wrapped=wrapped)
    assert result.text.split("\n\n") == paras
    assert result.stats["contact_paragraphs_dropped"] == 2


_NOTICE_BOX = [
    "*" * 74,
    "** This file contains an ASCII representation of the text of a  **",
    "** GAO report.                                                  **",
    "*" * 74, "",
]


def test_highlights_page_goes_only_with_the_cover():
    """Review: the overlap gate recorded a Highlights page as retained while
    the cover drop removed it. A Highlights page between the notice box and
    "Contents" is cover matter and is counted with it. Anywhere else it is
    kept, even when the letter repeats it."""
    finding = ("The widget program has grown quickly and the agency has not "
               "measured whether grants reach rural recipients.")
    highlights = ["Highlights of GAO-06-77, a report to the Chairman", "",
                  *textwrap.wrap("Why GAO Did This Study. " + finding, 66), ""]
    letter = ["Letter", "", *textwrap.wrap("Results in Brief. " + finding, 66), "",
              *textwrap.wrap(" ".join(_paragraphs("widget", 3)), 66)]
    contents = ["Contents", "", "Letter                     1", ""]

    cover = gao.clean_gao_text("\n".join(_NOTICE_BOX + highlights + contents + letter),
                               ["GAO-06-77"])
    assert cover.text.startswith("Letter\n\nResults in Brief.")
    assert cover.stats["cover_lines_dropped"] == sum(1 for s in highlights if s)

    kept = gao.clean_gao_text("\n".join(highlights + letter), ["GAO-06-77"])
    assert kept.text.startswith("Highlights of GAO-06-77")
    assert "Why GAO Did This Study" in kept.text


def test_agency_comment_letters_are_dropped():
    """Review: the "Comments from ..." appendix is a letter written and signed
    by the audited agency, not GAO prose. A body line that opens with
    "Comments from" is not a heading, and a later GAO appendix stays."""
    agency = textwrap.wrap(
        "Thank you for the opportunity to review the draft report. The "
        "Department concurs with the recommendation and has begun work on a "
        "common outcome measure.", 66)
    body = textwrap.wrap(" ".join(_paragraphs("widget", 4)), 66)
    modern = gao.clean_gao_text("\n".join([
        *body, "",
        "Comments from the regional offices are summarized in the letter.", "",
        "Appendix I: Comments from the Department of Widgets", "", *agency, "",
        "Appendix II: Objectives, Scope, and Methodology", "",
        "We reviewed widget grant files in four regions.",
    ]), ["GAO-06-77"])
    assert modern.stats["sections_dropped"] == [
        "appendix i: comments from the department of widgets"]
    assert "Thank you for the opportunity" not in modern.text
    paras = modern.text.split("\n\n")
    assert "Comments from the regional offices are summarized in the letter." in paras
    assert paras[-1] == "We reviewed widget grant files in four regions."

    # 1990s: the heading block sits above a tagged rule; with no later
    # heading the letter runs to the end of the text.
    ruled = gao.clean_gao_text("\n".join([
        "Letter", "=" * 63 + " LETTER", "", *body, "",
        "COMMENTS FROM THE DEPARTMENT OF", "WIDGETS", "=" * 59 + " Appendix I", "",
        *agency,
    ]), ["HEHS-97-1"])
    assert ruled.stats["sections_dropped"] == ["comments from the department of widgets"]
    assert "Thank you for the opportunity" not in ruled.text
    assert ruled.text.endswith("report it to the Congress.")

    # PDF text has no blank lines: the heading alone on its line is enough.
    pdf = gao.clean_gao_text(gao.pdf_text(_make_pdf([
        *textwrap.wrap(" ".join(_paragraphs("widget", 2)), 80),
        "Appendix I: Comments from the Department of Widgets", *agency,
        "Appendix II: Objectives, Scope, and Methodology",
        "We reviewed widget grant files in four regions.",
    ])), ["GAO-06-77"])
    assert "Thank you for the opportunity" not in pdf.text
    assert pdf.text.endswith("We reviewed widget grant files in four regions.")


@pytest.mark.parametrize("rendition", ["html", "text"])
def test_agency_heading_run_on_into_prose_is_no_heading(rendition):
    """Brief: an agency letter goes only under a heading that is a block of
    its own (in text, alone on its line), never one read at the start of a
    line that runs on into prose. Such a line is kept, and nothing after it
    is cut. Before, any line that opened "Appendix N: Comments from" counted,
    and the cut ran to the end, taking the GAO methodology."""
    method = _method_paragraphs(3)
    if rendition == "html":
        merged = ("Appendix II: Comments from the Department of Widgets Thank you for "
                  "the opportunity to review the draft report.")
        html = "<html><body>" + "".join(
            f"<p>{p}</p>" for p in [*_paragraphs("widget", 3), merged, *method]
        ) + "</body></html>"
        text, wrapped = gao.rendition_text(html)
    else:
        text, wrapped = "\n".join([
            *_wrap(_paragraphs("widget", 3)),
            "Appendix II: Comments from the Department of Widgets are",
            "reprinted in full, and we considered them in finalizing the report.", "",
            *_wrap(method),
        ]), True
    result = gao.clean_gao_text(text, ["GAO-06-77"], wrapped=wrapped)
    assert result.stats["sections_dropped"] == []
    assert "Appendix II: Comments from the Department of Widgets" in result.text
    for para in method:
        assert para in result.text.split("\n\n")


def test_long_agency_letter_is_dropped_wherever_it_starts():
    """Review: the 2000s recognizer read only the last 60% of lines. With the
    2005 fixture's agency letter grown to 160 lines, its heading fell in the
    first 40% and all 160 lines survived."""
    heading = "Appendix II: Comments from the Social Security Administration"
    letter = [f"SSA agrees with recommendation {k} and will report on it." for k in range(160)]
    raw = _fixture("GAOREPORTS-GAO-05-248.trimmed.txt").replace(
        heading, "\n".join([heading, "", *letter]))
    result = gao.clean_gao_text(raw, ["GAO-05-248"])
    assert "SSA agrees" not in result.text
    assert result.text.endswith("assessments of its program's performance.")


@pytest.mark.parametrize("heading,next_heading", [
    # Review: a heading wrapped right after "Comments from" was not seen.
    (["Appendix I: Comments from", "the Department of Widgets"],
     "Appendix II: Objectives, Scope, and Methodology"),
    # Review: a capitalised GAO appendix heading did not end the letter, so
    # the GAO prose under it went too.
    (["Appendix I: Comments from the Department of Widgets"],
     "APPENDIX II: OBJECTIVES, SCOPE, AND METHODOLOGY"),
    # Confirmation review: nor did one wrapped right after its colon.
    (["Appendix I: Comments from the Department of Widgets"],
     "Appendix II:\nObjectives, Scope, and Methodology"),
])
def test_agency_letter_bounds_survive_wraps_and_capitals(heading, next_heading):
    agency = textwrap.wrap(
        "Thank you for the opportunity to review the draft report. The "
        "Department concurs with the recommendation.", 66)
    body = textwrap.wrap(" ".join(_paragraphs("widget", 4)), 66)
    result = gao.clean_gao_text("\n".join([
        *body, "", *heading, "", *agency, "", next_heading, "",
        "We reviewed widget grant files in four regions.",
    ]), ["GAO-06-77"])
    assert "Thank you for the opportunity" not in result.text
    assert result.text.endswith("We reviewed widget grant files in four regions.")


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


def test_kept_contents_page_cannot_erase_the_body():
    """Confirmation review, P1: a contents page with no recognized end is
    kept, and its "Appendix II: Comments from ... 32" entry opened a section
    that ran over the whole letter to the next appendix heading (29 body
    paragraphs in, none out, exit 0). While the contents page is kept, a
    listed appendix cannot be told from the appendix itself."""
    body = _paragraphs("widget", 6)
    raw = "\n".join([
        "Contents", "",
        "Results in Brief                                              3",
        "Appendix I: Objectives, Scope, and Methodology               30",
        "Appendix II: Comments from the Department of Widgets         32", "",
        "March 2, 2005", "",
        *[line for para in body for line in textwrap.wrap(para, 66) + [""]],
        "Appendix I: Objectives, Scope, and Methodology", "",
        "We reviewed widget grant files in four regions.", "",
        "Appendix II: Comments from the Department of Widgets", "",
        "Thank you for the opportunity to review the draft report.",
    ])
    result = gao.clean_gao_text(raw, ["GAO-05-1234"])
    assert result.stats["contents_status"] == "unbounded_retained"
    paras = result.text.split("\n\n")
    for para in body + ["We reviewed widget grant files in four regions."]:
        assert para in paras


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


@pytest.mark.parametrize("gap", [" ", "\n"])
def test_structured_html_keeps_inline_numbers(gap):
    """Review: each inline element came out as a line of its own, so "60"
    and the "2" of "CO2" were dropped as page numbers ("The agency reported
    that states and CO mattered."). Confirmation review: source newlines
    around "<b>60</b>" inside the paragraph still dropped the 60."""
    html = (f"<html><body><p>The agency reported that{gap}<b>60</b>{gap}states and "
            "CO<sub>2</sub> mattered.</p></body></html>")
    text, wrapped = gao.rendition_text(html)
    assert gao.clean_gao_text(text, [], wrapped=wrapped).text == (
        "The agency reported that 60 states and CO2 mattered.")


def test_structured_html_agency_heading_wrapped_with_br_is_dropped():
    """Confirmation review: a heading wrapped with <br> reached the cleaner
    as two paragraphs, so the agency letter under it was kept as GAO prose.
    A <br> inside a block is a space."""
    body = _paragraphs("widget", 3)
    html = ("<html><body>" + "".join(f"<p>{p}</p>" for p in body)
            + "<h2>Appendix II: Comments from<br>the Department of Widgets</h2>"
            + "<p>Thank you for the opportunity to review the draft report.</p>"
            + "<h2>Appendix III: Objectives, Scope, and Methodology</h2>"
            + "<p>We reviewed widget grant files in four regions.</p></body></html>")
    text, wrapped = gao.rendition_text(html)
    assert gao.clean_gao_text(text, [], wrapped=wrapped).text.split("\n\n") == body + [
        "Appendix III: Objectives, Scope, and Methodology",
        "We reviewed widget grant files in four regions."]


@pytest.mark.parametrize("lead,tail", [
    ("", ""),
    ("Page 4    GAO-03-106 Sprocket Loans<br><br>", ""),
    ("", "<br><br>If you have any questions about this report, please contact "
         "Jane Doe at (202) 512-0000."),
], ids=["agency-heading", "footer-first", "contact-last"])
def test_double_br_is_a_paragraph_break_end_to_end(tmp_path, lead, tail):
    """Confirmation review, P1: every <br> became a space, so a <div> whose
    paragraphs <br><br> separates reached the cleaner as one line. The line
    was read as the agency letter's heading, as a page footer or as a
    contact paragraph, and went whole: 29 body paragraphs and none of the 7
    methodology paragraphs were written, exit 0. Two or more <br> in a row
    are a paragraph break, so only the letter, the footer and the contact
    line go."""
    body = _paragraphs("sprocket", 29)
    method = _method_paragraphs(7)
    html = ("<html><body>" + "".join(f"<p>{p}</p>" for p in body) + "<div>" + lead
            + "Appendix II: Comments from the Department of Widgets<br><br>"
            "Thank you for the opportunity to review the draft report.<br><br>"
            "Appendix III: Objectives, Scope, and Methodology<br><br>"
            + "<br><br>".join(method) + tail + "</div></body></html>")
    mapping = fixture_url_map()
    url = gao._keyed(f"{API}/packages/GAOREPORTS-GAO-03-106/htm", KEY)
    mapping[url] = _text(url, html)
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=make_fetcher(mapping)) == 0
    text, _meta = _emitted(out, "GAOREPORTS-GAO-03-106")
    paras = text.split("\n\n")
    for para in body + method:
        assert para in paras
    for gone in ("Thank you for the opportunity", "Page 4", "512-0000"):
        assert gone not in text


def test_abbreviation_list_ends_at_its_first_non_entry():
    """Review: in PDF text, which has no blank lines, every short line under
    "Abbreviations" counted as an entry, so the letter's first page went with
    the list. Only lines that open with an abbreviation are entries."""
    first_page = ["Abbreviations", "SSA Social Security Administration", "Letter",
                  "The agency reviews each application against a formula and",
                  "reports the result to headquarters. Officials told us that the",
                  "regional data are incomplete."]
    second_page = textwrap.wrap(" ".join(_paragraphs("widget", 2)), 80)
    result = gao.clean_gao_text("\n".join(first_page) + "\f" + "\n".join(second_page), [])
    assert result.stats["abbreviation_lines_dropped"] == 1
    assert "Social Security Administration" not in result.text
    assert result.text.startswith("Letter\n\nThe agency reviews each application")


_FOOTER = "<p>Page {n}    GAO-05-1234 Widget Grants</p>"


@pytest.mark.parametrize("reference", [
    "<sup>1</sup>",
    '<a href="#fn1"><sup>1</sup></a>',
    '<sup><a href="#fn1">1</a></sup>',
], ids=["superscript", "linked-superscript", "superscript-link"])
def test_footnote_cited_by_a_superscript_is_dropped(reference):
    """Review: "1 See the source for estimates." sat just above a page footer
    and survived. A footnote goes when the page above it cites its number
    with a superscript reference, bare or linked; the reference goes too. A
    body line that opens with another number stays."""
    html = "<html><body>" + "".join([
        "<p>The agency did not publish the estimates it used." + reference
        + " Officials said the regional offices collect the data each quarter.</p>",
        "<p><sup>1</sup> See the source for estimates.</p>", _FOOTER.format(n=3),
        "<p>The offices report to headquarters only when asked.</p>",
        "<p>12 States reported their outcomes late.</p>", _FOOTER.format(n=4),
    ]) + "</body></html>"
    text, wrapped = gao.rendition_text(html)
    result = gao.clean_gao_text(text, ["GAO-05-1234"], wrapped=wrapped)
    assert result.text.split("\n\n") == [
        "The agency did not publish the estimates it used. Officials said the "
        "regional offices collect the data each quarter.",
        "The offices report to headquarters only when asked.",
        "12 States reported their outcomes late.",
    ]
    assert result.stats["footnote_lines_dropped"] == 1
    assert result.removed["footnotes"] == len("1 See the source for estimates.".split())


@pytest.mark.parametrize("citing", [
    "The audit results are in table II.12 and reflect current data.",
    "The audit results in figure II.12 (GAO analysis) reflect current data.",
    "The audit applied 29 C.F.R. 1910.12 to each of the records.",
    # Confirmation review: "1910" read as a year and "(" as the next
    # sentence, so both sentences below went (exit 0).
    "The audit applied 29 C.F.R. 1910.12 (construction work) to each of the records.",
    "The agency concedes.12 Officials did not dispute the finding.",
], ids=["table", "figure", "regulation", "regulation-parenthesis", "glued"])
def test_plain_text_number_is_no_footnote_evidence(citing):
    """Confirmation review, P1: "table II.12" read as the page citing
    footnote 12, so every line from "12 States" down to the footer was cut.
    Only a superscript reference is evidence. A text or PDF rendition has
    none, so a number in plain text, glued to a sentence end or not, never
    authorizes a cut."""
    lines = [citing,
             "Of the jurisdictions submitting records,",
             "12 States reported material discrepancies.",
             "We found that the agency did not investigate these reports."]
    result = gao.clean_gao_text(
        "\n".join(lines + ["Page 4    GAO-05-1234 Widget Grants"]), ["GAO-05-1234"])
    assert result.stats["footnote_lines_dropped"] == 0
    for line in lines:
        assert line in result.text


def test_unwrapped_section_link_is_no_footnote_evidence():
    """A same-page link that is not a superscript is a cross-reference as
    often as a footnote reference. Unwrapped, its number is plain text
    ("standard.12 Of the ..."), which the old pattern read as citing
    footnote 12."""
    html = "<html><body>" + "".join([
        '<p>The agency applied the standard.<a href="#sec12">12</a> Of the '
        "jurisdictions submitting records, most reported on time.</p>",
        "<p>12 States reported material discrepancies.</p>", _FOOTER.format(n=4),
    ]) + "</body></html>"
    text, wrapped = gao.rendition_text(html)
    result = gao.clean_gao_text(text, ["GAO-05-1234"], wrapped=wrapped)
    assert result.stats["footnote_lines_dropped"] == 0
    assert result.text.endswith("12 States reported material discrepancies.")


# ------------------- URLs and key handling ------------------------


def test_published_url_is_date_only_and_key_free():
    url = gao._published_url(gao._govinfo_date(gao._dt.date(2003, 1, 2)), "2003-12-31")
    assert "/published/2003-01-02/2003-12-31?" in url
    assert "collection=GAOREPORTS" in url and "api_key" not in url


def test_key_never_printed_stored_or_sent_off_host(tmp_path, capsys):
    """The key reaches only api.govinfo.gov request URLs, and it never lands
    in stderr or in an output file."""
    mapping = fixture_url_map()
    pid = "GAOREPORTS-GAO-03-106"
    off_host = "https://mirror.example.org/gao/GAO-03-106.htm"
    mapping[gao._keyed(gao._summary_url(pid), KEY)] = _json(
        "s", {"title": "Sprocket Loans", "download": {"txtLink": off_host}})
    fetcher = make_fetcher(mapping)
    out = private_dir(tmp_path)
    report = out / "summary.json"
    assert run_into(out, fetcher=fetcher, out=str(report)) == 0

    err = capsys.readouterr().err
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
        # ``source`` is the provenance URL, as for every acquirer; the
        # persona names the pool.
        assert e["source"].startswith(f"{API}/packages/{e['source_id']}/")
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
        # The shared guard's record: the words each cleaner removed, by
        # category, under the guard's policy.
        record = meta["cleaning"]
        assert record["policy"] == ac.CLEANING_POLICY
        removed = record["removed_words"]
        assert set(removed) == set(ac.CLEANING_CATEGORIES)
        assert sum(removed.values()) == record["extracted_words"] - record["cleaned_words"]
        assert removed["furniture"] > 0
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


def test_resume_skips_done_packages_and_rereads_refused_ones(tmp_path):
    out = private_dir(tmp_path)
    assert run_into(out, max_items=2) == 0          # one report per year
    second = make_fetcher()
    assert run_into(out, fetcher=second, max_items=4) == 0
    entries = read_manifest(out / "draft_manifest.jsonl")
    assert len(entries) == 4 and len({e["source_id"] for e in entries}) == 4
    first_ids = ("GAO-03-101", "GAO-04-201")
    assert not any(f"GAOREPORTS-{p}/htm" in u or f"GAOREPORTS-{p}/pdf" in u
                   for p in first_ids for u in second.fetched_urls)

    # Review: refusals were remembered, so a report the cleaner had wrongly
    # emptied was never fetched again. The short report is read again.
    third = make_fetcher()
    assert run_into(out, fetcher=third, max_items=10) == 0
    assert any("GAOREPORTS-GAO-03-104/htm" in u for u in third.fetched_urls)


def test_rerun_of_a_finished_per_year_pull_exits_0(tmp_path):
    """Review: a year whose cap is met is skipped before its listing is
    read, so the identical rerun found no done work and exited 1."""
    out = private_dir(tmp_path)
    assert run_into(out, per_year=1) == 0
    fetcher = make_fetcher()
    assert run_into(out, fetcher=fetcher, per_year=1) == 0
    assert fetcher.fetched_urls == []


def test_torn_manifest_row_is_repaired_without_refetch(tmp_path):
    """Review: a kill mid-append left the second row cut off, and the repair
    appended the rebuilt row onto its bytes: one readable row, a validation
    error, exit 0. The cut-off row is dropped before anything is appended."""
    out = private_dir(tmp_path)
    assert run_into(out, max_items=2) == 0
    manifest = out / "draft_manifest.jsonl"
    first, second = manifest.read_bytes().splitlines(keepends=True)
    manifest.write_bytes(first + second[:40])   # killed mid-append
    fetcher = make_fetcher()
    assert run_into(out, fetcher=fetcher, max_items=2) == 0
    rows = [json.loads(line) for line in manifest.read_text(encoding="utf-8").splitlines()]
    assert sorted(r["source_id"] for r in rows) == [
        "GAOREPORTS-GAO-03-101", "GAOREPORTS-GAO-04-201"]
    assert not any(u.endswith(("/htm", "/pdf")) or "/htm?" in u or "/pdf?" in u
                   for u in fetcher.fetched_urls)


@pytest.mark.parametrize("failed", ["2004", "2003"])
def test_rerun_retries_a_failed_year_instead_of_refilling_another(tmp_path, failed):
    """Review: with --max-items 2, 2003 took its one report and the 2004
    listing answered 503 (exit 1). The identical rerun took a second 2003
    report, met the target, never read 2004 again and exited 0.
    Confirmation review: with the 2003 listing failing instead, 2004 took
    both places in the first run, so the rerun made no request at all. A
    failed year keeps its share."""
    mapping = fixture_url_map()
    listing = gao._keyed(gao._published_url(f"{failed}-01-01", f"{failed}-12-31"), KEY)
    mapping[listing] = _status(listing, 503)
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=make_fetcher(mapping), max_items=2) == 1
    fetcher = make_fetcher()
    assert run_into(out, fetcher=fetcher, max_items=2) == 0
    years = sorted(e["date_written"][:4] for e in read_manifest(out / "draft_manifest.jsonl"))
    assert years == ["2003", "2004"]
    assert listing in fetcher.fetched_urls


def test_explicit_annual_cap_keeps_a_failed_years_places(tmp_path):
    """Confirmation review, P2: with --max-items 2 --per-year 2 and the 2003
    listing failing, 2004 took both places (exit 1), and the healthy rerun
    made no request and exited 0, so 2003 was never read. Under a fixed
    annual cap too, a failed year holds its places back from the target."""
    mapping = fixture_url_map()
    listing = gao._keyed(gao._published_url("2003-01-01", "2003-12-31"), KEY)
    mapping[listing] = _status(listing, 503)
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=make_fetcher(mapping), max_items=2, per_year=2) == 1
    fetcher = make_fetcher()
    assert run_into(out, fetcher=fetcher, max_items=2, per_year=2) == 0
    assert listing in fetcher.fetched_urls
    years = sorted(e["date_written"][:4] for e in read_manifest(out / "draft_manifest.jsonl"))
    assert years == ["2003", "2003"]


def test_text_orphaned_by_an_interrupted_write_is_replaced(tmp_path):
    """Review: a sidecar lost after the text write left a second copy on the
    rerun (5 texts, 4 rows)."""
    out = private_dir(tmp_path)
    assert run_into(out, max_items=2) == 0
    manifest = out / "draft_manifest.jsonl"
    meta = sorted(out.glob("*.meta.json"))[0]
    lost = json.loads(meta.read_text(encoding="utf-8"))["govinfo_package_id"]
    meta.unlink()  # killed after the text write: no sidecar, no manifest row
    rows = [r for r in manifest.read_text(encoding="utf-8").splitlines()
            if json.loads(r)["source_id"] != lost]
    manifest.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert run_into(out, max_items=2) == 0
    texts, metas = sorted(out.glob("*.txt")), sorted(out.glob("*.meta.json"))
    assert len(texts) == len(metas) == len(read_manifest(manifest)) == 2


def test_default_cap_carries_a_thin_years_shortfall_forward(tmp_path):
    """Review: a fixed ceil(max/years) cap left the pull short when early
    years are thin. 2002 has no reports here; its share moves on."""
    mapping = fixture_url_map()
    p2002 = gao._keyed(gao._published_url("2002-01-01", "2002-12-31"), KEY)
    mapping[p2002] = _json(p2002, {"packages": [], "nextPage": None})
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=make_fetcher(mapping), since="2002-01-01",
                    max_items=3) == 0
    years = sorted(e["date_written"][:4] for e in read_manifest(out / "draft_manifest.jsonl"))
    assert years == ["2003", "2003", "2004"]


# ------------------- Rate limits and incomplete runs --------------


class SequenceFetcher(ac.FixtureFetcher):
    """A URL may map to a list of results, served in order (last repeats)."""

    def _do_fetch(self, url):
        target = self.url_map.get(url)
        if isinstance(target, list):
            self.fetched_urls.append(url)
            return target.pop(0) if len(target) > 1 else target[0]
        return super()._do_fetch(url)


def _status(url: str, status: int) -> ac.FetchResult:
    return ac.FetchResult(url=url, status=status, text="", final_url=url)


@pytest.fixture
def sleeps(monkeypatch):
    calls: list[float] = []
    monkeypatch.setattr(gao.time, "sleep", calls.append)
    return calls


def test_listing_429_backs_off_then_stops_with_exit_1(tmp_path, sleeps, capsys):
    """Review: a 2004 listing answered 429 and the run exited 0."""
    mapping = fixture_url_map()
    p2004 = gao._keyed(gao._published_url("2004-01-01", "2004-12-31"), KEY)
    mapping[p2004] = _status(p2004, 429)
    out = private_dir(tmp_path)
    fetcher = make_fetcher(mapping)
    assert run_into(out, fetcher=fetcher, backoff_seconds=1.5) == 1
    assert sleeps == [1.5, 3.0]
    assert fetcher.fetched_urls.count(p2004) == 3
    assert len(read_manifest(out / "draft_manifest.jsonl")) == 2  # 2003 kept
    err = capsys.readouterr().err
    assert "Stopped early: GovInfo returned HTTP 429 3 times in a row" in err
    assert KEY not in err


@pytest.mark.parametrize("answer,reason", [
    (lambda url: _status(url, 503), "listing-fetch-failed:503"),
    # Review: a 200 page without a packages list read as the listing's end.
    (lambda url: _json(url, {"error": "listing failed"}), "listing-parse-failed"),
])
def test_failed_next_page_makes_the_run_incomplete(tmp_path, sleeps, answer, reason):
    """Review: a failed nextPage exited 0. One upstream error is not a stop,
    so the next year is still read, but the run exits 1."""
    mapping = fixture_url_map()
    nxt = gao._keyed(NEXT_2003, KEY)
    mapping[nxt] = answer(nxt)
    out = private_dir(tmp_path)
    report = out / "summary.json"
    assert run_into(out, fetcher=make_fetcher(mapping), out=str(report)) == 1
    assert sleeps == []
    ids = sorted(e["source_id"] for e in read_manifest(out / "draft_manifest.jsonl"))
    assert ids == ["GAOREPORTS-GAO-03-101", "GAOREPORTS-GAO-04-201", "GAOREPORTS-GAO-04-202"]
    skips = json.loads(report.read_text(encoding="utf-8"))["skip_log"]
    assert any(s["reason"] == reason for s in skips)


def test_reaching_the_cap_fetches_no_further_page(tmp_path):
    """Review: the cap was checked only when the next package was drawn, so
    after its last report the run fetched the next listing page and exited 1
    when that request failed."""
    mapping = fixture_url_map()
    p2003 = gao._keyed(gao._published_url("2003-01-01", "2003-12-31"), KEY)
    mapping[p2003] = _json(p2003, {"packages": [
        _pkg("GAO-03-101", "2003-03-14", "Widget Grants: Agency Should Measure Outcomes"),
    ], "nextPage": NEXT_2003})
    nxt = gao._keyed(NEXT_2003, KEY)
    mapping[nxt] = _status(nxt, 503)
    fetcher = make_fetcher(mapping)
    assert run_into(private_dir(tmp_path), fetcher=fetcher, max_items=1) == 0
    assert nxt not in fetcher.fetched_urls


@pytest.mark.parametrize("body", [
    "<html><body>Service error</body></html>",
    json.dumps({"error": "summary failed"}),
])
def test_unusable_summary_refuses_the_package(tmp_path, body):
    """Review: a 200 summary that was not JSON became an empty summary, so
    GAO-03-105, which only its summary title marks as testimony, was admitted
    as a report. Only a missing summary (404) takes the granule route."""
    mapping = fixture_url_map()
    pid = "GAOREPORTS-GAO-03-105"
    url = gao._keyed(gao._summary_url(pid), KEY)
    mapping[url] = _text(url, body)
    url = gao._keyed(f"{API}/packages/{pid}/htm", KEY)
    mapping[url] = _text(url, _pre_html(_wrapped_report("GAO-03-105", "Widget Oversight",
                                                        "oversight", 6)))
    out = private_dir(tmp_path)
    report = out / "summary.json"
    assert run_into(out, fetcher=make_fetcher(mapping), out=str(report)) == 0
    assert pid not in {e["source_id"] for e in read_manifest(out / "draft_manifest.jsonl")}
    skips = json.loads(report.read_text(encoding="utf-8"))["skip_log"]
    assert any(pid in s["url"] and s["detail"] == "summary-invalid:200" for s in skips)


def test_packages_outside_gaoreports_are_never_fetched(tmp_path):
    """Review cut: --collection let a CHRG hearing through as persona gao. The
    collection is fixed, and a listed package without the GAOREPORTS- prefix
    is not fetched."""
    mapping = fixture_url_map()
    p2003 = gao._keyed(gao._published_url("2003-01-01", "2003-12-31"), KEY)
    page = json.loads(mapping[p2003].text)
    pid = "CHRG-108hhrg90001"
    page["packages"].insert(0, {"packageId": pid, "dateIssued": "2003-02-01",
                                "title": "Widget Grants: Hearing"})
    mapping[p2003] = _json(p2003, page)
    url = gao._keyed(gao._summary_url(pid), KEY)
    mapping[url] = _json(url, {"title": "Widget Grants: Hearing", "download": _links(pid)})
    url = gao._keyed(f"{API}/packages/{pid}/htm", KEY)
    mapping[url] = _text(url, _pre_html(_wrapped_report("108-1", "Widget Hearing", "hearing", 6)))
    fetcher = make_fetcher(mapping)
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=fetcher) == 0
    assert not any(pid in u for u in fetcher.fetched_urls)
    assert pid not in {e["source_id"] for e in read_manifest(out / "draft_manifest.jsonl")}


def test_rate_limited_packages_stop_without_fallback_requests(tmp_path, sleeps):
    """Review: every package request answered 429 (summary, granules, htm,
    pdf: 24 requests for 6 packages) and the run never stopped."""
    mapping = fixture_url_map()
    for url in list(mapping):
        if "/packages/" in url:
            mapping[url] = _status(url, 429)
    for pid in ("GAO-03-101", "GAO-03-104", "GAO-03-105", "GAO-03-106",
                "GAO-04-201", "GAO-04-202"):
        url = gao._keyed(gao._summary_url(f"GAOREPORTS-{pid}"), KEY)
        mapping[url] = _status(url, 429)
    fetcher = make_fetcher(mapping)
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=fetcher, backoff_seconds=0.0) == 1
    package_requests = [u for u in fetcher.fetched_urls if "/packages/" in u]
    assert len(package_requests) == 3
    assert all("/summary" in u for u in package_requests)


def test_429_retry_succeeds_and_resets_the_backoff(tmp_path, sleeps):
    mapping = fixture_url_map()
    p2003 = gao._keyed(gao._published_url("2003-01-01", "2003-12-31"), KEY)
    p2004 = gao._keyed(gao._published_url("2004-01-01", "2004-12-31"), KEY)
    mapping[p2003] = [_status(p2003, 429), mapping[p2003]]
    mapping[p2004] = [_status(p2004, 429), mapping[p2004]]
    out = private_dir(tmp_path)
    fetcher = make_fetcher(mapping, cls=SequenceFetcher)
    assert run_into(out, fetcher=fetcher, backoff_seconds=2.0, max_429=2) == 0
    assert sleeps == [2.0, 2.0]  # the success in between reset the count
    assert len(read_manifest(out / "draft_manifest.jsonl")) == 4


@pytest.mark.parametrize("status", [401, 403])
def test_refused_key_stops_with_exit_2(tmp_path, sleeps, status):
    mapping = fixture_url_map()
    p2003 = gao._keyed(gao._published_url("2003-01-01", "2003-12-31"), KEY)
    mapping[p2003] = _status(p2003, status)
    fetcher = make_fetcher(mapping)
    assert run_into(private_dir(tmp_path), fetcher=fetcher) == 2
    assert fetcher.fetched_urls == [p2003]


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
    {"until": "2022-11-15"},                 # outside era_from_date's band
    {"max_429": 0},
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


@pytest.mark.parametrize("edit,detail", [
    # A back-matter heading after the first page runs to the end of the text.
    (lambda text: text.replace("\f", "\fRelated GAO Products\n\n", 1), "cleaning removed"),
    (lambda text: "Bibliography\n\n" + text, "cleaning left no text"),
], ids=["most-words-removed", "nothing-left"])
def test_an_over_cleaned_report_is_refused_and_the_run_exits_1(tmp_path, edit, detail):
    """Over-cleaning guard (the shared acquisition_core.over_cleaning): a
    report whose cleaning removes more than 40% of its extracted words, or
    all of them, has more likely lost body prose than shed that much
    furniture. It is skipped as over-cleaned, the other reports are still
    written, and the run exits 1."""
    mapping = fixture_url_map()
    pid = "GAOREPORTS-GAO-03-106"
    url = gao._keyed(f"{API}/packages/{pid}/htm", KEY)
    mapping[url] = _text(url, _pre_html(edit(
        _wrapped_report("GAO-03-106", "Sprocket Loans", "sprocket", 6))))
    out = private_dir(tmp_path)
    report = out / "summary.json"
    assert run_into(out, fetcher=make_fetcher(mapping), out=str(report)) == 1
    [skip] = [s for s in json.loads(report.read_text(encoding="utf-8"))["skip_log"]
              if pid in s["url"]]
    assert skip["reason"] == "over-cleaned"
    assert skip["detail"].startswith(detail)
    assert sorted(e["source_id"] for e in read_manifest(out / "draft_manifest.jsonl")) == [
        "GAOREPORTS-GAO-03-101", "GAOREPORTS-GAO-04-201", "GAOREPORTS-GAO-04-202"]


def test_lost_report_body_is_refused_though_the_appendix_stays(tmp_path, capsys):
    """Structural guard (the shared over_cleaning, given the report body): a
    back-matter heading read above the letter took the whole letter, while
    the long methodology appendix after it stayed, so cleaning removed under
    40% of the words and the report was written. No substantive paragraph of
    the body (the text before the first appendix) survives, so it is
    refused. Without --out the run still names it and its loss on stderr,
    and points to no skip log."""
    pid = "GAOREPORTS-GAO-03-106"
    mapping = fixture_url_map()
    url = gao._keyed(f"{API}/packages/{pid}/htm", KEY)
    mapping[url] = _text(url, _pre_html("\n".join([
        "Related GAO Products", "", *_wrap(_paragraphs("sprocket", 6)),
        "Appendix I: Objectives, Scope, and Methodology", "", *_wrap(_method_paragraphs(14)),
    ])))
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=make_fetcher(mapping)) == 1
    err = capsys.readouterr().err
    assert "1 report(s) refused as over-cleaned" in err
    [line] = [ln for ln in err.splitlines() if f"{API}/packages/{pid}/htm:" in ln]
    assert "(back_matter " in line
    assert line.endswith("and left no substantive paragraph of the report body")
    assert "skip log" not in err
    assert pid not in {e["source_id"] for e in read_manifest(out / "draft_manifest.jsonl")}


def test_capped_rerun_checks_a_standing_refusal_again(tmp_path, capsys):
    """Confirmation review, P1: with --max-items 1 the first report was
    refused as over-cleaned and the second filled the target (exit 1). The
    identical rerun found the target met, made no request and exited 0, and
    its --out summary replaced the first with an empty skip log. A refusal
    is kept in the output directory and checked again by every later run,
    whatever its caps: refused again, the run names it and exits 1; once the
    guard passes it, the refusal clears."""
    pid = "GAOREPORTS-GAO-03-101"
    mapping = fixture_url_map()
    url = gao._keyed(f"{API}/packages/{pid}/htm", KEY)
    mapping[url] = _text(url, _pre_html(
        "Bibliography\n\n" + _wrapped_report("GAO-03-101", "Widget Grants", "widget", 6)))
    out = private_dir(tmp_path)
    assert run_into(out, fetcher=make_fetcher(mapping), max_items=1) == 1
    assert [e["source_id"] for e in read_manifest(out / "draft_manifest.jsonl")] == [
        "GAOREPORTS-GAO-03-106"]
    capsys.readouterr()

    rerun = make_fetcher(mapping)
    report = out / "summary.json"
    assert run_into(out, fetcher=rerun, max_items=1, out=str(report)) == 1
    assert url in rerun.fetched_urls
    skips = json.loads(report.read_text(encoding="utf-8"))["skip_log"]
    assert [(s["reason"], s["url"]) for s in skips] == [
        ("over-cleaned", f"{API}/packages/{pid}/htm")]
    assert f"{API}/packages/{pid}/htm: cleaning left no text" in capsys.readouterr().err

    # Once the guard passes the report, the refusal clears for good.
    assert run_into(out, max_items=1) == 0
    last = make_fetcher()
    assert run_into(out, fetcher=last, max_items=1) == 0
    assert last.fetched_urls == []


def test_cli_defaults_and_required_flag():
    with pytest.raises(SystemExit):
        gao.build_arg_parser().parse_args([])
    args = gao.build_arg_parser().parse_args(["--impostor-for", "x"])
    assert (args.register, args.persona, args.consent_status, args.era) == (
        "policy_analysis", "gao", "public_record", "pre_chatgpt")
    assert (args.since, args.until) == ("1990-01-01", "2008-12-31")
    assert (args.max_429, args.backoff_seconds) == (3, 30.0)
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
    # policy_analysis is a registered register: no errors and no warnings.
    assert [i for i in report["issues"]
            if i.get("severity") in ("error", "warning")] == []
