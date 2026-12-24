#!/usr/bin/env python3
"""Attachments that are not comments, by their form. Every text here is invented.

Each kind copies the layout of a document a pilot run wrongly collected, next to a
genuine comment that shares the layout's vocabulary and must be kept.
"""

from __future__ import annotations

import json

import pytest

import acquire_mirrulations as mr  # type: ignore
from conftest import read_manifest
from test_acquire_mirrulations import make_args

DOCKET = "EXA-2018-0042"
PREFIX = f"derived-data/EXA/{DOCKET}"

BODY = "\n\n".join([
    "The lantern standard would require every harbor to replace its lamps within "
    "one year of the final rule. Our members operate forty harbors, and most of "
    "them replaced their lamps two winters ago at a cost they are still paying.",
    "We ask the agency to allow five years instead. A longer schedule would let a "
    "harbor retire each lamp at the end of its useful life, and it would spare "
    "small ports from borrowing twice for the same equipment.",
    "The proposed rule also counts a lamp as failed when a single lens is cracked. "
    "A cracked lens does not dim the light by any amount a pilot can notice, so "
    "the count should rest on measured brightness and not on a visual check.",
]) + "\n"

FAX = ("FACSIMILE TRANSMITTAL\n\nTo: Docket Clerk\nPages: 5 (including cover)\n"
       "(1/5) 10/24/2018 03:55\n\nRe: Lantern standard\n\n" + BODY)
WEB_PAGE = ("Harbor lamps face new rule\n\n" + BODY + "".join(
    f"\n24 Oct 2018\n\nHarbor lamps face new rule\n\nhttps://news.example/harbor-lamps\n\n{n}/4\n"
    for n in range(1, 5)))
PRESS_RELEASE = "FOR IMMEDIATE RELEASE\n\nHarbor group questions lantern standard\n\n" + BODY
JOURNAL = ("Brightness of harbor lamps\n\nA. Example\n\n"
           "Received: 3 March 2016; Accepted: 9 June 2016\n\n" + BODY)
NEWSLETTER = ("The Lamplighter\n\nA quarterly publication of the Example Harbor League\n\n"
              "In This Issue\n\nPresident's Message\n\n" + BODY)
FACT_SHEET = "FACT SHEET\n\nHarbor lamps\n\n" + BODY + "\nFollow us on social media.\n"
OTHER_MEMO = ("MEMORANDUM\n\nTo: Docket EXA-2011-0007\nFrom: Lamp Division\n"
              "Subject: Meeting with harbor operators\n\n" + BODY)
SLIDES = "Lantern standard\n\nAgenda\n\n" + "\n\n".join(
    f"Harbor lamps, part {n}\n\nCost by port\n\nLens and brightness" for n in range(12)) + "\n\nQuestions?\n"

NOT_COMMENTS = {
    "fax": (FAX, "email-wrapper", "fax-cover-fields=fax_page_stamp,pages_including_cover"),
    "web page": (WEB_PAGE, "likely-prior-publication", "signals=printed_web_page"),
    "press release": (PRESS_RELEASE, "likely-prior-publication", "signals=press_release"),
    "journal": (JOURNAL, "likely-prior-publication", "signals=journal_review_dates"),
    "journal, one date": (JOURNAL.replace("Received: 3 March 2016; Accepted: 9 June 2016",
                                          "(received for review March 3, 2016)"),
                          "likely-prior-publication", "signals=journal_review_dates"),
    "newsletter": (NEWSLETTER, "likely-prior-publication", "signals=newsletter"),
    "fact sheet": (FACT_SHEET, "likely-prior-publication", "signals=fact_sheet"),
    "memo": (OTHER_MEMO, "likely-prior-publication", "signals=memo_to_another_docket"),
    "slides": (SLIDES, "likely-prior-publication", "signals=slide_deck"),
}

COMMENTS = {
    "letterhead with a fax number": (
        "Example Harbor League\nPhone: 555-0100  Fax: 555-0101\n\nDear Docket Clerk:\n\n" + BODY),
    "letter citing links": "Dear Docket Clerk:\n\n" + BODY + "".join(
        f"\nSee https://ports.example/study-{n}\n" for n in range(5)),
    "letter with page counters": "Dear Docket Clerk:\n\n" + BODY + "\n1/3\n\n2/3\n\n3/3\n",
    "letter with page counters and links": "Dear Docket Clerk:\n\n" + BODY + "".join(
        f"\nSee https://ports.example/study-{n}\n\n{n}/3\n" for n in range(1, 4)),
    "comment whose paragraphs end in note numbers": (
        BODY.replace(".\n", ".9\n") + "\nQuestions?\n\nCall the league office.\n\nThank you\n"),
    "letter made of bullets": "Dear Docket Clerk:\n\nQuestions?\n\n" + "\n\n".join(
        f"\u2022 Lamp {n} should be judged by its measured brightness" for n in range(20)),
    "letter about a press release": (
        "Dear Docket Clerk:\n\nThe agency's press release of May 3 announced the proposed rule.\n\n" + BODY),
    "letter with a received stamp": "Received May 3, 2018\n\nDear Docket Clerk:\n\n" + BODY,
    "letter with a received-for-review stamp": (
        "Received for review: May 3, 2018\n\nDear Docket Clerk:\n\n" + BODY),
    "letter about comments received for review": (
        "Dear Docket Clerk:\n\nWe ask that every comment received for review be made public.\n\n" + BODY),
    "letter from an editor": "Pat Example\nEditor: The Lamplighter\n\nDear Docket Clerk:\n\n" + BODY,
    "letter about a fact sheet": (
        "Dear Docket Clerk:\n\nYour fact sheet lists the lamps the proposed rule covers.\n\n" + BODY
        + "\nVisit our website for the full survey.\n"),
    "memo to this docket": (
        f"MEMORANDUM\n\nTo: Docket {DOCKET}\nFrom: Example Harbor League\n"
        "Subject: Comments, with reference to EXA-2011-0007\n\n" + BODY),
    "memo with its docket printed in en dashes": (
        "MEMORANDUM\n\nTo: Docket " + DOCKET.replace("-", "\u2013") + "\nFrom: Example Harbor League\n"
        "Subject: Comments, with reference to EXA-2011-0007\n\n" + BODY),
    "memo with its docket glued to a dash": (
        f"MEMORANDUM\n\nTo: Docket Clerk\nSUBJECT: COMMENTS\u2014{DOCKET}\n\n" + BODY),
    "letter citing another docket": (
        "Dear Docket Clerk:\n\nWe raised this in docket EXA-2011-0007 as well.\n\n" + BODY),
    "letter with an outline": "Dear Docket Clerk:\n\nOutline\n\n" + BODY,
}


def collect(tmp_path, texts, **overrides):
    keys = {name: f"{PREFIX}/derived/comments_extracted_text/c{i}_extracted.txt" for i, name in enumerate(texts)}
    out_dir = tmp_path / "ai-prose-baselines-private" / "run"
    args = make_args(**{"prefixes": [PREFIX], "output_dir": str(out_dir), "emit_manifest": str(out_dir / "d.jsonl"),
                        "out": str(tmp_path / "summary.json"), "min_words": 20, **overrides})
    rc = mr.run(args, store=mr.FixtureObjectStore({keys[n]: t.encode() for n, t in texts.items()}))
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    kept = {e["source"] for e in read_manifest(out_dir / "d.jsonl")}
    return rc, {name for name, key in keys.items() if key in kept}, {
        name: (s["reason"], s["detail"]) for s in summary["skip_log"] for name, key in keys.items() if s["url"] == key}


def test_only_the_comments_are_collected(tmp_path):
    texts = {**{name: case[0] for name, case in NOT_COMMENTS.items()}, **COMMENTS}
    rc, kept, skipped = collect(tmp_path, texts)
    assert rc == 0
    assert kept == set(COMMENTS)
    assert skipped == {name: (reason, detail) for name, (_, reason, detail) in NOT_COMMENTS.items()}


@pytest.mark.parametrize("name", NOT_COMMENTS)
def test_the_operator_can_still_keep_them(tmp_path, name):
    _, kept, _ = collect(tmp_path, {name: NOT_COMMENTS[name][0]}, flagged_content="keep")
    assert kept == {name}
