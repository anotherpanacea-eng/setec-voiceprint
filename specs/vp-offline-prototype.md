# VP-APP-1 prototype: the offline first workflow, run for real

> One command that takes a baseline folder and a draft, runs the real local voice-distance and punctuation checks with Hugging Face forced into offline mode (not a zero-egress guarantee; see **Offline** below), and writes a plain-language result that states its limits. A prototype for the planning spec, not the app and not alpha acceptance.

- **Status:** Draft prototype. Fleet card VP-APP-1, burndown 2026-12-09.
- **Authority:**
  - **Owner, Dec 9:** pick a baseline folder and a draft, run real local voice-distance and punctuation checks on public-domain samples, and explain the results and their limits. A prototype, not alpha acceptance; LuAR, LAPD and surprisal are still required for alpha.
  - **Parent spec:** `vp-offline-app.md` (PR #862). Its "Decisions for the owner" stay open. This prototype decides none of them: no packaging, no install route, no alpha membership, no acceptance bar.
- **Linked:** CB-13 (`svp-hermetic-construction-sites.md`, draft PR #877), the hermetic-mode amendment `svp-hermetic-mode-amendment.md`, spec 02 (`02-voice-fingerprint-embedding.md`), spec 16 (`16-explain-mode.md`).

## What it does

`python3 plugins/setec-voiceprint/scripts/vp_offline_prototype.py BASELINE_DIR DRAFT --out-dir DIR [--device DEVICE] [--skip-fingerprint]`

1. Checks its inputs before running anything, and exits 2 on failure: the baseline folder exists and holds at least one `.txt`/`.md` file; the draft exists; the draft is not one of the baseline files (by resolved path) and no baseline file has the same text as the draft after whitespace is collapsed; `--out-dir` does not exist yet. The prototype then creates it (`mkdir` with `exist_ok=False`), so the folder belongs to this run alone and a report can never pick up an envelope from an earlier or concurrent run. Filesystem errors during these checks also exit 2, as does a path whose `~user` prefix names no known user.
2. Runs the parent spec's first-workflow tools, unchanged, through their existing top-level launchers in `scripts/`, located with `setec.paths.scripts_dir()` and started as `sys.executable <launcher> ...` with absolute paths, one subprocess at a time (so at most one model is loaded at once):
   - `voice_fingerprint.py DRAFT --baseline-dir BASELINE_DIR --json --out DIR/voice_fingerprint.json` (LuAR, `rrivera1849/LUAR-MUD`, two-corpus mode; explicit MPS requests exit 2 before launching any tool because LuAR fails during inference on Apple silicon. Use `--device cpu` instead. Other devices pass through);
   - `voice_distance.py DRAFT --baseline-dir BASELINE_DIR --json --out DIR/voice_distance.json` (core tier: function words, character n-grams, POS and dependency n-grams, punctuation, pronouns and modals);
   - `punctuation_cadence_audit.py DRAFT --baseline-dir BASELINE_DIR --json --out DIR/punctuation_cadence_audit.json` (core tier);
   - `explain.py` on each envelope that came back (spec 16; renders the claim license, computes nothing).
3. Writes into `--out-dir`: each tool's envelope, each `explain.py` text (`<tool>.explain.txt`), a `run.json` record (argv, exit codes, stderr tails, the effective offline variables, interpreter, elapsed seconds per tool, whether each comparison is available) and `report.md`.
4. `report.md` shows, per tool, the four things the parent spec's result view requires:
   - the measurements against the baseline: LuAR `results.cosine_distribution` (n, mean, sd, min, p10, p50, p90) with window counts; voice distance `results.overall.weighted_delta` and, per feature family, its Burrows delta and cosine distance to the baseline centroid (the explanation states that each family's contribution to the weighted average is capped, 5.0 today, that measured zeros count and families without estimable baseline variance are excluded, and marks the families the tool reports as `capped_in_overall`); each measure also states the baseline file count from its own envelope (`baseline.n_files`), since LuAR keeps `README.md` files that the two core tools skip, so the header gives only the candidate count; cadence `results.baseline_comparison` (the per-density z values the tool reports) beside the draft's own densities;
   - every envelope warning, verbatim;
   - the claim license and its additional caveats, verbatim. For an absent comparison the report keeps the limits and caveats but suppresses the affirmative claim;
   - the `explain.py` text with nested headings for available comparisons. Standalone explanations are retained for rejected comparisons.
   It ends with a fixed limits section (below).

**Is the comparison there?** A tool can exit 0 and still not compare the draft with the baseline. The prototype counts a measure as available only when its comparison fields are present: LuAR needs `results.mode == "two_corpus"` and a `results.cosine_distribution` with `n > 0`; voice distance needs a numeric `results.overall.weighted_delta`; cadence needs `results.baseline_comparison.available` to be true and a numeric `punctuation_distribution_distance`. The envelope must also name the expected producer (`tool` is the launcher's own name, and `task_surface` is `authorship_embedding` for LuAR and `voice_coherence` for the other two), must say `available: true`, must include nonempty `claim_license.licenses` and `claim_license.does_not_license` strings, the LuAR window count must be a positive integer, each distance must be a finite number (an integer too large for a float counts as malformed), and cadence's `available` must be the literal `true`. Anything else, including a file that is not valid JSON, one whose JSON escapes decode to text that is not valid Unicode (a lone surrogate such as `\ud800`, which no UTF-8 report can hold), or one whose `results` is not an object, is shown as unavailable with a reason (the tool's exit code and stderr tail, the envelope's own `reason`, or the malformed field). A bad envelope is kept on disk for diagnosis and the other tools still run. Voice distance can also run without its spaCy families; the report lists the families that are present, so a missing family shows as missing.

**Exit status.** 0 when every requested measure is available; 1 when some are and some are not; 3 when none are; 2 for input errors. A failed `explain.py` does not make a measure unavailable; the report says the explanation is missing and `run.json` records the renderer's argv, exit code, stderr and timing.

**Offline.** The prototype forces `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` (and `PYTHONIOENCODING=utf-8`, since it decodes child output as UTF-8) in every child's environment, overriding any value the caller set, so Hugging Face libraries load from the local cache or fail. It makes no network call of its own. This is Hugging Face offline-mode loading on a machine that already has the weights cached. It is not a zero-egress proof and not the parent spec's disconnected acceptance, which needs a clean machine with networking off and a network monitor.

**Reuse, not reinvention.** The prototype computes no measurement. It reads fields out of the envelopes the tools wrote and prints them. It uses `setec.paths` and `setec.core.textprims` (no surface module, so the layering ratchet sees no new surface-to-surface edge), has no `__file__` anchor, and adds no capability card, task surface, threshold, band or combined score. Where a tool already emits a band (for example `voice_distance`'s provisional `overall.band`), the report prints it as that tool's provisional label with its threshold note.

**Self-exclusion differs between tools.** Both core tools drop a baseline file whose cleaned text matches the draft; `voice_fingerprint` does not. The prototype's exact-duplicate check closes the simple case for all three. A near-copy (a draft that is an edited version of a baseline file) is not detected and can bias every comparison; the report says so.

**Partial runs.** A tool that fails (missing dependency, missing weights offline, bad input) is recorded with its exit code and stderr tail, and the report says that measure is absent. The run continues with the other tools. `--skip-fingerprint` runs the two core tools alone, for machines without the LuAR weights; the report then says LuAR was not run.

## The fixed limits section in every report

- Not alpha. Surprisal (`surprisal_audit`) is not run, and LAPD is not a registered capability. Both are required for alpha, so this result can never stand in for an alpha run.
- No verdict. LuAR cosine is consistency on one model's learned style space. It is not evidence of authorship on its own, and a low value is not evidence of a different author.
- No calibration. No tool here has a calibrated same-author range for the user's register; the numbers mean most when compared with other drafts against the same baseline.
- Baseline size and register. A small baseline makes the voice-distance spreads unstable, and a register or genre change between baseline and draft moves every measure on its own.
- Offline loading only. The run used Hugging Face offline mode; it does not prove that nothing left the machine.

## Tests (`plugins/setec-voiceprint/scripts/tests/test_vp_offline_prototype.py`, single process, no model)

The tests call the prototype's `main()` in process and monkeypatch the standard library's `subprocess.run`. The fake records each argv and environment. For `voice_fingerprint` and `voice_distance` (a model load and a spaCy load) it writes a canned envelope to the tool's `--out` path; the canned envelopes are labelled fixture data in the test file. Calls to `punctuation_cadence_audit` and `explain.py` pass through to the real launchers, so one tool and the renderer are exercised for real from a source checkout. The prototype adds no test-only seam. No test asserts anything about real voice similarity.

- Supported `--device` values reach LuAR's argv; `--skip-fingerprint` means LuAR is never started; every launcher path is an existing file under `scripts/`;
- every child environment has `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, including when the caller set them to `0`;
- a failing tool is recorded, the others still run, the report says that measure is absent, and the exit status is 1; an all-failed run exits 3;
- an envelope that exits 0 without its comparison (LuAR in single mode, voice distance without a weighted distance) is reported unavailable with its reason;
- input errors exit 2 before any tool starts: missing baseline folder, baseline folder with no text files, missing draft, draft inside the baseline, a baseline file with the draft's text, an existing `--out-dir` (even empty), an `--out-dir` below a file;
- a malformed or incomplete envelope (truncated JSON, `results` not an object, a NaN or boolean distance, a negative LuAR window count, cadence's comparison unavailable or `available` given as a string) makes that measure absent, keeps the file, and the run continues with exit 1;
- a failed `explain.py` leaves the measures available and the report says the explanation is missing;
- `report.md` contains the canned LuAR cosine figures and voice-distance figures, the real cadence comparison, each envelope's warnings and additional caveats verbatim, both claim-license statements, the real `explain.py` text, and the fixed limits section.

The real-model behavior is shown by the recorded run below, not by tests. Build validation also runs `tools/check_layering.py --strict`, `tools/check_packaging_migration.py`, `tools/check_capabilities_drift.py` and `tools/check_docs_freshness.py`.

## The recorded run (public domain only)

Run 2026-12-09 on Code-PC (RX 7900 XT, ROCm), `HF_HUB_OFFLINE=1`, LuAR on `cuda:0`:

| Set | Baseline | Same-author held-out draft | Other-author drafts |
|---|---|---|---|
| Federalist, Hamilton | 8 Hamilton papers (Nos. 6, 7, 8, 11, 12, 13, 15, 16) | No. 70 | Madison No. 10 |
| Federalist, Madison | 8 Madison papers (Nos. 14, 37 to 43) | No. 44 | Hamilton No. 70 |
| Victorian fiction | 8 excerpts of about 1,500 words from four Oliphant novels | Oliphant, *The Lady's Walk* | Mayne Reid, *The Maroon*; C. M. Brame, *A Mad Love* |
| Register probe | the Oliphant baseline | Hamilton No. 70 (an essay against a fiction baseline) | |

Sources: Project Gutenberg eBook #18 and a local Gutenberg plain-text mirror. Disputed and joint Federalist papers (18 to 20, 49 to 58, 62, 63) are excluded. Every draft is held out from its baseline at the document level: a different paper, or a different novel by the same author. The fixtures stay on the run machine; only the results write-up is shared.

**Results** (all 8 runs exited 0 with all three measures available and every tool and `explain.py` exiting 0; each `run.json` records `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1` and LuAR's `--device cuda:0`; wall time per run: LuAR 17.4 to 21.1 s including model load, voice distance 25.8 to 35.5 s, cadence 0.2 to 2.3 s). These runs used the build before the build-review fixes, which change input checks, envelope validation and report wording, not the tools. One run (Oliphant against *The Lady's Walk*) was repeated with the final build, and all three tools' comparison figures came out identical, LuAR's cosine distribution included. LuAR is the mean (median) cosine of draft windows to the baseline centroid, higher is closer; voice distance is `overall.weighted_delta`, lower is closer; cadence is `punctuation_distribution_distance`, lower is closer.

| Baseline | Draft | LuAR mean (p50) | Voice distance | Cadence distance |
|---|---|---|---|---|
| Hamilton | Hamilton No. 70 (same) | 0.904 (0.919) | 0.933 | 0.065 |
| Hamilton | Madison No. 10 | 0.881 (0.916) | 0.947 | 0.103 |
| Madison | Madison No. 44 (same) | 0.935 (0.932) | 0.926 | 0.085 |
| Madison | Hamilton No. 70 | 0.908 (0.934) | 0.942 | 0.101 |
| Oliphant | Oliphant, *The Lady's Walk* (same) | 0.833 (0.875) | 0.775 | 0.237 |
| Oliphant | Brame, *A Mad Love* | 0.776 (0.777) | 1.137 | 0.414 |
| Oliphant | Reid, *The Maroon* | 0.704 (0.695) | 1.552 | 0.521 |
| Oliphant | Hamilton No. 70 (register probe) | 0.798 (0.801) | 1.458 | 0.681 |

Reading, with its limits. In the fiction set every measure puts the same-author draft closest. In the Federalist sets the same-author draft comes out closer on the LuAR mean, voice distance and cadence in both directions, but the gaps are small: voice distance differs by 0.014 and 0.016, and the LuAR medians differ by 0.003 and 0.002 (in the Madison set Hamilton's median is the higher one). Shared genre and subject may explain part of that closeness, but these runs do not isolate genre or topic. The register probe changes author, register and document at once. LuAR and voice distance both put the Hamilton essay closer to the Oliphant baseline than Reid's novel (0.798 against 0.704; 1.458 against 1.552); cadence puts it farther (0.681 against 0.521). None of these orderings has a calibrated meaning. Within Victorian fiction, subgenre and topic (Reid's adventure, Brame's romance, Oliphant's domestic and supernatural tales) may also move the numbers. One draft per condition, no calibration and no repeat sampling: this shows that the offline flow runs and gives readable contrasts. It is not evidence of accuracy.

## Relation to CB-13

CB-13 (draft PR #877, its build in progress on a separate branch) makes hermetic mode (`setec_hermetic_backend=stub`) refuse every model construction site, so CI can test plumbing without weights. This prototype is the complement: it runs the real model, offline, and shows what real output looks like. They do not overlap:

- The prototype's tests do not use hermetic mode. They fake `subprocess.run` instead, so they need nothing from CB-13 and do not touch its files (`voice_fingerprint.py`'s encoder loader among them).
- Once CB-13 lands, running the prototype with `setec_hermetic_backend=stub` should make `voice_fingerprint` refuse before import. The prototype then records that tool as absent and still runs the core tools. That is the intended interaction, and it needs no prototype change.
- Neither substitutes for the parent spec's disconnected real-model acceptance.

## Not in scope

The app shell, packaging, model packs, surprisal, LAPD, the handbook and videos, any calibration, any new capability card or task surface, and any change to the three tools. Edits to `scripts/README.md` wait: that file is under another session's custody grant, so the usage section lives here and in the script's docstring.
