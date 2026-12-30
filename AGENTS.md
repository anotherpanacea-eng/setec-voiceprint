# Agent workflow

This repo is single-author (`anotherpanacea-eng`) but multi-agent: Claude
sessions and Codex sessions both contribute. This document records the
workflow they should follow.

## Fleet / cross-repo context

This repo is one of four maintained together (all `github.com/anotherpanacea-eng`):
`setec-voiceprint` (producer · public · Python — **this repo**), `apodictic`
(consumer + producer · public · Python), `setec-voicewright` (consumer · private ·
Python), `APODICTIC-Gemini` (consumer · private · TS app).

**This repo's role:** PRODUCER of the SETEC normalized-entrypoint contract
(`setec run <surface> --json`, JSON envelope). Consumed by `apodictic` and
`setec-voicewright`, each of which pins a release tag and runs an offline drift
gate against the vendored contract. **Changing a consumed surface ripples to
them** — follow the surface-addition checklist (capabilities.d fragment + a per-id
`_golden_capabilities/<id>.json` fragment, no count bumps) and keep `references/contract_fixtures/` in sync; the
consumers catch drift on their next weekly pull.

**Shared workflow:** spec → review → build → review → merge.
**Each review (spec and build) is a pass by a fresh reviewer who did not write the
work, usually one subagent; iterate until everything is fixed.** One reviewer per
pass is the default; add more only when the change is large or risky enough to need
them.
Then the fork:
**every change becomes a draft constituent PR** (don't merge out from under its
review), then independently cleared exact heads are assembled into one fresh
integration train. Only the frozen train becomes ready and runs hosted CI. Merge
commits, never squash; version + changelog are cut at release (a PR ships a
`changelog.d/` fragment), tagged from `main`. (Full detail in §The flow below.)

**Draft-first integration trains (Spec 81):** constituent PRs stay draft and run
no hosted jobs. Near the end of the window, build a fresh `train/<date>[-<slug>]`
branch from `origin/main`, merge the reviewed constituent heads with `--no-ff`,
run the local suite (`-n auto`), and mark only the train ready. Its hosted jobs
validate the combined change once; merge it with the merge button when they are
green. An urgent standalone change can instead carry the `ci-ready` label.

**Cloud-reachable coordination hub** (added 2026-07-19):
[`anotherpanacea-eng/fleet-coordination`](https://github.com/anotherpanacea-eng/fleet-coordination)
carries the fleet's code-safe cross-machine layer — task handoff packets
(`handoffs/`), the live code-safe status board (`STATUS.md`), the portable
fleet briefing (`PROJECT-SUMMARY.md`), and the sanitized build/review
preflight. Unlike the Dropbox hub, **cloud threads can read it** — check its
`STATUS.md` and `handoffs/` before flagging missing cross-repo context. Hard
data boundary (CI-enforced leak gate): branch/commit refs, aggregates, and
whole-artifact hashes only — never corpus prose, per-unit identifiers,
private machine paths, or keys.

**Fuller cross-repo context** (full backlog, topology, deep lessons) lives in the
maintainer's Dropbox fleet hub at its JDex address,
`80-89 Projects/81 Software & tools/81.11 Repo fleet/` (moved from `Cowork/repo-fleet/` on
2026-10-11) — **not reachable from a bare cloud container**
(which holds only this one git repo); a session with the Dropbox connector can
read it. If you're a cloud session and
need cross-repo context beyond this section, flag it rather than guessing.

## The flow

```
spec  →  review  →  write  →  review  →  fix  →  merge
            ▲                    ▲
         codex                 codex
         claude                claude
```

Most cycles are:

1. **Spec.** The user (or an agent on the user's behalf) lays out what
   a release should do. For paired-release-schedule items this is
   already encoded in `ROADMAP.md`; for ad-hoc work, the spec is a
   written brief — chat for trivial changes, a GitHub Issue once the
   work is non-trivial. See "Where work comes from" below.
2. **Spec review.** Either Claude or Codex (or both) reads the spec
   and surfaces gaps, dependency issues, or scope creep before
   writing starts.
3. **Write.** One agent does the actual implementation. Currently
   Claude does most of the writing; this is not a rule, just a
   pattern.
4. **Code review.** The other agent reads the diff and flags issues.
   Codex emits structured `code-comment` blocks anchored to file +
   line; Claude reviews via `Skill: review` (see `~/.claude/skills/review`).
5. **Fix.** The writing agent applies the fixes, runs tests, commits.
6. **Merge.** Via PR + merge commit. See below.

## Test value convention

Every test must justify its maintenance cost by protecting at least one of:
observable behavior, a public or consumer contract, a reproduced bug, a
safety/security property, or a stable architectural prohibition. Coverage,
test count, and "this is how the source is written" are not sufficient reasons.

Use this litmus test: **if behavior and contracts stay unchanged, could a
reasonable refactor make the test fail?** If yes, the test is probably asserting
implementation rather than behavior. Usually delete or rewrite tests that pin
source/AST shape, hashes of implementation files, symbol location, exact internal
inventories, workflow or documentation text, oversized internal snapshots, or a
mock/monkeypatch seam that production would not otherwise need. Prefer black-box,
metamorphic, adversarial, and bug-regression tests. Do not keep two tests that
protect the same failure at different fidelity unless each catches a distinct
regression class.

Static inspection is justified only when it enforces a stable **negative** property
that is impractical to observe dynamically--for example anti-Goodhart separation,
held-out isolation, no forbidden dependency/network path, a security boundary, or
canonical/generated parity. Such a test must name the prohibited coupling and
should not pin incidental lines, helper names, or file layout. Frozen fixtures are
appropriate for genuinely external compatibility contracts, not internal
refactoring receipts.

When deleting a test, inspect the production code for seams, wrappers, indirection,
or exported helpers that existed only to satisfy it; simplify those in the same
change when safe. Preserve or replace behavior coverage before deletion. In the PR,
state why each deleted class was low-value and report the behavioral checks that
remain.

**Monthly sweep.** Once per month, audit the suite for source-reading tests, exact
inventories/hashes, duplicate coverage, large brittle snapshots, and test-only
production seams. Classify candidates as KEEP / REWRITE / DELETE with a one-line
justification; there is no deletion quota. Make changes in a per-repo branch, run
the relevant behavioral checks, and open a draft PR. Never merge sweep findings
without review; after the required reviews and green checks, follow this repo's
normal merge policy.

## Build pre-flight — root out the P1/P2 modes before review

A retrospective over 350 review findings (68 P1 / 115 P2) found the same handful of
mistakes recurring. Codex review is token-gated (≈one round per 5-hour window), so the
goal is **first-pass-clean**.

**Reader split (2026-06-21):** a *builder* carries only **mode-1** below — grep-verify every
anchor before asserting it, stop if absent (the one build-TIME-irreducible rule; deferring it
to review means the build is already wasted). The full mode list is the *reviewer's*
checklist — the build→panel lenses run it against the diff, and re-run it on every fix (*a fix
is a build*). See the fleet `BUILD-PREFLIGHT.md` → "Reader split." (its tree-hygiene rule
is superseded by § Automated-build tree hygiene below.)

**Root cause (~40% of P1s):** the spec/build *asserts* something about existing source —
an API, a field, a `file:line`, an env-var, a compute tier, a sibling spec, an invariant —
that it never opened the file to verify. Pattern-matching a plausible API from memory is
the single biggest defect source.

1. **API-anchor drift (dominant).** For every symbol / field / `file:line` / env-var /
   compute-tier / CLI-flag / sibling-spec / precedent you cite: **grep or open it. If grep
   finds nothing, it does not exist — do not assert it.** Verify the real signature *and*
   the real return shape (including caps like `.most_common(20)`). Don't describe a
   precedent file you haven't opened this session.
2. **Posture leak.** No bare thresholdable scalar in `results`; a `band` must name the
   **measured property** (`smoothed`/`typical`/`indeterminate`), never the **inference
   target** (`machine_like_spectrum`); fail-direction **closed**. Run the no-verdict
   recursive walk — no `is_ai`/`is_human`/`verdict`/`label`/selection key, and nothing one
   hand-edit from a back door.
3. **M1/M2 overclaim.** "stdlib / model-free" must be import-clean and CI-runnable —
   including `build_output`'s `task_surface` being in `VALID_TASK_SURFACES` (else M1 raises
   and literally doesn't build). spaCy POS/dependency is model-gated; numpy is an allowed
   transitive CI dep. If the core needs a model, it's M2.
4. **Stale registration / golden.** Drop-in only (post-#170): a per-id
   `_golden_capabilities/<id>.json` fragment, **NO `==N` count literal anywhere**, the YAML
   fragment carries `entries:` + `script_path:` (open a real sibling, e.g.
   `dependency_distance_audit.yaml`), `git add` the fragment, the dropin/drift/docs-freshness
   gates pass. There is no `_golden_task_surface_labels` (retired).
5. **Untestable / false-invariant AC.** Every acceptance must run against REAL behavior. No
   "byte-identical" without a frozen-fixture test; no "copied from line X" without opening
   line X. An AC the real API can't satisfy is NEEDS-REWORK, not a test to write.
6. **Math / data-structure.** Bounds hold on saturated / tie / empty input; immutable
   frozensets aren't "added to" from a caller (the module itself must change); once-consumed
   generators are materialized.
7. **Process.** Honor the spec's PR-split (don't bundle N sub-PRs in one commit — it defeats
   the per-PR Codex gate); complete the paper trail (signals-glossary / changelog / ROADMAP)
   even where CI doesn't gate it — Codex reads it.

**Fix loop:** after folding a Codex finding, confirm it fully resolves the finding, self-review
the fix against modes 1–7 (a fix that adds a field can introduce a mode-1/2/4 defect), re-run
the suite, *then* push. Round 2 should be empty because you caught the regression, not Codex.

**Automated-build tree hygiene:** build in your own worktree: new work from
`git fetch origin && git worktree add --no-track -b <branch> <dir> origin/main`; fixes to
an existing PR, or work on an unlanded dependency, from that branch freshly fetched, never
from whatever HEAD the checkout holds. Commit this build's files by explicit path and
`git push -u origin <branch>`; if you cannot push, report the branch and SHA. Never
switch, stash, `add -A`, reset, restore, clean, force-checkout or force-remove anything
this build did not create, and leave the primary checkout and local `main` as you found
them. If something is in the way, stop and report. This supersedes the fleet
`BUILD-PREFLIGHT.md` rule to `git reset --hard origin/main`.

## Fleet backlog

Fleet-wide work items are cards: one JSON file per card,
`backlog/cards/<ID>.json` on the `fleet-custody-state` branch of
[fleet-coordination](https://github.com/anotherpanacea-eng/fleet-coordination)
(its `docs/backlog-state.md` documents them). The fleet board is the cards the
owner has admitted that sit in build, review or landing. To look an item up,
read that folder or run `python3 -m tools.backlog_state list` in a
fleet-coordination checkout; card ids match the old board ids. To propose a new
item, use the `fleet-intake` skill; a seat without GitHub uses the fleet's
Dropbox intake folder. Only the owner admits a card. Don't add rows to
`BURN-DOWN-BOARD.md` or make a `BOARD.md`. This repo's own briefs (specs,
roadmap items, Issues) work as before, and a card links to them. When a change
here finishes or moves a card's work, move the card
(`python3 -m tools.backlog_state move`) or say so in the PR. A card's stage
never reserves files; a Fleet custody checkout still does.

## Where work comes from: roadmap, briefs, and Issues

Every change implements from a **written contract**, never from an
unscoped instruction like "improve the release workflow." Agents are
prone to plausible-adjacent work — reasonable-looking changes nobody
asked for — and this repo's roadmap is rich enough with adjacent ideas
to make that easy. The contract is the leash. It comes from one of
three places, in order of formality:

1. **A `ROADMAP.md` item.** Paired-release and cathedral-upgrade work
   is already specified there. The roadmap entry *is* the brief; no
   Issue is needed. Reference it in the PR.
2. **A GitHub Issue** (`Task brief` template: Goal / Acceptance
   criteria / Out of scope / Constraints). This is the home for
   **non-trivial ad-hoc work** that isn't on the roadmap — exactly the
   case that used to live only in chat and evaporate. The acceptance
   criteria are what the *second* reviewer checks the diff against, so
   write them concretely. The PR closes the Issue (`Closes #N`).
3. **A chat brief**, for trivial changes (typo, one-line fix, fixture
   regen). These changes still follow draft constituent and train delivery.

Roadmap and Issues do different jobs and should not duplicate each
other: the roadmap is strategic and narrative ("where is this going,
what's deferred, what's out of scope"); an Issue is a single bounded
work order with a definition of done. A roadmap item becomes an Issue
only when it's close enough to implement and needs acceptance criteria
the roadmap doesn't carry.

**Constraints belong in the contract, not just in the code.** This is a
forensics framework where an uncalibrated threshold silently shipped as
a default is a real failure mode. "Threshold stays provisional; no
registry default until calibrated" is the kind of line that belongs in
an Issue's acceptance criteria, where the reviewer will enforce it —
not only in a code comment the review might skim past.

## Long-running surfaces: belt, suspenders, buttons

SETEC is glass-box stylometry for commodity, local hardware — there is no
large cloud compute to fall back on, and the calibration host is
device-unstable (the WSL2 + ROCm path has documented host hangs). So any
process that runs longer than a few minutes MUST be:

- **Recoverable (belt).** Sharded, so a crash loses at most one shard's
  work — never the whole run.
- **Visible (suspenders).** Emit progress to stdout/disk while running, so
  an operator can see where it is and estimate completion.
- **Continuable (buttons).** Checkpoint partial results to disk and support
  `--resume`, so a killed or hung run picks up where it left off.

This is a standing requirement at the project's current stage, not a
per-feature nicety. The reference implementations are `shard_runner`
(per-shard claim + cache + SIGTERM-safe checkpointing) and the calibration
aggregate (a partial survey flushed after each signal completes). When you
add or touch a surface that loads a full corpus into one process, hold it
to all three before merging.

Worked example — `validation_harness` straddles the line:

- Its *scoring* phase is compliant: progress logging plus an incremental
  scored-records cache with `--resume`.
- Its *metrics/bootstrap* phase is recoverable **when `--metrics-cache` is
  passed**: a per-CI `_MetricsCheckpoint` (atomic, default flush-after-every-CI)
  logs each completed CI and resumes from the last one, gated by a
  records-fingerprint. The remaining gap is that it is **opt-in** — without the
  flag the bootstrap runs un-checkpointed, so a host hang loses it; the harness
  now emits a loud stderr warning naming the one-flag fix. (Within-CI resampling
  is still single-pass, but each CI is minutes, so a lost CI is bounded.)

**2026-06-14 audit disposition (#133):** the three high-value audit
remediations are complete.
`validation_harness` warns when its opt-in `--metrics-cache` is absent (#211);
single-process `check_corpus` can checkpoint and resume through the opt-in
`--records-cache`, with content- and configuration-bound reuse (#212); and
`calibration_survey.py` can checkpoint each completed signal through the opt-in
`--survey-cache`, with exact compatibility/version checks (#213).
Because all three cache paths remain opt-in, long runs must pass the applicable
cache flag unless and until default-on behavior is chosen.

What remains is deliberately trigger-bound rather than an active backlog:

- Making the validation/scoring caches default-on is a separate product choice.
- A crash inside one `derive_threshold` signal can still lose that signal's
  bounded bootstrap work; the survey-level cache prevents completed signals
  from being repeated, so no further checkpoint layer is planned now.
- When the currently stubbed `train_edit_magnitude` fine-tune loop is wired, it
  must ship epoch checkpoints and `--resume` from its first implementation.
- RAID/MAGE-scale aggregators, adapters, extractors, and fetchers need their own
  issue only when a real scale trigger makes their current bounded behavior a
  long-running surface.

## Acquisition scripts (`acquire_*.py`)

The impostor-corpus acquirers share `acquisition_core.py` and the
`acquire_corpus_template.py` shape (`discover_items` + `extract_one`; the rest
of the pipeline is shared). The full build/test guide lives in
`references/acquire-corpus-pattern.md`. Two hard-won conventions:

- **A zero-output run must fail.** When a run acquires nothing, exit non-zero
  unless it's a dedupe-only rerun (a `duplicate-hash` skip was seen) or
  `--allow-empty` was passed — a non-empty `skip_log` (everything filtered /
  no-text / below-min-words) must not mask a misconfigured source, filter,
  selector, or `--prefix`. (Codex review of #180.)
- **An API key never enters a stored locator.** Keep the manifest `source_url` /
  `ItemMeta.locator` clean — add a key only at the fetch boundary (`extract_one`),
  or pass it via an auth header, never embed it in a URL that gets persisted.
  (Build-review catch on the keyed acquirers — GovInfo / CORE / CourtListener / PTAB.)

## Keeping docs current (the docs-freshness step)

Shipping or changing a capability is not done until its paper trail moves with
it. These travel together. Manifest/source and producer-fixture drift remain
hosted through `tools/check_capabilities_drift.py`. Run
`tools/check_docs_freshness.py` locally before delivery for changelog coverage,
handbook coverage, fragment validity and readiness freshness:

- **`capabilities.d/`** — add/update the `<id>.yaml` fragment (one capability per
  file; the drift linter `tools/check_capabilities_drift.py` enforces the
  surface/script match). Never edit a shared manifest — fragments don't collide (#170).
- **Task-surface label** — if the work adds a new `TASK_SURFACE`, register it by
  dropping `scripts/claim_license_surfaces/<surface>.txt` (filename = key,
  contents = label). Never edit a shared surface dict/list: `TASK_SURFACE_LABELS`
  and `output_schema.VALID_TASK_SURFACES` both derive from that fragment dir, so a
  fragment is the whole change — and parallel audit PRs can't collide on it (#170).
- **`changelog.d/<slug>.md`** — drop a changelog fragment referencing the
  capability `id` (a `### Added/Changed/Fixed` header + prose; never edit a shared
  `## Unreleased` block). The freshness gate counts the `id` across `CHANGELOG.md`
  *and* these fragments; `tools/assemble_changelog.py` cuts them into a version
  section at release (#170).
- **Calibration-readiness matrix** — auto-derived; run
  `python3 tools/gen_calibration_readiness.py` and commit any change; run `--check` in local preflight.
- **`ROADMAP.md`** — update the dated status-reconciliation section when what's
  shipped/left changes.
- **`references/signals-glossary.md`** — if a new signal was added.

Before pushing capability work:

```bash
python3 tools/check_capabilities_drift.py     # manifest ↔ source
python3 tools/gen_calibration_readiness.py     # refresh the matrix, then commit
python3 tools/check_docs_freshness.py          # changelog, handbook, readiness freshness
```

## PRs and merges

**Default to PR-per-release with a merge commit.** This makes the
spec→review→write→review→fix structure durable on GitHub and gives
`git log --first-parent main` a clean release timeline.

### Branch naming

- `r<N>-<surface>` for paired-release-schedule items, e.g.
  `r12-semantic-trajectory`.
- `fix/r<N>-p<level>` for reviewer-flagged patch work, e.g.
  `fix/r11-p2-review`.
- `chore/<short-description>` for non-release work like this doc.
- `codex/<short-description>` for Codex-authored proposals (Codex's
  conventional prefix; respected here so authorship is legible).

### Merge mechanics

- **Merge the train, not its constituents.** Before marking the train ready,
  check that no constituent head moved since review, and run
  `git diff --check origin/main...HEAD` for stray conflict markers.
- **Use a merge commit, never squash/rebase.** Land the green train with
  GitHub's Create-a-merge-commit button.
- **Delete the train branch after landing.** Confirm `main` contains the exact
  train and constituent heads first. Close only unchanged constituent UI
  stragglers with the train link; a moved head remains open as new work.
- **Tag from `main`** after the merge commit lands, not from the
  branch. Tag names follow the `v1.MAJOR.MINOR` convention enforced
  by `CHANGELOG.md`'s versioning preamble.
- **Version + changelog are cut at release, not pinned in the PR.** Open PRs
  merge in an unknown order, so a `plugin.json` version pinned in a feature
  branch collides or goes stale. A PR ships a `changelog.d/<slug>.md` fragment
  naming its change (and bump *class*: `feat` → MINOR, `fix`/`docs`/`chore` →
  PATCH) but does **not** pin the number or edit `plugin.json`. At release, run
  `python3 tools/assemble_changelog.py --version X.Y.Z --date YYYY-MM-DD` to cut
  the accumulated fragments into a `## [X.Y.Z]` section, set `plugin.json`, then
  tag from `main`. This is the existing accumulate-then-cut "consolidated
  release" practice (see `## [1.111.0]`), now scripted and conflict-free.
- **Auto-merge only the train or an authorized standalone on dual agreement.**
  When both reviewing agents agree, CI is green and review threads are resolved,
  land it without a further prompt, if the owner called that train, approved it
  leaving early or authorized that standalone, or it is a Monday train (below).
  Agreement on a constituent admits it to a train; it does not authorize merging
  that constituent separately.
- **Monday train (trial through 2027-01-18).** While the owner's approval is active,
  small changes may land on a weekly train without a further ask if they meet every
  condition in fleet-coordination `PATTERNS.md` §5 "The Monday train", including two
  independent reviews and a posted rider list. That section also says what goes to the
  owner and when the train is paused. If you cannot read it, or the trial has ended
  without renewal, do not land one. Every other train needs the owner's ask or yes.
- **`gh` OAuth workflow-scope merge block (public repo).** A PR that touches
  `.github/workflows/` can't be merged with the `gh` OAuth token (403 "refusing to
  allow an OAuth App to create or update workflow"). Merge it in the GitHub web UI.

### No direct-to-main exception

Typos, deterministic fixture regeneration, docs-only work, and single-line
corrections still become draft constituents. They are cheap while unarmed and
can ride the next train. An urgent exception requires explicit owner
authorization and uses the `ci-ready` standalone path; it is not an ordinary
direct push.

## PR template

`.github/pull_request_template.md` ships the canonical PR shape:
**Summary / Why / Validation**. The Validation section is load-bearing
— it documents the proof-of-correctness the reviewer can read against
the diff. For this repo, "Validation" almost always includes a test
count (`N tests pass + 1 skipped`).

## Conventions in commit messages

- `feat(spine): paired-release schedule R<N> — <surface> (<version>)`
  for new R-releases.
- `fix(reviewer-p2): <short-description> (<version>)` for reviewer-
  flagged patch fixes.
- `chore: <description>` or `docs: <description>` for ancillary work.

Bodies should name what changed and (briefly) why. Reviewer-P2 fix
commits should name the reviewer's reproduction in one or two lines
per issue so the audit trail survives the integration-train merge.

## Co-authorship

Commits authored end-to-end by Claude include the trailer:

```
Co-Authored-By: Claude <model name> <noreply@anthropic.com>
```

Commits authored end-to-end by Codex use Codex's conventional
trailer. Pair-authored commits (e.g., Claude wrote, Codex reviewed
and Claude fixed) get both.

## Tagging

After a merge commit lands on `main`:

```bash
git fetch origin main
git tag v1.<MAJOR>.<MINOR> <verified-commit-on-main>
git push origin v1.<MAJOR>.<MINOR>
```

Tags are required for the marketplace + plugin install flow to find
the right version. Pushing a `v*` tag also auto-publishes a GitHub
**Release** for it (`.github/workflows/release.yml`) — the consumer
weekly-sync workflows resolve `latest` via that Release object, so a tag
without a Release means their auto-bump silently no-ops.

Full cross-repo release sequence (this tag → apodictic + voicewright
re-pin → apodictic release → APODICTIC-Gemini re-pin), with exact
commands and the known gotchas: `references/fleet-release-runbook.md`.

## When this document is wrong

Update it. It's a working document, not a contract. The goal is for
any future agent (Claude session, Codex session, future maintainer)
to read this file and know what shape the work should take.
