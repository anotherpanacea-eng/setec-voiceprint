"""Behavior of the label-quality comparison, on the synthetic demonstration graph."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from setec.core import argument_label_qc as qc

_DEMO = Path(__file__).resolve().parents[4] / "tools" / "cam06_pilot_demo.py"


@pytest.fixture(scope="module")
def demo():
    spec = importlib.util.spec_from_file_location("cam06_pilot_demo", _DEMO)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def graph(demo):
    return demo.run()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def adjudications(graph):
    works = json.loads(graph["manifest"])["works"]
    return [graph["artifacts"][work["adjudication_sha256"]] for work in works]


def unread(sample):
    return qc.make_audit_answers(sample, {p["population_id"]: None for p in json.loads(sample)["populations"]})


def compare(graph, *, sample=None, answers=None, records=None):
    sample = sample or graph["sample"]
    return qc.compare_labels(graph["cohort"], graph["protocol"], records or adjudications(graph),
                             graph["artifacts"], audit_sample_bytes=sample,
                             audit_answers_bytes=answers or unread(sample))


def draw(graph, runs=None, **settings):
    return qc.draw_audit_sample(graph["cohort"], graph["protocol"], runs or graph["all_runs"],
                                graph["artifacts"], **{"base_seed": 1, "sample_size": 5, **settings})


def refuses(reason, call, *args, **kwargs):
    with pytest.raises(qc.LabelQCError) as caught:
        call(*args, **kwargs)
    assert caught.value.reason == reason


def test_matrices_agree_with_the_descriptive_builder(graph):
    stage1 = json.loads(graph["stage1"])
    for ours, theirs in zip(stage1["populations"], graph["private_report"]["populations"]):
        for field in ("role", "mode"):
            built = theirs["labeler_comparison"][field]
            for name, cells in (("value_matrix", "assigned_value_pairs"), ("state_matrix", "state_pairs")):
                assert sum(ours[field][name]["rows"], []) == [cell["count"] for cell in built[cells]]
            assert ours[field]["raw_agreement"] == built["conditional_agreement"]


@pytest.mark.parametrize("pairs,expected", [
    ([("x", "x")] * 20 + [("x", "y")] * 5 + [("y", "x")] * 10 + [("y", "y")] * 15, 0.4),
    ([("x", "y"), ("y", "x")], -1.0),
    ([("x", "x")] * 4, None),
    ([], None),
])
def test_kappa_against_worked_values(pairs, expected):
    got = qc.cohens_kappa(pairs, ("x", "y"))
    assert got == (None if expected is None else pytest.approx(expected))


def test_draw_depends_on_frozen_inputs_not_on_the_order_runs_arrive(graph):
    assert draw(graph) == draw(graph, runs=graph["all_runs"][::-1])
    samples = {json.dumps(json.loads(draw(graph, base_seed=seed))["populations"][0]["role"]["sampled"])
               for seed in range(5)}
    assert len(samples) > 1
    everything = json.loads(draw(graph, sample_size=1000))["populations"]
    assert all(p[f]["sampled_n"] == p[f]["eligible_n"] for p in everything for f in ("role", "mode"))


def test_draw_refuses_an_incomplete_set_of_runs(graph):
    refuses("label_run_coverage", draw, graph, runs=graph["all_runs"][:-1])


def test_only_the_seeded_sample_and_its_own_answers_are_scored(graph):
    swapped = json.loads(graph["sample"])
    sampled = swapped["populations"][0]["role"]["sampled"]
    sampled[0], sampled[1] = sampled[1], sampled[0]
    refuses("audit_sample_mismatch", compare, graph, sample=encoded(swapped))
    refuses("audit_answers_mismatch", compare, graph, answers=unread(draw(graph)))


def test_audit_answers_must_cover_the_sample_in_the_rubrics_vocabulary(graph):
    drawn = json.loads(graph["sample"])["populations"]
    blank = {p["population_id"]: None for p in drawn}
    name, sizes = drawn[0]["population_id"], [drawn[0][f]["sampled_n"] for f in ("role", "mode")]
    refuses("audit_answer_coverage", qc.make_audit_answers, graph["sample"], {name: None})
    refuses("audit_answer_coverage", qc.make_audit_answers, graph["sample"],
            {**blank, name: {"role": ["support"], "mode": []}})
    refuses("invalid_audit_answer", qc.make_audit_answers, graph["sample"],
            {**blank, name: {"role": ["Support"] * sizes[0], "mode": ["narration"] * sizes[1]}})


def test_comparison_refuses_missing_or_foreign_adjudications(graph):
    records = adjudications(graph)
    refuses("adjudication_coverage", compare, graph, records=records[1:])
    foreign = {**json.loads(records[0]), "protocol_sha256": "0" * 64}
    refuses("adjudication_mismatch", compare, graph, records=[encoded(foreign), *records[1:]])


def test_an_agreed_unit_changed_by_adjudication_is_visible(graph, demo, monkeypatch):
    (name, population, text, responses), *rest = demo.WORKS
    changed_text = text.replace("T a | T a | T a", "T a | T a | S a")
    monkeypatch.setattr(demo, "WORKS", ((name, population, changed_text, responses), *rest))
    changed = json.loads(demo.run()["stage1"])["populations"][0]["role"]
    before = json.loads(graph["stage1"])["populations"][0]["role"]
    assert changed["agreed_but_final_differs_n"] == 1
    assert changed["disagreement_resolution"] == before["disagreement_resolution"]


def test_stage_two_refuses_a_report_built_from_other_annotations(graph):
    report = copy.deepcopy(graph["private_report"])
    report["works"][0]["final_annotation_sha256"] = "0" * 64
    refuses("descriptive_report_mismatch", qc.complete_report, graph["stage1"], report)
    refuses("descriptive_report_mismatch", qc.complete_report, graph["stage1"], {"schema": report["schema"]})
    refuses("unsupported_schema", qc.complete_report, graph["stage1"], None)


def test_stage_two_refuses_populations_that_do_not_line_up_with_stage_one(graph):
    def edited(change):
        report = copy.deepcopy(graph["private_report"])
        change(report["populations"], report["works"])
        return report

    def move(_populations, works):
        works[0]["population_id"], works[-1]["population_id"] = (
            works[-1]["population_id"], works[0]["population_id"])

    for change in (lambda p, _: p.insert(0, p.pop()), lambda p, _: p.pop(),
                   lambda p, _: p.append(p[0]), move):
        refuses("descriptive_report_mismatch", qc.complete_report, graph["stage1"], edited(change))


@pytest.mark.parametrize("change", [
    lambda r: r["populations"][0].pop("applicability_disposition"),
    lambda r: r["populations"][0].update(applicability_disposition="unheard_of"),
    lambda r: r["populations"][0].pop("measures"),
    lambda r: r["populations"][0].update(measures=None),
    lambda r: r["works"][0]["final_measures"].pop("argumentation_share"),
    lambda r: r["works"][0]["candidate_diagnostics"][0].pop("measures"),
    lambda r: r["works"][0]["final_measures"]["argumentation_share"].update(value="0.5"),
    lambda r: r["works"][0]["final_measures"]["argumentation_share"].update(value=2),
    lambda r: r["works"][0]["final_measures"]["argumentation_share"].update(value=10 ** 400),
    lambda r: r["populations"][0]["measures"].pop("argumentation_share"),
    lambda r: r["populations"][0]["measures"].update(invented={}),
    lambda r: r.update(works=iter(r["works"])),
    lambda r: r.update(populations=iter(r["populations"])),
    lambda r: r.pop("manifest_sha256"),
])
def test_stage_two_refuses_a_malformed_report_with_a_code(graph, change):
    report = copy.deepcopy(graph["private_report"])
    change(report)
    refuses("descriptive_report_malformed", qc.complete_report, graph["stage1"], report)


def test_stage_two_spread_is_the_gap_between_the_two_labelers(graph):
    # In the first scripted work, A calls 8 of 14 units argumentation and B calls 9.
    row = json.loads(graph["report"])["populations"][0]["measure_sensitivity"]["argumentation_share"]
    first = row["works"][0]
    assert (first["labeler_a"], first["labeler_b"]) == (8 / 14, 9 / 14)
    assert first["labeler_spread"] == pytest.approx(1 / 14)
