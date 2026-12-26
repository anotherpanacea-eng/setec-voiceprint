"""Producers for the records the argument descriptive-report builder consumes.

Pure functions over bytes: no file or network I/O, no model call, no measurement.
They write consistent records; they do not establish that a source is authentic,
that a reviewer signed anything, or that a label is right.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Any

from setec.core.argument_annotation_contract import (
    ANNOTATION_SCHEMA, BLOCK_MAP_SCHEMA, ValidationError, validate_candidate_bundle,
)
from argument_feature_schema import MODE_OPTIONS, ROLE_OPTIONS


PARSER_MODULE = "setec.core.argument_pilot_producers"
PARSER_VERSION = "1"

FAILURE_SCHEMA = "setec.argument_pilot_transport_failure.v1"
DIAGNOSTICS_SCHEMA = "setec.argument_pilot_parse_diagnostics.v1"
CONTEXT_SCHEMA = "setec.argument_pilot_context_evidence.v1"
PARSER_IDENTITY_SCHEMA = "setec.argument_pilot_parser_identity.v1"

FAILURE_CODES = ("timeout", "http_error", "empty_response", "refused", "other")

_COHORT_SCHEMA = "setec.argument_report_cohort.v1"
_PROTOCOL_SCHEMA = "setec.argument_report_protocol.v1"
_REVIEW_SCHEMA = "setec.argument_source_review.v1"
_RUN_SCHEMA = "setec.argument_label_run.v1"
_ADJUDICATION_SCHEMA = "setec.argument_adjudication.v1"
_APPLICABILITY_SCHEMA = "setec.argument_applicability.v1"
_MANIFEST_SCHEMA = "setec.argument_descriptive_report_input.v1"

_NODE_DISPOSITIONS = {"prose": "measure", "boundary": "substantive_nonprose",
                      "excluded": "layout_only"}
_MARKERS = {"boundary": "[boundary: non-prose material, not labeled]",
            "excluded": "[excluded: page layout, not labeled]"}
_GROUPS = ("author", "hearing", "agency")
_GROUP_STATES = ("known", "unknown", "not_applicable")
_INDEPENDENCE = ("separate_reviewers", "distinct_model_families",
                 "same_model_repeatability", "other_declared")
_DISPOSITIONS = ("applicable_for_B1_B2", "B2_only", "insufficiently_specified",
                 "requires_separately_versioned_instrument")
_PENDING = ("insufficient_context", "unresolved_interpretation")
_PLACEHOLDER = "{paragraphs}"
_ABSTAIN_REASON = "no_supported_argumentative_function"


class ProducerError(ValueError):
    """Refusal with a stable code and optional ordinal, never input text."""

    def __init__(self, reason: str, ordinal: int | None = None):
        self.reason = reason
        self.ordinal = ordinal
        super().__init__(reason if ordinal is None else f"{reason} at ordinal {ordinal}")


# --- shared checks -----------------------------------------------------------

def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):  # UnicodeEncodeError is a ValueError
        raise ProducerError("unserializable_value") from None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bytes(value: Any) -> bytes:
    if type(value) is not bytes:
        raise ProducerError("invalid_bytes")
    return value


def _opaque(value: Any) -> str:
    """Hash of a supporting artifact, which the builder requires to be non-empty."""
    if not _bytes(value):
        raise ProducerError("empty_supporting_artifact")
    return _sha(value)


def _text(value: Any, reason: str = "invalid_id") -> str:
    if type(value) is not str or not value.strip():
        raise ProducerError(reason)
    return value


def _enum(value: Any, allowed: tuple[str, ...]) -> str:
    if type(value) is not str or value not in allowed:
        raise ProducerError("invalid_enum")
    return value


def _time(value: Any) -> str:
    # strptime alone accepts unpadded fields and a lowercase t or z, which the builder refuses.
    if type(value) is not str or len(value) != 20 or value[10] != "T" or value[19] != "Z":
        raise ProducerError("invalid_timestamp")
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ProducerError("invalid_timestamp") from None
    return value


def _keys(value: Any, names: str, ordinal: int | None = None) -> dict[str, Any]:
    if type(value) is not dict or set(value) != set(names.split()):
        raise ProducerError("invalid_keys", ordinal)
    return value


def _list(value: Any) -> list[Any]:
    if type(value) is not list:
        raise ProducerError("invalid_list")
    return value


def _record(data: bytes, schema: str) -> dict[str, Any]:
    """Read a record one of these producers wrote."""
    try:
        value = json.loads(_bytes(data).decode("utf-8"))
    except (ValueError, RecursionError):
        raise ProducerError("invalid_record") from None
    if type(value) is not dict or value.get("schema") != schema:
        raise ProducerError("unsupported_schema")
    return value


def _field(value: str | None, state: str = "assigned", reason: str | None = None) -> dict[str, Any]:
    return {"value": value, "state": state, "reason": reason}


def _annotation(block_map_sha256: str, run_id: str, entries: list[dict[str, Any]]) -> bytes:
    return _canonical({"schema": ANNOTATION_SCHEMA, "block_map_sha256": block_map_sha256,
                       "annotator_run_id": run_id, "entries": entries})


def _prose_ids(block_map: dict[str, Any]) -> list[str]:
    try:
        return [node["id"] for node in block_map["nodes"] if node["kind"] == "prose"]
    except (KeyError, TypeError):
        raise ProducerError("invalid_block_map") from None


def _validated_map(source_bytes: bytes, block_map_bytes: bytes) -> dict[str, Any]:
    """Apply the landed contract to a source and map, using a throwaway candidate."""
    block_map = _record(block_map_bytes, BLOCK_MAP_SCHEMA)
    pending = _field(None, "adjudication_pending", "insufficient_context")
    probe = _annotation(_sha(block_map_bytes), "map-check",
                        [{"unit_id": unit, "role": pending, "mode": pending}
                         for unit in _prose_ids(block_map)])
    try:
        validate_candidate_bundle(source_bytes, block_map_bytes, probe)
    except ValidationError as exc:
        raise ProducerError(exc.reason, exc.ordinal) from None
    return block_map


# --- segmentation, rendering and context fit ---------------------------------

def make_block_map(source_bytes: bytes, spans: list[tuple[int, int, str]]) -> bytes:
    """Write a block map from ordered (start, end, kind) codepoint spans."""
    try:
        source = _bytes(source_bytes).decode("utf-8")
    except UnicodeDecodeError:
        raise ProducerError("invalid_utf8") from None
    nodes = []
    for ordinal, span in enumerate(_list(spans)):
        if type(span) not in (tuple, list) or len(span) != 3:
            raise ProducerError("invalid_span", ordinal)
        start, end, kind = span
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(source):
            raise ProducerError("invalid_span", ordinal)
        if type(kind) is not str or kind not in _NODE_DISPOSITIONS:
            raise ProducerError("invalid_node_kind", ordinal)
        nodes.append({"id": f"n{ordinal + 1}", "kind": kind, "start": start, "end": end,
                      "text_sha256": _sha(source[start:end].encode("utf-8")),
                      "disposition": _NODE_DISPOSITIONS[kind]})
    result = _canonical({"schema": BLOCK_MAP_SCHEMA, "source_sha256": _sha(source_bytes),
                         "nodes": nodes})
    _validated_map(source_bytes, result)
    return result


def render_prompt(source_bytes: bytes, block_map_bytes: bytes, template_bytes: bytes) -> bytes:
    """Fill the template's one {paragraphs} placeholder with the numbered work."""
    block_map = _validated_map(source_bytes, block_map_bytes)
    try:
        template = _bytes(template_bytes).decode("utf-8")
    except UnicodeDecodeError:
        raise ProducerError("invalid_utf8") from None
    if template.count(_PLACEHOLDER) != 1:
        raise ProducerError("invalid_template_placeholder")
    source = source_bytes.decode("utf-8")
    parts = []
    index = 0
    for node in block_map["nodes"]:
        if node["kind"] == "prose":
            index += 1
            parts.append(f"[paragraph {index}]\n{source[node['start']:node['end']]}")
        else:
            parts.append(_MARKERS[node["kind"]])
    before, after = template.split(_PLACEHOLDER)
    return (before + "\n\n".join(parts) + after).encode("utf-8")


def _fits(context_limit_tokens: Any, prompt_tokens: Any, max_output_tokens: Any,
          answer_estimate_tokens: Any) -> bool:
    counts = (context_limit_tokens, prompt_tokens, max_output_tokens, answer_estimate_tokens)
    if any(type(count) is not int or count <= 0 for count in counts):
        raise ProducerError("invalid_token_count")
    return (prompt_tokens + max_output_tokens <= context_limit_tokens
            and max_output_tokens >= 2 * answer_estimate_tokens)


def make_context_evidence(*, labeler_id: str, template_bytes: bytes, settings_bytes: bytes,
                          block_map_bytes: bytes, context_limit_tokens: int, prompt_tokens: int,
                          max_output_tokens: int, answer_estimate_tokens: int) -> bytes:
    """Record one whole-work context check, with the fit result computed here.

    A work fits when the prompt plus the output allowance is within the limit and
    the allowance is at least twice the estimated size of a complete answer.
    """
    _record(block_map_bytes, BLOCK_MAP_SCHEMA)
    fits = _fits(context_limit_tokens, prompt_tokens, max_output_tokens, answer_estimate_tokens)
    return _canonical({"schema": CONTEXT_SCHEMA, "labeler_id": _text(labeler_id),
                       "prompt_template_sha256": _opaque(template_bytes),
                       "settings_sha256": _opaque(settings_bytes),
                       "block_map_sha256": _sha(block_map_bytes),
                       "context_limit_tokens": context_limit_tokens,
                       "prompt_tokens": prompt_tokens, "max_output_tokens": max_output_tokens,
                       "answer_estimate_tokens": answer_estimate_tokens, "fits": fits})


# --- labeler responses -------------------------------------------------------

def make_parser_identity() -> bytes:
    """The parser identity artifact every labeler entry in a protocol binds."""
    return _canonical({"schema": PARSER_IDENTITY_SCHEMA, "module": PARSER_MODULE,
                       "parser_version": PARSER_VERSION})


def make_failure_response(code: str) -> bytes:
    """Stand-in raw response for a run whose final attempt returned no bytes."""
    return _canonical({"schema": FAILURE_SCHEMA, "provider_failure": _enum(code, FAILURE_CODES)})


class _Repeated:
    """Marks a JSON key that appeared twice, so neither value is silently chosen."""


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        result[key] = _Repeated() if key in result else value
    return result


def _not_json(_token: str) -> None:
    raise ValueError  # NaN and Infinity are Python extensions, not JSON


def _parse_value(item: dict[str, Any], name: str, options: tuple[str, ...]) -> dict[str, Any]:
    if name not in item:
        return _field(None, "missing_or_malformed", "missing_response_field")
    value = item[name]
    if type(value) is str and value in options:
        return _field(value)
    if name == "role" and type(value) is str and value == "none":
        return _field(None, "substantive_abstention", _ABSTAIN_REASON)
    return _field(None, "missing_or_malformed", "unsupported_response_value")


def _paragraph_list(raw: bytes) -> tuple[list[Any] | None, str | None]:
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                           parse_constant=_not_json)
    except (ValueError, RecursionError):
        return None, "not_json"
    if type(value) is not dict:
        return None, "not_object"
    if type(value.get("paragraphs")) is not list:
        return None, "no_paragraph_list"
    return value["paragraphs"], None


def parse_labeler_response(block_map_bytes: bytes, raw_response_bytes: bytes,
                           annotator_run_id: str, *, transport_failure: bool) -> tuple[bytes, bytes]:
    """Turn one raw response into (candidate annotation, parse diagnostics).

    `transport_failure` says who wrote the bytes: True only when the caller wrote
    them with make_failure_response. A model reply is always parsed as a reply,
    even one that copies the failure record's shape.
    """
    units = _prose_ids(_record(block_map_bytes, BLOCK_MAP_SCHEMA))
    if not _bytes(raw_response_bytes):
        raise ProducerError("empty_raw_response")
    _text(annotator_run_id)
    if type(transport_failure) is not bool:
        raise ProducerError("invalid_transport_failure_flag")
    counts = dict.fromkeys(("ignored_items", "duplicate_indexes", "units_missing",
                            "fields_unsupported", "fields_missing"), 0)
    entries = []
    if transport_failure:
        if raw_response_bytes not in {make_failure_response(code) for code in FAILURE_CODES}:
            raise ProducerError("not_a_failure_record")
        whole = "provider_failure"
        blank = _field(None, "provider_failure", "provider_failure")
    else:
        items, whole = _paragraph_list(raw_response_bytes)
        blank = _field(None, "missing_or_malformed", "missing_response_field")
    if whole is not None:
        entries = [{"unit_id": unit, "role": blank, "mode": blank} for unit in units]
    else:
        by_index: dict[int, list[dict[str, Any]]] = {}
        for item in items:
            index = item.get("index") if type(item) is dict else None
            if type(index) is int and 1 <= index <= len(units):
                by_index.setdefault(index, []).append(item)
            else:
                counts["ignored_items"] += 1
        for index, unit in enumerate(units, 1):
            found = by_index.get(index, [])
            if len(found) == 1:
                role = _parse_value(found[0], "role", ROLE_OPTIONS)
                mode = _parse_value(found[0], "mode", MODE_OPTIONS)
                for field in (role, mode):
                    counts["fields_unsupported"] += field["reason"] == "unsupported_response_value"
                    counts["fields_missing"] += field["reason"] == "missing_response_field"
            elif found:
                counts["duplicate_indexes"] += 1
                role = mode = _field(None, "missing_or_malformed", "unsupported_response_value")
            else:
                counts["units_missing"] += 1
                role = mode = blank
            entries.append({"unit_id": unit, "role": role, "mode": mode})
    diagnostics = {"schema": DIAGNOSTICS_SCHEMA, "parser_version": PARSER_VERSION,
                   "whole_response_failure": whole, **counts}
    return (_annotation(_sha(block_map_bytes), annotator_run_id, entries), _canonical(diagnostics))


# --- admission and freezes ---------------------------------------------------

def make_source_review(source_bytes: bytes, block_map_bytes: bytes, *, work_id: str,
                       reviewer_id: str, reviewed_at: str, evidence_bytes: bytes) -> bytes:
    _validated_map(source_bytes, block_map_bytes)
    return _canonical({"schema": _REVIEW_SCHEMA, "work_id": _text(work_id),
                       "source_sha256": _sha(source_bytes),
                       "block_map_sha256": _sha(block_map_bytes),
                       "reviewer_id": _text(reviewer_id), "reviewed_at": _time(reviewed_at),
                       "source_disposition": "admitted_for_declared_pilot",
                       "map_disposition": "reviewed_whole_work_map",
                       "evidence_sha256": _opaque(evidence_bytes)})


def _check_groups(groups: Any, ordinal: int) -> dict[str, Any]:
    _keys(groups, " ".join(_GROUPS), ordinal)
    for name in _GROUPS:
        group = _keys(groups[name], "state ids", ordinal)
        state = _enum(group["state"], _GROUP_STATES)
        ids = [_text(item) for item in _list(group["ids"])]
        if (state == "known") != bool(ids) or len(set(ids)) != len(ids):
            raise ProducerError("invalid_group", ordinal)
    return groups


def make_cohort(*, cohort_id: str, frozen_at: str, populations: list[str],
                works: list[dict[str, Any]], source_reviews: list[bytes]) -> bytes:
    """Freeze the cohort. `source_reviews` holds one review per work, in work order."""
    names = [_text(item) for item in _list(populations)]
    if not names or len(set(names)) != len(names):
        raise ProducerError("invalid_populations")
    if len(_list(works)) != len(_list(source_reviews)):
        raise ProducerError("source_review_coverage")
    seen: set[tuple[Any, ...]] = set()
    rows = []
    for ordinal, (work, review_bytes) in enumerate(zip(works, source_reviews)):
        _keys(work, "work_id population_id source_identity version_identity "
                    "duplicate_family_id groups", ordinal)
        for key in ("work_id", "population_id", "source_identity", "version_identity",
                    "duplicate_family_id"):
            _text(work[key])
        if work["population_id"] not in names:
            raise ProducerError("unknown_population", ordinal)
        review = _record(review_bytes, _REVIEW_SCHEMA)
        if review["work_id"] != work["work_id"]:
            raise ProducerError("source_review_mismatch", ordinal)
        for identity in (("work", work["work_id"]), ("family", work["duplicate_family_id"]),
                         ("source", review["source_sha256"]),
                         ("version", work["source_identity"], work["version_identity"])):
            if identity in seen:
                raise ProducerError("duplicate_work_identity", ordinal)
            seen.add(identity)
        rows.append({**work, "groups": _check_groups(work["groups"], ordinal),
                     "source_sha256": review["source_sha256"],
                     "block_map_sha256": review["block_map_sha256"],
                     "source_review_sha256": _sha(review_bytes)})
    return _canonical({"schema": _COHORT_SCHEMA, "cohort_id": _text(cohort_id),
                       "frozen_at": _time(frozen_at), "populations": names, "works": rows})


def make_protocol(*, protocol_id: str, frozen_at: str, rubric_bytes: bytes,
                  adjudication_rule_bytes: bytes, applicability_form_bytes: bytes,
                  adjudicator_id: str, applicability_reviewer_id: str,
                  labelers: list[dict[str, Any]], independence_basis: str,
                  independence_note: str) -> bytes:
    """Freeze the protocol.

    Each labeler is {labeler_id, identity_bytes, settings_bytes, prompt_template_bytes}.
    The parser identity is always this module's.
    """
    if len(_list(labelers)) != 2:
        raise ProducerError("invalid_labelers")
    rows = []
    for ordinal, labeler in enumerate(labelers):
        _keys(labeler, "labeler_id identity_bytes settings_bytes prompt_template_bytes", ordinal)
        rows.append({"labeler_id": _text(labeler["labeler_id"]),
                     "identity_sha256": _opaque(labeler["identity_bytes"]),
                     "settings_sha256": _opaque(labeler["settings_bytes"]),
                     "prompt_template_sha256": _opaque(labeler["prompt_template_bytes"]),
                     "parser_identity_sha256": _sha(make_parser_identity())})
    if rows[0]["labeler_id"] == rows[1]["labeler_id"]:
        raise ProducerError("duplicate_labeler")
    return _canonical({"schema": _PROTOCOL_SCHEMA, "protocol_id": _text(protocol_id),
                       "frozen_at": _time(frozen_at), "rubric_sha256": _opaque(rubric_bytes),
                       "adjudication_rule_sha256": _opaque(adjudication_rule_bytes),
                       "applicability_form_sha256": _opaque(applicability_form_bytes),
                       "adjudicator_id": _text(adjudicator_id),
                       "applicability_reviewer_id": _text(applicability_reviewer_id),
                       "labelers": rows,
                       "independence_basis": _enum(independence_basis, _INDEPENDENCE),
                       "independence_note": _text(independence_note)})


# --- runs, adjudication and applicability ------------------------------------

def _frozen(cohort_bytes: bytes, protocol_bytes: bytes) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    hashes = {"cohort_sha256": _sha(_bytes(cohort_bytes)),
              "protocol_sha256": _sha(_bytes(protocol_bytes))}
    return _record(cohort_bytes, _COHORT_SCHEMA), _record(protocol_bytes, _PROTOCOL_SCHEMA), hashes


def _work(cohort: dict[str, Any], work_id: Any) -> dict[str, Any]:
    for work in cohort["works"]:
        if work["work_id"] == work_id:
            return work
    raise ProducerError("unknown_work")


def _bound(record: dict[str, Any], hashes: dict[str, str]) -> dict[str, Any]:
    if any(record[key] != value for key, value in hashes.items()):
        raise ProducerError("frozen_record_mismatch")
    return record


def make_label_run(cohort_bytes: bytes, protocol_bytes: bytes, candidate_bytes: bytes, *,
                   run_id: str, work_id: str, labeler_id: str, context_checked_at: str,
                   started_at: str, completed_at: str, source_bytes: bytes,
                   block_map_bytes: bytes, prompt_template_bytes: bytes,
                   rendered_prompt_bytes: bytes, raw_response_bytes: bytes,
                   parse_diagnostics_bytes: bytes, context_evidence_bytes: bytes) -> bytes:
    """Bind one run. The prompt is rendered and the raw response parsed again, so
    the prompt, candidate and diagnostics must be exactly what this work, the
    frozen template and that response produce. The context fit is computed again too.
    """
    cohort, protocol, hashes = _frozen(cohort_bytes, protocol_bytes)
    work = _work(cohort, work_id)
    labeler = next((row for row in protocol["labelers"] if row["labeler_id"] == labeler_id), None)
    if labeler is None:
        raise ProducerError("unknown_labeler")
    if _sha(_bytes(block_map_bytes)) != work["block_map_sha256"]:
        raise ProducerError("block_map_mismatch")
    if _sha(_bytes(source_bytes)) != work["source_sha256"]:
        raise ProducerError("source_mismatch")
    if _sha(_bytes(prompt_template_bytes)) != labeler["prompt_template_sha256"]:
        raise ProducerError("prompt_template_mismatch")
    if render_prompt(source_bytes, block_map_bytes, prompt_template_bytes) != rendered_prompt_bytes:
        raise ProducerError("rendered_prompt_mismatch")
    diagnostics = _record(parse_diagnostics_bytes, DIAGNOSTICS_SCHEMA)
    parsed = parse_labeler_response(
        block_map_bytes, raw_response_bytes, run_id,
        transport_failure=diagnostics.get("whole_response_failure") == "provider_failure")
    if parsed != (candidate_bytes, parse_diagnostics_bytes):
        raise ProducerError("parse_mismatch")
    context = _record(context_evidence_bytes, CONTEXT_SCHEMA)
    if (context["labeler_id"] != labeler_id
            or context["block_map_sha256"] != work["block_map_sha256"]
            or any(context[key] != labeler[key]
                   for key in ("prompt_template_sha256", "settings_sha256"))):
        raise ProducerError("context_evidence_mismatch")
    fits = _fits(*(context.get(key) for key in ("context_limit_tokens", "prompt_tokens",
                                                "max_output_tokens", "answer_estimate_tokens")))
    if context.get("fits") is not fits:
        raise ProducerError("context_evidence_mismatch")
    if not fits:
        raise ProducerError("context_does_not_fit")
    return _canonical({"schema": _RUN_SCHEMA, "run_id": run_id, "work_id": work_id, **hashes,
                       "labeler_id": labeler_id, "context_checked_at": _time(context_checked_at),
                       "started_at": _time(started_at), "completed_at": _time(completed_at),
                       "source_sha256": work["source_sha256"],
                       "block_map_sha256": work["block_map_sha256"],
                       "candidate_sha256": _sha(candidate_bytes),
                       "rendered_prompt_sha256": _opaque(rendered_prompt_bytes),
                       "raw_response_sha256": _opaque(raw_response_bytes),
                       "parse_diagnostics_sha256": _sha(parse_diagnostics_bytes),
                       "parser_identity_sha256": labeler["parser_identity_sha256"],
                       "context_evidence_sha256": _sha(context_evidence_bytes)})


def _final_field(choice: Any, options: tuple[str, ...], *, is_role: bool, ordinal: int) -> dict[str, Any]:
    if type(choice) is dict and len(choice) == 1:
        (kind, value), = choice.items()
        if kind == "value" and type(value) is str and value in options:
            return _field(value)
        if kind == "abstain" and value is True and is_role:
            return _field(None, "substantive_abstention", _ABSTAIN_REASON)
        if kind == "pending" and type(value) is str and value in _PENDING:
            return _field(None, "adjudication_pending", value)
    raise ProducerError("invalid_adjudication_choice", ordinal)


def make_adjudication(cohort_bytes: bytes, protocol_bytes: bytes, label_runs: list[bytes], *,
                      adjudication_id: str, work_id: str, completed_at: str,
                      entries: list[dict[str, Any]]) -> tuple[bytes, bytes]:
    """Return (adjudication, final annotation). `label_runs` may be in either order."""
    cohort, protocol, hashes = _frozen(cohort_bytes, protocol_bytes)
    work = _work(cohort, work_id)
    by_labeler = {}
    for data in _list(label_runs):
        run = _bound(_record(data, _RUN_SCHEMA), hashes)
        if run["work_id"] != work_id:
            raise ProducerError("label_run_mismatch")
        by_labeler[run["labeler_id"]] = _sha(data)
    order = [row["labeler_id"] for row in protocol["labelers"]]
    if len(label_runs) != 2 or set(by_labeler) != set(order):
        raise ProducerError("invalid_label_runs")
    finals, decisions = [], []
    for ordinal, entry in enumerate(_list(entries)):
        _keys(entry, "unit_id role mode role_justification mode_justification", ordinal)
        unit = _text(entry["unit_id"])
        finals.append({"unit_id": unit,
                       "role": _final_field(entry["role"], ROLE_OPTIONS, is_role=True, ordinal=ordinal),
                       "mode": _final_field(entry["mode"], MODE_OPTIONS, is_role=False, ordinal=ordinal)})
        decisions.append({"unit_id": unit,
                          "role_justification": _text(entry["role_justification"], "empty_justification"),
                          "mode_justification": _text(entry["mode_justification"], "empty_justification")})
    final = _annotation(work["block_map_sha256"], _text(adjudication_id), finals)
    adjudication = _canonical({"schema": _ADJUDICATION_SCHEMA, "adjudication_id": adjudication_id,
                               "work_id": work_id, **hashes,
                               "source_sha256": work["source_sha256"],
                               "block_map_sha256": work["block_map_sha256"],
                               "adjudicator_id": protocol["adjudicator_id"],
                               "completed_at": _time(completed_at),
                               "disposition": "completed_with_unresolved_preserved",
                               "label_run_sha256": [by_labeler[name] for name in order],
                               "final_annotation_sha256": _sha(final), "decisions": decisions})
    return adjudication, final


def _by_work(works: list[dict[str, Any]], adjudications: list[bytes],
             hashes: dict[str, str]) -> list[str]:
    """Adjudication hashes in cohort work order, exactly one per listed work."""
    found: dict[str, str] = {}
    for data in _list(adjudications):
        record = _bound(_record(data, _ADJUDICATION_SCHEMA), hashes)
        if record["work_id"] in found:
            raise ProducerError("adjudication_coverage")
        found[record["work_id"]] = _sha(data)
    if set(found) != {work["work_id"] for work in works}:
        raise ProducerError("adjudication_coverage")
    return [found[work["work_id"]] for work in works]


def make_applicability(cohort_bytes: bytes, protocol_bytes: bytes, adjudications: list[bytes], *,
                       population_id: str, completed_at: str, disposition: str,
                       reasons: str) -> bytes:
    """`adjudications` holds exactly this population's records; none if it is empty."""
    cohort, protocol, hashes = _frozen(cohort_bytes, protocol_bytes)
    if population_id not in cohort["populations"]:
        raise ProducerError("unknown_population")
    works = [work for work in cohort["works"] if work["population_id"] == population_id]
    return _canonical({"schema": _APPLICABILITY_SCHEMA, "population_id": population_id, **hashes,
                       "reviewer_id": protocol["applicability_reviewer_id"],
                       "completed_at": _time(completed_at),
                       "disposition": _enum(disposition, _DISPOSITIONS),
                       "reasons": _text(reasons, "empty_reasons"),
                       "adjudication_sha256": _by_work(works, adjudications, hashes)})


def make_report_input(cohort_bytes: bytes, protocol_bytes: bytes, adjudications: list[bytes],
                      applicabilities: list[bytes]) -> bytes:
    """Write the builder's manifest, everything in cohort order."""
    cohort, _protocol, hashes = _frozen(cohort_bytes, protocol_bytes)
    ordered = _by_work(cohort["works"], adjudications, hashes)
    by_population: dict[str, str] = {}
    for data in _list(applicabilities):
        record = _bound(_record(data, _APPLICABILITY_SCHEMA), hashes)
        if record["population_id"] in by_population:
            raise ProducerError("applicability_coverage")
        by_population[record["population_id"]] = _sha(data)
    if set(by_population) != set(cohort["populations"]):
        raise ProducerError("applicability_coverage")
    return _canonical({"schema": _MANIFEST_SCHEMA, **hashes,
                       "works": [{"work_id": work["work_id"], "adjudication_sha256": key}
                                 for work, key in zip(cohort["works"], ordered)],
                       "populations": [{"population_id": name, "applicability_sha256": by_population[name]}
                                       for name in cohort["populations"]]})
