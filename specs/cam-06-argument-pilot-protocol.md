# cam-06-argument-pilot-protocol: study protocol for the CAM-06 argument-labeling pilot

> The procedure the CAM-06 pilot follows from admission to report: who decides what, how works
> are admitted and segmented, how two labelers label every prose paragraph, how disagreements are
> adjudicated, and what may leave private custody. Protocol only: this file runs nothing, labels
> nothing and acquires nothing.

- **Status:** Draft (2026-12-21) for review and owner approval. Docs only: no code, schema,
  surface or baseline changes ship with this file.
- **Fleet card:** CAM-06 (argumentative-corpus activation). The cohort's identities, the
  supply records and the owner's decision wording live in a private run plan and are not repeated
  here.
- **Calibration authority:** [`specs/argscope-calibration.md`](argscope-calibration.md), merged
  as a draft in #905. CAM-06 is its rung **P**, and this protocol applies its §3.2 label-QC report
  and §3.3 audit sample to the pilot. Adopting it as the replacement authority is its §8
  decision 1, still open; until then the owner's 2026-12-15 stand-in (the private run plan plus
  #438) holds for the pilot (§16).
- **Record contract:** voiceprint issue #438 and the two landed Arc 2 modules,
  `setec.core.argument_annotation_contract` and `setec.core.argument_descriptive_report`. Where
  this text and those modules disagree, the modules win and this text is corrected.
- **Producers:** the records are written by the CAM-06 producer functions, specified separately
  (`cam-06-argument-pilot-producers`, drafted, not yet filed or built). They are needed from the
  instrument-fit trial onward, so nothing in §10 starts until they land (§14).
- **Tier:** research protocol. **GPU:** no. **License decision:** N/A.
- **Base commit:** `origin/main` at `18391c1c`.

## §1 Purpose and scope

The pilot asks one question per population: is it worth spending labeling effort on this genre
with this instrument? It answers with a private descriptive report of the adjudicated measures,
a §3.2 label-QC report, and a go or no-go per population.

- **Scope (owner ruling, 2026-12-15):** two genres, six whole works per genre, pilot only.
- **Populations:** one APODICTIC Form genre each, never pooled. Population A is government policy
  research reports; population B is prepared statements submitted to legislative hearings.
- **Not in scope:** a register-baseline row, a band, a discrimination figure, a C1 cohort,
  expansion beyond six works per genre, an AI comparison arm, benchmark keys for any other tool.
  Nothing from the pilot changes `baselines/argument_register_baselines.yaml`.

## §2 Rulings this protocol rests on

| Date | Ruling (owner) | Where it binds |
|---|---|---|
| 2026-12-12 | The cohort is the twelve staged documents as they stand | §4 |
| 2026-12-12 | Hosted models may label: two different model families, route recorded per labeler | §8 |
| 2026-12-12 | Works whose third-party-material review is pending are admitted for the private pilot with the limit recorded | §5 |
| 2026-12-15 | Two genres of six, pilot only | §1 |
| 2026-12-15 | Minimal owner adjudication: an agent drafts, a fixed phrase covers agreed units, the owner rules only on labeler disagreements | §12 |
| 2026-12-15 | Write a real calibration spec (now `specs/argscope-calibration.md`) | header |
| 2026-12-16 | Proceed as explained on two 2026-12-15 points: the owner is the sole admission signer, and what handoffs may quote from the receipt | §5, §15 |

Two owner decisions remain, both named in the card's gate: **decision 9** approves the protocol
texts before the instrument-fit trial, and **decision 10** is the explicit ruling to start
annotation. §16 lists what each needs.

## §3 Roles

| Role | Who | Bound where |
|---|---|---|
| Owner | the project owner | signs every admission (§5); rules on disagreements (§12); makes decisions 9 and 10 |
| Adjudicator of record | the owner | protocol `adjudicator_id` |
| Adjudication drafter | an agent seat, named in the adjudication rule document | adjudication rule (§12) |
| Applicability reviewer of record | the owner, signing a record an agent drafts | protocol `applicability_reviewer_id` (to confirm at decision 9) |
| Labelers A and B | two models from different model families | protocol `labelers`, one identity artifact each (§8) |
| Audit reader | a human who sees neither labeler's answers (calibration spec §3.3) | named at decision 9 |
| Operator | the agent seat that segments works, runs the labelers and assembles records | run log |

No role changes after the protocol freeze: the protocol record binds the reviewer ids and every
label run binds the protocol. The builder does not check who signed a source review, so the
sole-signer rule (§5) is procedural, kept by the operator and visible in the source reviews.

## §4 Works

- Twelve works: six in each population, as authorized on 2026-12-12. Identities, versions and
  word counts are in the private run plan.
- **Whole works only.** B1 measures depend on position and adjacency across a work, so no work is
  excerpted or truncated.
- **Groups.** Works that share a report family, hearing, agency or author are recorded as groups
  (`author`, `hearing`, `agency`). Group counts describe dependence; they never support an
  independence claim.
- **Stop rule.** If fewer than six works in a population pass admission (§5) or the context-fit
  pre-check (§8), record the shortfall and stop that population: it is frozen declared and empty,
  like a no-go population (§9). No substitution: the cohort ruling covers these documents as they
  stand, so a replacement needs a new ruling.

## §5 Admission (gate G1)

Each work is admitted by one `setec.argument_source_review.v1` record with both fixed
dispositions (`admitted_for_declared_pilot`, `reviewed_whole_work_map`).

- **Signer.** The owner signs every source review, after looking at the source and its block
  map. No delegate signs admission (owner ruling, 2026-12-16).
- **Evidence artifact.** Exact version and date, rights basis, whole-work boundaries, how the
  cleaned source was derived from the raw document, and how it maps to blocks.
- **Limit sentence.** For every work whose third-party-material review is pending, the evidence
  note contains, verbatim: "Third-party-material review pending; admitted for the private CAM-06
  pilot only by owner ruling 2026-12-12; no text, quote or per-work output is published."
- Other known limits go in the same note: text in images not captured, rights resting on official
  duty with a third-party caveat, and unresolved later metadata changes.

## §6 Units and segmentation

- The operator segments each work by hand into a `setec.argument_block_map.v1`: ordered,
  half-open Unicode codepoint spans of kind `prose`, `boundary` or `excluded`.
- **Prose** is a paragraph of running text. **Boundary** is substantive non-prose that breaks
  adjacency: headings, titles, tables, figure captions, lists of references. **Excluded** is
  layout only: page headers, running footers, page numbers, dotted leader lines.
- Line breaks inside an extracted document are not paragraph breaks. A paragraph split across a
  page break is one prose node.
- A bulleted or numbered list of full sentences is one prose node per item only when each item
  reads as a paragraph; otherwise the list is one node. The operator records which rule applied.
- Footnotes and endnotes are `boundary` nodes. They are not labeled.
- The owner reviews the block map as part of admission (§5); a map changed after admission needs
  a new source review. A map corrected at admission may differ from the one the instrument-fit
  trial used; the trial notes say so, and only the admitted map is labeled.

## §7 Rubric

Each prose node gets one **role** and one **mode**, labeled separately. The definitions are the
shipped ones in `setec.core.argument_feature_schema` (`ROLE_DESCRIPTIONS`, `MODE_DESCRIPTIONS`);
the rubric document reproduces them verbatim and adds only the rules below.

**Roles (B1):** thesis, support, counterclaim, rebuttal, concession, reframing, implication,
proposal. **Modes (B2):** argumentation, exposition, narration, description.

Rules for hard cases:

1. **One function per paragraph.** Label the function that does most of the paragraph's work. A
   paragraph that states a claim and then supports it at length is `support` unless the claim is
   the work's central position.
2. **No argumentative function.** A paragraph that informs without advancing any position gets
   the role `none` (recorded as a substantive abstention) and its mode as usual, usually
   `exposition`. Abstention is a finding, not a failure; policy reports written to inform are
   expected to have many.
3. **Thesis without a central claim.** A work need not have a thesis. Do not promote the first
   substantive paragraph to `thesis` because it comes first.
4. **Recommendations.** `proposal` requires a recommended action, policy or solution. Listing
   options without favoring one is `exposition` with role `none`, or `implication` if the
   paragraph draws out what the options would mean.
5. **Quoted or attributed positions.** A paragraph reporting someone else's position is
   `counterclaim` only if the work treats it as opposing its own; otherwise it is `none` or
   `support`, by its use in the work.
6. **Mode is about the paragraph, not the work.** A narrative example inside an argument is
   `narration` if the paragraph recounts events in sequence.

**Pending.** The adjudicator may leave a field `adjudication_pending` with the reason
`insufficient_context` or `unresolved_interpretation`. Labelers do not use pending; they answer or
abstain.

## §8 Labelers and prompt

- **Two labelers from different model families** (owner ruling, 2026-12-12):
  `independence_basis = distinct_model_families`. A labeler run from an agent seat of one family
  pairs with a labeler of another family.
- **Identity artifact, one per labeler:** model name and snapshot, model family, route (owner-run
  keyed call, agent seat, or precomputed manifest) and date. **Settings artifact:** temperature,
  maximum output tokens and any other generation setting.
- **Prompt template.** A private protocol artifact bound by `prompt_template_sha256`, like the
  rubric. It must: contain exactly one `{paragraphs}` placeholder; present the prose nodes
  numbered 1 to K in map order, with boundary and excluded nodes shown as unnumbered one-line
  markers; include the rubric's definitions and rules; and ask for a JSON object
  `{"paragraphs": [{"index": i, "role": r, "mode": m}, ...]}` with role `"none"` for an
  abstention. The template's measures are not comparable with the public-debate paper anchors or
  with the default `argument_judge` prompt (calibration spec §4).
- **Context fit.** Each labeler sees the whole work in one context, never truncated. Before the
  cohort freeze the operator pre-checks every work's rendered prompt against both labelers'
  context limits; a work that does not fit is left out of the cohort and counts toward the §4 stop
  rule. At run time the check is repeated and recorded in the run's context evidence (the builder
  requires that check after both freezes). A frozen work cannot be dropped later, because the
  cohort needs an adjudication for every work.
- **One run per labeler per work**, started after both freezes (§10) and the annotation-start
  ruling. A transport failure (timeout, HTTP error, empty response, refusal) may be retried once.
  Only the final attempt is bound as the label run; the builder takes exactly two runs per
  adjudication and refuses unused artifacts, so a superseded attempt stays in private custody
  outside the artifact map, noted in the run log. If the retry also fails, its failure record is
  the run. A parsed response with bad fields is not re-run: the parser's failure states go forward
  to adjudication.
- An adjudication lists its two label runs in the order of the protocol's `labelers` entries,
  because the builder pairs them by position.
- Raw responses, rendered prompts and parse diagnostics are kept byte for byte in private
  custody.

## §9 Instrument-fit trial (gate G5)

- Before the cohort freeze, the operator runs the draft template with one of the two labelers on
  two works per population.
- The operator reads the unit-level output. The owner receives a summary per population with no
  unit labels (parse success, share of units assigned, abstention share, context fit, failures,
  and any rubric cases the operator found unclear) and makes a go or no-go. The question is whether
  labeling the population is worth the effort, not whether the labels are right. Keeping unit
  labels away from the owner keeps the owner eligible as the blind audit reader (§11); if the
  audit reader does see trial output, the trial works are left out of that reader's audit draw.
- The trial works stay in the cohort and the count. The protocol's `independence_note` and the
  write-up say the template was tried on them first.
- If the trial changes the template or the rubric, decision 9 is re-approved for the changed
  text before the protocol freeze.
- A no-go population is frozen declared and empty: it appears in the cohort with no works, its
  applicability record lists no adjudications, and no labeling is spent on it.

## §10 Order of work

1. **Producers merged** (§14).
2. **Decision 9** approves the rubric, adjudication rule, applicability form and prompt template,
   and answers the open items in §16.
3. **Segmentation** of every work (§6) and the **context-fit pre-check** (§8).
4. **Instrument-fit trial** (§9); re-approval under decision 9 if any text changed.
5. **Admission** (§5) for every work.
6. **Cohort freeze:** the cohort record, `frozen_at` after every source review. Stopped and no-go
   populations are declared with no works.
7. **Protocol freeze:** the approved texts, both reviewer ids, two labeler entries (identity,
   settings, template, parser identity), `independence_basis`, and an `independence_note` naming
   the two families and routes. The audit-sample seed and size are written into the adjudication
   rule document, which the protocol binds by hash.
8. **Decision 10:** the annotation-start ruling.
9. **Label runs:** two per work, one per labeler.
10. **Audit draw** (§11): after the label runs and before any adjudication drafting, made
    mechanically by the private glue so no person reads labels first.
11. **Audit reading**, per population, finished before its adjudication material is shown to the
    reader.
12. **Adjudication** (§12), then **applicability** (§13), then the descriptive and label-QC reports
    (§15).

A change to any frozen text after labels exist voids the pilot's label-QC numbers; the pilot may
still report descriptively, and says so.

## §11 Audit sample

Per calibration spec §3.3, applied to the pilot:

- **Eligible units, per field:** units where both labelers assigned the same value. Abstained,
  pending or failed units are never eligible.
- **Draw:** a seeded random draw of 30 units per population and field (the size is calibration
  spec §8 decision 3, still open), or every eligible unit if fewer. The glue makes it after the
  label runs and before the adjudication drafter or the owner sees any labels. The seed and size
  are fixed in the adjudication rule before the protocol freeze.
- **Worksheet:** for each sampled unit, the unit's text with its neighboring units for context and
  the field's definitions. No labeler answer, label count or agreement flag appears on it.
- **Reader:** the human named at decision 9 labels the sampled field blind, and finishes a
  population's audit before seeing any of its adjudication material. A third model cannot be the
  reader.
- **Scoring:** a reader abstention or a skipped unit counts as a disagreement. Below 10 eligible
  units the report gives the count only. With six works per population no interval is reported.

## §12 Adjudication rule

Per owner ruling, 2026-12-15:

- **The drafter prepares every unit** of every work, agreed or not, from the two label runs.
- **Agreed units** (both labelers gave the same value for a field): the drafter writes the labelers'
  value and, as that field's justification, the fixed phrase
  `both labelers agree; adjudicator concurs`. The owner does not review agreed units. The audit
  sample (§11) is the only check on them. The ruling allows a fixed agree phrase; this wording is
  the one the run plan proposed, and decision 9 approves it or replaces it (for example with
  `both labelers agree; checked by audit sample`), since the owner does not actually concur unit
  by unit.
- **Both labelers abstained on the role** (`none` from both): treated as agreed. The drafter
  records the abstention with the fixed phrase. Such units are not eligible for the audit sample,
  and the label-QC report counts them separately. This is a protocol rule, approved at decision 9.
- **Disagreements, including an abstention against a value:** the drafter lays out both answers
  with a short reason for each, proposes a resolution, and the owner rules. The justification
  records the ruling in one or two sentences, in the owner's words or the drafter's summary of
  them.
- **Parser or transport failures** (one or both labelers have no usable answer for a field): the
  ruling names only labeler disagreements, so this protocol's own rule, approved at decision 9,
  is that the drafter proposes a value or `adjudication_pending` with a reason, and the owner
  rules as for a disagreement.
- **Allowed final states:** an assigned value, a role abstention (`none`), or
  `adjudication_pending` with `insufficient_context` or `unresolved_interpretation`. A
  `missing_or_malformed` or `provider_failure` state never carries into the final annotation: the
  owner resolves it or leaves the field pending.
- **Both justifications are non-empty for every unit.** Non-empty text does not show a good
  justification (#438); the label-QC report and the audit sample are the checks.
- The adjudication rule document names the drafter, the fixed phrase and the audit seed and size.
  The adjudication record's disposition is the fixed `completed_with_unresolved_preserved`, and
  the final annotation's `annotator_run_id` equals the adjudication id.

## §13 Applicability form

One `setec.argument_applicability.v1` record per population, after its last adjudication. The
drafter proposes a disposition with reasons; the owner signs.

| Disposition | Use when |
|---|---|
| `applicable_for_B1_B2` | roles and modes were both labelable with acceptable abstention and pending shares |
| `B2_only` | modes were labelable but roles were mostly abstentions or disputed, so B1 measures say little |
| `insufficiently_specified` | the rubric did not settle recurring cases in this genre; it needs amendment before any further labeling |
| `requires_separately_versioned_instrument` | the genre needs a different taxonomy or prompt, not an amended rubric |

The reasons field is one string. It cites the label-QC report's coverage, abstention and
disagreement figures for the population. That report also informs the post-labeling go or no-go
on the instrument for each population. This is distinct from the G5 trial, which comes before
labeling and has no label-QC report to read; calibration spec §7 says G5 reads it, which needs a
correction there.

A population frozen empty (stopped under §4 or a G5 no-go) still needs an applicability record:
it takes `insufficiently_specified` with the reason "population stopped before labeling", naming
the stop rule or the no-go. This is a protocol choice, approved at decision 9.

## §14 Prerequisites before labeling

- The producer functions are merged before the instrument-fit trial (§10 step 1): the trial
  renders prompts and parses responses with them, and admission and the cohort record are written
  by them.
- The private glue (read files, render prompts, call or import labeler responses, draw the audit
  sample, print the audit and adjudication worksheets) exists in the operator's private workspace,
  outside every repository.
- Labeling starts only after §10 steps 1 to 8, in order.

## §15 Outputs and custody

- **Private:** every source, block map, prompt, response, diagnostic, adjudication worksheet, the
  descriptive report and the label-QC report. The builder's `private_report` stays private.
- **Receipt:** the builder's `setec.argument_descriptive_receipt.v1` is content-free but carries
  artifact hashes.
- **What handoffs may quote:** the receipt's counts only:
  `population_n`, `work_n`, `artifact_n` and `measure_work_counts`, plus its `schema` and
  `scope`. The manifest, cohort and protocol hashes and the artifact hash list stay in private
  custody. This is the rule the run plan recommended before the owner's 2026-12-16 approval of
  the 2026-12-15 explanation; decision 9 confirms that it matches what was explained.
- No text, quote, per-work value or per-work label leaves private custody. Nothing from the pilot
  is published.
- The write-up states n for every figure, says that six works support a description of six works,
  and makes no typicality, calibration or human-versus-AI claim.

## §16 What decisions 9 and 10 need

**Decision 9 (protocol texts, before the instrument-fit trial).** The owner approves or amends:

1. The rubric document (§7): the shipped definitions plus the six hard-case rules.
2. The adjudication rule (§12), including the fixed phrase, the named drafter, and the audit seed.
3. The applicability form (§13).
4. The prompt template (§8), presented with a rendered example on a synthetic text.

Decision 9 also approves these protocol choices, which go beyond the rulings: the segmentation
conventions (§6: list items, footnotes, page breaks), how the audit draw is made and what the
reader's worksheet shows (§11), the treatment of units where both labelers abstained, the routing
of parser and transport failures to the owner (§12), and the applicability disposition for an
empty population (§13).

It also needs these answers, which no ruling has settled yet:

- The two labelers: which models, from which families, by which routes.
- The audit reader (§11; calibration spec §8 decision 2): the owner or a named human delegate.
- The audit size (calibration spec §8 decision 3; recommended 30 units per field per population).
- Whether `specs/argscope-calibration.md` is adopted as the calibration authority (its §8
  decision 1), or the 2026-12-15 stand-in continues for the pilot.
- The fixed agree phrase's exact wording (§12).
- Confirmation that the owner is the applicability reviewer of record, signing agent drafts (§3).
- Confirmation that §15's receipt rule (counts only) matches the 2026-12-15 explanation the
  owner approved.
- Whether decision 9 is the board's "playbook gate" before annotation (recommended: yes).

**Decision 10 (annotation start, after the protocol freeze).** The owner sees, before ruling:

1. The frozen cohort record, with every work's signed source review and limit sentence where it
   applies, and any population stopped by §4 or §9.
2. The frozen protocol record and the hashes of the four approved texts, matching what decision 9
   approved (or its re-approval after the trial).
3. The two labeler identity and settings artifacts, showing different families and named routes.
4. The context-fit check for every remaining work, with each labeler's limit.
5. The instrument-fit trial notes and the go or no-go per population.
6. The audit reader's name and the fixed seed.
7. Confirmation that the producers are merged and the private glue has run end to end on a
   synthetic work.

The labels ruling of 2026-12-12 is not this ruling: it allows hosted models to label, and
decision 10 says when they start.

## Out of scope

The producer functions (their own spec), the label-QC comparison code (calibration spec §3.2,
its own change), any change to `argument_judge`, the contract validator, the descriptive-report
builder or the register-baseline YAML, the C1 cohort and baseline builder, and running any part
of the pilot.
