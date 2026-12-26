#!/usr/bin/env python3
"""Tests for zero_shot_provenance_read (vendored arXiv:2611.26216 prompts, no verdict).

Protects: the prompt sent is the vendored paper text (an external contract the read's meaning
depends on), parsing of the paper's plain-text answer format (including a reproduced bug where the
last evidence item swallowed the reasoning section), the quote check against the target, the
self-assessment refusal, refusal/format-drift handling, and the Anthropic path sending the
system/user split unchanged."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import types
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import zero_shot_provenance_read as zsp  # type: ignore

TARGET = (
    "The lighthouse keeper had not spoken to anyone for eleven days when the supply boat came "
    "round the point. He watched it from the gallery, counting the strokes of the oars, and found "
    "that he had forgotten how a voice sounded across water. The boatman shouted something about "
    "the weather and the price of paraffin, and the keeper answered in a croak that surprised them "
    "both. Later, unpacking the tins on the kitchen table, he caught himself rehearsing the next "
    "conversation, which would not come for another fortnight.\n"
)

IDEAS_PROSE_ANSWER = """PART 1: IDEAS

KEY IDEAS:
1. IDEA: An isolated keeper loses the habit of speech. LEANS: human STRENGTH: medium QUOTE: "had forgotten how a voice sounded across water" WHY: a particular, unexplained detail.
2. IDEA: The ending withholds a moral. LEANS: Human STRENGTH: Low QUOTE: “rehearsing the next conversation”
QUOTE: "the price of paraffin" WHY: no theme is spelled out.

REASONING (IDEAS):
The ideas are concrete.

DECISIVE FACTOR(S) (IDEAS):
No stated moral.

ideas_ai_share: 0.2
ideas_prediction: human-leaning

PART 2: PROSE

KEY OBSERVATIONS:
1. OBSERVATION: A tidy close. LEANS: ai STRENGTH: low QUOTE: "a croak that surprised them both [...] tins on the kitchen table" QUOTE: "words the text never uses" WHY: neat final beat.

REASONING (PROSE):
Mostly plain.

DECISIVE FACTOR(S) (PROSE):
Unshowy rhythm.

prose_ai_share: 0.65
prose_prediction: ai-leaning
"""

WHICH_MODEL_ANSWER = """KEY OBSERVATIONS:
1. OBSERVATION: A quiet ending. POINTS TO: Claude Opus 5.5 STRENGTH: medium QUOTE: "which would not come for another fortnight" WHY: ends quietly.

REASONING:
Quiet ending.

DECISIVE FACTOR(S):
The close.

confidence: 0.4
model: Anthropic, Claude Opus, Claude Opus 5.5
"""

# sha256 of the two wired templates as published upstream (github.com/denizbt/unmasking_authors,
# prompts/ at 75f4f48). An external contract: the read means "the paper's prompt" only while the
# vendored bytes are the paper's.
UPSTREAM_SHA256 = {
    "RQ1/joint.txt": "5b1a207238cbf887ba9baef4cc2dab24d61b704ef3646dd5d481c25ec26c9d93",
    "RQ2/holistic.txt": "236e039463bfa700ae576bd66aaf813b8bfc2faab08a5dd274f5d98b16a7836d",
}


def _run(tmp_path: Path, answer: str | None, *extra: str,
         target_text: str = TARGET) -> tuple[int, dict]:
    target = tmp_path / "target.txt"
    target.write_text(target_text, encoding="utf-8")
    args = [str(target), "--json", *extra]
    if answer is not None:
        resp = tmp_path / "answer.txt"
        resp.write_text(answer, encoding="utf-8")
        args += ["--response", str(resp)]
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = zsp.main(args)
    return code, json.loads(buf.getvalue())


@pytest.mark.parametrize("task", sorted(zsp.TASKS))
def test_wired_templates_are_the_upstream_bytes(task):
    rel = zsp.TASKS[task]
    raw = (zsp.prompts_root() / rel).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == UPSTREAM_SHA256[rel]
    assert zsp.render_prompt(task, "x")["sha256"] == UPSTREAM_SHA256[rel]


def test_rendered_prompt_is_the_vendored_paper_text():
    msgs = zsp.render_prompt("ideas-prose", "BODY OF TEXT")
    assert msgs["system"].startswith("TASK: Judge two separate things")
    assert "===== " not in msgs["system"] + msgs["user"]
    assert msgs["user"] == "<text>\nBODY OF TEXT\n</text>"
    which = zsp.render_prompt("which-model", "BODY OF TEXT")
    assert which["user"] == "BODY OF TEXT"
    assert which["system"].startswith("TASK: Judge which AI language model wrote")


def test_vendored_license_travels_with_prompts():
    lic = (zsp.prompts_root() / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in lic and "Deniz BT" in lic


def test_ideas_prose_answer_is_parsed_without_a_verdict(tmp_path):
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "gpt-6.1-sol",
                     "--generator-lab", "anthropic")
    assert code == 0 and env["available"] is True
    r = env["results"]
    assert (r["ideas"]["ai_share"], r["ideas"]["reader_label"]) == (0.2, "human-leaning")
    assert (r["prose"]["ai_share"], r["prose"]["reader_label"]) == (0.65, "ai-leaning")
    assert r["reader"]["lab"] == "openai"
    assert r["prompt"]["template"] == "RQ1/joint.txt"
    second = r["ideas"]["evidence"][1]
    assert second["leans"] == "human" and second["strength"] == "low"
    assert second["quotes"] == ["rehearsing the next conversation", "the price of paraffin"]
    # Reproduced bug: the last item's WHY must not absorb the reasoning section after it.
    assert second["why"] == "no theme is spelled out."
    assert r["ideas"]["reasoning"] == "The ideas are concrete."
    assert r["ideas"]["decisive_factors"] == "No stated moral."
    assert "verdict" not in json.dumps(r).lower()
    assert env["claim_license"]["does_not_license"]


def test_quote_check_flags_quotes_missing_from_target(tmp_path):
    _, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "gpt-6.1-sol")
    qc = env["results"]["quote_check"]
    assert (qc["n_quotes"], qc["n_found"]) == (5, 4)
    obs = env["results"]["prose"]["evidence"][0]
    assert obs["quotes_found"] == [True, False]  # ellipsis fragments found; invented one not
    assert any("do not occur in the target" in w for w in env["warnings"])


def test_which_model_names_lab(tmp_path):
    code, env = _run(tmp_path, WHICH_MODEL_ANSWER, "--task", "which-model",
                     "--reader-model", "gemini-4-argon", "--generator-lab", "openai")
    assert code == 0
    r = env["results"]
    assert r["lab_named"] == "anthropic" and r["confidence"] == 0.4
    assert r["reader"]["lab"] == "google"
    assert r["quote_check"]["found_rate"] == 1.0


@pytest.mark.parametrize("reader_model, extra", [
    ("claude-fable-5-2", []),         # same lab as the generator
    ("mystery-model", []),            # lab unknown: cannot be shown to differ
    ("mystery-model", ["--reader-lab", "anthropic"]),
])
def test_self_assessment_is_refused(tmp_path, reader_model, extra):
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", reader_model,
                     "--generator-lab", "Anthropic", *extra)
    assert code == 3
    assert env["available"] is False and env["reason_category"] == "policy_refused"


def test_named_reader_lab_from_another_family_is_allowed(tmp_path):
    code, _ = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "mystery-model",
                   "--reader-lab", "openai", "--generator-lab", "anthropic")
    assert code == 0


@pytest.mark.parametrize("answer", [
    "I can't help identify who wrote this.",
    IDEAS_PROSE_ANSWER.replace("prose_ai_share: 0.65", "prose_ai_share: 1.4"),
    IDEAS_PROSE_ANSWER.replace("ideas_prediction: human-leaning", "ideas_prediction: probably"),
])
def test_refusal_or_format_drift_is_unavailable(tmp_path, answer):
    code, env = _run(tmp_path, answer, "--reader-model", "gpt-6.1-sol")
    assert code == 3
    assert env["available"] is False and env["reason_category"] == "bad_input"


def test_too_short_target_is_refused(tmp_path):
    target = tmp_path / "t.txt"
    target.write_text("Too short to read.", encoding="utf-8")
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = zsp.main([str(target), "--json", "--response", str(target)])
    assert code == 3 and json.loads(buf.getvalue())["reason_category"] == "text_too_short"


def test_anthropic_reader_gets_the_paper_prompt_as_plain_text(tmp_path, monkeypatch):
    sent = {}

    class _Messages:
        def create(self, **kw):
            sent.update(kw)
            block = types.SimpleNamespace(type="text", text=IDEAS_PROSE_ANSWER)
            return types.SimpleNamespace(content=[block], stop_reason="end_turn")

    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda: types.SimpleNamespace(messages=_Messages())
    monkeypatch.setitem(sys.modules, "anthropic", fake)
    monkeypatch.delenv("setec_hermetic_backend", raising=False)

    code, env = _run(tmp_path, None, "--reader", "anthropic", "--reader-model",
                     "claude-fable-5-2", "--generator-lab", "openai")
    assert code == 0
    expected = zsp.render_prompt("ideas-prose", TARGET)
    assert sent["system"] == expected["system"]
    assert sent["messages"] == [{"role": "user", "content": expected["user"]}]
    assert env["results"]["reader"] == {"kind": "anthropic", "model": "claude-fable-5-2",
                                        "lab": "anthropic"}
    assert env["results"]["prose"]["ai_share"] == 0.65


def test_api_reader_needs_a_model(tmp_path):
    code, env = _run(tmp_path, None, "--reader", "anthropic")
    assert code == 3 and env["reason_category"] == "bad_input"


# ---- review fixes (PR #872 cross-vendor review) ----

@pytest.mark.parametrize("family", ["claude", "Fable", "anthropic"])
def test_generator_lab_accepts_model_family_names(tmp_path, family):
    # Reproduced bug: "--generator-lab claude" never matched the reader's canonical lab, so a
    # same-family reader ran with no refusal.
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "claude-opus-5-5",
                     "--generator-lab", family)
    assert code == 3
    assert env["available"] is False and env["reason_category"] == "policy_refused"


def test_unknown_generator_lab_is_an_error(tmp_path):
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "gpt-6.2-astra",
                     "--generator-lab", "acme-writer")
    assert code == 3
    assert env["available"] is False and env["reason_category"] == "bad_input"


@pytest.mark.parametrize("value", ["1e-3", "1/2", "0.2 or so"])
def test_share_must_be_a_whole_decimal(tmp_path, value):
    # Reproduced bug: a prefix match read "1e-3" as 1.0.
    answer = IDEAS_PROSE_ANSWER.replace("ideas_ai_share: 0.2", f"ideas_ai_share: {value}")
    code, env = _run(tmp_path, answer, "--reader-model", "gpt-6.1-sol")
    assert code == 3
    assert env["available"] is False and env["reason_category"] == "bad_input"


@pytest.mark.parametrize("quote,ok", [
    ("a croak that surprised them both [...] tins on the kitchen table", True),
    ("tins on the kitchen table [...] a croak that surprised them both", False),  # reversed
    ("came round the point ... came round the point", False),                    # repeated
])
def test_ellipsis_fragments_must_appear_in_order(quote, ok):
    assert zsp.quote_in_text(quote, zsp._norm(TARGET)) is ok


def test_target_with_placeholder_text_reaches_reader_unchanged():
    doc = TARGET + "A note in the margin reads {document} and {doc}.\n"
    user = zsp.render_prompt("ideas-prose", doc)["user"]
    assert doc in user and user.count("A note in the margin") == 1


def test_curly_edge_marks_do_not_hide_a_quote():
    assert zsp.quote_in_text("“The road was closed”", zsp._norm("The road was closed."))


# ---- RV-1 review fixes ----

def test_saved_answer_is_unverified_unless_attested(tmp_path):
    # Reproduced finding: a saved answer replayed against an unrelated target came back with the
    # same prompt metadata as the original, as if that prompt had produced it.
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "gpt-6.1-sol")
    assert code == 0 and env["results"]["prompt"]["provenance"] == "unverified"
    assert any("not attested" in w for w in env["warnings"])

    rendered = zsp.render_prompt("ideas-prose", TARGET)["rendered_sha256"]
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "gpt-6.1-sol",
                     "--prompt-sha256", rendered)
    # A matching checksum is the operator's word, not proof of where the answer came from.
    assert code == 0 and env["results"]["prompt"]["provenance"] == "operator_attested"
    assert any("origin itself is unverified" in w for w in env["warnings"])

    other = zsp.render_prompt("ideas-prose", TARGET + "An unrelated line.\n")["rendered_sha256"]
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "gpt-6.1-sol",
                     "--prompt-sha256", other)
    assert code == 3 and env["reason_category"] == "bad_input"


def test_live_backend_lab_cannot_be_overridden(tmp_path, monkeypatch):
    # Reproduced finding: --reader-lab openai let an Anthropic reader grade Anthropic text.
    called = []
    monkeypatch.setattr(zsp, "run_reader", lambda *a, **k: called.append(1))
    code, env = _run(tmp_path, None, "--reader", "anthropic", "--reader-model", "claude-opus-5-5",
                     "--reader-lab", "openai", "--generator-lab", "anthropic")
    assert code == 3 and env["reason_category"] == "bad_input" and not called
    code, env = _run(tmp_path, None, "--reader", "anthropic", "--reader-model", "claude-opus-5-5",
                     "--generator-lab", "anthropic")
    assert code == 3 and env["reason_category"] == "policy_refused" and not called


# ---- VP-QUOTE-1: quote check by words, field order for metadata ----
# Guessing where a quotation ends failed five review rounds: the answer format uses the same
# marks and field names for quoted text and for structure. Now every field name in an answer is
# structure (targets that contain one skip the quote check), fields must follow the prompt's
# order so an invented field cannot set metadata, and quotes are compared as words in order.

def _one(value: str, head: str = "OBSERVATION: x. LEANS: human STRENGTH: low ") -> dict:
    item, = zsp._parse_items(f"{head}QUOTE: {value}", "OBSERVATION")
    return item


@pytest.mark.parametrize("value, quotes, why", [
    # Real answers: quotes that begin or end in dialogue, with marks merged or dropped.
    ('"He said, "No," and left." WHY: y.', ['He said, "No," and left.'], "y."),
    ('""You look thin," the boatman said" WHY: y.', ['You look thin," the boatman said'], "y."),
    ('"Stop," he said. WHY: y.', ['Stop," he said.'], "y."),
    ("‘the keeper laughed’ WHY: y.", ["the keeper laughed"], "y."),
    ('"a b c"\nQUOTE: "d e f"\nQUOTE: "g h i" WHY: y.', ["a b c", "d e f", "g h i"], "y."),
    ("the road was closed WHY: plain.", ["the road was closed"], "plain."),
])
def test_well_formed_observation_is_read(value, quotes, why):
    item = _one(value)
    assert item["quotes"] == quotes and item["why"] == why
    assert item["leans"] == "human" and item["strength"] == "low"
    assert "quote_notes" not in item


@pytest.mark.parametrize("value", [
    # A field name invented inside a quotation surfaces as a repeated or out-of-order field.
    '"The sign read\nWHY: invented." WHY: real.',
    '"The label said WHY: none." WHY: y.',
    '"The sign read LEANS: ai today." LEANS: human WHY: real.',
    '"The sign read STRENGTH: high today." STRENGTH: low WHY: real.',
])
def test_invented_field_in_a_quote_never_sets_metadata(value):
    item = _one(value)
    assert item["refused"] and item["quotes"] == [] and item["why"] is None
    assert item["strength"] is None and "leans" not in item
    assert "left out of the quote check" in item["quote_notes"][0]


def test_refusal_is_per_observation_and_kept_out_of_the_found_rate():
    block = ('OBSERVATION: a. LEANS: ai STRENGTH: high QUOTE: "it said WHY: no" WHY: real.\n'
             'OBSERVATION: b. LEANS: human STRENGTH: low QUOTE: "We saw" WHY: ok.')
    first, second = zsp._parse_items(block, "OBSERVATION")
    note = first["quote_notes"][0]
    summary, notes = zsp.check_quotes({"evidence": [first, second]}, "Then we saw it.")
    assert first["refused"] and second["quotes"] == ["We saw"]
    assert summary == {"n_quotes": 1, "n_found": 1, "found_rate": 1.0}
    assert notes == [f"item 1: {note}"]


def test_refused_observation_reaches_the_envelope_warnings(tmp_path):
    answer = IDEAS_PROSE_ANSWER.replace(
        "OBSERVATION:", 'OBSERVATION: x. QUOTE: "a line" WHY: z. WHY: again.\nOBSERVATION:', 1)
    assert answer != IDEAS_PROSE_ANSWER
    code, env = _run(tmp_path, answer)
    assert code == 0 and env["available"] is True
    assert env["results"]["prose"]["evidence"][0]["refused"]
    assert any(w.startswith("prose item 1: observation refused") for w in env["warnings"])


def test_many_quote_fields_parse_in_linear_time():
    import time
    start = time.perf_counter()
    zsp._parse_items("OBSERVATION: x. " + "QUOTE: “abc " * 4000, "OBSERVATION")
    zsp._parse_items('OBSERVATION: x. QUOTE: "' + "He said “go” then " * 4000 + 'end." WHY: y.',
                     "OBSERVATION")
    assert time.perf_counter() - start < 1.0


@pytest.mark.parametrize("quote, text, found", [
    # Review 5: an apostrophe is not a word edge, so 'tis matches neither word.
    ("’tis", "The Tissue sample.", False),
    ("’tis", "The artist spoke.", False),
    ("’tis the season", "And ’tis the season.", True),
    # Marks and escapes are removed the same way on both sides, before splitting into words.
    ("don’t", "I don't know.", True),
    ("don\\'t", "I don't know.", True),
    ("don't", "I don\\'t know.", True),
    ('\\"Somebody\'s got to walk on it,\\" he said.', '"Somebody\'s got to walk on it," he said.',
     True),
    ("a 'court.' Plenty", 'a "court." Plenty', True),
    # Only whole words in order count; punctuation is not compared.
    ("the keeper, laughed.", "The keeper laughed.", True),
    ("laughed the keeper", "The keeper laughed.", False),
    ("keep", "The keeper laughed.", False),
    ("ing the door", "Closing the door.", False),  # a cut word is a known false miss
    # Review 6: a combining mark stays in its word, so different words stay different.
    ("I ran", "İran", False),
    ("दिन", "दीन", False),
    ("दीन", "वह दीन था", True),
    # Underscores are removed like marks, in both directions.
    ("the team", "the_team", False),
    ("something", "some_thing", True),
    ("some_thing", "something", True),
])
def test_quote_check_compares_words_in_order(quote, text, found):
    assert zsp.quote_in_text(quote, zsp._norm(text)) is found


def test_invented_quote_label_splits_the_quotation():
    # Review 5 repro. A documented limit: each piece is really in the text, so both count.
    item = _one("‘He wrote ‘yes’ QUOTE: no.’ WHY: y.")
    assert item["quotes"] == ["He wrote ‘yes", "no.’"]
    summary, _ = zsp.check_quotes({"evidence": [item]}, "He wrote yes. Then no.")
    assert summary["n_found"] == 2
    # The joined citation was never verbatim, and is not found as one quote.
    assert not zsp.quote_in_text("He wrote ‘yes’ no", zsp._norm("He wrote yes. Then no."))


@pytest.mark.parametrize("value", [
    # Review 6: a heading invented inside a quote ends the observation before its WHY.
    '"The road was closed\nREASONING about the bridge collapsing." WHY: actual reason.',
    '"The road was closed\nOBSERVATION: the bridge collapsed." WHY: actual reason.',
    # Any observation missing a field the prompt asks for.
    '"The road was closed"',
])
def test_incomplete_observation_is_refused(value):
    first = zsp._parse_items(f"OBSERVATION: x. LEANS: human STRENGTH: low QUOTE: {value}",
                             "OBSERVATION")[0]
    assert first["refused"] and "no WHY: field" in first["refused"]
    assert first["quotes"] == []


def test_observation_without_leans_or_points_to_is_refused():
    item = _one('"the road" WHY: y.', head="OBSERVATION: x. STRENGTH: low ")
    assert item["refused"] and "LEANS or POINTS TO" in item["refused"]


def test_invented_why_replacing_a_missing_why_is_a_known_limit():
    # Review 6 repro, documented: with no real WHY, an invented one inside the quote is read
    # as the WHY. It never happened in 60 real answers.
    item = _one('"The road was closed WHY: the bridge fell."')
    assert item["quotes"] == ["The road was closed"] and item["why"] == 'the bridge fell."'


def test_label_scan_is_fast_on_many_blank_lines():
    import time
    start = time.perf_counter()
    assert zsp._structure_in("text" + "\n" * 20000 + "end") is None
    assert time.perf_counter() - start < 0.5


def test_skipped_quote_check_keeps_refusal_warnings():
    block = ('OBSERVATION: a. LEANS: ai STRENGTH: high QUOTE: "x WHY: no" WHY: real.\n'
             'OBSERVATION: b. LEANS: human STRENGTH: low QUOTE: "We saw" WHY: ok.')
    first, second = zsp._parse_items(block, "OBSERVATION")
    summary, notes = zsp.check_quotes({"evidence": [first, second]}, "We saw it. WHY: none.")
    assert summary["found_rate"] is None
    assert notes[0].startswith("quote check skipped")
    assert any(n.startswith("item 1: observation refused") for n in notes)


@pytest.mark.parametrize("quote", ["...", "“”", "\\'", "…"])
def test_quote_with_no_words_is_not_checked(quote):
    item = {"quotes": [quote, "the keeper"], "why": None}
    summary, notes = zsp.check_quotes({"evidence": [item]}, "The keeper laughed.")
    assert item["quotes_found"] == [None, True]
    assert summary == {"n_quotes": 1, "n_found": 1, "found_rate": 1.0}
    assert any("no words were not checked" in n for n in notes)


@pytest.mark.parametrize("structure", [
    "WHY: because.", "QUOTE: this", "POINTS TO: human", "\nOBSERVATION: one",
    "\n2. IDEA: two", "\nREASONING about it", "\nPART 2 begins",
])
def test_target_holding_answer_structure_skips_the_quote_check(structure):
    item = {"quotes": ["the keeper"], "why": None}
    summary, notes = zsp.check_quotes({"evidence": [item]}, "The keeper laughed. " + structure)
    assert summary == {"n_quotes": 0, "n_found": 0, "found_rate": None}
    assert item["quotes_found"] is None
    assert notes and notes[0].startswith("quote check skipped")


def test_skipped_quote_check_keeps_the_readers_answer(tmp_path):
    code, env = _run(tmp_path, IDEAS_PROSE_ANSWER, "--reader-model", "gpt-6.1-sol",
                     "--generator-lab", "anthropic",
                     target_text=TARGET + "\nThe form said WHY: none.\n")
    assert code == 0 and env["available"] is True
    assert env["results"]["prose"]["ai_share"] == 0.65
    assert any(w.startswith("quote check skipped") for w in env["warnings"])
