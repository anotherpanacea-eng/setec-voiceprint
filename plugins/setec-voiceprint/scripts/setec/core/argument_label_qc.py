"""Label-quality comparison for a two-labeler, adjudicated argument pilot.

Describes how two labelers, the adjudication and a blind audit reader compare.
The adjudicated annotation is a reference, not ground truth, and nothing here
passes or fails a labeler. Pure functions over bytes: no file or network I/O.
Every output names works or units and belongs in private custody.
"""

from __future__ import annotations

import hashlib
import json
import random
import statistics
from typing import Any, Mapping

from setec.core.argument_annotation_contract import ValidationError, validate_candidate_bundle
from setec.core.argument_descriptive_report import MEASURES
from argument_feature_schema import MODE_OPTIONS, ROLE_OPTIONS


SAMPLE_SCHEMA = "setec.argument_label_qc_audit_sample.v1"
ANSWERS_SCHEMA = "setec.argument_label_qc_audit_answers.v1"
STAGE1_SCHEMA = "setec.argument_label_qc_stage1.v1"
REPORT_SCHEMA = "setec.argument_label_qc_report.v1"

AUDIT_RATE_FLOOR = 10  # below this many eligible units the audit reports counts only

FIELDS = (("role", ROLE_OPTIONS), ("mode", MODE_OPTIONS))
STATES = ("assigned", "substantive_abstention", "adjudication_pending",
          "missing_or_malformed", "provider_failure")
_FAILED = ("missing_or_malformed", "provider_failure")
_FINAL_STATES = STATES[:3]


class LabelQCError(ValueError):
    """Refusal with a stable code, never input text."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _record(data: Any, schema: str) -> dict[str, Any]:
    if type(data) is not bytes:
        raise LabelQCError("invalid_bytes")
    try:
        value = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):
        raise LabelQCError("invalid_record") from None
    if type(value) is not dict or value.get("schema") != schema:
        raise LabelQCError("unsupported_schema")
    return value


def _list(value: Any) -> list[Any]:
    if type(value) is not list:
        raise LabelQCError("invalid_list")
    return value


def _get(artifacts: Mapping[str, bytes], key: str) -> bytes:
    if not isinstance(artifacts, Mapping):
        raise LabelQCError("invalid_artifacts")
    data = artifacts.get(key)
    if data is None:
        raise LabelQCError("missing_artifact")
    if type(data) is not bytes or _sha(data) != key:
        raise LabelQCError("artifact_hash_mismatch")
    return data


def _units(work: dict[str, Any], annotation_sha256: str, run_id: str,
           artifacts: Mapping[str, bytes]) -> tuple[Any, ...]:
    data = _get(artifacts, annotation_sha256)
    try:
        result = validate_candidate_bundle(_get(artifacts, work["source_sha256"]),
                                           _get(artifacts, work["block_map_sha256"]), data)
    except ValidationError as exc:
        raise LabelQCError("annotation_" + exc.reason) from None
    if json.loads(data)["annotator_run_id"] != run_id:
        raise LabelQCError("annotator_run_mismatch")
    return result.candidate_projection.units


def _frozen(cohort_bytes: bytes, protocol_bytes: bytes) -> tuple[dict[str, Any], list[str], dict[str, str]]:
    cohort = _record(cohort_bytes, "setec.argument_report_cohort.v1")
    protocol = _record(protocol_bytes, "setec.argument_report_protocol.v1")
    return (cohort, [row["labeler_id"] for row in protocol["labelers"]],
            {"cohort_sha256": _sha(cohort_bytes), "protocol_sha256": _sha(protocol_bytes)})


def _labeled(cohort: dict[str, Any], labelers: list[str], hashes: dict[str, str],
             label_runs: list[bytes], artifacts: Mapping[str, bytes]) -> dict[str, dict[str, Any]]:
    """Both labelers' validated units per work, refusing gaps and strays."""
    works = {work["work_id"]: work for work in cohort["works"]}
    found: dict[tuple[str, str], tuple[dict[str, Any], str]] = {}
    for data in _list(label_runs):
        run = _record(data, "setec.argument_label_run.v1")
        key = (run["work_id"], run["labeler_id"])
        if (key in found or run["work_id"] not in works or run["labeler_id"] not in labelers
                or any(run[name] != value for name, value in hashes.items())
                or any(run[name] != works[run["work_id"]][name]
                       for name in ("source_sha256", "block_map_sha256"))):
            raise LabelQCError("label_run_mismatch")
        found[key] = (run, _sha(data))
    result = {}
    for work_id, work in works.items():
        pair = [found.get((work_id, labeler)) for labeler in labelers]
        if None in pair:
            raise LabelQCError("label_run_coverage")
        units = [_units(work, run["candidate_sha256"], run["run_id"], artifacts) for run, _ in pair]
        if any(getattr(unit, field + "_state") == "adjudication_pending"
               for side in units for unit in side for field, _ in FIELDS):
            raise LabelQCError("labeler_left_field_pending")
        result[work_id] = {"units": units, "run_sha256": [key for _, key in pair],
                           "candidate_sha256": [run["candidate_sha256"] for run, _ in pair]}
    return result


def _answer(unit: Any, field: str) -> tuple[str, str | None]:
    return getattr(unit, field + "_state"), getattr(unit, field + "_value")


def _agreed(first: Any, second: Any, field: str) -> bool:
    left = _answer(first, field)
    return left[0] == "assigned" and left == _answer(second, field)


# --- audit sample ------------------------------------------------------------

def draw_audit_sample(cohort_bytes: bytes, protocol_bytes: bytes, label_runs: list[bytes],
                      artifacts: Mapping[str, bytes], *, base_seed: int, sample_size: int) -> bytes:
    """Draw agreed units per population and field, before any adjudication.

    Eligible units are listed in cohort work order, then map order. The draw is
    random.Random("<seed>:<population>:<field>").sample; the result is written
    back in that listing order.
    """
    if type(base_seed) is not int or type(sample_size) is not int or sample_size < 1:
        raise LabelQCError("invalid_draw_settings")
    cohort, labelers, hashes = _frozen(cohort_bytes, protocol_bytes)
    labeled = _labeled(cohort, labelers, hashes, label_runs, artifacts)
    populations = []
    for population in cohort["populations"]:
        row: dict[str, Any] = {"population_id": population}
        works = [w["work_id"] for w in cohort["works"] if w["population_id"] == population]
        for field, _ in FIELDS:
            eligible = [(work_id, a.unit_id) for work_id in works
                        for a, b in zip(*labeled[work_id]["units"]) if _agreed(a, b, field)]
            picked = set(random.Random(f"{base_seed}:{population}:{field}").sample(
                eligible, min(sample_size, len(eligible))))
            row[field] = {
                "eligible_n": len(eligible), "sampled_n": len(picked),
                "sampled": [{"work_id": w, "unit_id": u} for w, u in eligible if (w, u) in picked],
                "per_work": [{"work_id": work_id,
                              "eligible_n": sum(w == work_id for w, _ in eligible),
                              "sampled_n": sum(w == work_id for w, _ in picked)}
                             for work_id in works]}
        populations.append(row)
    return _canonical({"schema": SAMPLE_SCHEMA, **hashes, "base_seed": base_seed,
                       "sample_size": sample_size, "populations": populations})


def make_audit_answers(sample_bytes: bytes, answers: dict[str, Any]) -> bytes:
    """Record the reader's answers against one drawn sample.

    `answers` maps every population to None (the audit was not done) or to
    {"role": [...], "mode": [...]}, one answer per sampled unit in sample order:
    a taxonomy value, "none" for a reader abstention, or None for a skipped unit.
    """
    sample = _record(sample_bytes, SAMPLE_SCHEMA)
    if type(answers) is not dict or set(answers) != {p["population_id"] for p in sample["populations"]}:
        raise LabelQCError("audit_answer_coverage")
    rows = []
    for population in sample["populations"]:
        given = answers[population["population_id"]]
        if given is not None:
            if type(given) is not dict or set(given) != {"role", "mode"}:
                raise LabelQCError("audit_answer_coverage")
            for field, options in FIELDS:
                if type(given[field]) is not list or len(given[field]) != population[field]["sampled_n"]:
                    raise LabelQCError("audit_answer_coverage")
                if any(value is not None and value != "none" and value not in options
                       for value in given[field]):
                    raise LabelQCError("invalid_audit_answer")
        rows.append({"population_id": population["population_id"], "answers": given})
    return _canonical({"schema": ANSWERS_SCHEMA, "audit_sample_sha256": _sha(sample_bytes),
                       "populations": rows})


def _audit(sample: dict[str, Any], answers: list[Any] | None, agreed: dict[tuple[str, str], str]) -> dict[str, Any]:
    result = {"status": "completed", "eligible_n": sample["eligible_n"], "sampled_n": sample["sampled_n"],
              "same_n": None, "different_n": None, "reader_abstained_or_skipped_n": None,
              "agreement": None}
    if answers is None:
        return {**result, "status": "not_done"}
    if sample["eligible_n"] < AUDIT_RATE_FLOOR:
        return {**result, "status": "too_few_eligible_units"}
    same = sum(value == agreed[(unit["work_id"], unit["unit_id"])]
               for unit, value in zip(sample["sampled"], answers))
    blank = sum(value in (None, "none") for value in answers)
    return {**result, "same_n": same, "different_n": len(answers) - same - blank,
            "reader_abstained_or_skipped_n": blank, "agreement": same / len(answers)}


# --- stage 1 -----------------------------------------------------------------

def _matrix(labels: tuple[str, ...], pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Counts with labeler A (the protocol's first) in rows and B in columns."""
    return {"labels": list(labels),
            "rows": [[pairs.count((first, second)) for second in labels] for first in labels]}


def cohens_kappa(pairs: list[tuple[str, str]], options: tuple[str, ...]) -> float | None:
    """Cohen's kappa, or None when it is undefined (no pairs, or chance agreement of 1)."""
    n = len(pairs)
    expected = sum(sum(a == value for a, _ in pairs) * sum(b == value for _, b in pairs)
                   for value in options)
    if not n or expected == n * n:
        return None
    observed = sum(a == b for a, b in pairs) * n
    return (observed - expected) / (n * n - expected)


def _resolution(rows: list[tuple[Any, Any, Any]]) -> dict[str, int]:
    """Where the final answer landed when the labelers' usable answers differed."""
    counts = dict.fromkeys(("n", "toward_a", "toward_b", "other_value", "abstention", "pending"), 0)
    for a, b, final in rows:
        counts["n"] += 1
        if final[0] == "adjudication_pending":
            counts["pending"] += 1
        elif final[0] == "substantive_abstention":
            counts["abstention"] += 1
        else:
            counts["toward_a" if final == a else "toward_b" if final == b else "other_value"] += 1
    return counts


def _failure_resolution(rows: list[tuple[Any, Any, Any]]) -> dict[str, Any]:
    one = dict.fromkeys(("n", "surviving_value", "other_value", "abstention", "pending"), 0)
    both = dict.fromkeys(("n", "assigned", "abstention", "pending"), 0)
    for a, b, final in rows:
        if a[0] in _FAILED and b[0] in _FAILED:
            target, value_key = both, "assigned"
        else:
            target = one
            value_key = "surviving_value" if final in (a, b) else "other_value"
        target["n"] += 1
        target[{"assigned": value_key, "substantive_abstention": "abstention",
                "adjudication_pending": "pending"}[final[0]]] += 1
    return {"one_labeler_failed": one, "both_labelers_failed": both}


def _share(count: int, total: int) -> float | None:
    return count / total if total else None


def _field_report(works: list[list[tuple[Any, Any, Any]]], field: str, options: tuple[str, ...],
                  labelers: list[str]) -> dict[str, Any]:
    rows = [row for work in works for row in work]
    n = len(rows)
    joint = [(a[1], b[1]) for a, b, _ in rows if a[0] == b[0] == "assigned"]
    same = sum(a == b for a, b in joint)
    states = [(a[0], b[0]) for a, b, _ in rows]
    final_counts = {state: sum(final[0] == state for *_, final in rows) for state in _FINAL_STATES}
    per_work = []
    for work in works:
        both = [(a, b) for a, b, _ in work if a[0] == b[0] == "assigned"]
        if both:
            per_work.append(sum(a == b for a, b in both) / len(both))
    usable = [row for row in rows if row[0][0] not in _FAILED and row[1][0] not in _FAILED]
    agreed = [row for row in usable if row[0] == row[1]]
    either = {state: sum(state in pair for pair in states) for state in STATES[1:]}
    labeler_states = []
    for side, labeler in enumerate(labelers):
        counts = {state: sum(pair[side] == state for pair in states) for state in STATES}
        labeler_states.append({"labeler_id": labeler, "counts": counts,
                               "failed_share": _share(sum(counts[s] for s in _FAILED), n)})
    report = {
        "unit_n": n,
        "labeler_states": labeler_states,
        "either_labeler_state_n": either,
        "either_labeler_state_shares": {state: _share(count, n) for state, count in either.items()},
        "jointly_assigned_n": len(joint), "same_value_n": same, "different_value_n": len(joint) - same,
        "raw_agreement": _share(same, len(joint)), "cohens_kappa": cohens_kappa(joint, options),
        "value_matrix": _matrix(options, joint), "state_matrix": _matrix(STATES, states),
        "disagreement_resolution": {
            "different_values": _resolution(
                [r for r in usable if r[0][0] == r[1][0] == "assigned" and r[0] != r[1]]),
            "a_value_b_abstained": _resolution(
                [r for r in usable if (r[0][0], r[1][0]) == ("assigned", "substantive_abstention")]),
            "a_abstained_b_value": _resolution(
                [r for r in usable if (r[0][0], r[1][0]) == ("substantive_abstention", "assigned")])},
        "failure_resolution": _failure_resolution(
            [r for r in rows if r[0][0] in _FAILED or r[1][0] in _FAILED]),
        "agreed_but_final_differs_n": sum(final != a for a, _, final in agreed),
        "final_state_counts": final_counts,
        "final_state_shares": {state: _share(count, n) for state, count in final_counts.items()},
        "per_work_raw_agreement": {
            "work_n": len(per_work), "median": statistics.median(per_work) if per_work else None,
            "min": min(per_work, default=None), "max": max(per_work, default=None)},
    }
    if field == "role":
        report["both_abstained_n"] = states.count(("substantive_abstention",) * 2)
    return report


def compare_labels(cohort_bytes: bytes, protocol_bytes: bytes, adjudications: list[bytes],
                   artifacts: Mapping[str, bytes], *, audit_sample_bytes: bytes,
                   audit_answers_bytes: bytes) -> bytes:
    """Stage 1: compare candidates, finals and the audit, before applicability."""
    cohort, labelers, hashes = _frozen(cohort_bytes, protocol_bytes)
    by_work: dict[str, dict[str, Any]] = {}
    for data in _list(adjudications):
        record = _record(data, "setec.argument_adjudication.v1")
        if record["work_id"] in by_work or any(record[k] != v for k, v in hashes.items()):
            raise LabelQCError("adjudication_mismatch")
        by_work[record["work_id"]] = record
    if set(by_work) != {work["work_id"] for work in cohort["works"]}:
        raise LabelQCError("adjudication_coverage")
    runs = [_get(artifacts, key) for work in cohort["works"]
            for key in by_work[work["work_id"]]["label_run_sha256"]]
    labeled = _labeled(cohort, labelers, hashes, runs, artifacts)

    sample = _record(audit_sample_bytes, SAMPLE_SCHEMA)
    if draw_audit_sample(cohort_bytes, protocol_bytes, runs, artifacts, base_seed=sample["base_seed"],
                         sample_size=sample["sample_size"]) != audit_sample_bytes:
        raise LabelQCError("audit_sample_mismatch")
    answers = _record(audit_answers_bytes, ANSWERS_SCHEMA)
    if answers["audit_sample_sha256"] != _sha(audit_sample_bytes) or make_audit_answers(
            audit_sample_bytes, {p["population_id"]: p["answers"] for p in answers["populations"]}
    ) != audit_answers_bytes:
        raise LabelQCError("audit_answers_mismatch")

    compared, bindings = {}, []
    for work in cohort["works"]:
        work_id, record = work["work_id"], by_work[work["work_id"]]
        item = labeled[work_id]
        if record["label_run_sha256"] != item["run_sha256"]:
            raise LabelQCError("label_run_order")
        final = _units(work, record["final_annotation_sha256"], record["adjudication_id"], artifacts)
        if any(getattr(unit, field + "_state") in _FAILED for unit in final for field, _ in FIELDS):
            raise LabelQCError("final_carries_failure")
        compared[work_id] = {field: [tuple(_answer(unit, field) for unit in row)
                                     for row in zip(*item["units"], final)] for field, _ in FIELDS}
        bindings.append({"work_id": work_id, "population_id": work["population_id"],
                         "candidate_sha256": item["candidate_sha256"],
                         "final_annotation_sha256": record["final_annotation_sha256"]})

    populations = []
    for drawn, answered in zip(sample["populations"], answers["populations"]):
        name = drawn["population_id"]
        works = [w["work_id"] for w in cohort["works"] if w["population_id"] == name]
        row: dict[str, Any] = {"population_id": name, "work_n": len(works)}
        for field, options in FIELDS:
            agreed = {(work_id, a.unit_id): _answer(a, field)[1] for work_id in works
                      for a, b in zip(*labeled[work_id]["units"]) if _agreed(a, b, field)}
            row[field] = _field_report([compared[w][field] for w in works], field, options, labelers)
            row[field]["audit"] = _audit(
                drawn[field], None if answered["answers"] is None else answered["answers"][field], agreed)
        populations.append(row)
    return _canonical({"schema": STAGE1_SCHEMA, **hashes, "labelers": labelers,
                       "audit_sample_sha256": _sha(audit_sample_bytes),
                       "audit_answers_sha256": _sha(audit_answers_bytes),
                       "works": bindings, "populations": populations})


# --- stage 2 -----------------------------------------------------------------

def _value(measures: Any, measure: str) -> int | float | None:
    value = measures[measure]["value"]
    # Every measure is a share. NaN fails the comparison too.
    if value is not None and (type(value) not in (int, float) or not 0 <= value <= 1):
        raise ValueError
    return value


def _sensitivity(works: list[dict[str, Any]], measure: str) -> dict[str, Any]:
    rows = []
    for work in works:
        a, b = (_value(item["measures"], measure) for item in work["candidate_diagnostics"])
        rows.append({"work_id": work["work_id"], "labeler_a": a, "labeler_b": b,
                     "final": _value(work["final_measures"], measure),
                     "labeler_spread": abs(a - b) if a is not None and b is not None else None})
    spreads = [row["labeler_spread"] for row in rows if row["labeler_spread"] is not None]
    finals = [row["final"] for row in rows if row["final"] is not None]
    return {"suppressed_by_disposition": False, "works": rows,
            "labeler_spread_work_n": len(spreads),
            "labeler_spread_median": statistics.median(spreads) if spreads else None,
            "labeler_spread_max": max(spreads, default=None),
            "final_work_n": len(finals),
            "final_between_work_range": max(finals) - min(finals) if finals else None}


def complete_report(stage1_bytes: bytes, private_report: Mapping[str, Any]) -> bytes:
    """Stage 2: add measure sensitivity from the builder's private report.

    The report must describe the same works, in the same populations and order, as
    stage 1. A report that does but lacks a field used here is refused as malformed.
    """
    stage1 = _record(stage1_bytes, STAGE1_SCHEMA)
    if (not isinstance(private_report, Mapping)
            or private_report.get("schema") != "setec.argument_descriptive_report.v1"):
        raise LabelQCError("unsupported_schema")
    # An iterator would pass the checks below and then be empty for the calculation.
    if any(type(private_report.get(key, [])) is not list for key in ("works", "populations")):
        raise LabelQCError("descriptive_report_malformed")
    try:
        bindings = [{"work_id": work["work_id"], "population_id": work["population_id"],
                     "candidate_sha256": [c["candidate_sha256"] for c in work["candidate_diagnostics"]],
                     "final_annotation_sha256": work["final_annotation_sha256"]}
                    for work in private_report["works"]]
        matches = (bindings == stage1["works"]
                   and [row["population_id"] for row in private_report["populations"]]
                   == [row["population_id"] for row in stage1["populations"]]
                   and all(private_report[key] == stage1[key]
                           for key in ("cohort_sha256", "protocol_sha256")))
    except (KeyError, TypeError):
        matches = False
    if not matches:
        raise LabelQCError("descriptive_report_mismatch")
    try:
        return _with_sensitivity(stage1, _sha(stage1_bytes), private_report)
    except (KeyError, TypeError, ValueError):
        raise LabelQCError("descriptive_report_malformed") from None


def _with_sensitivity(stage1: dict[str, Any], stage1_sha256: str,
                      private_report: Mapping[str, Any]) -> bytes:
    if type(private_report["manifest_sha256"]) is not str:
        raise TypeError
    populations = []
    for row, described in zip(stage1["populations"], private_report["populations"]):
        works = [w for w in private_report["works"] if w["population_id"] == row["population_id"]]
        disposition = described["applicability_disposition"]
        if type(described["measures"]) is not dict or set(described["measures"]) != set(MEASURES):
            raise TypeError
        permitted = {"applicable_for_B1_B2": MEASURES,
                     "B2_only": ("argumentation_share",),
                     "insufficiently_specified": (),
                     "requires_separately_versioned_instrument": ()}[disposition]
        populations.append({**row, "applicability_disposition": disposition, "measure_sensitivity": {
            measure: _sensitivity(works, measure) if measure in permitted
            else {"suppressed_by_disposition": True} for measure in MEASURES}})
    return _canonical({**stage1, "schema": REPORT_SCHEMA, "stage1_sha256": stage1_sha256,
                       "descriptive_manifest_sha256": private_report["manifest_sha256"],
                       "populations": populations})
