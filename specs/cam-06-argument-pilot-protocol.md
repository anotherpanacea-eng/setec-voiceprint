# cam-06-argument-pilot-protocol: study protocol for the CAM-06 argument-labeling pilot

> The procedure the CAM-06 pilot follows from admission to report: who decides what, how works
> are admitted and segmented, how two labelers label every prose paragraph, how disagreements are
> adjudicated, and what may leave private custody. Protocol only: this file runs nothing, labels
> nothing and acquires nothing.

- **Status:** Draft (2026-12-21; revised 2026-12-22 and 2026-12-26 after cross-vendor reviews) for owner
  approval. Docs only: no code, schema, surface or baseline changes ship with this file.
- **Fleet card:** CAM-06 (argumentative-corpus activation). The cohort's identities, the
  supply records and the owner's decision wording live in a private run plan and are not repeated
  here.
- **Calibration authority:** [`specs/argscope-calibration.md`](argscope-calibration.md), merged
  as a draft in #905. CAM-06 is its rung **P**, and this protocol applies its §3.2 label-QC report
  and §3.3 audit sample to the pilot. Adopting it as the replacement authority is its §8
  decision 1, still open; until then the owner's 2026-12-15 stand-in (the private run plan plus
  #438) holds for the pilot. That spec has two known errors that matter here (§17): its §7 says
  the G5 trial reads the label-QC report, which cannot exist before labeling, and its §3.2 says
  the report can be computed from the builder's private report alone, which lacks the unit-level
  comparison it needs. Adoption at decision 9 is therefore offered only subject to this
  protocol's corrections (§16).
- **Record contract:** voiceprint issue #438 and the two landed Arc 2 modules,
  `setec.core.argument_annotation_contract` and `setec.core.argument_descriptive_report`. Where
  this text and those modules disagree, the modules win and this text is corrected.
- **Code this protocol depends on that does not exist yet** (§14): the CAM-06 producer functions
  (`cam-06-argument-pilot-producers`, drafted, not yet filed or built), which include the
  response parser and the transport-failure record; and the label-QC comparison (calibration
  spec §3.2, not yet specified or built). Nothing in §10 past step 1 starts until the producers
  land, and decision 10 is not asked until the comparison has run on the synthetic demonstration.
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
| Audit reader | a human who has seen no unit-level label for any cohort work (calibration spec §3.3) | named at decision 9, with the replacement rule of §11 |
| Operator | the agent seat that segments works, runs the labelers and assembles records | run log |

No role changes after the protocol freeze: the protocol record binds the reviewer ids and every
label run binds the protocol. The audit reader is not in the protocol record; a replacement
under §11 is recorded in the run log and the write-up. The builder does not check who signed a
source review, so the sole-signer rule (§5) is procedural, kept by the operator and visible in
the source reviews.

## §4 Works

- Twelve works: six in each population, as authorized on 2026-12-12. Identities, versions and
  word counts are in the private run plan.
- **Whole works only.** B1 measures depend on position and adjacency across a work, so no work is
  excerpted or truncated.
- **Groups.** Works that share a hearing, agency or author are recorded in the cohort record's
  builder groups (`author`, `hearing`, `agency`; the builder accepts exactly these three).
- **Report families.** The builder has no report-family dimension, and its
  `duplicate_family_id` must be unique per work, so it cannot carry this either:
  `duplicate_family_id` is used only for duplicate exclusion, one value per work. Works that
  belong to the same report family (successive editions or companion reports from one series)
  are recorded in a private **dependence ledger** beside the run plan: one line per family, with
  its member works. The write-up gives, per population, the number of report families with more
  than one member and the number of works in them.
- Group counts and the ledger describe dependence; they never support an independence claim.
- **Stop rule.** If fewer than six works in a population pass admission (§5) or the context-fit
  checks (§8), record the shortfall and stop that population: it is frozen declared and empty,
  like a no-go population (§9). No substitution: the cohort ruling covers these documents as they
  stand, so a replacement needs a new ruling.

## §5 Admission (gate G1)

Each work is admitted by one `setec.argument_source_review.v1` record with both fixed
dispositions (`admitted_for_declared_pilot`, `reviewed_whole_work_map`).

- **Signer.** The owner signs every source review, after looking at the source and its block
  map. No delegate signs admission (owner ruling, 2026-12-16).
- **Evidence artifact.** Exact version and date, rights basis, whole-work boundaries, how the
  cleaned source was derived from the raw document (including every cleaning step in §6), and
  how it maps to blocks.
- **Limit sentence.** For every work whose third-party-material review is pending, the evidence
  note contains, verbatim: "Third-party-material review pending; admitted for the private CAM-06
  pilot only by owner ruling 2026-12-12; no text, quote or per-work output is published."
- Other known limits go in the same note: text in images not captured, rights resting on official
  duty with a third-party caveat, and unresolved later metadata changes.

## §6 Units and segmentation

- **Cleaning first.** The cleaned source is derived from the raw document before its hash and
  block offsets are computed, and every step is recorded in the evidence artifact (§5):
  - Layout material that falls inside a paragraph (a page number, running header or footer, or
    page-break artifact between the two halves of a paragraph) is removed, so the paragraph is
    one contiguous span. The contract accepts only ordered, non-overlapping spans
    (`argument_annotation_contract.py:181-205`), so a prose span cannot contain a separate
    excluded node.
  - A substantive footnote whose text the extraction places inside or between paragraphs is
    moved, unchanged, to a notes section at the end of the work. Endnotes already at the end
    stay there. A footnote left in place would become a boundary node and break the adjacency
    the author wrote.
  - Layout material between paragraphs may stay and be mapped as `excluded`.
- The operator segments each cleaned work by hand into a `setec.argument_block_map.v1`: ordered,
  half-open Unicode codepoint spans of kind `prose`, `boundary` or `excluded`.
- **Prose** is a paragraph of running text. **Boundary** is substantive non-prose that breaks
  adjacency: headings, titles, tables, figure captions, lists of references, the notes section.
  **Excluded** is layout only: page headers, running footers, page numbers, dotted leader lines.
  Excluded nodes do not break adjacency; boundary nodes do.
- Line breaks inside an extracted document are not paragraph breaks.
- A bulleted or numbered list of full sentences is one prose node per item only when each item
  reads as a paragraph; otherwise the list is one node. The operator records which rule applied.
- Footnotes and endnotes are `boundary` nodes. They are not labeled.
- The owner reviews the cleaned source and block map as part of admission (§5); a map changed
  after admission needs a new source review. A map corrected at admission may differ from the one
  the instrument-fit trial used; the trial notes say so, and only the admitted map is labeled.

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
   the role `none` (recorded as a substantive abstention, §8) and its mode as usual, usually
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
  abstention.
- **`none` is response vocabulary only.** The parser turns a labeler's role `"none"` into the
  contract's field `{"value": null, "state": "substantive_abstention", "reason":
  "no_supported_argumentative_function"}`. Label-run candidates and final annotations both carry
  that object; the contract refuses the literal `none` as a value. `none` is not a mode, so
  `"none"` as a mode is an unsupported value. Elsewhere in this protocol, "role abstention" and
  "`none`" mean this state.
- **Comparability.** The template's measures are not comparable with the public-debate paper anchors or
  with the default `argument_judge` prompt (calibration spec §4).

### Context fit

Each labeler sees the whole work in one context, never truncated. A work **fits** a labeler when
the rendered prompt plus the labeler's maximum output tokens is within the labeler's context
limit, and the maximum output tokens is at least twice the size of a complete answer for that
work's K paragraphs (the size of a synthetic full answer for K items, counted the way the
provider counts output). The context evidence records the labeler id, the hashes of the template,
the settings artifact and the block map, the limit, the prompt size, the output allowance and the
answer-size estimate. Evidence made for another labeler, template, settings artifact or map does
not count, even when its numbers are the same.

There are three checks:

1. **Preliminary** (§10 step 3): the template approved at decision 9 against the segmentation
   maps. A work that fails here can still be fixed before the freeze by a map change or a
   template change; a template change at step 3 or 4 needs decision 9 re-approval before the
   final check. No trial call is made on a trial work until that work passes this check for the
   trial labeler (§9).
2. **Final, before the cohort freeze** (§10 step 6): the approved template (after any trial
   re-approval) and the frozen settings, against the admitted maps. A work that fails is left
   out of the cohort and counts toward the §4 stop rule. Decision 10 sees these results, and the
   hashes they were made against must equal the frozen template, settings and maps.
3. **Run time** (§10 step 11): the builder requires each label run's `context_checked_at` to be
   at or after both freezes. The operator makes every work's run-time check, for both labelers,
   before starting any label run.

**If a frozen work fails the run-time check** (for example, a provider changed a limit): no
label run starts, and nothing is truncated. The operator stops and reports to the owner, who
either re-freezes the cohort without the work (which stops that population under §4 unless the
owner makes a new ruling) or approves a different labeler route that fits (a protocol change:
decision 9 re-approval for that labeler and a new protocol freeze). Either branch needs a new
decision 10 on the new frozen records. Every
record bound to a superseded cohort or protocol hash is kept privately, unbound and noted in the
run log, and the checks are repeated under the new freeze.

### Runs and failures

- **One run per labeler per work**, started after both freezes (§10) and the annotation-start
  ruling.
- **Transport failure** means no response bytes came back: a timeout, an HTTP or connection
  error, a reply with a zero-byte body, or a provider-signaled refusal with no body. It may be
  retried once. Only the final attempt is bound as the label run; the builder takes exactly two
  runs per adjudication and refuses unused artifacts, so a superseded attempt stays in private
  custody outside the artifact map, noted in the run log.
- **Failure evidence.** The builder needs a non-empty raw response artifact for every run
  (`argument_descriptive_report.py:163-170, 459-461`), so a run with no response cannot bind
  zero bytes. When the final attempt is a transport failure, the run's raw response is the
  producers' typed failure record, `{"provider_failure": <code>, "schema":
  "setec.argument_pilot_transport_failure.v1"}`, with `code` one of `timeout`, `http_error`, `empty_response`, `refused`, `other` and no provider error text. The
  code keeps an absent response (`timeout`, `http_error`) apart from an empty one
  (`empty_response`). The parser turns that record into a candidate with every field of every
  unit in state `provider_failure`, reason `provider_failure`, and diagnostics with
  `whole_response_failure` = `provider_failure`.
- **Who wrote the bytes is stated, never inferred.** A model can return the same bytes as a
  failure record, `schema` key included. So the transport layer tells the parser, in a required
  argument, whether a response arrived. Bytes that arrived are always read as a model reply: a
  reply that copies the record is `missing_or_malformed`, with diagnostics `no_paragraph_list`.
  The bound parse diagnostics keep that distinction, because the raw bytes alone cannot, and the
  run log records it too. The failure record and parser are producer code that is not built yet
  (§14).
- **Any non-empty response is the raw response**, stored byte for byte and parsed, never
  retried. A response that is wholly unparseable (not UTF-8 JSON, not an object, or with no
  `paragraphs` list), including a model's prose refusal, gives every field
  `missing_or_malformed` with reason `missing_response_field`, and diagnostics name the whole
  response failure (`not_json`, `not_object` or `no_paragraph_list`). A parsed response with bad
  fields gives the per-unit states of the producers' parsing table. All these states go forward
  to adjudication.
- An adjudication lists its two label runs in the order of the protocol's `labelers` entries,
  because the builder pairs them by position.
- Raw responses, rendered prompts and parse diagnostics are kept byte for byte in private
  custody.

## §9 Instrument-fit trial (gate G5)

- **Selection (fixed at decision 9, no operator choice).** In each population, the trial works
  are the longest and the shortest work by word count in the private run plan (ties broken by run
  plan order). The trial labeler is the labeler with the smaller context limit (ties: the first
  entry in the protocol's labeler order). The longest work tests context fit; the pair spans the
  population's length range.
- **Fit before any call.** Both trial works must pass the preliminary context check (§8) for the
  trial labeler before the trial makes any call for that population. If one fails, the
  population's trial halts. Either the map or the template is corrected (a template change needs
  decision 9 re-approval) and the check repeated, or the owner records a no-go before the trial,
  with no call made. The work is not truncated, and no other work or labeler is substituted.
- Before the cohort freeze, the operator runs the template approved at decision 9 with the
  trial labeler on the trial works.
- The operator reads the unit-level output. The owner receives a summary per population with no
  unit labels (parse success, share of units assigned, abstention share, context fit, failures,
  and any rubric cases the operator found unclear) and makes a go or no-go. The question is whether
  labeling the population is worth the effort, not whether the labels are right. The G5 go or
  no-go reads this summary; it does not read the label-QC report, which cannot exist before
  labeling (§13).
- Keeping unit labels away from the owner keeps the owner eligible as the blind audit reader
  (§11). If the audit reader nonetheless sees unit-level trial output, §11's replacement rule
  applies; the trial works are not dropped from the audit draw.
- The trial works stay in the cohort and the count. The protocol's `independence_note` and the
  write-up say the template was tried on them first.
- If the trial changes the template or the rubric, decision 9 is re-approved for the changed
  text before the protocol freeze, and the final context check (§8) uses the changed template.
- A no-go population is frozen declared and empty: it appears in the cohort with no works, its
  applicability record lists no adjudications, and no labeling is spent on it.

## §10 Order of work

1. **Producers merged** (§14).
2. **Decision 9** approves the rubric, adjudication rule, applicability form and prompt template,
   and answers the open items in §16.
3. **Cleaning and segmentation** of every work (§6) and the **preliminary context check** (§8).
4. **Instrument-fit trial** (§9), only for a population whose trial works passed step 3's check
   for the trial labeler; re-approval under decision 9 if any text changed.
5. **Admission** (§5) for every work.
6. **Final context check** (§8) against the approved template, the settings to be frozen and the
   admitted maps.
7. **Cohort freeze:** the cohort record, `frozen_at` after every source review. Stopped and no-go
   populations are declared with no works.
8. **Protocol freeze:** the approved texts, both reviewer ids, two labeler entries (identity,
   settings, template, parser identity), `independence_basis`, and an `independence_note` naming
   the two families and routes. The audit-sample seed, size and algorithm (§11) and the
   applicability decision table (§13) are written into the adjudication rule and applicability
   form documents, which the protocol binds by hash.
9. **QC comparison merged and synthetic demonstration run** (§14). This can happen any time
   before this point; decision 10 waits for it.
10. **Decision 10:** the annotation-start ruling.
11. **Run-time context checks** for every work and both labelers (§8), then **label runs:** two
    per work, one per labeler.
12. **Audit draw** (§11): after the label runs and before any adjudication drafting, made
    mechanically by the private glue so no person reads labels first.
13. **Audit reading** for every population, with the reader's answers for all populations
    locked before any adjudication material reaches the reader.
14. **Adjudication** (§12).
15. **QC stage 1** (§13): the disposition-independent comparison.
16. **Applicability** (§13), citing stage 1.
17. **Descriptive report** from the builder, then **QC stage 2**, completing the label-QC report
    (§13, §15).

A change to any frozen text after labels exist voids the pilot's label-QC numbers; the pilot may
still report descriptively, and says so.

## §11 Audit sample

Per calibration spec §3.3, applied to the pilot:

- **Eligible units, per population and field:** units where both labelers assigned the same
  value. Abstained, pending or failed units are never eligible. No work is excluded from
  eligibility for exposure; exposure is handled by replacing the reader (below).
- **Canonical order:** eligible units listed in cohort work order, then in block-map order of
  prose nodes within a work.
- **Algorithm:** for each population and field, a Python `random.Random` seeded with the string
  `"<base seed>:<population_id>:<field>"` draws `sample(eligible, min(n, len(eligible)))` from the
  canonical list, where `field` is `role` or `mode`. The base seed (an integer), `n` and this
  rule are fixed in the adjudication rule before the protocol freeze, together with the Python
  implementation and version (for example CPython 3.12) that makes the draw, because Python does
  not promise the same `sample` result across versions. The draw runs under that version, and the
  run log records it. The same frozen inputs under that version give the same sample for any
  operator.
- **Size:** `n` = 30 units per population and field (calibration spec §8 decision 3, still
  open), or every eligible unit if fewer.
- **Record:** eligible and sampled counts per work, per field, in private custody; the label-QC
  report gives them per population.
- **Reader materials:** the complete cleaned text of each work that has a sampled unit, shown
  with its prose numbering and boundary markers as in the rendered prompt, with the sampled units
  marked by field; and the complete approved rubric document (§7). No labeler answer, label
  count, agreement flag, adjudication material or audit score is accessible to the reader until
  the reader's answers for every population are locked. Locked means saved as a private
  artifact, with the time recorded in the run log, before any adjudication material is opened.
  This matters when the owner is both reader and adjudicator: adjudicating one population first
  would expose the reader for the other.
- **Reader:** the human named at decision 9, who must have seen no unit-level label for any
  cohort work before the audit locks. A third model cannot be the reader. **Exposure rule:** if
  the named reader has seen unit-level labels (trial output or label runs), the owner names an
  unexposed replacement reader, who reads the whole sample; the sample is not narrowed. If no
  unexposed reader is available, what follows depends on when that is known:
  - **Before the first call of the label runs** (§10 step 11), including after decision 10: no
    label run starts until an unexposed reader is named. Decision 10 needs one (§16).
  - **From that call on:** the audit for each affected population is recorded as **not done**, an
    explicit entry in the audit answers rather than a missing file. Stage 1 accepts the entry and
    gives the eligible and sampled counts and no rate. Adjudication, applicability and the
    descriptive report go ahead. The write-up says that agreed units had no check in that
    population, and the post-labeling go or no-go (§13) on it cannot be a go.
- **Which locked answers stand:** a population's locked answers stand only if the reader was
  unexposed until that lock. If it is found at any later time that the reader was exposed before
  it, those answers are set aside: kept in private custody, marked as such, and used for nothing.
  An unexposed replacement then reads that population's whole sample, or its audit is recorded as
  not done as above. Any stage 1, applicability or report output that used the answers is redone.
- **Scoring:** a reader abstention or a skipped unit counts as a disagreement. Below 10 eligible
  units the report gives the count only. With six works per population no interval is reported.

## §12 Adjudication rule

Per owner ruling, 2026-12-15:

- **The drafter prepares every unit** of every work, agreed or not, from the two label runs.
- **Agreed units** (both labelers gave the same value for a field): the drafter writes the labelers'
  value and, as that field's justification, the fixed phrase
  `both labelers agree; accepted under the frozen adjudication rule`. The owner does not review agreed units. The audit
  sample (§11) is the only check on them. The ruling allows a fixed agree phrase, and decision 9
  approves this wording or replaces it. The run plan proposed `both labelers agree; adjudicator
  concurs`, but the owner does not concur unit by unit, and a phrase that mentions the audit would
  be false for every unit outside the sample. Which units were audited, and the result, are
  recorded only in the audit sample and answers.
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
- The adjudication rule document names the drafter, the fixed phrase and the audit base seed,
  size and algorithm. The adjudication record's disposition is the fixed
  `completed_with_unresolved_preserved`, and the final annotation's `annotator_run_id` equals the
  adjudication id.

## §13 Label-QC stages and the applicability form

The builder will not run without an applicability record for every population, and it
suppresses measures by disposition (`argument_descriptive_report.py:486-530`). So applicability
cannot cite a report the builder produces. The label-QC comparison (§14) runs in two stages.

**Stage 1 (before applicability, disposition-independent).** Reads the bound label-run
candidates and final annotations directly, each validated with `validate_candidate_bundle`, plus
the locked audit answers, and gives per population and field:

- unit count; each labeler's state counts; units where either labeler abstained, left the field
  unassigned, or failed, by state;
- jointly assigned units, same and different values, raw agreement and Cohen's kappa (not gated);
  the 8×8 role and 4×4 mode value matrices and the 5×5 state matrices (the builder keeps
  abstention as a state, not a ninth role value);
- for units where the labelers disagreed, how the final annotation resolved them, in three
  separate tables: different values, A assigned while B abstained, and A abstained while B
  assigned. Each unit is in one table and counts once, as toward A (A's assigned value), toward B
  (B's assigned value), another value, an abstention, or pending. In the two abstention tables a
  final abstention counts only as an abstention, and the table says which labeler it sides with;
- for units where one or both labelers failed (`missing_or_malformed` or `provider_failure`),
  split into one failed and both failed, how the final annotation resolved them: an assigned
  value (toward the surviving labeler's value or another), an abstention, or pending;
- units where both abstained on the role;
- final state counts and shares (assigned, abstention, pending);
- per-work raw agreement, median and range;
- the audit result (§11).

**Undefined figures** are given as unavailable, never as 0 or 1, and each figure states the count
it rests on. Raw agreement is unavailable with no jointly assigned units. Kappa is unavailable
with none, or when chance agreement is 1 (both labelers used one and the same value throughout).
A work with no jointly assigned units has no per-work agreement: it is left out of the median and
range, which say how many works contributed.

**Applicability.** One `setec.argument_applicability.v1` record per population, after its last
adjudication and stage 1. The drafter applies the decision table below, proposes the
disposition with reasons, and the owner signs. The reasons field is one string that cites the
stage 1 figures it used.

The table is a pilot procedure for choosing a disposition, approved at decision 9. Its cut
points are not the calibration spec's §3.5 thresholds, which stay descriptive at rung P
(calibration spec §7), and they license no calibration claim. Shares are over the population's
prose units. Take the first row that matches:

| # | Condition | Disposition | Reasons begin with |
|---|---|---|---|
| 1 | Population frozen empty (§4 stop or §9 no-go) | `insufficiently_specified` | "population stopped before labeling", naming the stop rule or the no-go |
| 2 | Either labeler has `provider_failure` or `missing_or_malformed` on 50% or more of units for either field | `insufficiently_specified` | "operationally inconclusive: the instrument could not be assessed", with the failure shares |
| 3 | Final mode pending share above 20% | `insufficiently_specified` if the drafter can name a rubric amendment that would settle the recurring cases; otherwise `requires_separately_versioned_instrument` | the pending share and the recurring case |
| 4 | Final role assigned share below 50%, or final role pending share above 20% (modes passed row 3) | `B2_only` | the role assigned, abstention and pending shares |
| 5 | Otherwise | `applicable_for_B1_B2` | the assigned, abstention, pending and agreement figures for both fields |

Rows 1 to 3 suppress every measure, row 4 suppresses the three role measures, row 5 none. The
builder has no separate "inconclusive" disposition; row 2 uses `insufficiently_specified` and
says why in the reasons. At row 3 the choice between the two dispositions is the owner's, on the
drafter's proposal. Row 4 counts role abstentions against the assigned share on purpose: the
role measures are computed only over assigned roles, so a population that mostly abstains gives
them little to work with. Population A is expected to abstain often (§7 rule 2) and may land on
`B2_only` for that reason; decision 9 approves this choice explicitly. The owner may depart from the table only with a sentence in the reasons
saying why; the write-up reports any departure.

**Stage 2 (after the builder).** Adds measure sensitivity (calibration spec §3.2 item 4) from
the builder's `candidate_diagnostics[].measures` and `final_measures`, for the measures the
disposition permits: per work, the value from labeler A, labeler B and the final annotation and
the gap between the labelers; across works, the median and largest gap and the range of the final
values. Suppressed measures are listed as suppressed by disposition. A measure undefined for a
work is unavailable there, and the across-work figures say how many works they cover. Stage 1 plus
stage 2 is the pilot's label-QC report. It also informs the post-labeling go or no-go on the
instrument for each population.

**Calibration thresholds, descriptively.** Calibration spec §7 has the pilot report the §3.5
thresholds without gating on them. The write-up therefore lists, per population, each §3.5
quantity beside its proposed value: joint coverage and each labeler's failure share for role and
mode, audit agreement for role and mode, and the §3.5 conditions for each measure the disposition
permits. They are worked out from stages 1 and 2; a suppressed, undefined or unaudited quantity is
listed as unavailable. No line is marked pass or fail: §3.5 needs at least 10 works, so six works
cannot meet it whatever the figures say.

## §14 Prerequisites

None of these exist today. Each is its own reviewed change; this protocol does not build them.

1. **Producers** (`cam-06-argument-pilot-producers`), merged first (§10 step 1, before
   decision 9): decision 9's rendered example and the trial render prompts with them, the trial
   parses responses with them, and admission and the cohort record are written by them. They include the typed transport-failure record and the
   parser behavior §8 relies on.
2. **Label-QC comparison**, merged before decision 10: a reviewed implementation that reads the
   bound candidate and final annotation artifacts and the audit results and produces stage 1,
   then reads the builder's private report for stage 2 (§13). The builder's private report alone
   cannot supply the disagreement-resolution counts: it has no unit-level candidate-to-final
   comparison.
3. **Private glue** (read files, render prompts, call or import labeler responses, run the
   context checks, draw the audit sample, print the audit and adjudication worksheets) in the
   operator's private workspace, outside every repository.
4. **Synthetic end-to-end demonstration**, before decision 10: synthetic works only, through the
   producers, the glue, the builder and both QC stages, showing:
   - a timeout and a zero-byte reply, each bound as a typed failure record, and a non-empty
     unparseable reply, with the graph still building;
   - the same bytes given once as a failure record and once as a model reply, classified
     differently, with the difference kept in the bound diagnostics;
   - context evidence made for another settings artifact, with the same counts, refused;
   - a role abstention from one labeler and from both;
   - disagreements resolved toward A, toward B, to a third value, to an abstention and to
     pending, and a failed unit resolved by the owner, each counted right by stage 1;
   - a value against an abstention, resolved to the abstention and counted once;
   - a population with no jointly assigned role, and one where both labelers used a single value
     throughout, with agreement and kappa unavailable where §13 says so;
   - an audit recorded as not done, with stage 1, applicability and the report still completing;
   - exposure before a lock, found only after it: the locked answers set aside, then a
     replacement's reading used in one run and the audit recorded as not done in another;
   - an empty population with its applicability record;
   - a `B2_only` population with its role measures suppressed, and a row 2 population with every
     measure suppressed;
   - the audit draw giving the same sample on a second run from the same inputs.

Labeling starts only after §10 steps 1 to 10, in order.

## §15 Outputs and custody

- **Private:** every source, block map, prompt, response, diagnostic, adjudication worksheet,
  audit worksheet and answers, the dependence ledger, the descriptive report and the label-QC
  report. The builder's `private_report` stays private.
- **Receipt:** the builder's `setec.argument_descriptive_receipt.v1` is content-free but carries
  artifact hashes.
- **What handoffs may quote:** the receipt's four count fields, `population_n`, `work_n`,
  `artifact_n` and `measure_work_counts`. Its `schema` and `scope` fields are fixed constants
  and carry no count; whether handoffs may quote them too is a separate question for decision 9.
  The manifest, cohort and protocol hashes and the artifact hash list stay in private custody.
  This is the rule the run plan recommended before the owner's 2026-12-16 approval of the
  2026-12-15 explanation; decision 9 confirms that it matches what was explained.
- No text, quote, per-work value or per-work label leaves private custody. Nothing from the pilot
  is published.
- The write-up states n for every figure, says that six works support a description of six works,
  reports report-family dependence from the ledger (§4), and makes no typicality, calibration or
  human-versus-AI claim.

## §16 What decisions 9 and 10 need

**Decision 9 (protocol texts, before the instrument-fit trial).** The owner approves or amends:

1. The rubric document (§7): the shipped definitions plus the six hard-case rules.
2. The adjudication rule (§12), including the fixed phrase, the named drafter, and the audit base
   seed, size and algorithm (§11).
3. The applicability form (§13), including the decision table.
4. The prompt template (§8), presented with a rendered example on a synthetic text.

Decision 9 also approves these protocol choices, which go beyond the rulings:

- the cleaning and segmentation conventions (§6: removal of layout material inside a paragraph,
  relocation of footnotes, list items, footnotes as boundaries);
- the context-fit rule and its three checks, including the output allowance and the halt and
  re-freeze procedure (§8);
- the failure-evidence convention: what counts as a transport failure, the typed failure record
  and its codes, the stated origin of every response, one retry, and no retry for any non-empty
  response (§8);
- the trial selection rule, and no trial call before the context check passes (§9);
- the audit draw (canonical order, algorithm, seed derivation by population and field, Python
  version), the reader's materials and locking, the exposure rule, and what follows when no
  unexposed reader is left (§11);
- the treatment of units where both labelers abstained, and the routing of parser and transport
  failures to the owner (§12);
- the two QC stages and the applicability decision table, including its cut points, the
  empty-population and operationally inconclusive rows, and row 4's counting of role
  abstentions against the assigned share (§13);
- the report-family dependence ledger (§4).

It also needs these answers, which no ruling has settled yet:

- The two labelers: which models, from which families, by which routes, with which generation
  settings (the maximum output tokens enters the context-fit rule, §8).
- The audit reader (§11; calibration spec §8 decision 2): the owner or a named human delegate.
- The audit size (calibration spec §8 decision 3; recommended 30 units per field per population).
- **Calibration authority** (calibration spec §8 decision 1). Its §7 says G5 reads the label-QC
  report, which this protocol cannot do (§9). An unconditional "adopt" would leave two
  contradictory instructions in force, so the options are: keep the 2026-12-15 stand-in for the
  pilot; adopt it subject to this protocol's G5 rule (G5 reads the trial summary; the label-QC
  report informs only the post-labeling go or no-go) and its §3.2 correction (§17); or correct
  §7 and §3.2 first in their own change, then adopt.
- The fixed agree phrase's exact wording (§12).
- Confirmation that the owner is the applicability reviewer of record, signing agent drafts (§3).
- Confirmation that §15's receipt rule (the four count fields) matches the 2026-12-15
  explanation the owner approved, and whether the `schema` and `scope` constants may also be
  quoted.
- Whether decision 9 is the board's "playbook gate" before annotation (recommended: yes).

**Decision 10 (annotation start, after the protocol freeze).** The owner sees, before ruling:

1. The frozen cohort record, with every work's signed source review and limit sentence where it
   applies, and any population stopped by §4 or §9.
2. The frozen protocol record and the hashes of the four approved texts, matching what decision 9
   approved (or its re-approval after the trial).
3. The two labeler identity and settings artifacts, showing different families and named routes.
4. The final context check (§8) for every remaining work and both labelers, with each limit,
   prompt size and output allowance, made against the frozen template, settings and admitted
   maps (the labeler id and the template, settings and map hashes in the context evidence match
   the frozen ones).
5. The instrument-fit trial notes and the go or no-go per population.
6. The audit reader's name, a statement that the reader has seen no unit-level label for any
   cohort work, and the fixed base seed and Python version.
7. Confirmation that the producers and the label-QC comparison are merged, and the synthetic
   end-to-end demonstration (§14 item 4) passed every case listed there.

The labels ruling of 2026-12-12 is not this ruling: it allows hosted models to label, and
decision 10 says when they start.

## §17 Follow-ups outside this file

- **Calibration spec §7:** the line saying the G5 trial reads the label-QC report needs to say
  instead that G5 reads a trial summary and the label-QC report informs the post-labeling go or
  no-go.
- **Calibration spec §3.2:** it says the report is "a small comparison over the builder's private
  report". Item 2 (disagreement resolution) needs a unit-level candidate-to-final comparison the
  private report does not contain, so the comparison must read the bound candidate and final
  annotation artifacts. Item 3's "8×8 (plus abstention)" matrix is two structures in the
  builder: an 8×8 assigned-value matrix and a 5×5 state matrix. It should also say that
  applicability needs a disposition-independent stage before the builder runs (§13).
- **Label-QC comparison spec:** not yet written (§14 item 2).
- **Producer spec:** when filed, it should name this protocol's failure-evidence convention (§8)
  as the use of `make_failure_response`, and take the origin of the bytes as a required parser
  argument (a `schema` key alone is not enough, since a model can return one). Its
  context-evidence artifact should carry every field §8 lists (labeler id, template, settings and
  map hashes, limit, prompt size, output allowance, answer-size estimate).

## Out of scope

The producer functions and the label-QC comparison code (their own changes, §14), any change to
`argument_judge`, the contract validator, the descriptive-report builder or the register-baseline
YAML, the C1 cohort and baseline builder, edits to `specs/argscope-calibration.md` (§17), and
running any part of the pilot.
