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


def _run(tmp_path: Path, answer: str | None, *extra: str) -> tuple[int, dict]:
    target = tmp_path / "target.txt"
    target.write_text(TARGET, encoding="utf-8")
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


def test_field_name_inside_a_quote_is_kept():
    kept = zsp._parse_items(
        'OBSERVATION: x. LEANS: ai STRENGTH: low QUOTE: "The label said WHY: none." WHY: y.',
        "OBSERVATION")
    assert kept[0]["quotes"] == ["The label said WHY: none."] and kept[0]["why"] == "y."
    unclosed, = zsp._parse_items('OBSERVATION: x. QUOTE: "never closes WHY: y.', "OBSERVATION")
    assert unclosed["quotes"] == ["never closes"] and unclosed["why"] == "y."
    assert "never closes" in unclosed["quote_notes"][0]
    # Mixed quote styles (curly open, straight close) are common; the WHY after them must
    # stay its own field.
    mixed = zsp._parse_items(
        'OBSERVATION: x. QUOTE: “The road was closed." WHY: The phrase “road was closed” is '
        'explicit.', "OBSERVATION")
    assert mixed[0]["quotes"] == ["The road was closed."]
    assert mixed[0]["why"] == "The phrase “road was closed” is explicit."


@pytest.mark.parametrize("value, expected", [
    ('“The board read "WHY: wait"”', 'The board read "WHY: wait"'),
    ('"The board read “QUOTE: wait”"', 'The board read “QUOTE: wait”'),
])
def test_nested_quotes_keep_literal_fields_and_stop_before_the_next_quote(value, expected):
    item, = zsp._parse_items(
        f'OBSERVATION: x. QUOTE: {value} QUOTE: "next" WHY: “wait” repeats.', "OBSERVATION")
    assert item["quotes"] == [expected, "next"]
    assert item["why"] == "“wait” repeats."


def test_unquoted_quote_value_still_drops_a_stray_closing_mark():
    item, = zsp._parse_items('OBSERVATION: x. QUOTE: the road was closed” WHY: plain.', "OBSERVATION")
    assert item["quotes"] == ["the road was closed"]


@pytest.mark.parametrize("value, expected", [
    # Dialogue copied exactly inside a cited passage.
    ('""You look thin," the boatman said" WHY: y.', ['"You look thin," the boatman said']),
    ('"He said, "No," and left." WHY: y.', ['He said, "No," and left.']),
    ('“She said, “wait,” and left.” WHY: y.', ['She said, “wait,” and left.']),
    ('"said that,” she replied" WHY: y.', ['said that,” she replied']),
    ('“she replied, "I never did” WHY: y.', ['she replied, "I never did']),
    # Excerpts cut through dialogue, followed by another QUOTE or a quoted WHY (Opus review
    # of PR 888, finding 1).
    ('"He said, "I never did that"\nQUOTE: "The tide turned." WHY: y.',
     ['He said, "I never did that', 'The tide turned.']),
    ('"He said, "I never did that"\nQUOTE: "and I never will," she replied" WHY: y.',
     ['He said, "I never did that', 'and I never will," she replied']),
    ('“She said, “wait”\nQUOTE: “The tide turned.” WHY: y.',
     ['She said, “wait', 'The tide turned.']),
    # Curly open, straight close, wherever the quote sits.
    ('“The road was closed."\nQUOTE: "the tide turned" WHY: y.',
     ['The road was closed.', 'the tide turned']),
    ('"Stop.” WHY: y.', ['Stop.']),
    ('"the keeper laughed". WHY: y.', ['the keeper laughed']),
    # A straight-nested field name stays in the quote.
    ('"The board read "WHY: wait" all day" WHY: y.', ['The board read "WHY: wait" all day']),
    ('"the form had "QUOTE: none" printed on it" WHY: y.',
     ['the form had "QUOTE: none" printed on it']),
    ('”Vägen var stängd” WHY: y.', ['Vägen var stängd']),
])
def test_quotes_with_inner_marks_parse(value, expected):
    item, = zsp._parse_items(f"OBSERVATION: x. QUOTE: {value}", "OBSERVATION")
    assert item["quotes"] == expected and item["why"] == "y."
    assert "quote_notes" not in item


@pytest.mark.parametrize("value, quotes, why", [
    # Text after a quote's closing mark ends at the next field (Opus re-review, finding 1).
    ('"Stop," he said.\nQUOTE: "The tide turned." WHY: y.',
     ['Stop,', 'The tide turned.'], 'y.'),
    ('“Stop,” he said.\nQUOTE: “The tide turned.” WHY: y.',
     ['Stop,', 'The tide turned.'], 'y.'),
    ('"Stop," he said. WHY: the clipped "Stop."', ['Stop,'], 'the clipped "Stop."'),
    ('"the keeper laughed" (para 2)\nQUOTE: "The tide turned." WHY: y.',
     ['the keeper laughed', 'The tide turned.'], 'y.'),
    ('"the keeper laughed" (para 2) WHY: the word "laughed".',
     ['the keeper laughed'], 'the word "laughed".'),
    ('"a b c" (s1)\nQUOTE: "d e f"\nQUOTE: "g h i" WHY: y.', ['a b c', 'd e f', 'g h i'], 'y.'),
    # An unclosed quote stops at a QUOTE that starts the next line (finding 2).
    ('"never closes\nQUOTE: "The tide turned." WHY: y.',
     ['never closes', 'The tide turned.'], 'y.'),
])
def test_text_after_a_closing_mark_stops_at_the_next_field(value, quotes, why):
    item, = zsp._parse_items(f"OBSERVATION: x. QUOTE: {value}", "OBSERVATION")
    assert item["quotes"] == quotes and item["why"] == why
    assert len(item["quote_notes"]) == 1


def test_quoted_why_after_a_cut_excerpt_stays_in_why():
    item, = zsp._parse_items(
        'OBSERVATION: x. QUOTE: "He said, "I never did that" WHY: it leans on "never"',
        "OBSERVATION")
    assert item["quotes"] == ['He said, "I never did that']
    assert item["why"] == 'it leans on "never"'


def test_trailing_text_after_a_quote_is_noted():
    item, = zsp._parse_items(
        'OBSERVATION: x. QUOTE: "the keeper laughed" (opening line) WHY: y.', "OBSERVATION")
    assert item["quotes"] == ["the keeper laughed"] and item["why"] == "y."
    assert "(opening line)" in item["quote_notes"][0]


def test_mangled_quotes_are_still_checked_and_noted(tmp_path):
    # Opus review finding 2: a quote the parser cannot place must still reach the quote check.
    answer = IDEAS_PROSE_ANSWER.replace(
        "OBSERVATION:",
        'OBSERVATION: x. QUOTE: “a sentence the target never contains" QUOTE: '
        '"another invented line WHY: z.\nOBSERVATION:', 1)
    assert answer != IDEAS_PROSE_ANSWER
    code, env = _run(tmp_path, answer)
    assert code == 0 and env["available"] is True
    first = env["results"]["prose"]["evidence"][0]
    assert first["quotes"] == ["a sentence the target never contains",
                               "another invented line"]
    assert first["quotes_found"] == [False, False]
    assert "quote_notes" not in first
    assert any(w.startswith("prose item 1: a QUOTE's quotation mark never closes")
               for w in env["warnings"])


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


@pytest.mark.parametrize("value, quotes, why", [
    # A line-initial field inside a quotation that closes later stays in the quote, so an
    # invented suffix is still checked (12-24 outside review, finding 1).
    ('"The sign read\nWHY: invented." WHY: real.', ['The sign read\nWHY: invented.'], 'real.'),
    # Dialogue of the other style inside the quote is skipped as a pair (finding 2).
    ('"He said “stop” and left." (para 2) WHY: real.', ['He said “stop” and left.'], 'real.'),
    ('“she said "go" and left.” (p3) WHY: real.', ['she said "go" and left.'], 'real.'),
    # A new quoted citation ends an unclosed one, inline or on its own line (finding 3).
    ('"never closes QUOTE: "The tide turned." WHY: y.', ['never closes', 'The tide turned.'], 'y.'),
])
def test_quote_boundaries_from_the_outside_review(value, quotes, why):
    item, = zsp._parse_items(f"OBSERVATION: x. QUOTE: {value}", "OBSERVATION")
    assert item["quotes"] == quotes and item["why"] == why


def test_invented_suffix_after_a_line_initial_field_is_not_found():
    item, = zsp._parse_items(
        'OBSERVATION: x. QUOTE: "The sign read\nWHY: invented." WHY: real.', "OBSERVATION")
    parsed = {"evidence": [item]}
    summary, _ = zsp.check_quotes(parsed, "The sign read nothing at all.")
    assert summary["n_found"] == 0


def test_dialogue_heavy_quote_parses_in_linear_time():
    import time
    body = "He said “go” and “stop” then " * 4000
    start = time.perf_counter()
    zsp._parse_items(f'OBSERVATION: x. QUOTE: "{body}end. WHY: y.', "OBSERVATION")
    assert time.perf_counter() - start < 1.0
