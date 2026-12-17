# argscope-calibration — calibrating argument-role labels and the measures built on them

> How the ArgScope argument measures (`argument_decision_audit` B1 structural arc and B2
> discourse mode) earn each rung of SETEC's calibration ladder, starting from the paragraph
> labels they are computed from. Replaces the historical
> `.argscope-spec/argscope-calibration-SPEC.md`, which is cited by
> `baselines/argument_register_baselines.yaml`,
> `plugins/setec-voiceprint/scripts/setec/core/argument_register_baselines.py` and the changelog
> but was never committed and cannot be found.

- **Status:** Draft (2026-12-16) for cross-vendor review. Docs only: no code, schema, surface or
  baseline changes ship with this file.
- **Authority:** the owner, 2026-12-15, asked for a real calibration spec to replace the missing
  one; until it lands, the CAM-06 run plan plus issue #438 stand in for the pilot only. This file
  keeps the section numbers the YAML and loader cite (§2 schema, §4 honesty discipline, §6 ladder
  with C0). The old file's §3.5 role-taxonomy cross-walk was not recovered; the schema comment
  that cited it now says so, and §3.5 here is new.
- **Fleet card:** CAM-06-CAL, for CAM-06 (argumentative-corpus activation). The CAM-06 cohort,
  gates, run order and owner decisions live in a private run plan and are not repeated here.
- **Tier:** research-grade. **GPU:** no. **License decision:** N/A (no third-party code or data).
- **Base commit:** `origin/main` at `cc8371a6e16a0c49b71c8463e63a79db5b7af926`.

## §1 What is calibrated, and in what order

Three layers stack, and each can only be as trustworthy as the one beneath it:

1. **Labels.** Each prose paragraph of a whole work gets a B1 role (one of the 8
   `ROLE_OPTIONS`: thesis, support, counterclaim, rebuttal, concession, reframing, implication,
   proposal, or a substantive abstention) and a B2 mode (one of the 4 `MODE_OPTIONS`:
   argumentation, exposition, narration, description). Labels come from model or human
   labelers and are fixed by adjudication.
2. **Measures.** The descriptive-report builder's four `MEASURES` are computed from final
   (adjudicated) labels: `support_to_proposal_rate`, `support_to_support_rate`,
   `thesis_opening_tendency` and `argumentation_share` (definitions:
   `plugins/setec-voiceprint/references/argument-descriptive-report.md`, § Calculation).
3. **Register rows and bands.** Per-genre baseline rows in
   `baselines/argument_register_baselines.yaml` (§2) that let a signal's `calibration_status`
   graduate, and eventually a band that can carry an earned reading.

The previous plan went straight from acquisition to a C1 row. This spec inserts an explicit
label-calibration step (§3) first, because a register mean computed from labels nobody has
checked is a mean of an unknown instrument. No measure from a labeler that has not passed §3
for that register may enter a row above `heuristic`.

## §2 Register-baseline schema (restated; the loader is normative)

The schema is the one `argument_register_baselines.py` already loads; this section restates it
so the YAML's citation has a target. Where this text and the loader disagree, the loader wins
and this section is corrected.

```yaml
argument_register_baselines:
  <genre>:                         # normalized APODICTIC Form genre
    <signal_key>:                  # a DERIVED_SIGNALS key
      human: { mean: <f>[, sd: <f>, band: [<lo>, <hi>], n: <int>] }
      ai:    { ... }               # present only at `calibrated`
      status: <calibration_status> # heuristic | literature_anchored | empirically_oriented
                                   # | calibrated | structural_only
      provenance: "<corpus slug> · <date range> · <human-authorship basis> · label-QC <run>"
      provisional: <bool>
discrimination:                    # document root, a sibling of argument_register_baselines;
  <genre>: { da_AUC: <f>, FPR_at: <f>, TPR_at: <f>, validator_run: "<slug>", model: "<llm+date>" }
```

**What the loader enforces today:** a known `status`; `provenance` above `heuristic`; a valid,
in-range `human.mean` and, when present, `ai.mean`; and, for `calibrated`, a root-level
`discrimination` entry for the genre with a `da_AUC` value. It does not require the `ai:` block,
the model-plus-date stamp or `provisional`, and it does not check the size of `da_AUC` (it accepts
`0.5`). Those are calibration requirements this spec adds (§4, §6 C3); until a reviewed loader
change enforces them, a row that claims `calibrated` without them is a review failure, not a
loader failure. The loader keeps only each block's `mean`; `sd`, `band` and `n` are recorded for
review but not yet read (§6).

A row's `provenance` names the §3 label-QC run that cleared its labels; the labeler pair is read
from that report, not repeated in the row.

## §3 Label calibration (new)

### §3.1 Reference and units

- **Unit:** one prose node of a reviewed whole-work block map
  (`setec.argument_block_map.v1`); boundary and layout-only nodes are not labeled. Role and mode
  are calibrated separately.
- **Reference:** the adjudicated final annotation. It is a reference, not ground truth: the
  report never says "accuracy".
- **Cluster:** the work. Paragraphs within a work are not independent, so every interval in this
  section resamples works, never paragraphs.

### §3.2 What a label-QC report contains

For each population (register) and each field (role, mode), from the label runs and the
adjudication the descriptive-report builder already binds:

1. **Inter-labeler agreement:** raw agreement between the two labelers on units where both
   assigned a value, with Cohen's kappa reported beside it (not gated, §3.5); plus the share of
   units where either abstained, left the field pending, or failed (`missing_or_malformed`,
   `provider_failure`), reported separately and never folded into agreement.
2. **Disagreement resolution:** for units where the labelers disagreed, how adjudication
   resolved them: toward A, toward B, a third value, or still pending. (Agreement with
   adjudication is not reported: under the light policy of §3.3 it is 100% on agreed units by
   construction.)
3. **Value pairs:** the 8×8 (plus abstention) role and 4×4 mode A-versus-B matrices the builder
   already emits. The pairs that move a measure matter most: support versus proposal (moves both
   support rates) and argumentation versus exposition (moves `argumentation_share`).
4. **Measure sensitivity:** each of the four measures per work from labeler A's labels, labeler
   B's and the adjudication, taken from the builder's existing `candidate_diagnostics[].measures`
   and `final_measures`, and the per-work spread. A measure whose labeler-to-labeler spread is as
   wide as the between-work spread in the population cannot support a register mean, whatever
   the agreement says.
5. **Per-work agreement:** the median and range of the builder's per-work
   `conditional_agreement`, so one hard work cannot hide in a pooled figure.
6. **Intervals:** a percentile bootstrap over works (2,000 resamples, fixed seed) for pooled
   agreement and for each measure's mean, reported only when the population has at least 10
   works. Below 10, the report gives point values and says that no interval is meaningful.

The report needs no separate module: it is a small comparison over the builder's private report
(proposed: a per-labeler candidate-versus-final comparison added to `candidate_diagnostics`,
plus kappa from `assigned_value_pairs`), shipped as its own reviewed change. It changes no
builder rule.

### §3.3 The agreed-unit blind spot, and the audit sample

The pilot's adjudication policy (owner, 2026-12-15) is deliberately light: an agent drafts the
adjudication, units where both labelers agree get a fixed concurrence phrase, and the owner rules
only on disagreements. That is a sound way to spend the owner's time, but it means the reference
on agreed units is the labelers' own answer, so nothing in the adjudication checks cases where
both labelers are wrong the same way. Two model families make shared errors less likely; they do
not rule them out.

So every label-QC run includes an **audit sample**, drawn and scored separately for role and for
mode, because the labelers can agree on one field and not the other:

- **Eligible units** for a field: units where both labelers assigned a value to that field and the
  values match. Abstained, pending or failed units are never eligible.
- **Draw:** before the adjudicator sees any labels, a seeded random draw of 30 units per
  population and field, or every eligible unit when there are fewer; below 10 the report gives the
  count only, with no rate.
- **Reader:** a human who has not seen either labeler's answer labels that field blind, and
  finishes a population's audit before seeing any of its adjudication material. A third model
  cannot fill this role: its concurrence measures a third model, not human agreement.
- **Scoring:** a reader abstention, or a unit the reader leaves unanswered, counts as a
  disagreement.
- **Report:** the reader's agreement with the agreed label per field, with a work-cluster interval
  when the sample spans at least 10 works.

This is the only number in the report that estimates how often the instrument is wrong when it is
confident. At 30 units it is a screen, not an estimate: a 90% bar passes a pair whose true rate is
80% about 12% of the time and fails a true-90% pair about 35% of the time. Which human reads it is
an owner decision (§8).

### §3.4 Pre-registration

Before any label run in a calibration (not pilot) cohort, the protocol freezes: the two labelers
(identity, model family, route, settings, prompt template, parser identity, as the protocol
record already binds), the audit-sample rule and seed, and the pass thresholds below. The seed and
thresholds are written into the adjudication-rule document, which the protocol record already
binds by hash and freezes before runs (the record's key set is closed, so they get no field of
their own). A threshold changed after labels exist voids the run for calibration; it may still be
reported as descriptive.

### §3.5 Pass thresholds for a labeler pair, per register

Proposed values, for the owner to confirm or amend (§8). Agreement alone can pass an unusable pair:
a pair can agree almost everywhere while disagreeing on the few transitions a rate depends on, or
agree perfectly while leaving almost every unit pending. So a pair passes for a register only when
all of these hold in a cohort of at least 10 works:

- **Joint coverage:** for role and for mode, both labelers assigned a value on at least 90% of
  units. Pending, abstained and failed units count against coverage.
- **Failures:** each labeler's failure share (missing or provider failure) ≤ 5% of units.
- **Audit:** audit-sample agreement on agreed units ≥ 90% for role and for mode (§3.3).
- **Per measure that will enter a row,** over the works where the *adjudicated* measure is defined
  (works where it is unavailable do not count toward the 10-work floor here or the 30-work floor
  in §6); a work where either labeler's measure is undefined counts as a spread failure, never as
  dropped:
  - for the three rates, the register mean from labeler A's labels and from labeler B's differ by
    less than a quarter of the population's between-work IQR of the adjudicated measure, and at
    most 10% of works have a labeler-to-labeler spread of half that IQR or more. Quartiles use
    linear interpolation between order statistics (Python `statistics.quantiles(...,
    method="inclusive")`). If the IQR is zero, the measure passes only if every per-work spread
    and the mean difference are also zero; otherwise it fails, and the report names it as
    degenerate;
  - for `thesis_opening_tendency`, which is 0 or 1 per work, the IQR rule tracks the base rate,
    not the labelers, so the gate is instead: the labelers disagree on at most 10% of works.

Kappa is reported beside raw agreement (§3.2) and never gated: in a skewed register it can fail a
pair whose measures are identical, and the per-measure gate already tests what a row depends on.

A pair that passes may label further works of that register with disagreement-only adjudication
plus a fresh audit sample per label run. A run whose audit falls below the bar is excluded from
rows, and the pair must re-qualify on a new cohort before its labels enter a row again. A pair
that fails may still produce descriptive reports, but not rows above `heuristic`. Passing is
model-bound: a new model snapshot, prompt template or parser version is a new pair.

## §4 Honesty discipline

Carried over from the shipped YAML header and loader. The loader enforces the first; review
enforces the rest until a reviewed loader change checks them (§2):

- `provenance` is mandatory above `heuristic`.
- A human baseline must be defensibly human: prefer a pre-2022 cutoff (the source paper's own
  temporal confound); a thin or one-sided corpus stays `provisional: true`.
- `calibrated` requires measured discrimination and a model-plus-date stamp, and is re-validated
  on model drift.

Added by this spec:

- **Labels are part of the instrument.** A row's provenance names the label-QC run (§2). Rows
  built from different labeler pairs are not pooled.
- **Prompt drift.** The pilot prompt template is a private protocol artifact bound by hash;
  measures under it are not comparable with the paper anchors (Kim et al. 2026,
  arXiv:2606.01736v3), whose labels came from a different prompt and model. The default
  `argument_judge` prompt fingerprint pinned in `references/contract_fixtures/argument_decision_audit.json`
  is a different instrument again.
- **No typicality from a pilot.** Six works per population supports a description of six works.
  No pilot result graduates a row, sets a band, or appears in a public artifact beyond counts.
- **Abstention is data.** Substantive abstentions and pending units are reported as shares; they
  are never coerced to a role or dropped from denominators silently.
- **Cluster honesty.** Works that share a report family, hearing, agency or author are recorded
  as groups; group counts describe dependence and never support an independence claim.

## §5 Corpus requirements for calibration cohorts

- Whole works with reviewed block maps (no excerpts): B1 measures depend on position and
  adjacency across the whole work.
- Register-matched to one APODICTIC Form genre per population; a population is never pooled
  across genres.
- Rights, version and completeness recorded per work in its source review
  (`setec.argument_source_review.v1` evidence artifact).
- Duplicates excluded by source hash, declared duplicate family and source-plus-version pair (the
  cohort record already enforces these).
- Context fit: each labeler sees the whole work in one context, never truncated; the label run's
  context evidence records the check.

## §6 The ladder

| Rung | What it is | Status reached | Needs | Licenses |
|---|---|---|---|---|
| **C0** | Register plumbing; `op-ed` seeded with the paper's human means | `literature_anchored` | shipped | a directional comparison with the paper's public-debate register only |
| **P** | Pilot (CAM-06): a small authorized cohort labeled by two families, adjudicated, reported privately with a §3 label-QC report | none (no row) | the producers and builder; the owner's pilot gates | a private description of the cohort, and a go or no-go on the instrument for each register |
| **C1** | Register-matched human row | `empirically_oriented` per signal | ≥ 30 works per genre, a labeler pair that passed §3.5 for that genre, a reviewed baseline builder, and the six integration changes below | a typicality read against that genre's human works; no AI-collapse claim; band stays `uncalibrated` |
| **C2** | Discrimination measured | (row still `empirically_oriented`) | a labeled human-versus-AI corpus in the same genre, labeled by the same passed pair; `validation_harness` discrimination with FPR at a fixed target | a reported discrimination figure with its corpus and model stamp |
| **C3** | Calibrated band | `calibrated` | C1 + C2 rows, the root `discrimination:` entry, model-plus-date stamp, and discrimination that clears two pre-registered numbers (proposed: lower bootstrap bound of da_AUC ≥ 0.70, and TPR ≥ 0.50 at an `FPR_at` ≤ 0.05) | an earned band for that genre, re-validated on model drift; C3 rows stay operator-local, per the no-shipped-calibrated-defaults policy in `references/signals-glossary.md` |

The 30-work floor for C1 is a proposal (§8): with fewer works the between-work spread that §3.5
compares against is itself too noisy to anchor anything. Works count per measure, as in §3.5. A
genre may hold mixed statuses across signals.

**Integration the surface still needs.** The shipped audit cannot yet deliver C1 to C3, and fixing
only the first three gaps below would set a register mean from one instrument beside an observed
value from another:

1. It reads register rows only for anchored signals (an `empirically_oriented` row for
   `thesis_opening_tendency` comes back as `literature_anchored` with no register mean).
2. It hardcodes an `uncalibrated` band.
3. `validation_harness` scores compression, not argument-register discrimination.
4. **Units differ.** The audit measures blank-line paragraphs, so titles and headings count as
   units, transitions cross them and thesis-opening reads paragraph 0. Rows are built from
   block-map prose nodes, where boundaries break adjacency and thesis-opening reads the first
   prose unit.
5. **Labeler differs.** The audit's labels come from one judge run, by default the shipped prompt,
   which §4 treats as a different instrument from a passed pair.
6. **Spread is dropped.** The loader keeps only `mean`, so a C1 typicality read has no `sd`, `band`
   or `n` to read against.

Until reviewed changes fix all six, rungs C1 to C3 are offline research outputs: they may produce
rows and reports, and the audit keeps reporting `uncalibrated`.

## §7 How CAM-06 uses this spec

CAM-06 is rung **P**. Its run plan cites this file in place of "the run plan plus #438" for
calibration authority. Concretely:

- The pilot produces the §3.2 label-QC report for each population alongside the descriptive
  report, with point values only (six works is below the interval floor).
- The audit sample (§3.3) runs on the pilot's agreed units, sized by the same rule.
- §3.5 thresholds are not gated in the pilot; the pilot reports them and they become the
  pre-registered values for the first C1 cohort if the owner confirms them.
- The G5 instrument-fit go or no-go in the run plan reads the pilot's label-QC report.
- Nothing from the pilot writes or changes `argument_register_baselines.yaml`.

## §8 Owner decisions

1. **Adopt this spec as the replacement calibration authority** (recommend yes, after a
   cross-vendor review).
2. **Audit-sample reader** for §3.3: you, or a named human delegate (a third model cannot stand
   in for the human audit; §3.3).
3. **Audit-sample size** (recommend 30 units per field per population, or all eligible units if
   fewer).
4. **§3.5 thresholds** (recommend the values given), and the two C3 discrimination numbers in §6.
5. **C1 floor** of 30 works per genre (recommend yes).

## Out of scope

The label-QC comparison itself (its own reviewed change), the CAM-06 producers (their own spec),
the C1 baseline builder, the six integration changes in §6, any discrimination run, any change to
`argument_judge`, the contract validator or the shipped YAML seed.

## Basis

Written against `cc8371a6`. Contract references: `argument_register_baselines.py` (loader and
`CALIBRATION_STATUS_VALUES`), `argument_feature_schema.py` (`ROLE_OPTIONS`, `MODE_OPTIONS`,
`DERIVED_SIGNALS`), `argument_descriptive_report.py` (`MEASURES`, `candidate_diagnostics`,
protocol record), `plugins/setec-voiceprint/references/argument-descriptive-report.md`
§ Calculation, and issue #438.
