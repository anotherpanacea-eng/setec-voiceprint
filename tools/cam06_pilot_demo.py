#!/usr/bin/env python3
"""Run the repository's CAM-06 pilot components, in order, on made-up documents.

    python3 tools/cam06_pilot_demo.py [--out DIR]

Cohort, block maps, two scripted label sets, audit draw, adjudication, label QC
stage 1, applicability, descriptive report, label QC stage 2. No model is called
and no real document is read. Every case in the pilot protocol's demonstration
list is checked against counts worked out by hand from the scripts below.
Exit code 0 when every case holds, 1 otherwise. `--out` also writes the QC report,
the descriptive report and its receipt to an existing directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugins/setec-voiceprint/scripts"))

from setec.core import argument_label_qc as qc  # noqa: E402
from setec.core import argument_pilot_producers as pp  # noqa: E402
from setec.core.argument_descriptive_report import (  # noqa: E402
    ReportValidationError, build_descriptive_report,
)

LABELERS = ("labeler-a", "labeler-b")
AUDIT_SEED, AUDIT_SIZE = 20261222, 8
TEMPLATE = b"Synthetic template. Label each numbered paragraph.\n\n{paragraphs}\n\nReturn JSON."

VALUES = {"T": "thesis", "S": "support", "C": "counterclaim", "R": "rebuttal", "X": "concession",
          "F": "reframing", "I": "implication", "P": "proposal",
          "a": "argumentation", "e": "exposition", "n": "narration", "d": "description",
          "N": "none", "BAD": "Supports the claim"}

# One line per paragraph: labeler A role and mode, labeler B role and mode, final
# role and mode. N is an abstention, BAD an unsupported value, "-" an absent item,
# "2x" an index answered twice, "?" a final answer left pending.
STATEMENT_1 = """
T a | T a | T a
S a | S a | S a
S e | S a | S a
P a | S a | P a
S a | P a | P a
T a | S a | I a
S a | I a | N a
T e | P e | ? e
N e | S e | S e
S e | N e | N e
N e | N e | N e
S n | S n | S n
P a | P a | P a
S a | S a | S a
"""
STATEMENT_2 = """
S a | S a | S a
P a | P a | P a
S a | S a | S a
P a | BAD a | P a
-   | S a | I a
-   | BAD e | S e
S a | S a | S a
2x  | C a | ? a
S e | S e | S e
BAD d | BAD d | ? d
BAD e | N e | N e
"""
REPORT_1 = """
N e | N e | N e
N e | N e | N e
N e | N e | N e
S e | S e | S e
"""
REPORT_2 = """
N e | N e | N e
N e | N e | N e
T e | T e | T e
"""
BRIEF_1 = """
- | - | S e
- | - | ? ?
- | - | ? ?
"""
BRIEF_2 = """
- | S e | S e
- | N e | N e
"""

# A labeler's whole response, where it is not the scripted JSON answer.
# A string is the failure code of a run that got no reply. Bytes are the reply itself.
TIMEOUT, ZERO_BYTES, PROSE = "timeout", b"", b"I would rather not label this document."
WORKS = (
    ("statement-1", "statements", STATEMENT_1, (None, None)),
    ("statement-2", "statements", STATEMENT_2, (None, None)),
    ("report-1", "reports", REPORT_1, (None, None)),
    ("report-2", "reports", REPORT_2, (None, None)),
    ("brief-1", "briefs", BRIEF_1, (TIMEOUT, ZERO_BYTES)),
    ("brief-2", "briefs", BRIEF_2, (PROSE, None)),
)
POPULATIONS = ["statements", "reports", "briefs", "stopped"]


def script(text: str) -> list[list[list[str]]]:
    return [[side.split() for side in line.split("|")] for line in text.strip().splitlines()]


def document(work_id: str, paragraphs: int) -> tuple[bytes, bytes]:
    """A made-up work: a heading, numbered paragraphs, one page number, a table."""
    pieces = [(f"Synthetic heading for {work_id}", "boundary")]
    for number in range(1, paragraphs + 1):
        pieces.append((f"Synthetic paragraph {number} of {work_id}, about a made-up café budget.", "prose"))
        if number == 1:
            pieces.append(("Page 1", "excluded"))
        if number == 3:
            pieces.append(("Synthetic table: 1 2 3", "boundary"))
    spans, offset = [], 0
    for text, kind in pieces:
        spans.append((offset, offset + len(text), kind))
        offset += len(text) + 2
    source = "\n\n".join(text for text, _ in pieces).encode("utf-8")
    return source, pp.make_block_map(source, spans)


def answer(rows: list[list[list[str]]], side: int) -> bytes:
    items: list[dict[str, Any]] = []
    for index, row in enumerate(rows, 1):
        cell = row[side]
        if cell == ["2x"]:
            items += [{"index": index, "role": "support", "mode": "argumentation"}] * 2
        elif cell != ["-"]:
            items.append({"index": index, "role": VALUES[cell[0]], "mode": VALUES[cell[1]]})
    return json.dumps({"paragraphs": items}).encode("utf-8")


def choice(code: str) -> dict[str, Any]:
    if code == "?":
        return {"pending": "unresolved_interpretation"}
    return {"abstain": True} if code == "N" else {"value": VALUES[code]}


def disposition(row: dict[str, Any]) -> tuple[str, str]:
    """The protocol's applicability table (section 13), first matching row."""
    role, mode = row["role"], row["mode"]
    if not row["work_n"]:
        return "insufficiently_specified", "population stopped before labeling: section 4 stop rule"
    if any(state["failed_share"] >= .5 for field in (role, mode) for state in field["labeler_states"]):
        return ("insufficiently_specified",
                "operationally inconclusive: the instrument could not be assessed")
    if mode["final_state_shares"]["adjudication_pending"] > .2:
        return "requires_separately_versioned_instrument", "mode pending share above 20%"
    if role["final_state_shares"]["assigned"] < .5 or role["final_state_shares"]["adjudication_pending"] > .2:
        return "B2_only", "role assigned share below 50% or role pending share above 20%"
    return "applicable_for_B1_B2", "assigned, abstention, pending and agreement shares as in stage 1"


def run(statements_reader: str = "first") -> dict[str, Any]:
    """Build the whole graph once and return what the cases inspect.

    `statements_reader` says whose audit answers the statements population uses:
    the "first" reader's; a "replacement" reader's, who agrees with every label;
    or "none", an audit recorded as not done. The last two are what protocol
    section 11 allows once the first reader's locked answers have been set aside.
    """
    artifacts: dict[str, bytes] = {}

    def keep(data: bytes) -> bytes:
        artifacts[hashlib.sha256(data).hexdigest()] = data
        return data

    documents, rows, reviews = {}, [], []
    for work_id, population, text, _ in WORKS:
        source, block_map = document(work_id, len(script(text)))
        documents[work_id] = (keep(source), keep(block_map))
        reviews.append(keep(pp.make_source_review(
            source, block_map, work_id=work_id, reviewer_id="synthetic-owner",
            reviewed_at="2026-01-01T00:00:00Z", evidence_bytes=keep(f"evidence {work_id}".encode()))))
        unknown = {"state": "unknown", "ids": []}
        rows.append({"work_id": work_id, "population_id": population, "source_identity": work_id,
                     "version_identity": "v1", "duplicate_family_id": work_id,
                     "groups": {"author": unknown, "hearing": unknown,
                                "agency": {"state": "known", "ids": ["synthetic-agency"]}}})
    cohort = keep(pp.make_cohort(cohort_id="synthetic-cohort", frozen_at="2026-01-02T00:00:00Z",
                                 populations=POPULATIONS, works=rows, source_reviews=reviews))
    keep(pp.make_parser_identity())
    settings = {name: keep(f"settings {name}".encode()) for name in LABELERS}
    protocol = keep(pp.make_protocol(
        protocol_id="synthetic-protocol", frozen_at="2026-01-03T00:00:00Z",
        rubric_bytes=keep(b"synthetic rubric"), adjudication_rule_bytes=keep(b"synthetic rule"),
        applicability_form_bytes=keep(b"synthetic form"), adjudicator_id="synthetic-owner",
        applicability_reviewer_id="synthetic-owner",
        labelers=[{"labeler_id": name, "identity_bytes": keep(f"identity {name}".encode()),
                   "settings_bytes": settings[name], "prompt_template_bytes": keep(TEMPLATE)}
                  for name in LABELERS],
        independence_basis="distinct_model_families",
        independence_note="Scripted label sets standing in for two model families"))

    runs: dict[str, list[bytes]] = {}
    bindings: dict[str, list[dict[str, Any]]] = {}
    for work_id, _, text, responses in WORKS:
        source, block_map = documents[work_id]
        prompt = keep(pp.render_prompt(source, block_map, TEMPLATE))
        runs[work_id], bindings[work_id] = [], []
        for side, name in enumerate(LABELERS):
            reply = answer(script(text), side) if responses[side] is None else responses[side]
            code = "empty_response" if reply == b"" else reply if isinstance(reply, str) else None
            failed = code is not None
            raw = keep(pp.make_failure_response(code) if failed else reply)
            run_id = f"run-{work_id}-{name}"
            candidate, diagnostics = pp.parse_labeler_response(block_map, raw, run_id,
                                                               transport_failure=failed)
            context = keep(pp.make_context_evidence(
                labeler_id=name, template_bytes=TEMPLATE, settings_bytes=settings[name],
                block_map_bytes=block_map, context_limit_tokens=100000, prompt_tokens=len(prompt),
                max_output_tokens=4000, answer_estimate_tokens=40 * len(script(text))))
            binding = {
                "candidate_bytes": keep(candidate), "run_id": run_id, "work_id": work_id, "labeler_id": name,
                "context_checked_at": "2026-01-04T00:00:00Z", "started_at": "2026-01-04T01:00:00Z",
                "completed_at": "2026-01-04T02:00:00Z", "source_bytes": source, "block_map_bytes": block_map,
                "prompt_template_bytes": TEMPLATE, "rendered_prompt_bytes": prompt,
                "raw_response_bytes": raw, "parse_diagnostics_bytes": keep(diagnostics),
                "context_evidence_bytes": context}
            bindings[work_id].append(binding)
            runs[work_id].append(keep(pp.make_label_run(cohort, protocol, **binding)))

    all_runs = [data for pair in runs.values() for data in pair]
    sample = qc.draw_audit_sample(cohort, protocol, all_runs, artifacts,
                                  base_seed=AUDIT_SEED, sample_size=AUDIT_SIZE)
    # The first reader agrees except on two sampled roles, one different value and
    # one skipped unit, and on one sampled mode.
    drawn = json.loads(sample)["populations"][0]
    scripts = {work_id: script(text) for work_id, _, text, _ in WORKS}
    prose = {work_id: [n["id"] for n in json.loads(block_map)["nodes"] if n["kind"] == "prose"]
             for work_id, (_, block_map) in documents.items()}
    read = {field: [VALUES[scripts[u["work_id"]][prose[u["work_id"]].index(u["unit_id"])][0][column]]
                    for u in drawn[field]["sampled"]]
            for column, field in enumerate(("role", "mode"))}
    if statements_reader == "first":
        read["role"][:2] = ["concession", None]
        read["mode"][0] = "description"
    reader: dict[str, Any] = {"statements": None if statements_reader == "none" else read,
                              "briefs": None, "stopped": None}
    reader["reports"] = {field: ["none"] * json.loads(sample)["populations"][1][field]["sampled_n"]
                         for field in ("role", "mode")}
    answers = qc.make_audit_answers(sample, reader)

    adjudications = {}
    for work_id, _, text, _ in WORKS:
        entries = [{"unit_id": unit, "role": choice(row[2][0]), "mode": choice(row[2][1]),
                    "role_justification": "scripted role ruling", "mode_justification": "scripted mode ruling"}
                   for unit, row in zip(prose[work_id], script(text))]
        record, final = pp.make_adjudication(
            cohort, protocol, runs[work_id], adjudication_id=f"adjudication-{work_id}",
            work_id=work_id, completed_at="2026-01-05T00:00:00Z", entries=entries)
        adjudications[work_id] = keep(record)
        keep(final)
    stage1 = qc.compare_labels(cohort, protocol, list(adjudications.values()), artifacts,
                               audit_sample_bytes=sample, audit_answers_bytes=answers)

    applicabilities = []
    for row in json.loads(stage1)["populations"]:
        decided, reasons = disposition(row)
        applicabilities.append(keep(pp.make_applicability(
            cohort, protocol, [adjudications[w] for w, name, *_ in WORKS if name == row["population_id"]],
            population_id=row["population_id"], completed_at="2026-01-06T00:00:00Z",
            disposition=decided, reasons=reasons)))
    manifest = pp.make_report_input(cohort, protocol, list(adjudications.values()), applicabilities)
    described = build_descriptive_report(manifest, artifacts)
    return {"cohort": cohort, "protocol": protocol, "runs": runs, "all_runs": all_runs,
            "bindings": bindings, "sample": sample, "answers": answers, "artifacts": artifacts, "manifest": manifest, "stage1": stage1,
            "private_report": described.private_report, "receipt": described.receipt,
            "report": qc.complete_report(stage1, described.private_report)}


def refused(error: type[Exception], reason: str, call: Callable[[], Any]) -> bool:
    try:
        call()
    except error as exc:
        return str(exc).startswith(reason)
    return False


def same_bytes_read_both_ways(built: dict[str, Any]) -> bool:
    """One run's failure record, bound again as if a model had returned those bytes."""
    as_failure = built["bindings"]["brief-1"][0]
    candidate, diagnostics = pp.parse_labeler_response(
        as_failure["block_map_bytes"], as_failure["raw_response_bytes"], as_failure["run_id"],
        transport_failure=False)
    as_reply = {**as_failure, "candidate_bytes": candidate, "parse_diagnostics_bytes": diagnostics}
    records = [json.loads(pp.make_label_run(built["cohort"], built["protocol"], **binding))
               for binding in (as_failure, as_reply)]
    wholes = [json.loads(b["parse_diagnostics_bytes"])["whole_response_failure"] for b in (as_failure, as_reply)]
    mixed = {**as_failure, "parse_diagnostics_bytes": diagnostics}
    return (records[0]["raw_response_sha256"] == records[1]["raw_response_sha256"]
            and all(records[0][key] != records[1][key] for key in ("candidate_sha256", "parse_diagnostics_sha256"))
            and wholes == ["provider_failure", "no_paragraph_list"]
            and refused(pp.ProducerError, "parse_mismatch",
                        lambda: pp.make_label_run(built["cohort"], built["protocol"], **mixed)))


def other_settings_refused(built: dict[str, Any]) -> bool:
    """The same counts, checked for another settings artifact."""
    binding = built["bindings"]["statement-1"][0]
    checked = json.loads(binding["context_evidence_bytes"])
    evidence = pp.make_context_evidence(
        labeler_id=binding["labeler_id"], template_bytes=TEMPLATE, settings_bytes=b"other settings",
        block_map_bytes=binding["block_map_bytes"],
        **{key: checked[key] for key in ("context_limit_tokens", "prompt_tokens", "max_output_tokens",
                                         "answer_estimate_tokens")})
    return refused(pp.ProducerError, "context_evidence_mismatch",
                   lambda: pp.make_label_run(built["cohort"], built["protocol"],
                                             **{**binding, "context_evidence_bytes": evidence}))


def set_aside(first: dict[str, Any], redone: dict[str, Any], audits: dict[str, dict[str, Any]]) -> bool:
    """`redone` uses none of the first reader's statements answers, and nothing else moved."""
    before, after = json.loads(first["report"]), json.loads(redone["report"])
    old, new = before["populations"][0], after["populations"][0]
    held = {field: new[field].pop("audit") for field in audits}
    for field in audits:
        old[field].pop("audit")
    bound = json.loads(redone["stage1"])["audit_answers_sha256"]
    return (held == audits and before["populations"] == after["populations"]
            and first["sample"] == redone["sample"]
            and bound == hashlib.sha256(redone["answers"]).hexdigest()
            and bound != json.loads(first["stage1"])["audit_answers_sha256"])


def cases(first: dict[str, Any], second: dict[str, Any], replaced: dict[str, Any],
          not_done: dict[str, Any]) -> list[tuple[str, bool]]:
    report = json.loads(first["report"])
    pops = {row["population_id"]: row for row in report["populations"]}
    statements, reports, briefs, stopped = (pops[name] for name in POPULATIONS)
    role, mode = statements["role"], statements["mode"]
    solved, failed = role["disagreement_resolution"], role["failure_resolution"]
    artifacts = first["artifacts"]

    def raw_and_diagnostics(work_id: str, side: int) -> tuple[dict[str, Any] | None, str | None]:
        run_record = json.loads(first["runs"][work_id][side])
        raw = artifacts[run_record["raw_response_sha256"]]
        diagnostics = json.loads(artifacts[run_record["parse_diagnostics_sha256"]])
        return (json.loads(raw) if raw.startswith(b"{") else None), diagnostics["whole_response_failure"]

    def failure(work_id: str, side: int, code: str) -> bool:
        raw, whole = raw_and_diagnostics(work_id, side)
        return raw == {"schema": pp.FAILURE_SCHEMA, "provider_failure": code} and whole == "provider_failure"

    def counts(table: dict[str, int], **expected: int) -> bool:
        return table == {**dict.fromkeys(table, 0), **expected}

    def suppressed(row: dict[str, Any]) -> set[str]:
        """Measures the builder withheld from every work, if the QC report says the same."""
        works = [w for w in first["private_report"]["works"] if w["population_id"] == row["population_id"]]
        withheld = [{name for name, value in measures.items()
                     if value["unavailable_reason"] == "applicability_not_permitted" and value["value"] is None}
                    for w in works for measures in
                    (w["final_measures"], *(c["measures"] for c in w["candidate_diagnostics"]))]
        flagged = {name for name, value in row["measure_sensitivity"].items()
                   if value["suppressed_by_disposition"]}
        return flagged if all(names == flagged for names in withheld) else {"builder and QC report disagree"}

    one_run = json.loads(first["runs"]["statement-1"][0])
    damaged = {**artifacts, one_run["candidate_sha256"]: b"{}"}
    blank = dict.fromkeys(("same_n", "different_n", "reader_abstained_or_skipped_n", "agreement"))
    drawn = {"role": {"eligible_n": 11, "sampled_n": 8}, "mode": {"eligible_n": 21, "sampled_n": 8}}
    b1 = {"support_to_proposal_rate", "support_to_support_rate", "thesis_opening_tendency"}
    return [
        ("a timeout is bound as a typed failure record", failure("brief-1", 0, "timeout")),
        ("a zero-byte reply is bound as a typed failure record", failure("brief-1", 1, "empty_response")),
        ("runs with no reply are counted as provider failures, field by field",
         all([s["counts"]["provider_failure"] for s in briefs[f]["labeler_states"]] == [3, 3]
             for f in ("role", "mode"))),
        ("an unparseable reply is kept as a reply and marked malformed",
         raw_and_diagnostics("brief-2", 0) == (None, "not_json")
         and briefs["role"]["labeler_states"][0]["counts"]["missing_or_malformed"] == 2),
        ("the same bytes are a failure record or a reply only as the caller states, and stay told apart",
         same_bytes_read_both_ways(first)),
        ("context evidence made for other settings is refused", other_settings_refused(first)),
        ("the graph with failures still builds", first["receipt"]["work_n"] == 6
         and first["receipt"]["population_n"] == 4),
        ("missing and malformed answers are counted by state",
         [s["counts"]["missing_or_malformed"] for s in role["labeler_states"]] == [5, 3]
         and [s["counts"]["missing_or_malformed"] for s in mode["labeler_states"]] == [3, 0]),
        ("a role abstention from one labeler is counted",
         solved["a_value_b_abstained"]["n"] == 1 and solved["a_abstained_b_value"]["n"] == 1),
        ("a role abstention from both labelers is counted", role["both_abstained_n"] == 1),
        ("value disagreements resolve toward A, B, another value, an abstention and pending",
         counts(solved["different_values"], n=5, toward_a=1, toward_b=1, other_value=1,
                abstention=1, pending=1)),
        ("value against abstention resolves to a value and to an abstention",
         counts(solved["a_value_b_abstained"], n=1, abstention=1)
         and counts(solved["a_abstained_b_value"], n=1, toward_b=1)),
        ("failed units are resolved and counted apart from disagreements",
         counts(failed["one_labeler_failed"], n=4, surviving_value=1, other_value=1, abstention=1, pending=1)
         and counts(failed["both_labelers_failed"], n=2, assigned=1, pending=1)),
        ("agreement counts match the scripts",
         (role["unit_n"], role["jointly_assigned_n"], role["same_value_n"]) == (25, 16, 11)
         and (mode["jointly_assigned_n"], mode["same_value_n"]) == (22, 21)),
        ("with no jointly assigned role, agreement, kappa and per-work agreement are unavailable",
         briefs["role"]["jointly_assigned_n"] == 0 and briefs["role"]["raw_agreement"] is None
         and briefs["role"]["cohens_kappa"] is None
         and briefs["role"]["per_work_raw_agreement"] == {"work_n": 0, "median": None, "min": None, "max": None}),
        ("with one mode used throughout, kappa is unavailable and raw agreement is not",
         (reports["mode"]["jointly_assigned_n"], reports["mode"]["raw_agreement"],
          reports["mode"]["cohens_kappa"]) == (7, 1.0, None)),
        ("agreed labels carry through adjudication",
         all(row[f]["agreed_but_final_differs_n"] == 0 for row in pops.values() for f in ("role", "mode"))),
        ("an empty population has an applicability record and no units",
         stopped["work_n"] == 0 and stopped["role"]["unit_n"] == 0
         and stopped["applicability_disposition"] == "insufficiently_specified"),
        ("a population of role abstentions lands on B2_only with role measures suppressed",
         reports["applicability_disposition"] == "B2_only" and suppressed(reports) == b1),
        ("an operationally inconclusive population has every measure suppressed",
         briefs["applicability_disposition"] == "insufficiently_specified"
         and suppressed(briefs) == b1 | {"argumentation_share"}),
        ("a usable population reports every measure for A, B and the final",
         statements["applicability_disposition"] == "applicable_for_B1_B2" and not suppressed(statements)),
        ("the audit counts a different value and a skipped unit as disagreements",
         role["audit"] == {"status": "completed", "eligible_n": 11, "sampled_n": 8, "same_n": 6,
                           "different_n": 1, "reader_abstained_or_skipped_n": 1, "agreement": .75}
         and mode["audit"] == {"status": "completed", "eligible_n": 21, "sampled_n": 8, "same_n": 7,
                               "different_n": 1, "reader_abstained_or_skipped_n": 0, "agreement": .875}),
        ("a small audit reports counts only, and a missing audit says so",
         reports["role"]["audit"]["status"] == "too_few_eligible_units"
         and reports["role"]["audit"]["agreement"] is None
         and briefs["role"]["audit"]["status"] == "not_done"),
        ("answers set aside after late exposure give way to a replacement reader's",
         set_aside(first, replaced, {
             field: {"status": "completed", **counted, "same_n": 8, "different_n": 0,
                     "reader_abstained_or_skipped_n": 0, "agreement": 1.0} for field, counted in drawn.items()})),
        ("answers set aside with no replacement leave the audit not done, and the report completes",
         set_aside(first, not_done, {field: {"status": "not_done", **counted, **blank}
                                     for field, counted in drawn.items()})
         and not_done["receipt"]["work_n"] == 6),
        ("the audit draw repeats", first["sample"] == second["sample"]),
        ("every artifact and report repeats byte for byte",
         all(first[key] == second[key] for key in ("artifacts", "manifest", "stage1", "report"))),
        ("a damaged record is refused by the builder and the comparison",
         refused(ReportValidationError, "artifact_hash_mismatch",
                 lambda: build_descriptive_report(first["manifest"], damaged))
         and refused(qc.LabelQCError, "artifact_hash_mismatch",
                     lambda: qc.draw_audit_sample(first["cohort"], first["protocol"], first["all_runs"],
                                                  damaged, base_seed=AUDIT_SEED, sample_size=AUDIT_SIZE))),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="existing directory for the synthetic reports")
    args = parser.parse_args(argv)
    if args.out and not args.out.is_dir():
        parser.error("--out must be an existing directory")
    first, second = run(), run()
    results = cases(first, second, run("replacement"), run("none"))
    for name, held in results:
        print(f"{'ok  ' if held else 'FAIL'} {name}")
    if args.out:
        (args.out / "label-qc-report.json").write_bytes(first["report"])
        for name, key in (("descriptive-report.json", "private_report"), ("receipt.json", "receipt")):
            (args.out / name).write_text(json.dumps(first[key], indent=2, sort_keys=True) + "\n",
                                         encoding="utf-8")
    failures = sum(not held for _, held in results)
    print(f"{len(results) - failures} of {len(results)} cases held on synthetic documents")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
