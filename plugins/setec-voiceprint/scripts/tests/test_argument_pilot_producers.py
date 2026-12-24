"""Contract behavior for the argument pilot producers. Synthetic text only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from setec.core import argument_pilot_producers as pp
from setec.core.argument_annotation_contract import validate_candidate_bundle
from setec.core.argument_descriptive_report import build_descriptive_report

TEMPLATE = b"Label these.\n{paragraphs}\nEnd."
UNKNOWN = {"state": "unknown", "ids": []}
GROUPS = {"author": UNKNOWN, "hearing": UNKNOWN, "agency": {"state": "known", "ids": ["agency"]}}
AGREED = [("support", "argumentation"), ("proposal", "argumentation"), ("none", "exposition")]
NON_ASCII = "Deuxième paragraphe w \U0001d6fc."


def sha(data):
    return hashlib.sha256(data).hexdigest()


def document(tag="w"):
    """Heading, prose, page number, adjacent non-ASCII prose, table, prose."""
    pieces = [(f"Heading {tag}", "boundary"), (f"First {tag} paragraph.", "prose"), ("7", "excluded"),
              (NON_ASCII.replace(" w ", f" {tag} "), "prose"), ("1 | 2", "boundary"),
              (f"Third {tag} paragraph.", "prose")]
    spans, offset = [], 0
    for text, kind in pieces:
        spans.append((offset, offset + len(text), kind))
        offset += len(text) + 1
    return "\n".join(text for text, _ in pieces).encode("utf-8"), spans


def reply(items):
    return json.dumps({"paragraphs": items}).encode("utf-8")


def items(labels):
    return [{"index": i, "role": role, "mode": mode} for i, (role, mode) in enumerate(labels, 1)]


def parse(raw, *, transport_failure=False):
    source, spans = document()
    block_map = pp.make_block_map(source, spans)
    candidate, diagnostics = pp.parse_labeler_response(block_map, raw, "run",
                                                       transport_failure=transport_failure)
    validate_candidate_bundle(source, block_map, candidate)  # every parse result is contract-valid
    return json.loads(candidate)["entries"], json.loads(diagnostics)


def entry(unit, role, mode, **changes):
    def field(value):
        if isinstance(value, dict):
            return value
        return {"abstain": True} if value == "none" else {"value": value}
    return {"unit_id": unit, "role": field(role), "mode": field(mode), "role_justification": "why role",
            "mode_justification": "why mode", **changes}


class Graph:
    """A two-work, two-population pilot written only by the producers."""

    def __init__(self, *, failure=None, finals=AGREED):
        self.artifacts = {}
        keep = self.keep
        documents, works, reviews = {}, [], []
        for name in ("w1", "w2"):
            source, spans = document(name)
            block_map = pp.make_block_map(source, spans)
            documents[name] = (keep(source), keep(block_map))
            reviews.append(keep(pp.make_source_review(
                source, block_map, work_id=name, reviewer_id="signer", reviewed_at="2026-01-01T00:00:00Z",
                evidence_bytes=keep(f"evidence {name}".encode("utf-8")))))
            works.append(dict(work_id=name, population_id="full", source_identity=name, version_identity="v1",
                              duplicate_family_id=name, groups=GROUPS))
        self.works, self.reviews = works, reviews
        self.cohort = keep(pp.make_cohort(cohort_id="c", frozen_at="2026-01-02T00:00:00Z",
                                          populations=["empty", "full"], works=works, source_reviews=reviews))
        keep(pp.make_parser_identity())
        self.protocol = keep(pp.make_protocol(
            protocol_id="p", frozen_at="2026-01-02T00:00:00Z", rubric_bytes=keep(b"rubric"),
            adjudication_rule_bytes=keep(b"rule"), applicability_form_bytes=keep(b"form"),
            adjudicator_id="the adjudicator", applicability_reviewer_id="the reviewer",
            labelers=[dict(labeler_id=name, identity_bytes=keep(b"id " + name.encode("utf-8")),
                           settings_bytes=keep(b"set " + name.encode("utf-8")),
                           prompt_template_bytes=keep(TEMPLATE)) for name in "AB"],
            independence_basis="distinct_model_families", independence_note="two families"))
        self.runs, self.adjudications = {}, {}
        for name, (source, block_map) in documents.items():
            self.runs[name] = [self.label_run(name, source, block_map, labeler, failure) for labeler in "AB"]
            units = [n["id"] for n in json.loads(block_map)["nodes"] if n["kind"] == "prose"]
            # Runs are passed B first: the producer owes the builder protocol order.
            record, final = pp.make_adjudication(
                self.cohort, self.protocol, self.runs[name][::-1], adjudication_id="adj " + name,
                work_id=name, completed_at="2026-01-04T00:00:00Z",
                entries=[entry(unit, *labels) for unit, labels in zip(units, finals)])
            self.adjudications[name] = keep(record)
            keep(final)
        both = [self.adjudications["w2"], self.adjudications["w1"]]
        self.applicabilities = [
            keep(pp.make_applicability(self.cohort, self.protocol, records, population_id=name,
                                       completed_at="2026-01-05T00:00:00Z",
                                       disposition="applicable_for_B1_B2", reasons="synthetic"))
            for name, records in (("full", both), ("empty", []))]
        self.manifest = pp.make_report_input(self.cohort, self.protocol, both, self.applicabilities)

    def keep(self, data):
        self.artifacts[sha(data)] = data
        return data

    def label_run(self, name, source, block_map, labeler, failure=None, bind=None, prompt=None,
                  edit=None, **changes):
        raw = self.keep(pp.make_failure_response(failure) if failure else reply(items(AGREED)))
        run_id = f"{name} {labeler}"
        candidate, diagnostics = pp.parse_labeler_response(block_map, raw, run_id,
                                                           transport_failure=bool(failure))
        raw, candidate, diagnostics = (bind or (lambda *parts: parts))(raw, candidate, diagnostics)
        evidence = dict(labeler_id=labeler, template_bytes=TEMPLATE,
                        settings_bytes=b"set " + labeler.encode("utf-8"), block_map_bytes=block_map,
                        context_limit_tokens=300, prompt_tokens=100, max_output_tokens=200,
                        answer_estimate_tokens=100)
        context = pp.make_context_evidence(**{**evidence, **changes})
        if edit:
            context = json.dumps({**json.loads(context), **edit}).encode("utf-8")
        prompt = prompt or pp.render_prompt(source, block_map, TEMPLATE)
        return self.keep(pp.make_label_run(
            self.cohort, self.protocol, self.keep(candidate), run_id=run_id, work_id=name,
            labeler_id=labeler, context_checked_at="2026-01-03T00:00:00Z",
            started_at="2026-01-03T00:00:00Z", completed_at="2026-01-03T00:00:00Z",
            source_bytes=source, block_map_bytes=block_map, prompt_template_bytes=TEMPLATE,
            rendered_prompt_bytes=self.keep(prompt),
            raw_response_bytes=raw, parse_diagnostics_bytes=self.keep(diagnostics),
            context_evidence_bytes=self.keep(context)))

    def build(self):
        return build_descriptive_report(self.manifest, self.artifacts)


def refuses(reason, call, *args, **kwargs):
    with pytest.raises(pp.ProducerError) as caught:
        call(*args, **kwargs)
    assert caught.value.reason == reason


def test_a_graph_written_only_by_the_producers_builds_and_repeats():
    graph = Graph()
    report = graph.build().private_report  # refuses unused, missing or misordered artifacts
    assert [p["total_work_n"] for p in report["populations"]] == [0, 2]
    assert report["works"][0]["final_measures"]["support_to_proposal_rate"]["value"] == 1.0
    again = Graph()
    assert (again.manifest, again.artifacts) == (graph.manifest, graph.artifacts)


def test_block_map_accepts_codepoint_spans_and_refuses_what_the_contract_refuses():
    source, spans = document()
    node = json.loads(pp.make_block_map(source, spans))["nodes"][3]
    assert source.decode("utf-8")[node["start"]:node["end"]] == NON_ASCII
    text = b"One two.\n   \nThree."
    for reason, bad in (
            ("unordered_span", [(0, 8, "prose"), (4, 19, "prose")]),
            ("empty_measurement_node", [(0, 8, "prose"), (9, 12, "prose"), (13, 19, "prose")]),
            ("no_measurement_units", [(0, 19, "boundary")]),
            ("unmapped_substantive_text", [(0, 8, "prose")]),
            ("invalid_span", [(0, 99, "prose")]),
            ("invalid_node_kind", [(0, 19, "heading")])):
        refuses(reason, pp.make_block_map, text, bad)


def test_prompt_numbers_prose_only_and_a_reply_lands_on_the_units_it_names():
    source, spans = document()
    block_map = pp.make_block_map(source, spans)
    prompt = pp.render_prompt(source, block_map, TEMPLATE).decode("utf-8")
    cursor = 0
    for expected in ("Label these.", "[boundary", "[paragraph 1]\nFirst w", "[excluded",
                     "[paragraph 2]\nDeuxi", "[boundary", "[paragraph 3]\nThird w", "End."):
        cursor = prompt.index(expected, cursor) + 1
    assert "[paragraph 4]" not in prompt
    prose = [node["id"] for node in json.loads(block_map)["nodes"] if node["kind"] == "prose"]
    entries, _ = parse(reply(items(AGREED)[::-1]))  # item order does not matter, numbers do
    assert [(e["unit_id"], e["role"]["value"]) for e in entries] == list(
        zip(prose, ["support", "proposal", None]))
    for template in (b"none", b"{paragraphs}{paragraphs}"):
        refuses("invalid_template_placeholder", pp.render_prompt, source, block_map, template)


GOOD = {"index": 1, "role": "support", "mode": "narration"}
MISSING = ("missing_or_malformed", "missing_response_field")
UNSUPPORTED = ("missing_or_malformed", "unsupported_response_value")
ABSTAINED = ("substantive_abstention", "no_supported_argumentative_function")


@pytest.mark.parametrize("raw,whole", [
    (b"\xff\xfe", "not_json"),
    (b"I decline.", "not_json"),
    (b"```json\n{\"paragraphs\": []}\n```", "not_json"),
    (b"[" * 100000, "not_json"),
    (b"{\"paragraphs\": [NaN]}", "not_json"),
    (b"[]", "not_object"),
    (b"{}", "no_paragraph_list"),
    (b"{\"paragraphs\": {}}", "no_paragraph_list"),
    (b"{\"paragraphs\": [], \"paragraphs\": []}", "no_paragraph_list"),
], ids=["bytes", "prose", "fenced", "deep", "nan", "array", "no-key", "not-list", "repeated-key"])
def test_an_unusable_reply_marks_every_field_malformed_not_failed(raw, whole):
    entries, diagnostics = parse(raw)
    assert {(e[f]["state"], e[f]["reason"]) for e in entries for f in ("role", "mode")} == {MISSING}
    assert diagnostics["whole_response_failure"] == whole


@pytest.mark.parametrize("first,role,mode,count", [
    (["not an object", GOOD], "support", "narration", "ignored_items"),
    ([{**GOOD, "index": True}], MISSING, MISSING, "ignored_items"),
    ([{**GOOD, "index": 4}], MISSING, MISSING, "ignored_items"),
    ([GOOD, GOOD], UNSUPPORTED, UNSUPPORTED, "duplicate_indexes"),
    ([], MISSING, MISSING, "units_missing"),
    ([{"index": 1, "mode": "narration"}], MISSING, "narration", "fields_missing"),
    ([{**GOOD, "role": "none"}], ABSTAINED, "narration", None),
    ([{**GOOD, "mode": "none"}], "support", UNSUPPORTED, "fields_unsupported"),
    ([{**GOOD, "role": "Support"}], UNSUPPORTED, "narration", "fields_unsupported"),
    ([{**GOOD, "role": ["support"]}], UNSUPPORTED, "narration", "fields_unsupported"),
    ([{**GOOD, "role": None}], UNSUPPORTED, "narration", "fields_unsupported"),
])
def test_each_parsing_rule_affects_only_its_own_unit(first, role, mode, count):
    rest = [{"index": i, "role": "thesis", "mode": "exposition"} for i in (2, 3)]
    entries, diagnostics = parse(reply(first + rest))
    for field, expected in (("role", role), ("mode", mode)):
        got = entries[0][field]
        if isinstance(expected, str):
            assert got == {"value": expected, "state": "assigned", "reason": None}
        else:
            assert (got["state"], got["reason"]) == expected
    assert [e["role"]["value"] for e in entries[1:]] == ["thesis", "thesis"]
    if count:
        assert diagnostics[count] == 1


def test_a_repeated_index_leaves_the_item_unplaced():
    entries, diagnostics = parse(b"{\"paragraphs\": [{\"index\": 1, \"index\": 2, \"role\": \"support\", "
                                 b"\"mode\": \"narration\"}]}")
    assert {e["role"]["state"] for e in entries} == {"missing_or_malformed"}
    assert diagnostics["ignored_items"] == 1


def test_a_repeated_key_is_not_resolved_by_picking_one_value():
    entries, _ = parse(b"{\"paragraphs\": [{\"index\": 1, \"role\": \"support\", "
                       b"\"role\": \"thesis\", \"mode\": \"narration\"}]}")
    assert entries[0]["role"]["reason"] == "unsupported_response_value"
    assert entries[0]["mode"]["value"] == "narration"


def test_diagnostics_never_echo_the_response():
    raw = reply([{**GOOD, "role": "SENTINEL quoted text", "note": "SENTINEL"}, "SENTINEL"])
    assert "SENTINEL" not in json.dumps(parse(raw)[1])


def test_transport_failure_marks_every_field_and_the_graph_still_builds():
    entries, diagnostics = parse(pp.make_failure_response("timeout"), transport_failure=True)
    assert {e[f]["state"] for e in entries for f in ("role", "mode")} == {"provider_failure"}
    assert diagnostics["whole_response_failure"] == "provider_failure"
    work = Graph(failure="empty_response").build().private_report["works"][0]
    assert work["labeler_comparison"]["role"]["jointly_assigned_n"] == 0
    refuses("invalid_enum", pp.make_failure_response, "Error 503: overloaded")


def test_failure_records_and_model_replies_cannot_stand_in_for_each_other():
    entries, diagnostics = parse(pp.make_failure_response("timeout"))  # a model copies the record
    assert {e["role"]["state"] for e in entries} == {"missing_or_malformed"}
    assert diagnostics["whole_response_failure"] == "no_paragraph_list"
    block_map = pp.make_block_map(*document())
    for raw in (reply(items(AGREED)), b"{\"provider_failure\":\"timeout\"}"):
        refuses("not_a_failure_record", pp.parse_labeler_response, block_map, raw, "run",
                transport_failure=True)
    refuses("empty_raw_response", pp.parse_labeler_response, block_map, b"", "run",
            transport_failure=False)


def test_adjudication_preserves_pending_and_abstention():
    graph = Graph(finals=[("none", "argumentation"), ({"pending": "insufficient_context"}, "argumentation"),
                          ("support", "exposition")])
    work = graph.build().private_report["works"][0]
    assert work["final_diagnostics"]["role_state_counts"] == {
        "assigned": 1, "substantive_abstention": 1, "adjudication_pending": 1,
        "missing_or_malformed": 0, "provider_failure": 0}
    assert work["final_measures"]["argumentation_share"]["denominator"] == 3
    assert work["final_measures"]["thesis_opening_tendency"]["unavailable_reason"] == "opening_role_unassigned"


@pytest.mark.parametrize("bad,reason", [
    (entry("n2", {"state": "provider_failure"}, "exposition"), "invalid_adjudication_choice"),
    (entry("n2", {"value": "missing_or_malformed"}, "exposition"), "invalid_adjudication_choice"),
    (entry("n2", "support", {"abstain": True}), "invalid_adjudication_choice"),
    (entry("n2", "support", "exposition", mode_justification="  "), "empty_justification"),
])
def test_adjudication_refuses_failure_states_and_empty_reasons(bad, reason):
    graph = Graph()
    refuses(reason, pp.make_adjudication, graph.cohort, graph.protocol, graph.runs["w1"],
            adjudication_id="x", work_id="w1", completed_at="2026-01-04T00:00:00Z", entries=[bad])


def test_records_from_another_work_or_freeze_are_refused():
    graph = Graph()
    call = dict(adjudication_id="x", work_id="w1", completed_at="2026-01-04T00:00:00Z", entries=[])
    refuses("label_run_mismatch", pp.make_adjudication, graph.cohort, graph.protocol,
            graph.runs["w2"], **call)
    refuses("invalid_label_runs", pp.make_adjudication, graph.cohort, graph.protocol,
            graph.runs["w1"][:1] * 2, **call)
    refrozen = pp.make_cohort(cohort_id="c2", frozen_at="2026-01-02T00:00:00Z",
                              populations=["empty", "full"], works=graph.works,
                              source_reviews=graph.reviews)
    refuses("frozen_record_mismatch", pp.make_adjudication, refrozen, graph.protocol,
            graph.runs["w1"], **call)
    refuses("adjudication_coverage", pp.make_report_input, graph.cohort, graph.protocol,
            [graph.adjudications["w1"]], graph.applicabilities)


def test_cohort_refuses_repeated_identities():
    graph = Graph()
    for change in ({"duplicate_family_id": "w1"}, {"source_identity": "w1"}):
        refuses("duplicate_work_identity", pp.make_cohort, cohort_id="c", frozen_at="2026-01-02T00:00:00Z",
                populations=["full"], works=[graph.works[0], {**graph.works[1], **change}],
                source_reviews=graph.reviews)


@pytest.mark.parametrize("change,reason", [
    ({"context_limit_tokens": 299}, "context_does_not_fit"),
    ({"answer_estimate_tokens": 101}, "context_does_not_fit"),
    ({"template_bytes": b"another template"}, "context_evidence_mismatch"),
    ({"settings_bytes": b"other settings"}, "context_evidence_mismatch"),
    ({"edit": {"context_limit_tokens": 1}}, "context_evidence_mismatch"),  # still says it fits
    ({"edit": {"prompt_tokens": None}}, "invalid_token_count"),
])
def test_label_run_refuses_a_failed_or_foreign_context_check(change, reason):
    graph = Graph()
    source, spans = document("w1")
    refuses(reason, graph.label_run, "w1", source, pp.make_block_map(source, spans), "A", **change)


def test_label_run_refuses_a_prompt_this_work_does_not_render():
    graph = Graph()
    source, spans = document("w1")
    block_map = pp.make_block_map(source, spans)
    other, other_spans = document("w2")
    swapped = pp.render_prompt(other, pp.make_block_map(other, other_spans), TEMPLATE)
    truncated = pp.render_prompt(source, block_map, TEMPLATE)[:-1]
    for prompt in (swapped, truncated):
        refuses("rendered_prompt_mismatch", graph.label_run, "w1", source, block_map, "A", prompt=prompt)


def test_label_run_refuses_a_reply_bound_to_another_attempts_labels():
    graph = Graph()
    source, spans = document("w1")
    block_map = pp.make_block_map(source, spans)
    timeout = pp.make_failure_response("timeout")
    failed = pp.parse_labeler_response(block_map, timeout, "w1 A", transport_failure=True)
    call = (graph.label_run, "w1", source, block_map, "A")
    refuses("parse_mismatch", *call, bind=lambda _raw, *parsed: (timeout, *parsed))
    refuses("not_a_failure_record", *call, bind=lambda raw, *_parsed: (raw, *failed))


@pytest.mark.parametrize("stamp", ["2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00",
                                   "2026-13-01T00:00:00Z", "2026-01-01t00:00:00Z",
                                   "2026-01-01T00:00:00z", None])
def test_only_the_builders_timestamp_form_is_accepted(stamp):
    source, spans = document()
    refuses("invalid_timestamp", pp.make_source_review, source, pp.make_block_map(source, spans),
            work_id="w", reviewer_id="r", reviewed_at=stamp, evidence_bytes=b"e")


def test_producers_import_without_site_packages():
    root = Path(pp.__file__).resolve().parents[2]
    code = (f"import sys; sys.path.insert(0, {str(root)!r}); "
            "import setec.core.argument_pilot_producers")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", code], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
