# cam-06-label-qc-comparison

> The label-quality comparison the CAM-06 pilot protocol requires: how two labelers, the adjudication and a blind audit reader compare, per population and field, in two stages.

- **Status:** Built, filed 2026-12-22 with its implementation; demonstration extended 2026-12-26. It is a separate change from the producers it follows, [`cam-06-argument-pilot-producers.md`](cam-06-argument-pilot-producers.md).
- **Tier:** near-term. **GPU required:** no. **License decision:** N/A.
- **Authority:** [`cam-06-argument-pilot-protocol.md`](cam-06-argument-pilot-protocol.md) §11 (audit sample), §13 (the two stages) and §14 item 2. It also covers `argscope-calibration.md` §3.2 items 1 to 5. Item 6, intervals, is out of scope: that spec reports none below 10 works, and the pilot has six per population.

## Motivation

The descriptive builder refuses to run without an applicability record, and it suppresses measures by disposition. So the figures an applicability decision rests on cannot come from the builder's report. That report also has no unit-level comparison between a labeler and the final annotation, so it cannot say how disagreements were resolved.

**Orthogonality:** no new signal or measure of a text. It describes the labels.

## Contract

One standard-library module, `plugins/setec-voiceprint/scripts/setec/core/argument_label_qc.py`. Library only: no CLI, no `capabilities.d/` fragment, no task surface, no file or network I/O. Inputs are the bytes the producers wrote, plus the same hash-to-bytes artifact map the builder takes. Refusals are `LabelQCError(reason)`, a code with no input text.

| Function | When | Returns |
|---|---|---|
| `draw_audit_sample(cohort_bytes, protocol_bytes, label_runs, artifacts, *, base_seed, sample_size)` | after every label run, before adjudication | `setec.argument_label_qc_audit_sample.v1` |
| `make_audit_answers(sample_bytes, answers)` | when the reader's answers are locked | `setec.argument_label_qc_audit_answers.v1` |
| `compare_labels(cohort_bytes, protocol_bytes, adjudications, artifacts, *, audit_sample_bytes, audit_answers_bytes)` | stage 1, before applicability | `setec.argument_label_qc_stage1.v1` |
| `complete_report(stage1_bytes, private_report)` | stage 2, after the builder | `setec.argument_label_qc_report.v1` |

`cohens_kappa(pairs, options)` is also public. It returns `None` when kappa is undefined: no pairs, or chance agreement of 1.

### Audit draw

- **Eligible:** units where both labelers assigned the same value to the field.
- **Order:** cohort work order, then block-map order. The order the runs are passed in does not matter.
- **Draw:** `random.Random("<base_seed>:<population_id>:<field>").sample(eligible, min(sample_size, len(eligible)))`. The record lists the drawn units in eligible order.
- **Counts:** eligible and sampled, per population, field and work.

Drawing needs the full set of runs and refuses a partial one. The Python version goes in the run log (protocol §11), not in the record.

### Audit answers and scoring

`answers` maps every population to `None` (audit not done) or to one list per field, in sample order: a taxonomy value, `"none"` for a reader abstention, or `None` for a skipped unit. Abstentions and skips count as disagreements and are also counted separately. Below 10 eligible units, or when the audit was not done, the report gives the eligible and sampled counts and nothing else.

The module cannot tell whether a reader was exposed. When protocol §11 sets locked answers aside, the operator writes a new answers record, with a replacement reader's answers or `None` for that population, and runs both stages again. Stage 1 names the answers record it used by hash.

### Stage 1

Stage 1 validates every candidate and final annotation with `validate_candidate_bundle`. It checks that the records belong to the same freeze, and redraws the audit sample from the recorded seed. A sample that differs from the redraw is refused. Per population and field it gives:

- unit count, each labeler's state counts and failed share, and the count and share of units where either labeler is in each unassigned state;
- jointly assigned units, same and different values, raw agreement, and Cohen's kappa (null when undefined);
- the value matrix and the 5×5 state matrix, labeler A (the protocol's first) in rows;
- **disagreement resolution**, in three tables: different values, A assigned while B abstained, and A abstained while B assigned. Each counts final answers as `toward_a`, `toward_b`, `other_value`, `abstention` or `pending`. In the two abstention tables a final abstention also sides with the labeler who abstained; it is counted once, under `abstention`, and the table says which labeler that was;
- **failure resolution**, split into one labeler failed (the surviving value, another value, an abstention, pending) and both failed (assigned, an abstention, pending);
- for roles, units where both labelers abstained;
- `agreed_but_final_differs_n`: units where the labelers agreed and the final answer is something else. The protocol's §12 expects 0;
- final state counts and shares, and the median and range of per-work raw agreement;
- the audit result.

A labeler annotation with a pending field, or a final annotation that carries a failure state, is refused.

### Stage 2

Stage 2 copies stage 1 and adds each population's disposition and, for each measure the disposition permits, the per-work values from labeler A, labeler B and the final annotation, the gap between the labelers, its median and maximum, and the range of the final values across works. Suppressed measures say `suppressed_by_disposition`. It refuses a descriptive report built from other annotations or another freeze, one whose populations are missing, repeated, reordered or hold other works (`descriptive_report_mismatch`), and one that lacks a field used here (`descriptive_report_malformed`).

### Claim license

**Licenses:** a private description of how two named labelers, one adjudication and one reader compared on the declared works. **Refuses:** accuracy, a pass or fail for a labeler, calibration, typicality, and any statement about a text or its author. The module does not apply the protocol's applicability table or choose a disposition. All four records name works or units and stay in private custody.

## Test contract

`plugins/setec-voiceprint/scripts/tests/test_argument_label_qc.py`, on the synthetic demonstration graph:

1. Both matrices and raw agreement equal the builder's own for every population.
2. Kappa matches worked values, including the undefined cases.
3. The draw does not depend on run order, does depend on the seed, takes every eligible unit when the sample size is larger, and refuses a partial set of runs.
4. An altered sample, answers to another sample, answers of the wrong length and answers outside the vocabulary are refused.
5. Missing adjudications and adjudications from another freeze are refused.
6. An agreed unit that adjudication changed is counted, and does not enter disagreement resolution.
7. Stage 2 refuses a report built from other annotations, and its labeler gap matches a hand count.

`test_cam06_pilot_demo.py`, in the same folder, runs the demonstration below twice.

## Synthetic demonstration

`python3 tools/cam06_pilot_demo.py` runs protocol §14 item 4 from one command: cohort, block maps, two scripted label sets, audit draw, adjudication, stage 1, applicability, descriptive report, stage 2. It covers every case that item lists and checks them against counts worked out by hand from the scripts. It builds everything twice, compares the bytes, and exits 1 if any case fails. It uses four small populations, since the pilot's two could not show every disposition at once.

## Out of scope

Intervals, the calibration spec's §3.5 thresholds, applying the applicability table, worksheets for the reader or adjudicator, edits to `argscope-calibration.md`, and any change to the producers' records or the builder.
