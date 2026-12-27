"""Focused tests for the VP-ARC2 pilot's second acquirer fix round.

1. Mirrulations wrapper filter: regulations.gov web-form cover sheets and
   email-client header blocks ("From: Name <address>" / "Date: ... 4:08 AM").
2. Mirrulations prior-publication filter: attached studies, rosters and
   statutes that carry no comment language, and reports with front matter.
3. Mirrulations text: no NUL or other control characters, no "(cid:N)".
4. Reflow: sentences cut at a PDF page break (double-spaced pdfminer text,
   a capitalised next page, footnotes or furniture between the halves), and
   paragraph_qc that does not count contents, address, contact and
   signature lines as reflow failures.
"""
from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1]
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from setec.core import acquisition_core as ac  # noqa: E402
from setec.surfaces import acquire_govinfo_gaoreports as gao  # noqa: E402
from setec.surfaces import acquire_mirrulations as mr  # noqa: E402

_BODY = (
    "We write to oppose the proposed rule because the agency has not shown that "
    "its cost estimates rest on the record, and the comment period was too short "
    "for the regulated community to respond in full."
)


# ---- 1. wrapper filter ----------------------------------------------


def test_web_form_cover_sheet_is_flagged():
    cover = (
        "As of: December 22, 2010\nReceived: December 15, 2010\n"
        "Status: Pending_Post\nTracking No. 80bb7adf\n"
        "Comments Due: January 20, 2011\nSubmission Type: Web\n\n"
        "Submitter Information\n\nName: Pat Example\n\n" + _BODY
    )
    fields = mr.web_form_cover_fields(cover)
    assert {"tracking_number", "submission_type", "comments_due"} <= set(fields)
    # One stray label is not a cover sheet.
    assert mr.web_form_cover_fields("Comment On: the proposal\n\n" + _BODY) == []


def test_email_client_header_with_a_timed_date_is_flagged():
    bracketed = (
        "From: Pat Example <pat@example.net>\nTo: A-AND-R-DOCKET\n"
        "Date: 8/20/2014 4:08:11 AM\nSubject: Docket comment\n\n" + _BODY
    )
    assert mr.email_wrapper_headers(bracketed) == ["Date", "From", "Subject", "To"]
    timed = "From: Pat Example\nTo: Docket\nDate: 8/20/2014 4:08 PM\n\n" + _BODY
    assert mr.email_wrapper_headers(timed) == ["Date", "From", "To"]
    # An Outlook printout lists its labels first and the values below.
    printout = "From:\nTo:\nSubject:\nDate:\nAttachments:\nPat Example\n\n" + _BODY
    assert mr.email_wrapper_headers(printout) == [
        "Attachments", "Date", "From", "Subject", "To",
    ]


def test_memo_headers_are_still_not_a_wrapper():
    memo = (
        "To: Docket Operations\nFrom: Example Association\nDate: June 2, 2014\n"
        "Subject: Comments on the proposal\n\n" + _BODY
    )
    assert mr.email_wrapper_headers(memo) == []
    assert mr.web_form_cover_fields(memo) == []
    # A memo that lists its attachments gives each label a value.
    listed = memo.replace("Subject:", "Attachments: Table 1\nSubject:", 1)
    assert mr.email_wrapper_headers(listed) == []
    # Counsel's address on the memo's From line does not make it an email.
    counsel = memo.replace("Example Association", "Jane Counsel <jane@law.example>", 1)
    assert mr.email_wrapper_headers(counsel) == []


# ---- 2. prior-publication filter -------------------------------------


def test_attachment_with_no_comment_language_is_a_prior_publication():
    roster = "Last\n\nFirst\n\n" + "\n".join(f"Name Person{i}" for i in range(300))
    assert mr.prior_publication_signals(roster) == ["no_comment_language"]
    study = (
        "Wildlife Strikes to Civil Aircraft in the United States\n\n"
        + "Strikes rose each year of the study period as traffic grew. " * 40
    )
    assert mr.prior_publication_signals(study) == ["no_comment_language"]
    # Too few words to judge: left to the word floor and the cleaning guard.
    assert mr.prior_publication_signals("".join(f"{n}\n" for n in range(300))) == []


def test_report_front_matter_counts_toward_prior_publication():
    report = (
        "The Economic Impact of a National Carbon Fee\n\nPrepared by Example Models, Inc.\n\n"
        "Executive Summary\n\n"
        + "A carbon fee would change regulation of power plants (Smith et al. 2012). " * 6
    )
    assert mr.prior_publication_signals(report) == [
        "article_type", "et_al_citations", "prepared_by",
    ]


def test_comment_letter_is_not_a_prior_publication():
    letter = "Dear Administrator:\n\n" + _BODY + "\n\nReferences\n\nSmith (2012).\n"
    assert mr.prior_publication_signals(letter) == []
    # A letter that cites studies but never names the docket in its opening
    # still speaks to the proposal, so one signal is not enough.
    essay = "My Views\n\n" + _BODY + " See Smith et al. 2012." * 5
    assert mr.prior_publication_signals(essay) == []


# ---- 3. control characters --------------------------------------------


def test_extracted_text_loses_nul_and_unmapped_glyphs():
    raw = "The rule\x00 would cost (cid:9)more\x07 than\tit saves.\f\nNext page."
    assert mr.clean_extracted_text(raw) == "The rule would cost more than\tit saves.\f\nNext page."


def test_extract_one_strips_nul_bytes_before_the_receipt():
    key = (
        "derived-data/EPA/EPA-HQ-OAR-2013-0602/mirrulations/extracted_txt/"
        "comments_extracted_text/pdfminer/EPA-HQ-OAR-2013-0602-1_attachment_1_extracted.txt"
    )
    store = mr.FixtureObjectStore({key: ("Comment\x00 text " * 40).encode("utf-8")})
    options = mr.ProcessOptions.__new__(mr.ProcessOptions)
    options.metadata_mode = "off"
    options.author = None
    item = mr.ItemMeta(locator=key, title="t")
    text, _title, _author, _date = mr.extract_one(item, options, store)
    assert "\x00" not in text and text.startswith("Comment text")


# ---- 4. reflow at page breaks and paragraph_qc ------------------------


def test_reflow_reads_double_spaced_pdfminer_text_as_wrapped_lines():
    lines = [
        "The proposed rules attempt to address the criticism that listing decisions",
        "rest on long-term modelling, and in recent years climate change has been",
        "used as a factor in listing populations as threatened, including wolverines",
        "and Arctic bearded seals",
        "(Erignathus barbatus). Projections showed significant impacts to the habitat",
        "of the species, and households with citizen parents received Supplemental",
        "Nutrition Assistance Program benefits at a higher rate than the others did.",
        "Page 4 of 9",
        "\fA second paragraph opens after the page break and runs over two lines of",
        "the page before it ends.",
    ]
    text = " \n\n".join(lines) + " \n"
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        " ".join(lines[:7]),
        " ".join(lines[8:]).lstrip("\f"),
    ]


def test_reflow_keeps_single_spaced_blank_line_paragraphs_apart():
    """Ordinary text (wrapped paragraphs, one blank line between) is not
    read as double-spaced."""
    paragraphs = [
        "Paragraph one argues a point at some length so that it wraps over several "
        "lines of the page and then ends.",
        "Paragraph two takes up the next point and also wraps over more than one "
        "line before it ends.",
    ] * 4
    import textwrap
    text = "\n\n".join("\n".join(textwrap.wrap(p, 72)) for p in paragraphs)
    assert ac.reflow_hard_wraps(text).split("\n\n") == paragraphs


def test_reflow_bridges_a_page_break_to_a_capitalised_continuation():
    text = (
        "The surveys were designed to obtain the views of program officials on the\n"
        "costs of compliance, and they covered the agencies that held the\n"
        "\n"
        "Defense contracts in fiscal year 2004 and reported on them.\n"
        "\n"
        "Background\n"
        "\n"
        "The program began in 1998.\n"
    )
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        "The surveys were designed to obtain the views of program officials on the "
        "costs of compliance, and they covered the agencies that held the Defense "
        "contracts in fiscal year 2004 and reported on them.",
        "Background",
        "The program began in 1998.",
    ]


def test_reflow_does_not_bridge_into_a_heading_or_from_a_title():
    text = (
        "Recommendations for Executive Action and Agency Comments and Our Evaluation\n"
        "\n"
        "Education concurred with our findings and agreed to act on them soon.\n"
        "\n"
        "Officials said that states would need more time to report on the\n"
        "requirements, which several states had not yet met in full for teachers\n"
        "\n"
        "Background\n"
        "\n"
        "Teachers must hold a degree.\n"
    )
    assert ac.reflow_hard_wraps(text).split("\n\n")[:2] == [
        "Recommendations for Executive Action and Agency Comments and Our Evaluation",
        "Education concurred with our findings and agreed to act on them soon.",
    ]
    assert "Background" in ac.reflow_hard_wraps(text).split("\n\n")


def test_reflow_moves_footnotes_and_furniture_out_of_a_cut_sentence():
    text = (
        "The agency explained that exclusions are never required, and to the extent\n"
        "that the proposed rule would bar them it departs from the settled reading\n"
        "\n"
        "32 The basis for determinations applies to both Secretaries.\n"
        "\n"
        "33 Id.\n"
        "\n"
        "NATO UNCLASSIFIED\n"
        "\n"
        "of the statute that the courts have adopted for thirty years.\n"
    )
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        "The agency explained that exclusions are never required, and to the extent "
        "that the proposed rule would bar them it departs from the settled reading "
        "of the statute that the courts have adopted for thirty years.",
        "32 The basis for determinations applies to both Secretaries.",
        "33 Id.",
        "NATO UNCLASSIFIED",
    ]


def test_reflow_keeps_list_items_between_the_lines_around_them():
    blocks = [
        "Please follow these two instructions when you arrive at the public loading dock",
        "- No service on holidays",
        "- No overnight idling",
        "The gate will reopen at six every morning.",
    ]
    for marks in (("- ", "- "), ("• ", "• "), ("1. ", "2. "), ("(a) ", "(b) ")):
        listed = [blocks[0], *(m + b[2:] for m, b in zip(marks, blocks[1:3])), blocks[3]]
        assert ac.reflow_hard_wraps("\n\n".join(listed) + "\n").split("\n\n") == listed


def test_reflow_leaves_a_terminated_paragraph_before_footnotes_alone():
    text = (
        "The rule takes effect in 2020 and applies to every covered plan sponsor.\n"
        "\n"
        "4 See the preamble.\n"
        "\n"
        "Commenters raised three concerns about the transition period.\n"
    )
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        "The rule takes effect in 2020 and applies to every covered plan sponsor.",
        "4 See the preamble.",
        "Commenters raised three concerns about the transition period.",
    ]


def test_paragraph_qc_does_not_count_contents_address_contact_or_signoff_lines():
    text = "\n\n".join([
        "Example Association",
        "100 Main Street, Suite 200",
        "Springfield, IL 62701",
        "Phone 217-555-0100 | info@example.org",
        "Introduction and Summary .................................. 1",
        "We oppose the proposed rule because it would raise costs.",
        "Sincerely,",
        "Sent: Monday, June 2, 2014 9:14 AM",
        "A prose paragraph that a page break cut in the middle of the",
        "§",
    ])
    qc = ac.paragraph_qc(text)
    assert qc["non_prose"] == 7
    assert qc["without_terminal_punctuation"] == 1
    assert qc["body_paragraphs"] == 2
    assert qc["headings"] == 1


def test_gao_page_footer_with_ocr_spaced_report_number_is_furniture():
    assert gao._PAGE_FOOTER_RE.match("Page 14 GAO- 01- 18 Defense Logistics")
    assert gao._PAGE_FOOTER_RE.match("Page 14 GAO-01-18 Defense Logistics")
