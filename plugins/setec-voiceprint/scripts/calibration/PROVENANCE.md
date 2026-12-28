# SETEC threshold calibration provenance

> **MAGE correction, 2026-12-26.** Earlier imports reversed both classes.
> Treat MAGE-derived thresholds, directions and cross-corpus conclusions
> as unverified until replayed. See [Checking MAGE labels](#checking-mage-labels)
> and the [corrected comparisons](../../references/calibration-findings-2026-05-11-mage.md).

## Policy: this ledger is an audit trail, not a registry of authoritative thresholds

As of 2026-05-11, SETEC follows a **"Stylometry to the people"** posture: the framework ships methods, tooling, and PROVENANCE discipline. It does not ship per-signal decision thresholds derived from labeled corpora (EditLens, RAID, MAGE, or any other) as load-bearing defaults. Anchored thresholds derived from one corpus do not generalize to the user's register mix without local recalibration, and shipping them as defaults would constitute the implicit-generalization claim SETEC otherwise refuses to make.

What this means in practice:

- **Calibration runs documented in this ledger are audit records of work performed**, not assertions that the derived numbers should be used at runtime by anyone other than the original calibrator.
- **`COMPRESSION_HEURISTICS` ships with `provisional=True` and `provenance=None` for every signal.** The "Status" section below stays at "0 of 11" as a load-bearing invariant under this policy.
- **Users wanting a corpus-anchored threshold for their own context** should run `calibrate_thresholds.py` against their own labeled baseline. The PROVENANCE pattern is the methodology to follow; the entries below are illustrative examples of what a calibration run produces, not a registry of authoritative numbers.
- **Entries pre-dating this policy** are tagged below with a `[POLICY: AUDIT-ONLY]` banner. The numbers stay in `thresholds_calibrated.json` for reproducibility, but `COMPRESSION_HEURISTICS` was reverted to its pre-calibration heuristic for the affected signals.

Calibration depends on the population, labels and operating point. Evidence on one corpus leaves transfer to other registers open. The framework ships methods and a provenance trail so users can validate against their own corpora.

---

This ledger records every empirically-calibrated per-signal
threshold derived from SETEC's calibration toolchain, with full
provenance. Derived values are abstract aggregate measurements
(CC-NC corpora used for derivation are not redistributed).

v1 covers per-signal thresholds only; band thresholds, directional-
cluster consistency, and POS-bigram smoothing α stay heuristic. See
`internal/SPEC_calibration_toolchain.md` (gitignored) for the
toolchain design and the calibration-vs-evaluation split policy.

Format: one section per threshold, in chronological order. New
entries land via PR. Slugs match the keys in
`scripts/calibration/thresholds_calibrated.json`.

## Replaying a calibration safely

Use a private, fresh `--out`. Both relative input and output paths are
relative to the process working directory. From the repository root, a
model-free check with a local synthetic manifest looks like this.

```sh
python3 plugins/setec-voiceprint/scripts/calibration/calibrate_thresholds.py \
  --manifest "fixtures/example manifest.jsonl" --signal burstiness_B \
  --fpr-target 0.01 --bootstrap-seed 91 --bootstrap-resamples 10 \
  --no-tier2 --no-tier3 --no-tier4 --slug fixture_only \
  --out "local results/fresh audit.json"
```

On Windows use `py -3.12` or the Python interpreter in your environment
and pass the same arguments on one line. Fresh publication requires a
filesystem that supports hard links. An
existing destination is refused before scoring. To append deliberately,
use `--update-ledger` on an existing private JSON list of calibration
entries with unique slugs. Invalid JSON and nonfinite values block an
update. Preserve the original and choose a fresh path. Replacing a matching slug also requires
`--replace`. Updates check the original bytes under a sibling lock before
replacing the file. Keep other writers away during an update. If a process
dies with a lock, verify ownership and the saved ledger before recovery.
The CLI protects the bundled ledger and the obsolete root default location.
Fresh files and replacements come from private temporary files. On POSIX
their permissions are owner-only, including after an update.
Review any proposed public entry separately under the audit policy above.

New entries have a versioned `replay` object. The historical
`harness_command` field is display text only. Older commands can omit tier
opt-outs, seeds and other settings. Recover those from the original run
record before attempting a legacy replay.

1. Check the calibrator digest, commit when available, runtime, selected
   tiers, model revisions, precision and bootstrap settings. Reuse the
   same environment. A moving model alias or an unpinned revision may
   produce different scores. Only enable model tiers you intend to run.
2. Use `replay.version == 1` and `scope` of `standalone` or `subsample`.
   A sample remains a pipeline check. Library, survey and shard entries
   based on records or pre-extracted pairs have no standalone argv.
3. Resolve `replay.entrypoint` against the same repository root. For an
   installed plugin, use its own `scripts/calibration/calibrate_thresholds.py`.
   Review the options in `replay.argv` from a trusted ledger. Each
   `{"input": "name"}` is one required local argument. Supply the original
   manifest, a fresh output and any indicated models, revisions, routing
   values or cache. Use absolute paths to change directories safely.
   When `local_input_names` is nonempty, keep those original settings
   separately in a trusted private JSON object. Use exactly the listed
   names and their original string values. For example, the synthetic
   slot `generator` could have the local record `{"generator": "fixture/example"}`.
   Bind `expect_local_inputs` to that file's path and supply the values as
   separate arguments. Never include credentials. The CLI compares these
   values before scoring. The original local record is the source of truth.
   Changing both the record and the supplied values defeats that check.
4. Pass the resulting array as individual process arguments on Windows or
   POSIX, with the Python executable and script path first. For example,
   with a reviewed entry, local script path and private bindings in memory,
   the following Python code creates the process argument list.

   ```python
   options = [bindings[item["input"]] if isinstance(item, dict) else item
              for item in entry["replay"]["argv"]]
   command = [sys.executable, str(script), *options]
   ```

5. Use `subprocess.run(command, shell=False, check=True)` after inspection.
   The replay checks the manifest and settings before scoring. A change to
   the ordered label/score pairs also aborts publication.
   When a records cache was used, it requires a compatible complete cache
   and never refreshes it. Cache fingerprints include resolved paths.
   Stick to the original data location for cached work. Choose a fresh cache path
   for new data or use `--refresh-cache` deliberately on a verified cache. On the same CPU
   and Python loop engine, compare the threshold, rates and intervals
   exactly. Investigate differing results before reuse. GPU and other
   runtime changes can affect numeric reproducibility.

`replay.score_request` records the configured Tier 4 batch size and the
precision requests for active pluggable models. The batch size is a request,
not a count of items actually scored together. A first cache hit checks the
original requests as well as resolved precision. A missing setting on a
complete legacy cache is recorded as `null`. Use the original cache for
replay. A partial cache with an unknown active setting cannot safely resume.
Choose a fresh path and retain the old file.

New score caches record `scoring_meta.input_snapshot` as
`manifest-and-text-v1`. The calibrator validates and loads one manifest
snapshot. It fingerprints only the selected text files, then checks each
buffer against those fingerprints before it goes into scoring. It checks
the inputs again before saving a partial, completing the run or publishing
the standalone ledger entry. Keep inputs stable. These checks cannot lock
files against a concurrent writer or authenticate a cache supplied by
someone else.

If the manifest or selected text changes, stop. Restore the original
bytes and paths before resuming the last good checkpoint, or use fresh
destinations for new inputs. Preserve the original ledger. Deliberate
`--refresh-cache` can discard an earlier partial. Each checkpoint reads
every distinct selected text path again. On large corpora, balance that
cost against the amount of work you would lose between checkpoints.

A shard worker that refuses these inputs records a failed shard and
releases its claim. It leaves an earlier good checkpoint intact. Check
the sources and the cache before retrying. A deliberate signal checkpoint
still keeps its claim for the original worker to resume.

Older caches can have correct-looking digests computed after scoring.
Do not extend a partial without the snapshot marker. For historical
inspection of a compatible complete cache, use `--require-cache-hit`
with the original `--records-cache` and a fresh `--out`. The command warns
and records `replay.input_verification` as `unverified_legacy_cache`. Library
callers that request the same inspection receive this warning in the
returned scoring metadata. Keep that metadata with the records when
deriving an entry. The historical cache itself stays unchanged.

A replay from those scores cannot verify that the current files produced
them. Use a new cache and an independent fresh score pass for a new
measurement.

Treat the ledger and caches as private. Slugs and simple routing identifiers
are public labels. Keep operator notes separately. Private paths become
input slots. The settings digest covers public settings and the names of
private slots. It excludes the private values. Keep the original local
record out of shared artifacts. A manifest, text or pair fingerprint may
still identify data. Never publish the raw ledger or cache. Share only
independently reviewed aggregate findings. The resolved bootstrap device
and chunk size are separate. A moving alias or a local model may change
even with the same identifier. A records-only entry lists withheld routing
fields under `redacted_routing`. Keep those labels separately. The
`calibration.bootstrap_confidence` field applies to
`tpr_ci`, `fpr_ci` and `precision_ci`. The older `*_ci_95` fields carry
values only at 95% confidence.

Attribution defaults to `unknown`. A local `.fetch_record.json` must sit
beside the manifest, name a supported public repository, contain a
40-hex revision and bind the actual manifest via `manifest_sha256` in
`sha256:<hex>` form. Only an explicit recognized license from a matching
record is reported. This records a local declaration. Verify terms with
the source before redistribution. A nearby or ancestor download receipt
alone cannot establish the origin of a converted manifest.

## Status

Under the "Stylometry to the people" policy stated above, **no
thresholds are encoded as load-bearing in the runtime registry**.
All 11 signal thresholds in `COMPRESSION_HEURISTICS` carry
`provisional=True` and `provenance=None`. Variance audits report
"0 of 11 signal thresholds carry calibration provenance" in the
Calibration status footer. This is the load-bearing invariant
under the current policy, not a transitional state.

To populate this ledger:

1. Install calibration deps: `pip install -r requirements-calibration.txt` (only required for the HuggingFace fetch path; the GitHub path below is stdlib-only).
2. Fetch the corpus. **Two paths**, equivalent CC BY-NC-SA 4.0 license posture:
   - **GitHub (recommended for first-time runs).** No auth, no license-acceptance UI, no HF token. Stdlib only:
     ```
     python3 scripts/calibration/fetch_pangram_editlens_github.py \
         --split nonnative_english
     # or pin a specific upstream commit for reproducibility:
     python3 scripts/calibration/fetch_pangram_editlens_github.py \
         --split nonnative_english \
         --commit-sha <sha>
     ```
     The GitHub fetcher writes the same `NOTICE.md` license + provenance block as the HuggingFace fetcher and a `.fetch_record.json` containing the pinned commit SHA + per-file SHA-256 hashes for tamper detection.
   - **HuggingFace (license-card check, dataset-revision pin).** Requires `HF_TOKEN` and license acceptance at https://huggingface.co/datasets/pangram/editlens_iclr:
     ```
     python3 scripts/calibration/fetch_pangram_editlens.py \
         --split nonnative_english
     ```
     The HuggingFace path additionally verifies the dataset card declares CC BY-NC-SA 4.0 at fetch time. Use this path when the calibration run's provenance entry should reference an HF dataset revision rather than a GitHub commit.

   Both fetchers write CSVs for the next step. Preserve their original revision
   records separately. See [Replaying a calibration safely](#replaying-a-calibration-safely)
   for the additional manifest binding needed to attribute a ledger entry.
3. Convert to manifest: `python3 scripts/calibration/editlens_to_manifest.py --source <fetched-csv> --preset editlens_nonnative --out ai-prose-baselines-private/editlens/manifest_nonnative.jsonl --text-dir ai-prose-baselines-private/editlens/nonnative_text`
4. **Survey** every signal in `COMPRESSION_HEURISTICS` (all 11) before picking the first to encode (see "Selection criteria" below — do not assume any specific signal is the first to land). The survey wrapper handles the loop, the aggregation, and the gate evaluation:
   ```
   python3 scripts/calibration/calibration_survey.py \
       --manifest ai-prose-baselines-private/editlens/manifest_nonnative.jsonl \
       --fpr-target 0.01 \
       --use validation \
       --out ai-prose-baselines-private/editlens/_survey_2026-XX-XX.json
   ```
   The wrapper runs every signal through `calibrate_thresholds.derive_threshold`, evaluates the four automatable selection-criteria gates (polarity, FPR resolution, TPR ≥ floor, calibrated-vs-heuristic aggressiveness), leaves Gate 2 (AUC/AP not embarrassing) for maintainer judgment, and prints a single ranked markdown table to stdout plus a JSON ledger to `--out`. The survey JSON is private (treat as scratch); only the first signal that earns provenance under the criteria below lands in the committed `thresholds_calibrated.json`.

   Three flags worth knowing about:

   - `--no-tier2` and `--no-tier3` skip the spaCy POS-bigram and SBERT/TF-IDF cohesion features for a faster Tier-1-only sweep. Useful as a cheap first pass while you decide which signals are worth the full compute.
   - `--signal <name>` restricts the survey to one signal. Useful for re-checking a specific calibration after the corpus or the registry changed.
   - `--max-entries N` caps the manifest entries scored per signal. Label-stratified sub-sampling, deterministic via the bootstrap seed (or `--max-entries-seed`). **Use this for pipeline checks before committing to a full calibration run.** A partial run verifies the toolchain works end-to-end (deps, SSL, spaCy model, manifest shape), surfaces any environment friction, and gives you a wall-clock estimate for the full run. Small-N runs will not pass the FPR-resolution and TPR-interpretability gates and the resulting threshold MUST NOT be committed to the ledger — the survey output marks `--max-entries` runs as `is_pipeline_check: true` and the inner `derive_threshold` tags the resulting provenance entry's `notes` with a "PIPELINE CHECK" prefix and a `sub_sample` block. Example partial-run sequence:
     ```
     # 10% pipeline check (~13 essays of the 130-essay ESL slice):
     python3 scripts/calibration/calibration_survey.py \
         --manifest ai-prose-baselines-private/editlens/manifest_nonnative.jsonl \
         --fpr-target 0.01 \
         --max-entries 13 \
         --no-tier2 --no-tier3 \
         --out /tmp/_pipeline_check.json
     # If that runs cleanly, commit to the full run:
     python3 scripts/calibration/calibration_survey.py \
         --manifest ai-prose-baselines-private/editlens/manifest_nonnative.jsonl \
         --fpr-target 0.01 \
         --out ai-prose-baselines-private/editlens/_survey_2026-XX-XX.json
     ```
5. Pick the signals whose calibration entries pass the **Selection criteria**.
   For each one, use a separate fresh private `--out` for the single-signal
   command as shown in [Replaying a calibration safely](#replaying-a-calibration-safely).
   Review the resulting entry before proposing any change to the bundled ledger.
6. **Document the run as an audit entry in this file.** Use the **Template for new entries** below, tag with `[POLICY: AUDIT-ONLY]`, and reference the synthesis doc (a sibling of `references/calibration-findings-2026-05-10.md`) where the cross-signal narrative and any polarity-inversion findings get the longer treatment. The corresponding entry in `scripts/calibration/thresholds_calibrated.json` is the calibrator's audit ledger; under the Stylometry-to-the-people policy this is the load-bearing artifact for the run.
7. **Do NOT edit `scripts/variance_audit.py`'s `COMPRESSION_HEURISTICS`** to set `provenance=<slug>`, `provisional=False`, and `value=<derived>` as a framework commit. The pre-policy workflow (in place through v1.42.3) did exactly that and produced a single committed EditLens-anchored threshold that was rolled back in v1.42.6 when the MAGE calibration surfaced the cross-corpus polarity-inversion finding. The framework's shipped `COMPRESSION_HEURISTICS` values stay at the pre-calibration heuristic level (`provisional=True`, `provenance=None`) regardless of how many corpora the calibration toolchain has run against.
8. **Two legitimate next moves**, depending on what you want from the calibration:
   - **Audit-only PR**: ship the PROVENANCE entry + the synthesis doc + an updated CHANGELOG that names the policy-compliant audit record. `COMPRESSION_HEURISTICS` stays unchanged. This is the framework-side workflow for nearly all calibration runs.
   - **User-local fork (NOT a framework commit)**: in your own deployment, you may legitimately want to apply the calibrated thresholds locally for *your* register mix and corpus context. Maintain the change on a private branch or a local config override; do NOT submit it as a framework PR. The framework's posture is that anchored thresholds are user-side decisions, not framework defaults.
9. **CHANGELOG entry** describes the audit-only nature of the run, names the polarity-inversion findings where applicable, and explicitly does NOT claim the framework's shipped thresholds changed.

## Selection criteria for a calibration entry

Pre-registered before any data was inspected. A signal earns its first committed `provenance` slug only when all five gates pass. A signal that fails any gate is documented as a calibration *finding* (recorded in the survey, not in the committed ledger), not a threshold to encode.

1. **Expected polarity matches.** Empirical AUC ≥ 0.5 in the registry's declared `direction` — i.e., `direction_aware_auc ≥ 0.5`. If the registry says a signal is `lt` (compressed when low) but the calibration sweep finds the opposite direction discriminates better, the corpus's polarity inverts the registry's. That's a *finding* about the corpus or about the registry's polarity convention, not a threshold to commit. **As of v1.59.0 this gate is enforced in code** — `calibrate_thresholds.py` refuses to publish a threshold entry when `direction_aware_auc` falls below the chance line, raising `PolarityInversionRefusal`. See the **Polarity-inversion gate** section below for the CLI flags, the override semantics, and the `polarity_inversion` provenance block that override-path entries carry.
2. **AUC / AP not embarrassing.** No fixed cutoff baked into the toolchain — left to maintainer judgment per signal. Low-discrimination signals (AUC ~0.55-0.65) become part of the visible record via the provenance entry rather than something the threshold value alone can hide. The bar a calibrated threshold should clear is "the empirical evidence in the entry would not embarrass a careful reviewer."
3. **Enough negative controls for the requested FPR.** The toolchain's `fpr_resolution = 1 / n_neg` check enforces the lower bound. The softer question this gate adds: *even if the FPR target is reachable, is the resulting TPR statistically interpretable?* Wide bootstrap CIs on TPR at the chosen threshold mean the operating point is noisy; commit anyway only with explicit acknowledgement in the entry's `notes` field.
4. **Interpretable threshold (not "predict almost nothing").** If the highest-TPR threshold within the FPR ceiling fires the signal on 1/130 positives, the threshold is technically valid but operationally meaningless. Look for thresholds with TPR substantially above zero at the chosen FPR target.
5. **ESL slice behaves conservatively.** When calibrating against `nonnative_english.csv` (the ESL slice), the calibrated threshold is implicitly tuned to spare ESL writers from false-positive labeling. If the threshold ends up *more aggressive* than the heuristic on this corpus, that is surprising — investigate before committing. The framework's ethical commitment is that ESL prose is not the failure mode the band classifier should aggressively flag.

## Polarity-inversion gate (v1.59.0+)

The historical EditLens/MAGE comparison motivated this gate. Its MAGE interpretation has since been withdrawn. The gate checks agreement with a declared direction. It cannot verify the labels supplied to it.

### How the gate fires

After computing `direction_aware_auc` for the chosen signal, `calibrate_thresholds.py` compares it against the chance line (0.5 minus an optional margin). When `direction_aware_auc < chance_line` the helper raises `PolarityInversionRefusal` — a `SystemExit` subclass with a diagnostic that names the signal, the registry direction, the observed DA-AUC, the corpus, and the override flag. The CLI exits non-zero; programmatic callers can catch the specific exception type.

### CLI flags

| Flag | Default | Purpose |
|---|---|---|
| `--allow-polarity-inversion` | off (strict) | Override the gate when explicitly documenting an inversion in the ledger. The entry's `notes` field gains a `POLARITY INVERSION` prefix and a `polarity_inversion` provenance block. |
| `--polarity-inversion-margin <float>` | `0.0` | Widens the chance line downward by exactly this amount. Valid range `[0.0, 0.5)`. A typo-class invalid value (e.g., `5` instead of `0.5`) fails loudly at the earliest possible point. |

The strict default (margin 0.0, no override) means any DA-AUC below 0.5 trips the gate. Set `--polarity-inversion-margin 0.05` to tolerate borderline values down to DA-AUC 0.45 — useful when AUC variance is wide on small corpora. The override (`--allow-polarity-inversion`) is for documenting the inversion in the ledger, not for shipping the threshold as load-bearing.

### Override-path entries

When the operator runs with `--allow-polarity-inversion`, the resulting provenance entry carries:

- A `polarity_inversion` block (machine-readable) recording `recorded: true`, the observed `direction_aware_auc`, the validated `chance_line`, and the `registry_direction` the corpus disagreed with.
- A `POLARITY INVERSION` prefix on the `notes` field (human-readable; same convention as the `PIPELINE CHECK` prefix for sub-sampled runs).

Both are intentionally redundant — different downstream consumers filter on different signals. Programmatic ledger readers parse the block; operators reading the markdown render see the prefix. Either is enough to refuse to treat the entry as a load-bearing calibration.

### Recommended workflow

1. Run `calibrate_thresholds.py` without `--allow-polarity-inversion`. If the gate fires, the diagnostic tells you which signal disagrees with the registry hypothesis on this corpus.
2. Treat the inversion as a **calibration finding**, not a threshold to commit. Record it in the survey's per-signal results table (rows like `inverted` / `2 of 4` in the MAGE entry below) and reference the synthesis doc.
3. Only run with `--allow-polarity-inversion` when you want the ledger to *document* the inversion explicitly — e.g., for cross-corpus comparisons where the finding itself is the artifact.

## Available calibration corpora

Three labeled corpora ship as fetcher pipelines under
`scripts/calibration/`. Pick the one whose license posture and
shape match the calibration run you want to commit.

| Corpus | License | Rows | Size | Fetcher | Manifest converter |
|---|---|---|---|---|---|
| **EditLens** (Pangram) | CC BY-NC-SA 4.0 | ~14 K | ~62 MB | `fetch_pangram_editlens.py` / `fetch_pangram_editlens_github.py` | `editlens_to_manifest.py` |
| **RAID** (Dugan et al., NAACL 2024) | Apache-2.0 | ~8 M | ~16.7 GB | `fetch_raid.py` | `raid_to_manifest.py` |
| **MAGE** (Li et al., ACL 2024) | MIT | ~437 K | ~554 MB | `fetch_mage.py` | `mage_to_manifest.py` |

**License posture matters for the ledger.** EditLens-derived
thresholds carry the CC-NC awkwardness — the calibration
toolchain treats EditLens as local-only; derived single-float
thresholds ship under SETEC's GPL-3 as aggregate measurements
of pipeline behavior, not adaptations of corpus content. RAID
and MAGE are permissively licensed; derived thresholds carry an
attribution trailer in NOTICE but no redistribution constraint
on the corpora themselves.

**Coverage tradeoffs.** EditLens is small but ships with
reference-detector scores (Fast-DetectGPT, Binoculars,
EditLens-Llama, EditLens-RoBERTa, Pangram v3.2) that let the
ledger cross-reference. RAID is large and adversarial-rich (12
attack transforms × 11 models × 8 domains); the right corpus
for R7's robustness card AND for threshold calibration that
should generalize across decoding strategies. MAGE is the
cross-check across multiple source datasets. Keep the GPT paraphrase
split separate from the other binary-labeled examples.

**Recommended sequence for the first cross-corpus calibration:**

1. `python3 scripts/calibration/fetch_raid.py --subset train --no-adversarial` — pulls labeled English without adversarial (~802 MB; everything you need for first-pass calibration of the 11 `COMPRESSION_HEURISTICS` thresholds).
2. `python3 scripts/calibration/raid_to_manifest.py --no-adversarial --no-nonprose` — converts to manifest.
3. Run `calibration_survey.py` against the RAID manifest; commit any signals whose RAID-derived threshold passes the five selection-criteria gates.
4. `python3 scripts/calibration/fetch_mage.py` — pulls all of MAGE (~554 MB).
5. Convert the source files into a fresh manifest and [check MAGE labels](#checking-mage-labels).
6. Run `calibration_survey.py` against the MAGE manifest. Confirm RAID-derived thresholds replicate. Where they don't, the divergence goes into the calibration *findings* (not the ledger) and becomes part of the next ledger entry's `notes`.
7. For R7's adversarial robustness card: pull the adversarial variants (`fetch_raid.py` without `--no-adversarial`, ~17 GB total) and feed `adversarial_robustness_card.py` from the RAID adversarial-class slices.

## Checking MAGE labels

Use the [upstream binary convention](https://github.com/yafuly/MAGE/blob/6d11f851184b9f04166f952ddc1f47727f36710f/README.md).
For a fresh import, point both destinations at a new private directory.
For example, from the plugin root, with `MAGE` set to the source
directory and `OUT` to a fresh directory under the private data root,
run the following command.

```sh
python3 scripts/calibration/mage_to_manifest.py --source-dir "$MAGE" \
  --manifest "$OUT/manifest.jsonl" --text-dir "$OUT/text"
```

- Join each row to its original file, zero-based row position and source.
  Compare `notes.label` and `ai_status`. A source label of `1` maps to
  `pre_ai_human`. A `0` maps to `ai_generated` by default. Only machine
  rows can receive outline or explicit paraphrase refinements. The
  upstream `*_human_para` and `*_gpt4_para` rows carry `0` and retain
  the default machine class. Their suffix does not establish a DIPPER attack.
- New rows record `notes.label_convention` as `0=machine,1=human`. A
  missing stamp leaves the orientation unknown. A filename, valid JSON
  or successful schema check alone cannot establish the source mapping.
  Check skips, split counts and text fingerprints before reuse. Keep
  only one export per split in the source tree. Files mapped to the
  same split can overwrite one another’s text. Check line endings when
  moving between platforms.
- Keep old inputs and outputs for audit. Rebuild any reversed or
  unverifiable manifest, invalidate dependent caches for future runs,
  and recompute class counts, metrics, gate decisions and intervals.
  Check downstream references to May and June MAGE runs before reuse.

## In-sample calibration

The empirical metrics in every committed provenance entry (AUC, AP, TPR / FPR / precision at the chosen threshold, bootstrap CIs) are computed on the same corpus the threshold was derived from. They are not heldout-test performance claims.

A heldout test split is roadmap. Until then, every committed threshold's evidentiary weight is:

> "This value separates the two classes on this fixture under this calibration method."

It is not:

> "This value generalizes to other corpora, registers, or AI-prose generations."

That distinction lives in three places to keep it from drifting:

- The `notes` field of every JSON ledger entry (`thresholds_calibrated.json`).
- The **Notes** bullet in every Markdown ledger entry (this file).
- The CHANGELOG entry's prose for every calibrated-threshold commit, until a heldout split lands.

When the heldout split lands, the seatbelt phrase changes from "in-sample" to "out-of-sample" and prior entries can be re-evaluated against held-out data and either confirmed (provenance gains a `heldout_validation` block) or flagged (entry annotated with the divergence).

## Calibration commit shape

Pre-registered. Each calibration commit should be a small reviewable diff covering exactly four artifacts:

- One `COMPRESSION_HEURISTICS` registry edit (`value` + `provenance` + `provisional` flipped together — the `ThresholdSpec` dataclass enforces the `provisional` / `provenance` mutex in `__post_init__`).
- One new section in this file using the **Template for new entries** below.
- A separately reviewed audit entry prepared in a fresh private ledger with an explicit `--out`.
- CHANGELOG entry + `plugin.json` version bump. PATCH if the calibration is documentation-shaped (no behavior change because the new value lands close to the old heuristic); MINOR if the band classifier's verdict will shift on borderline documents under realistic inputs.

The 9 corpus-independent regression tests in `scripts/tests/test_calibration_provenance.py` will catch any drift across the four artifacts before the commit can land. The 10th test (corpus-dependent re-derive) will additionally re-run calibration in environments where the private corpus is available.

## Calibrated thresholds

## editlens_val_burstiness_B_fpr0.01_2026-05-10

> **[POLICY: AUDIT-ONLY]** This entry pre-dates the "Stylometry to the people" policy stated at the top of this file. The derived value (`-0.6227...`) is preserved here and in `thresholds_calibrated.json` for reproducibility, but `COMPRESSION_HEURISTICS["burstiness_B"]` was reverted on 2026-05-11 to its pre-calibration heuristic (`-0.40`, `provisional=True`, `provenance=None`). The framework does not assert that this EditLens-anchored value generalizes to other registers or corpora; users wanting an anchored threshold against their own baseline should run `calibrate_thresholds.py` locally.

- **Signal:** `burstiness_B` (direction `lt`)
- **Derived value:** `-0.622724270454707`
- **Corpus:** EditLens val split (`pangramlabs/EditLens` GitHub mirror, commit `05a588f15d792330ccaf91be8ee4fdb54ce26835`)
- **License:** CC BY-NC-SA 4.0 (local-only use; not redistributed)
- **Calibration:** direction-aware FPR-target sweep at FPR ≤ `0.01`
- **Split role:** calibration_only (in-sample; heldout test split is roadmap)
- **FPR resolution:** `1/n_neg = 0.001328` (`753` negatives)
- **Empirical:** AUC `0.317` (raw) / `0.683` (direction-aware), AP `0.388`, TPR `0.0704` `[0.0524, 0.0889]` at FPR `0.0093` `[0.0028, 0.0167]`, precision `0.883` `[0.794, 0.958]`
- **CI method:** fixed-threshold paired bootstrap (`2000` resamples, seed `42`)
- **SETEC commit:** `dee8f6f858ffe0786d84767bd3f96cf83d3aa2e5`
- **Date:** 2026-05-10
- **Notes:** First committed calibration against the SETEC framework. Polarity matches the registry's smoothing-diagnosis hypothesis (AI prose has lower sentence-length variance than human prose) on this corpus — direction-aware AUC 0.683 confirms a moderate-strength real signal. The calibrated threshold is more *conservative* than the prior heuristic (-0.622 < -0.40 means a stricter "below threshold" condition), catching 7.0% of AI essays at the cost of 0.93% false positives on human writers, with a precision of 88% at the operating point. The corpus is the EditLens val split — predominantly student-essay register, with the human comparator being ESL student writing. Generalization to the canonical SETEC registers (literary fiction, blog essay, academic philosophy) is **unverified**; out-of-corpus performance is the heldout-split roadmap deliverable. Five other registry signals showed direction-aware AUC ≥ 0.5 on this corpus (`sentence_length_sd`, `adjacent_cosine_sd`, `fkgl_sd`, `mdd_sd`, `connective_density`) but failed gate 4 (TPR floor at FPR ≤ 0.01); five signals (`mtld`, `mattr`, `shannon_entropy`, `yules_k`, `adjacent_cosine_mean`) had inverted polarity on this corpus — see `references/calibration-findings-2026-05-10.md` for the polarity-inversion analysis. The bootstrap CI here is fixed-threshold paired (it bounds rate uncertainty at the chosen threshold, not selection uncertainty in the threshold itself); selection uncertainty via nested bootstrap is roadmap.

## mage_full_tier1_fpr0.01_2026-05-11

> **Superseded.** The following record preserves the original class
> counts and conclusions for audit. The MAGE polarity and gate claims
> are withdrawn. See [the correction](../../references/calibration-findings-2026-05-11-mage.md).

> **[POLICY: AUDIT-ONLY]** Audit record under the "Stylometry to the people" policy stated at the top of this file. No threshold from this run is encoded in `COMPRESSION_HEURISTICS`. The empirical findings are recorded here for reproducibility and for the cross-corpus comparison documented in `references/calibration-findings-2026-05-11-mage.md`.

- **Run type:** Full Tier-1 survey across all 11 SETEC signals (8 Tier 1 scored; Tier 2 / Tier 3 skipped via `--no-tier2 --no-tier3`)
- **Corpus:** MAGE (Yichen Li et al., ACL 2024; HF `yaful/MAGE`)
- **License (precise):**
  - **Paper**: MIT (per Li et al. 2024)
  - **HuggingFace dataset card**: Apache-2.0 (observed 2026-05-10; `fetch_mage.py` accepts MIT or Apache-2.0 at fetch time and records the observed value in the corpus NOTICE.md)
  - **Source-dataset texts**: 10 underlying datasets with per-source licenses; aggregate wrapper does not override per-source restrictions
  - **SETEC framework code** (fetcher, manifest converter, calibration toolchain): GPL-3-or-later
  - **Posture**: local-only per Stylometry-to-the-people; MAGE-derived corpus content is not redistributed in framework artifacts
- **Manifest path:** `ai-prose-baselines-private/mage/manifest.jsonl` (436,606 rows total)
- **Calibration:** direction-aware FPR-target sweep at FPR ≤ `0.01`
- **Split role:** calibration_only (validation slice; `--use validation` filter)
- **n_pos / n_neg:** 120,476 AI / 217,750 human (338,226 rows after `use: validation` filter)
- **FPR resolution:** `1/n_neg = 4.59e-06` (217,750 negatives — far more than needed for the 0.01 FPR target)
- **Wall-clock:** ~15h 8m single-threaded on M-series Mac (inside the predicted 11-18h window from the README costs table)
- **CI method:** fixed-threshold paired bootstrap (2000 resamples, seed 42)
- **SETEC commit:** main at 1.42.5 + open PRs #15/16/17 (the survey was launched from 1.42.5 state before subsequent work landed)
- **Date:** 2026-05-11

### Per-signal results

| signal | registry direction | raw AUC | da_AUC | TPR at threshold | polarity | gates passed |
|---|---|---:|---:|---:|---|---:|
| `mattr` | lt | 0.425 | **0.575** | 0.0025% | matches | 3 of 4 |
| `mtld` | lt | 0.436 | **0.564** | 0.020% | matches | 3 of 4 |
| `yules_k` | gt | 0.560 | **0.560** | 0.014% | matches | 3 of 4 |
| `shannon_entropy` | lt | 0.483 | **0.517** | 0.016% | matches (weak) | 3 of 4 |
| `connective_density` | gt | 0.493 | 0.493 | 0.60% | **inverted** | 2 of 4 |
| `sentence_length_sd` | lt | 0.521 | 0.479 | — | **inverted** | 2 of 4 |
| `fkgl_sd` | lt | 0.521 | 0.479 | — | **inverted** | 2 of 4 |
| `burstiness_B` | lt | 0.546 | 0.454 | 0.58% | **inverted** | 2 of 4 |
| `adjacent_cosine_mean` | (tier 3) | — | — | — | not scored | 0 of 0 |
| `adjacent_cosine_sd` | (tier 3) | — | — | — | not scored | 0 of 0 |
| `mdd_sd` | (tier 2) | — | — | — | not scored | 0 of 0 |

The four-of-four passable gates are `polarity_matches`, `enough_negatives`, `interpretable_threshold` (TPR floor), and `esl_conservative`. The fifth gate (`auc_ap_not_embarrassing`) is left to maintainer judgment per the calibration toolchain's selection criteria; `null` for every row above. The `interpretable_threshold` gate failed for every signal because the TPR at the 1% FPR operating point sits well below the 5% floor — the framework's stated minimum for a "non-trivial fraction of AI essays caught."

### Headline finding

**0 of 11 signals passed all gates.** No signal earns a committed threshold under the framework's pre-registered selection criteria. Even if the framework's policy permitted shipping anchored thresholds (which it does not, per the "Stylometry to the people" posture), the MAGE results would not produce one.

### Cross-corpus polarity inversion (withdrawn)

Every Tier 1 signal that produced a comparable measurement on both EditLens (2026-05-10) and MAGE (2026-05-11) **flipped polarity between the two corpora**. The signals that matched the registry hypothesis on EditLens (`burstiness_B`, `sentence_length_sd`, `fkgl_sd`, `connective_density`) inverted on MAGE. The signals that inverted on EditLens (`mattr`, `mtld`, `yules_k`, `shannon_entropy`) matched polarity on MAGE. This is the load-bearing finding: stylometric signals do not have stable polarity across corpora because the polarity depends on what the human comparator looks like. EditLens's ESL-student-writing comparator and MAGE's adversarial-mixed comparator produce opposite-direction signals for the same underlying corpus property.

### Implication for the framework

The MAGE result confirms the "Stylometry to the people" policy as load-bearing. No single corpus produces a threshold that generalizes to another; the framework's value is the methodology and the per-user calibration discipline, not the shipped numbers. Future RAID calibration runs will produce a third polarity profile; the prediction matches the cross-corpus evidence we have.

Full analysis in `references/calibration-findings-2026-05-11-mage.md`.

## raid_full_smoothing_fpr0.01_2026-06-03

> **Partial correction.** The historical MAGE comparisons below are
> withdrawn, including the three-corpus interpretation and the direction
> comparison for adjacent cosine. Rejoining the MAGE source labels changes
> its integrated AUC from 0.357 to 0.643 on the same 171 usable rows.
> This label correction leaves the standalone RAID results unchanged.

> **[POLICY: AUDIT-ONLY]** Audit record under the "Stylometry to the people" policy stated at the top of this file. No threshold from this run is encoded in `COMPRESSION_HEURISTICS`. Recorded for reproducibility and for the three-corpus (EditLens / MAGE / RAID) polarity comparison the 2026-05-11 MAGE entry predicted. Full analysis lives in the run summaries under `ai-prose-baselines-private/gi_runs/` (not in the plugin tree): `raid_calib_strongpair_2026-06-03/VALIDATION_smoothing_polarity_2026-06-03.md`, `mage_harness_2026-06-03/MAGE_SUMMARY_2026-06-03.md`, `raid_adversarial_R7_2026-06-03/R7_SUMMARY_2026-06-03.md`, `raid_bakeoff_FG_2026-06-03/BAKEOFF_SUMMARY_2026-06-03.md`.

- **Run type:** (a) `validation_harness.py` smoothing-diagnosis over Tier-1/2/3 signals on a clean de-duplicated RAID **Books** slice; (b) `calibration_survey.py --tier4` + `slice_bakeoff_v2.py --audit polarity` over the Tier-4 surprisal signals on a 9-generator RAID Books slice.
- **Corpus:** RAID (Dugan et al., NAACL 2024; HF `liamdugan/raid`, rev `865cac74188466cb0c3b7574a10204007b57a459`), Books domain, attack=`none`.
- **License:** Apache-2.0 / MIT (per dataset card); local-only per Stylometry-to-the-people; RAID-derived content not redistributed in framework artifacts.
- **Manifests:** `gi_runs/raid_calib_strongpair_2026-06-03/raid_literary_manifest_harness.jsonl` (138 human + 146 machine, harness) and `gi_runs/raid_bakeoff_FG_2026-06-03/raid_bakeoff_manifest.jsonl` (150 human + 408 machine across 9 generators, bake-off).
- **Calibration:** direction-aware FPR-target sweep at FPR ≤ `0.01`; per-(judge × generator) polarity audit at `min_n=30`, comparator-class `raid`, judge `tinyllama`.
- **Split role:** calibration_only (validation slice; `--use validation`).
- **CI method:** harness paired percentile bootstrap (2000 resamples, seed 7); bake-off Hanley-McNeil approximate CIs.
- **SETEC commit:** main at 4.45.2-era working tree (transformers 4.45.2); harness run on the AMD ROCm desktop host.
- **Date:** 2026-06-03

### Per-signal results — Tier 1/2/3 (validation_harness, clean RAID Books)

| signal | registry direction | raw AUC | da_AUC | polarity on RAID |
|---|---|---:|---:|---|
| `yules_k` | gt | 0.851 | **0.851** | matches |
| `shannon_entropy` | lt | 0.099 | **0.901** | matches |
| `mtld` | lt | 0.186 | **0.814** | matches |
| `mattr` | lt | 0.197 | **0.803** | matches |
| `burstiness_B` | lt | 0.193 | **0.807** | matches |
| `fkgl_sd` | lt | 0.176 | **0.824** | matches |
| `sentence_length_sd` | lt | 0.169 | **0.831** | matches |
| `mdd_sd` | lt | 0.219 | **0.781** | matches |
| `adjacent_cosine_sd` | lt | 0.444 | 0.556 | matches (weak) |
| `connective_density` | gt | 0.348 | 0.348 | **inverted** |
| `adjacent_cosine_mean` | lt (gated) | 0.755 | 0.245 | **inverted** (machine HIGHER cohesion) |

Integrated compression_fraction ROC AUC = **0.810** on RAID Books (vs **0.357** on the MAGE general slice — inverted; see `mage_harness_2026-06-03`). At FPR 0.01 the integrated TPR is only ~6% (not accusation-grade; the Feizi operating point).

### Per-signal results — Tier 4 surprisal (calibration_survey + slice_bakeoff_v2 polarity audit, judge=tinyllama)

| signal | slicer-mirror direction | raw AUC (95% CI) | verdict | recommended |
|---|---|---:|---|---|
| `surprisal_sd` | lt | 0.123 [0.085, 0.160] | globally_consistent | keep `lt` |
| `surprisal_mean` | gt | 0.146 [0.105, 0.186] | **globally_inverted** | flip → `lt` |
| `surprisal_acf_lag1` | lt | 0.631 [0.581, 0.681] | **globally_inverted** | flip → `gt` |

All three verdicts are **global** (4/4 generator cells agree) → the surprisal directions are **generator-independent** on RAID Books under a tinyllama judge.

### Headline finding

**0 of 11 signals earns a committed threshold** (policy invariant holds). RAID is the **third distinct polarity profile** the MAGE entry predicted: the variance/burstiness family (`burstiness_B`, `sentence_length_sd`, `fkgl_sd`) **matches** the registry on RAID (as on EditLens) but **inverts on MAGE**; the lexical family (`mattr`, `mtld`, `yules_k`, `shannon`) **matches** on both RAID and MAGE but **inverts on EditLens**. No two corpora share a polarity profile. `adjacent_cosine_mean` and `connective_density` invert on RAID — `adjacent_cosine_mean` is the gated, corpus-unstable signal (RAID da 0.245 vs MAGE da 0.607: opposite directions), confirming the `_POLARITY_UNBASELINED_GATE` decision.

### Bake-off / mirror reconciliation (F-bis)

The Tier-4 polarity audit **empirically confirms the open F-bis mirror reconciliation**: `slice_bakeoff_v2.SIGNAL_SPECS` / `polarity_audit.DEFAULT_REGISTRY_DIRECTIONS` still carry the pre-fix MAGE directions for `surprisal_mean` (`gt`) and `surprisal_acf_lag1` (`lt`); RAID data recommends flipping both — to `lt` and `gt` respectively — which is exactly the smoothing direction `COMPRESSION_HEURISTICS` / `surprisal_backend.SMOOTHED_DIRECTION` was already corrected to (2026-06-02 compression-polarity fix). The mirror flip now has operator data, not just the internal-consistency argument — and a **full 6-judge × 9-generator matrix** (2026-06-05) confirms it is **judge- and generator-independent**: `surprisal_mean` 6/6 globally_inverted (`gpt2`, `gpt2-medium`, `tinyllama`, `llama32_1b`, `qwen25_1_5b`, `llama32_3b`), `surprisal_sd` 6/6 consistent, `surprisal_acf_lag1` 4/4 discriminating judges inverted (the GPT-2 family at chance, non-contradicting). The residual comparator-dependence (the 13-cell question) lives in the Tier-3 signal **`adjacent_cosine_mean`**, which is generator-dependent in *strength* within RAID (per-generator minilm AUC 0.52–0.78, all inverted) and corpus-dependent in *direction* across corpora (RAID raw AUC 0.648 inverted vs MAGE 0.393 consistent) — vindicating its `_POLARITY_UNBASELINED_GATE` exclusion. Full matrix: `gi_runs/raid_bakeoff_FG_2026-06-03/BAKEOFF_SUMMARY_2026-06-03.md`.

### Adversarial robustness (R7, same RAID Books slice)

Per-attack integrated AUC: none 0.822 → synonym 0.842 → whitespace 0.818 → homoglyph 0.682 → paraphrase 0.623. The smoothing surface is **surface-robust but paraphrase-fragile** (−0.20 AUC under semantic paraphrase; not destroyed, stays > 0.5).

### Implication for the framework

The three-corpus polarity table (EditLens / MAGE / RAID) closes the cross-corpus prediction the MAGE entry left open and re-confirms the "Stylometry to the people" posture as load-bearing: no single corpus produces a generalizing threshold. The actionable framework follow-up is the F-bis mirror flip (now data-backed) and an explicit "paraphrase-fragile" caveat on the smoothing surface.

## litprose_frontier_binoculars_multiscorer_2026-06-05

> **[POLICY: AUDIT-ONLY]** Audit record under the "Stylometry to the people" policy at the top of this file. This is a **Binoculars cross-perplexity (Surface 5)** register-matched detection study, **not** a `COMPRESSION_HEURISTICS` threshold calibration: no value here is encoded in the registry, and no threshold is shipped as load-bearing. Recorded for reproducibility and for the scorer-robustness comparison. Full detail + JSON: `gi_runs/litprose_frontier_2026-06-05/` (`FRONTIER_SUMMARY_2026-06-05.md`, three `frontier_calibration_*n87*.json`).

- **Register:** literary horror (fiction), register-matched (not RAID summaries / not MAGE).
- **Corpus:** 125 human (litprose impostor-pool published literary-horror windows, 13 authors) + **87 machine** frontier continuations of source-disjoint human-author prompts — 20 Claude + 20 GPT-5.5 + 10 Gemini + 37 Muse Spark (operator-run). License: human windows local-only (impostor pool); machine class operator-generated.
- **Scorers (Binoculars v2 cross-perplexity, score_version `binoculars_cross_perplexity_v2`):** Llama-3.2-3B/1B (strong; same family as Muse Spark = Llama 4/5), Qwen2.5-3B/0.5B (strong; cross-family to all four), gpt2-medium/gpt2 (weak; cross-family). 3 length regimes (native / lm3000 / lm1800), chunk 1000.
- **Polarity gate:** matched — machine **lower** B (Hans/RAID direction) in all 3 regimes × 3 scorers × 4 generators (DA-AUC ≥ 0.5 throughout). No inversion (contrast: weak-base generators *do* invert — Addendum 5).

### Headline — overall AUC (machine below human, native)
Llama **0.963** · Qwen **0.934** · gpt2 **0.767**. Per-generator (Llama / Qwen / gpt2): Claude 0.982/0.961/0.683; Gemini 0.992/0.992/0.957; GPT-5.5 0.878/0.780/0.457; Muse Spark 0.992/0.988/0.929.

### Findings
- **Scorer STRENGTH, not Llama-specificity:** the size-matched cross-family Qwen pair tracks Llama; the weak gpt2 pair is the lone low outlier.
- **Muse Spark family-match confound cleared:** Llama (same-family) 0.992 vs Qwen (cross-family, strong) 0.988 → inflation ≈ 0.004, negligible; genuinely highly detectable.
- **GPT-5.5 best-evader / Gemini most robustly detectable**, consistent across families.

### The novel
B → **2nd pctile human (Llama)**, **4th pctile human (Qwen)**, ~70–75th pctile of the AI class under both strong scorers — **AI-shaped on the predictability axis**. Weak gpt2 reads it 40th-pctile-human, a poor-discrimination artifact (gpt2 cannot separate GPT at all). Converges with the stylometric "AI house style" finding on a calibrated, register-matched, multi-scorer axis.

### Implication for the framework
Surface 5 (Binoculars) cross-family robustness now demonstrated for *frontier* fiction: detection power is a function of scorer **strength**, and the register-matched frontier signal survives a strong cross-family check. Consistent with the "Stylometry to the people" posture — reported as an audit finding, no shipped threshold. AUDIT-ONLY; not encoded in `COMPRESSION_HEURISTICS`; no JSON ledger / `thresholds_calibrated.json` entry.

## Template for new entries

When you populate a calibration run, format the entry like this:

```markdown
## <slug>

- **Signal:** `<heuristic_key>` (direction `<gt|lt>`)
- **Derived value:** `<float>`
- **Corpus:** `<corpus_name>` (HF revision `<sha>`)
- **License:** `<license>` (local-only use; not redistributed)
- **Calibration:** direction-aware FPR-target sweep at FPR ≤ `<target>`
- **Split role:** calibration_only (in-sample; heldout test split is roadmap)
- **FPR resolution:** `1/n_neg = <value>` (`<n_neg>` negatives)
- **Empirical:** AUC `<auc>`, AP `<ap>`, TPR `<tpr>` `[<lo>, <hi>]` at FPR `<fpr>`, direction-aware AUC `<da_auc>`
- **CI method:** fixed-threshold paired bootstrap (`<resamples>` resamples, seed `<seed>`)
- **Polarity gate:** matched (DA-AUC ≥ 0.5) — _OR, on override-path entries:_ **POLARITY INVERSION** (DA-AUC `<da_auc>` < chance line `<chance_line>`; registry direction `<gt|lt>`; `--allow-polarity-inversion` engaged with margin `<margin>`)
- **SETEC commit:** `<sha>`
- **Date:** `<iso>`
- **Notes:** `<context>` _(override-path entries: prefix with `POLARITY INVERSION (…) DO NOT treat as load-bearing calibration. …`)_
```

The `Polarity gate` bullet is required as of v1.59.0 — it reads `matched` for normal entries (the common case) and carries the full inversion diagnostic for override-path entries. The corresponding JSON ledger entry gains a `polarity_inversion` block under the same conditions (see `_check_polarity_inversion` in `calibrate_thresholds.py`).

Slugs follow the convention `<corpus>_<signal>_fpr<target>_<iso-date>`,
e.g. `editlens_nonnative_burstiness_B_fpr0.01_2026-05-08`. The
slug is the foreign key into
`scripts/calibration/thresholds_calibrated.json`. The tests in
`scripts/tests/test_calibration_provenance.py` check the JSON ledger and
its registry references. Check the corresponding Markdown entry separately.

## Reading this ledger

- New entries record the declared public source when it can be matched
  to the manifest. Otherwise the attribution is unknown. Keep source
  text and per-row reference scores out of public entries.
- The `derived_value` records the fitted threshold for this run. The
  shipped registry remains subject to the audit policy above.
- The empirical metrics (AUC, AP, TPR, FPR, precision, CIs) are
  in-sample on the corpus the threshold was derived from. Heldout
  performance is roadmap.
- The CI is fixed-threshold paired bootstrap on rate uncertainty;
  it does not capture the uncertainty in selecting the threshold
  itself (selection uncertainty is a nested bootstrap, roadmap).
- A threshold without a section here means it's still heuristic /
  provisional. Audit the variance audit JSON's `calibration_status`
  block to see which signals are which.
