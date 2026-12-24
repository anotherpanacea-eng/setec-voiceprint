# cam-06-argument-pilot-producers

> Importable producers that write every record the landed Arc 2 descriptive-report builder consumes, so a small authorized pilot cohort can be labeled, adjudicated and reported without hand-built JSON.

- **Status:** In build (`claude/cam-06-producers-20261222`), filed 2026-12-22 with its implementation. Stacked on the pilot protocol, [`cam-06-argument-pilot-protocol.md`](cam-06-argument-pilot-protocol.md). "What changed from the reviewed draft" below lists every departure from the draft reviewed on 2026-12-12.
- **Fleet card:** CAM-06. The procedure is the pilot protocol; the cohort's identities and the owner's decision wording are in a private run plan. This file is the build contract for the producers only.
- **Tier:** near-term.
- **GPU required:** no.
- **Upstream / prior art:** the two landed Arc 2 modules, `setec.core.argument_annotation_contract` (`plugins/setec-voiceprint/references/argument-annotation-contract.md`) and `setec.core.argument_descriptive_report` (`plugins/setec-voiceprint/references/argument-descriptive-report.md`). **Voiceprint issue #438 is normative** for every record's field types and fixed values; that reference already calls it "the complete field-level contract". This spec does not retype #438. It adds what #438 lacks: the producer functions, their signatures, the response parser and the prompt renderer. Role and mode taxonomies: `setec.core.argument_feature_schema` `ROLE_OPTIONS`, `MODE_OPTIONS`.
- **License decision:** N/A. Clean-room producers for this repo's own record schemas; no third-party code or weights.
- **Base commit:** `origin/main` at `18391c1c`. The two Arc 2 modules are unchanged since the draft's base, `cc8371a6`.
- **Fleet build fields:** `tier: COMPLEX`, `builder: Claude (Opus class)`. Reason: many small functions that must emit byte-exact records a strict validator accepts.

## Motivation

The builder validates a graph of nine record kinds plus opaque supporting artifacts, and refuses on any mismatch. Before this change, main had no code that wrote any of the nine: `git grep -l` on `cc8371a6` for each schema id (`argument_block_map`, `argument_annotation_candidate`, `argument_label_run`, `argument_adjudication`, `argument_report_cohort`, `argument_report_protocol`, `argument_source_review`, `argument_applicability`, `argument_descriptive_report_input`) found only the validator, the builder, their reference docs and the builder's test. An operator would have had to hand-write every record; the builder's own test fixture (`plugins/setec-voiceprint/scripts/tests/test_argument_descriptive_report.py`, `bundle()`) shows how many cross-links that involves.

**Orthogonality:** adds no measurement, signal or verdict. It only produces inputs for the existing calculator.

## What changed from the reviewed draft

1. **The failure record is typed.** The draft's `{"provider_failure": code}` could also be a model's own reply. The record now carries `schema: setec.argument_pilot_transport_failure.v1`, and `parse_labeler_response` takes a required `transport_failure` argument that says who wrote the bytes. This is the change the pilot protocol's §17 asks for; its §8 still shows the draft's shape.
2. **Context evidence is a record, not free bytes.** `make_context_evidence` writes every field the protocol's §8 lists and computes the fit result. `make_label_run` computes the fit again from the four counts and refuses evidence that does not fit, says otherwise, or was made for another labeler, template, settings or block map.
3. **The parser identity is not an argument.** `make_protocol` always binds this module's identity, from `make_parser_identity`.
4. **Repeated JSON keys are malformed.** The draft's table did not say. Neither value is picked.
5. **A label run is parsed twice.** `make_label_run` takes the block map, parses the raw response again, and refuses a candidate or diagnostics that response does not produce. Pieces of two attempts cannot be bound as one run. One case rests on the operator's word: if a model's reply were byte for byte a failure record, the bytes alone could not say whether a reply arrived, so the diagnostics decide.

## Method

One new module, `plugins/setec-voiceprint/scripts/setec/core/argument_pilot_producers.py`, standard library only, no file or network I/O.

- **Canonical bytes.** Every record is serialized as `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`, no trailing newline. Every record includes its `schema` key.
- **Timestamps.** Strings in exactly `%Y-%m-%dT%H:%M:%SZ` (20 characters), the only form the builder's `_time` accepts. Producers refuse any other form, including `+00:00` offsets. Producers do not check time order between records; the builder does.
- **Errors.** Producers raise `ProducerError(reason)`, a `ValueError` subclass with a reason code and no input text, like the two landed modules' error classes.
- **Copied fields.** Each producer copies the cross-record values the builder compares from the record it binds (passed as bytes), not from free arguments, so a mismatch cannot be typed in.

### Functions and records

Keys and types: #438 and the builder's `_record` strings at `cc8371a6`. Argument names below are the contract.

| Function | Returns | Copies from bound records |
|---|---|---|
| `make_block_map(source_bytes: bytes, spans: list[tuple[int, int, str]]) -> bytes` | `setec.argument_block_map.v1` | `source_sha256` |
| `render_prompt(source_bytes: bytes, block_map_bytes: bytes, template_bytes: bytes) -> bytes` | rendered prompt bytes | |
| `parse_labeler_response(block_map_bytes: bytes, raw_response_bytes: bytes, annotator_run_id: str, *, transport_failure: bool) -> tuple[bytes, bytes]` | (candidate, parse diagnostics) | `block_map_sha256` |
| `make_failure_response(code: str) -> bytes` | `setec.argument_pilot_transport_failure.v1` | |
| `make_parser_identity() -> bytes` | `setec.argument_pilot_parser_identity.v1` | |
| `make_context_evidence(*, labeler_id, template_bytes, settings_bytes, block_map_bytes, context_limit_tokens, prompt_tokens, max_output_tokens, answer_estimate_tokens) -> bytes` | `setec.argument_pilot_context_evidence.v1` | artifact hashes |
| `make_source_review(source_bytes, block_map_bytes, *, work_id, reviewer_id, reviewed_at, evidence_bytes) -> bytes` | `setec.argument_source_review.v1` with the two fixed dispositions | `source_sha256`, `block_map_sha256` |
| `make_cohort(*, cohort_id, frozen_at, populations: list[str], works: list[dict], source_reviews: list[bytes]) -> bytes` | `setec.argument_report_cohort.v1` | per work: `source_sha256`, `block_map_sha256`, `source_review_sha256` from its review |
| `make_protocol(*, protocol_id, frozen_at, rubric_bytes, adjudication_rule_bytes, applicability_form_bytes, adjudicator_id, applicability_reviewer_id, labelers: list[dict], independence_basis, independence_note) -> bytes` | `setec.argument_report_protocol.v1` | artifact hashes; `parser_identity_sha256` is this module's |
| `make_label_run(cohort_bytes, protocol_bytes, candidate_bytes, *, run_id, work_id, labeler_id, context_checked_at, started_at, completed_at, source_bytes, block_map_bytes, prompt_template_bytes, rendered_prompt_bytes, raw_response_bytes, parse_diagnostics_bytes, context_evidence_bytes) -> bytes` | `setec.argument_label_run.v1` | `cohort_sha256`, `protocol_sha256`, the work's `source_sha256` and `block_map_sha256` from the cohort, `parser_identity_sha256` from the protocol's labeler entry |
| `make_adjudication(cohort_bytes, protocol_bytes, label_runs: list[bytes], *, adjudication_id, work_id, completed_at, entries: list[dict]) -> tuple[bytes, bytes]` | (adjudication, final annotation candidate) | `adjudicator_id` from the protocol; run hashes ordered by the protocol's `labelers` |
| `make_applicability(cohort_bytes, protocol_bytes, adjudications: list[bytes], *, population_id, completed_at, disposition, reasons: str) -> bytes` | `setec.argument_applicability.v1` | `reviewer_id` from the protocol's `applicability_reviewer_id` |
| `make_report_input(cohort_bytes, protocol_bytes, adjudications: list[bytes], applicabilities: list[bytes]) -> bytes` | `setec.argument_descriptive_report_input.v1` | everything, in cohort order |

`make_cohort` takes one source review per work, in work order. Each of its `works` is `{work_id, population_id, source_identity, version_identity, duplicate_family_id, groups}`. Each of `make_protocol`'s `labelers` is `{labeler_id, identity_bytes, settings_bytes, prompt_template_bytes}`. `make_adjudication`, `make_applicability` and `make_report_input` accept their input records in any order and write the order the builder needs.

Notes from #438 and the builder that producers enforce early, with `ProducerError`:

- `labelers` has exactly two entries with distinct `labeler_id`s; `independence_basis` is one of the four builder values.
- Work ids, `duplicate_family_id`s, source hashes and source-plus-version pairs are unique within a cohort.
- `reasons` in an applicability record is one non-empty string, not a list. `disposition` is one of the four builder values.
- A population with no works is allowed: it appears in `populations` with no `works` entries, and its applicability record lists no adjudications.

### Block map and rendering

- `spans` is an ordered list of `(start, end, kind)` with half-open **Unicode codepoint** offsets into the decoded source, `kind` in `prose`, `boundary`, `excluded`. Ids are `n1..nN` over all nodes. Kind and disposition pairs are fixed by the contract (`prose/measure`, `boundary/substantive_nonprose`, `excluded/layout_only`). Segmentation is operator input; this module never infers paragraphs.
- `render_prompt` fills the template with the work's prose nodes numbered **1..K in map order (1-based)**. A prose node is the line `[paragraph N]` followed by its exact text. Boundary and excluded nodes appear as a fixed one-line marker so adjacency is visible, with no number and none of their text. The template is an argument: this module ships no prompt wording. The pilot's template is a private protocol artifact bound by `prompt_template_sha256`, so a wording change after the instrument trial needs no repo change. The template's only placeholder is `{paragraphs}`; rendering refuses a template without exactly one.

### Response parsing

`parse_labeler_response` has its own parser; it does not call `argument_judge.validate_labels`, which turns missing and unsupported values alike into `None`. The accepted shape, the same for API and manifest labelers, is a JSON object `{"paragraphs": [{"index": i, "role": r, "mode": m}, ...]}` with `i` an integer 1..K. A manifest labeler's file is stored byte for byte as the raw response. The parser always returns one candidate entry per prose unit in map order (entry `{"unit_id", "role", "mode"}`, each field `{"value", "state", "reason"}`).

| Case | Result |
|---|---|
| `transport_failure=True` and the bytes are exactly a record from `make_failure_response` | every field `provider_failure`/`provider_failure` |
| `transport_failure=True` and the bytes are anything else, or the raw response is empty | `ProducerError` |
| Not UTF-8 JSON, not an object, `paragraphs` missing or not a list | every field `missing_or_malformed`/`missing_response_field` |
| An item that is not an object, or whose `index` is not an integer in 1..K | item ignored; counted in diagnostics |
| A key repeated inside one object | that key's value counts as unusable: a repeated `role` is unsupported, a repeated `index` makes the item ignored, a repeated `paragraphs` is a missing list |
| Two or more items with the same `index` | that unit's fields `missing_or_malformed`/`unsupported_response_value`; counted |
| No item for a unit | that unit's fields `missing_or_malformed`/`missing_response_field` |
| Field absent in an item | `missing_or_malformed`/`missing_response_field` |
| Field present, a member of `ROLE_OPTIONS`/`MODE_OPTIONS` | `assigned` |
| Role is the literal `"none"` | `substantive_abstention`/`no_supported_argumentative_function` |
| Field present, any other value (including `"none"` as a mode) | `missing_or_malformed`/`unsupported_response_value` |

With `transport_failure=False` the bytes are always read as a model reply, so a reply that copies the failure record is `no_paragraph_list`, never a provider failure. No near-miss coercion: a JSON object inside a Markdown code fence is `not_json`, so the prompt template must ask for bare JSON. `NaN` and `Infinity` are not JSON. An integer too long for Python to convert (over 4,300 digits by default) also makes the reply `not_json`. `PARSER_VERSION` is a module constant; the parser identity artifact is the module name and `PARSER_VERSION`.

**Parse diagnostics** are canonical JSON with exactly these keys: `schema` (`setec.argument_pilot_parse_diagnostics.v1`), `parser_version`, `whole_response_failure` (null or one of `provider_failure`, `not_json`, `not_object`, `no_paragraph_list`), `ignored_items`, `duplicate_indexes`, `units_missing`, `fields_unsupported`, `fields_missing`. The two field counts cover units with exactly one item; `duplicate_indexes` and `units_missing` count units. All counts are 0 when `whole_response_failure` is set. Counts only. They never echo a response value, because a model can quote source text in a bad field.

**Transport failure.** `make_failure_response(code)` returns `{"provider_failure": code, "schema": "setec.argument_pilot_transport_failure.v1"}` with `code` in `timeout`, `http_error`, `empty_response`, `refused`, `other`. It has no `paragraphs` key, so it can never be read as labels. No provider error text goes in it. The record is non-empty because the builder refuses an empty supporting artifact.

### Adjudication input

`entries` holds one dict per prose unit in map order: `unit_id`, `role`, `mode`, `role_justification`, `mode_justification`. Each of `role` and `mode` is one of:

- `{"value": <taxonomy member>}`, giving `assigned`;
- `{"abstain": true}` (role only), giving `substantive_abstention`/`no_supported_argumentative_function`;
- `{"pending": "insufficient_context"}` or `{"pending": "unresolved_interpretation"}`, giving `adjudication_pending`.

The adjudicator may not carry `missing_or_malformed` or `provider_failure` into the final annotation; the producer refuses them. Both justifications are non-empty, non-whitespace strings for every unit, agreed or not. The final annotation's `annotator_run_id` equals `adjudication_id`; `disposition` is `completed_with_unresolved_preserved`.

### Supporting artifacts

The builder checks these only for presence, non-empty bytes and hash; it cannot judge their content. `make_label_run` also checks that the diagnostics and candidate are what the raw response parses to, that the rendered prompt is byte for byte what the frozen template gives for this work, and that the context evidence belongs to this run and fits.

| Artifact | Pilot content (#438 lists) |
|---|---|
| rubric, adjudication rule, applicability form | the private protocol texts |
| labeler identity, settings | model or reviewer name, model family, route (keyed call, agent seat, human), date; generation settings. One identity artifact per labeler, so each labeler's route is recorded separately |
| prompt template | the private template bytes |
| parser identity | module name and `PARSER_VERSION` |
| source review evidence | exact version and date, rights, whole-work boundaries, and how the cleaned source was derived from the raw document and mapped to blocks |
| rendered prompt, raw response, parse diagnostics | per run, as produced |
| context evidence | written by `make_context_evidence`: labeler, template, settings and block map hashes, context limit, prompt size, output allowance, answer-size estimate and `fits` (prompt plus allowance within the limit, and allowance at least twice the estimate; the whole work in one context, never truncated). The four counts are the operator's, in the provider's tokens |

## Contract (the testable interface)

- **task_surface:** none. Library only; no CLI, no `capabilities.d/` fragment, no claim-license surface, like the two landed modules. A CLI can follow if the pilot shows a need.
- **Claim license:** unchanged from the builder: the outputs are inputs to a private descriptive report and a content-free receipt; no admission, calibration, baseline or verdict.
- **Deliverables:** the module; `plugins/setec-voiceprint/scripts/tests/test_argument_pilot_producers.py`; `plugins/setec-voiceprint/references/argument-pilot-producers.md`; a `changelog.d/` fragment.
- **Dependencies:** none new.

## Test contract

File `plugins/setec-voiceprint/scripts/tests/test_argument_pilot_producers.py`, synthetic text only. Run single-process: `py -3.12 -m pytest plugins/setec-voiceprint/scripts/tests/test_argument_pilot_producers.py -q`.

1. **End-to-end.** Two populations, one of them empty; two works in the other, each with a boundary node, an excluded node and a non-ASCII paragraph; two labelers. Built only from this module's producers plus opaque fixture bytes, the graph passes `build_descriptive_report`, and the artifact map holds nothing unused.
2. **Block map.** A non-ASCII source with codepoint spans validates under `validate_candidate_bundle`. Refusals by the contract's own reasons: overlap (`unordered_span`), whitespace-only prose (`empty_measurement_node`), no prose (`no_measurement_units`), non-whitespace outside all spans (`unmapped_substantive_text`).
3. **Rendering and index mapping.** A map with prose, boundary and excluded nodes renders prose as 1..K only; a response keyed to those numbers lands on the right `unit_id`s. A template with zero or two `{paragraphs}` placeholders is refused.
4. **Parsing.** One case per row of the parsing table. Diagnostics contain no string from the response (checked with a response whose bad field holds a sentinel string).
5. **Transport failure.** Every field `provider_failure`; the graph still builds. A model reply that copies the record is not a provider failure, and a label reply passed as a failure record is refused.
6. **Adjudication.** A pending entry stays `adjudication_pending` in the final annotation. An abstained role with an assigned mode passes the builder and counts toward mode coverage only (#438 acceptance 3). An entry carrying `missing_or_malformed` is refused by the producer. `annotator_run_id` equals `adjudication_id`.
7. **Copied fields.** `adjudicator_id` and the applicability `reviewer_id` come from the protocol; `parser_identity_sha256` in a label run comes from the protocol's labeler entry; `make_cohort` refuses duplicate `duplicate_family_id`s and source-plus-version pairs before the builder sees them.
8. **Timestamps.** A `+00:00` timestamp, or a lowercase `t` or `z`, is refused by the producer.
9. **Determinism.** Same inputs give byte-identical output.
10. **Run binding.** A label run is refused when its raw response comes from another attempt than its labels, when the check does not fit, at each limit's edge, or was made for another template or settings.
11. **No regression and packaging.** `test_argument_annotation_contract.py`, `test_argument_descriptive_report.py` and `test_argument_judge.py` pass unchanged; `tools/check_layering.py` passes (the module is L1 and imports only L0 and L1); no flat launcher is added under `scripts/`; the module imports with only the standard library present (#438's packaging acceptance).

## Calibration posture

Nothing is calibrated. The producers make a descriptive pilot possible; they do not change `baselines/argument_register_baselines.yaml` (still the C0 seed) or `SignalBaseline`. Results under a pilot prompt are not comparable with the public-debate paper anchors, and the report must say so.

## Out of scope / non-goals

- Editing `argument_judge.py`, `argument_decision_audit` or its contract fixture. The pinned default prompt fingerprint is in `plugins/setec-voiceprint/references/contract_fixtures/argument_decision_audit.json`; this card leaves it alone.
- Any change to the two landed Arc 2 modules. If a producer cannot meet a builder rule, that is a separate reviewed change to the builder.
- A C1 baseline row, a baseline builder, `n`/`sd` fields on `SignalBaseline`, AI comparison, discrimination rows.
- Prompt wording. The template is a private protocol artifact.
- Running the pilot, and the private glue that reads files and calls models.

## Verification log

- 2026-12-12, against `cc8371a6`: builder key sets and rules, the contract's state and reason vocabulary, #438's field list, and the absence of any producer for the nine schema ids.
- 2026-12-22, against `18391c1c`: no commit since `cc8371a6` touches `argument_annotation_contract.py` or `argument_descriptive_report.py`. The module's output is accepted by both, unchanged, in the test suite and in `tools/cam06_pilot_demo.py`.
