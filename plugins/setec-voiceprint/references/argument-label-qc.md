# Argument label-quality comparison

`setec.core.argument_label_qc` describes how two labelers, the adjudication and a blind audit
reader compare on an adjudicated pilot. It is importable and standard-library-only, with no file or
network I/O. The contract is `specs/cam-06-label-qc-comparison.md`; the procedure around it is
`specs/cam-06-argument-pilot-protocol.md`.

```python
from setec.core import argument_label_qc as qc

# After every label run, before anyone drafts an adjudication:
sample = qc.draw_audit_sample(cohort, protocol, label_runs, artifacts, base_seed=seed, sample_size=30)
# When the reader's answers are locked:
answers = qc.make_audit_answers(sample, {"population-a": {"role": roles, "mode": modes},
                                         "population-b": None})   # None: audit not done
# After adjudication, before applicability:
stage1 = qc.compare_labels(cohort, protocol, adjudications, artifacts,
                           audit_sample_bytes=sample, audit_answers_bytes=answers)
# After build_descriptive_report:
report = qc.complete_report(stage1, result.private_report)
```

The inputs are the bytes written by the [pilot producers](argument-pilot-producers.md) and the same
`artifacts` dictionary the [report builder](argument-descriptive-report.md) takes.

## Reading the output

- **Raw agreement and kappa** cover only units where both labelers assigned a value. Read them with
  the state counts, which show how many units that leaves out. Kappa is null when it is undefined,
  for example when both labelers used a single value throughout.
- **Disagreement resolution** counts where the final answer landed. A labeler the final answer
  often sides with is not thereby more accurate.
- **Failure resolution** is kept apart from disagreement, because a failed reply is not an answer.
- **`agreed_but_final_differs_n`** should be 0 under the pilot's adjudication rule.
- **The audit** is the only check on units where the labelers agreed. A reader abstention or a
  skipped unit counts as a disagreement. Below 10 eligible units there is no rate.
- **Measure sensitivity** (stage 2) shows how far each measure moves between labelers A and B,
  beside how far the final values range across works. Measures the applicability record does not
  permit are marked as suppressed.

The adjudicated annotation is a reference, not ground truth, so nothing here is an accuracy figure,
and nothing passes or fails a labeler. The module gives no intervals. Every record names works or
units and belongs in private custody.
