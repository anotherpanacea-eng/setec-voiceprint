# Argument pilot producers

`setec.core.argument_pilot_producers` writes the records that
[`build_descriptive_report`](argument-descriptive-report.md) reads. It is an importable,
standard-library-only module with no file or network I/O. It calls no model and measures nothing.
Field types and fixed values are in
[Issue #438](https://github.com/anotherpanacea-eng/setec-voiceprint/issues/438); the function
contract is in `specs/cam-06-argument-pilot-producers.md`.

Call the functions in this order. Every one returns bytes. Keep each result, and each supporting
file you pass in, in one dictionary keyed by lowercase SHA256: that dictionary is the builder's
`artifacts` argument.

| Step | Function |
|---|---|
| Segment a cleaned work | `make_block_map` |
| Admit it | `make_source_review` |
| Freeze | `make_cohort`, `make_protocol` (also keep `make_parser_identity()`) |
| Prepare a run | `render_prompt`, `make_context_evidence` |
| Record a run | `parse_labeler_response`, `make_label_run` |
| Adjudicate | `make_adjudication` (returns the adjudication and the final annotation) |
| Close a population | `make_applicability` |
| Build the report | `make_report_input`, whose result is `manifest_bytes` and is not an artifact |

`tools/cam06_pilot_demo.py` is a complete worked example on made-up documents.

## Replies and failures

```python
from setec.core import argument_pilot_producers as producers

# reply: the bytes received, or None if none arrived. failure_code: why, set by your transport code.
if reply:                      # any bytes at all, even a refusal in prose
    raw, failed = reply, False
else:                          # after the one allowed retry; a zero-byte body is "empty_response"
    raw, failed = producers.make_failure_response(failure_code), True
candidate, diagnostics = producers.parse_labeler_response(
    block_map, raw, run_id, transport_failure=failed)
```

The codes are `timeout`, `http_error`, `empty_response`, `refused` and `other`.
Set `transport_failure=True` only for bytes that `make_failure_response` wrote. A model reply is
always parsed as a reply, even if it copies a failure record, so the two states stay apart:
`provider_failure` means no reply arrived, and `missing_or_malformed` means a reply arrived without
a usable answer.

The parser accepts one shape, `{"paragraphs": [{"index": 1, "role": "...", "mode": "..."}]}`, and
repairs nothing. A reply wrapped in a Markdown code fence is unusable, so ask for bare JSON in the
template. `"none"` is an abstention for a role and an unsupported value for a mode. Diagnostics
hold counts only and never repeat what a model wrote.

## Limits

- `ProducerError` carries a reason code and at most an ordinal, never input text.
- Timestamps must look like `2026-01-31T09:00:00Z`. The builder, not this module, checks that
  records happened in the right order.
- `make_label_run` parses the raw response again and refuses labels it does not produce. It
  renders the prompt again from the source, block map and frozen template, and refuses any other
  prompt. It also refuses a context check whose counts do not fit, or that was made for another
  labeler, template, settings or work. The token counts themselves are the operator's.
- `make_adjudication` cannot see the block map, so the builder is what refuses entries that skip a
  paragraph.
- Consistent records are not evidence that a source is authentic, a reviewer signed, or a label is
  right. Everything these functions return belongs in private custody.
