# VP-APP-1 prototype: the offline first workflow, run for real

> One command that takes a baseline folder and a draft, runs the real local voice-distance and punctuation checks with no network, and writes a plain-language result that states its limits. A prototype for the planning spec, not the app and not alpha acceptance.

- **Status:** Draft prototype. Fleet card VP-APP-1, burndown 2026-12-09.
- **Authority:**
  - **Owner, Dec 9:** pick a baseline folder and a draft, run real local voice-distance and punctuation checks on public-domain samples, and explain the results and their limits. A prototype, not alpha acceptance; LuAR, LAPD and surprisal are still required for alpha.
  - **Parent spec:** `vp-offline-app.md` (PR #862). Its "Decisions for the owner" stay open. This prototype decides none of them: no packaging, no install route, no alpha membership, no acceptance bar.
- **Linked:** CB-13 (`svp-hermetic-construction-sites.md`, draft PR #877), the hermetic-mode amendment `svp-hermetic-mode-amendment.md`, spec 02 (`02-voice-fingerprint-embedding.md`), spec 16 (`16-explain-mode.md`).

## What it does

`plugins/setec-voiceprint/scripts/vp_offline_prototype.py BASELINE_DIR DRAFT --out-dir DIR [--device DEVICE] [--skip-fingerprint]`

1. Checks its inputs: the baseline folder exists and holds `.txt`/`.md` files, the draft exists and is not inside the baseline folder.
2. Runs the parent spec's first-workflow tools, unchanged, each as its own subprocess with the same interpreter, one after another:
   - `voice_fingerprint.py DRAFT --baseline-dir BASELINE_DIR --json --out DIR/voice_fingerprint.json` (LuAR, `rrivera1849/LUAR-MUD`, two-corpus mode; `--device` passes through);
   - `voice_distance.py DRAFT --baseline-dir BASELINE_DIR --json --out DIR/voice_distance.json` (core tier: function words, character n-grams, POS and dependency n-grams, punctuation, pronouns and modals);
   - `punctuation_cadence_audit.py DRAFT --baseline-dir BASELINE_DIR --json --out DIR/punctuation_cadence_audit.json` (core tier);
   - `explain.py` on each envelope that came back (spec 16; renders the claim license, computes nothing).
3. Writes into `--out-dir`: each tool's envelope (`voice_fingerprint.json`, `voice_distance.json`, `punctuation_cadence_audit.json`), each `explain.py` text, a `run.json` record (argv, exit codes, the network-related environment variables, interpreter, elapsed time per tool) and `report.md`.
4. `report.md` shows, per tool, the four things the parent spec's result view requires: the measurements themselves, every envelope warning, the claim license with its additional caveats, and the `explain.py` text. It ends with a fixed limits section (below).

**Offline.** The prototype sets `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1` in the child environment unless the caller already set them, so model files load from the local Hugging Face cache or the run fails. It makes no network call of its own. This is an offline-loading check on a machine that has the weights cached, not the parent spec's disconnected acceptance (no clean machine, no network monitor).

**Reuse, not reinvention.** The prototype computes no measurement. It reads fields out of the envelopes the tools wrote and prints them. It does not import any surface module (each runs as a subprocess, so the layering ratchet sees no new surface-to-surface edge) and adds no capability card, task surface, threshold, band or combined score. Where a tool already emits a band (for example `voice_distance`'s provisional `overall.band`), the report prints it as that tool's provisional label, quoted with its threshold note.

**Partial runs.** A tool that fails (missing dependency, missing weights offline, bad input) is recorded with its exit code and stderr tail, and the report says that measure is absent. The run continues with the other tools. `--skip-fingerprint` runs the two core tools alone, for machines without the LuAR weights; the report then says LuAR was not run.

## The fixed limits section in every report

- Not alpha. Surprisal (`surprisal_audit`) is not run, and LAPD is not a registered capability. Both are required for alpha, so this result can never stand in for an alpha run.
- No verdict. LuAR cosine is consistency on one model's learned style space. It is not evidence of authorship on its own, and a low value is not evidence of a different author.
- No calibration. No tool here has a calibrated same-author range for the user's register; the numbers mean most when compared with other drafts against the same baseline.
- Baseline size and register. A small baseline makes the voice-distance spreads unstable, and a register or genre change between baseline and draft moves every measure on its own.

## Tests (`scripts/tests/test_vp_offline_prototype.py`, single process, no model)

The tests cover argument handling and flow only. They call the prototype's `main()` in process and monkeypatch the standard library's `subprocess.run` with a fake that records each argv and environment and writes a canned envelope to the tool's `--out` path. The prototype adds no test-only seam. The canned envelopes are labelled fixture data in the test file, and no test asserts anything about real voice similarity.

- the three tools run in the stated order with the stated argv, `--device` passes through, and `--skip-fingerprint` drops LuAR;
- the child environment carries `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`, and a caller's own value is kept;
- a failing tool is recorded and the others still run; the report says the measure is absent;
- input errors exit 2 before any tool runs: missing baseline folder, empty baseline folder, missing draft, draft inside the baseline folder;
- `report.md` carries each envelope's warnings and additional caveats verbatim and the fixed limits section, and contains no composite score.

The real-model behavior is shown by the recorded run below, not by tests.

## The recorded run (public domain only)

On Code-PC (RX 7900 XT, ROCm), `HF_HUB_OFFLINE=1`, LuAR on `cuda:0`:

| Set | Baseline | Same-author held-out draft | Other-author drafts |
|---|---|---|---|
| Federalist, Hamilton | 8 Hamilton papers (Nos. 6, 7, 8, 11, 12, 13, 15, 16) | No. 70 | Madison No. 10 |
| Federalist, Madison | 8 Madison papers (Nos. 14, 37 to 43) | No. 44 | Hamilton No. 70 |
| Victorian fiction | 8 excerpts of about 1,500 words from four Oliphant novels | Oliphant, *The Lady's Walk* | Mayne Reid, *The Maroon*; C. M. Brame, *A Mad Love* |
| Register probe | the Oliphant baseline | Hamilton No. 70 (an essay against a fiction baseline) | |

Sources: Project Gutenberg eBook #18 and a local Gutenberg plain-text mirror. Disputed and joint Federalist papers (18 to 20, 49 to 58, 62, 63) are excluded. The fixtures stay on the run machine; only the results write-up is shared.

## Relation to CB-13

CB-13 (draft PR #877, its build in progress on a separate branch) makes hermetic mode (`setec_hermetic_backend=stub`) refuse every model construction site, so CI can test plumbing without weights. This prototype is the complement: it runs the real model, offline, and shows what real output looks like. They do not overlap:

- The prototype's tests do not use hermetic mode. They fake `subprocess.run` instead, so they need nothing from CB-13 and do not touch its files (`voice_fingerprint.py`'s encoder loader among them).
- Once CB-13 lands, running the prototype with `setec_hermetic_backend=stub` should make `voice_fingerprint` refuse before import. The prototype then records that tool as absent and still runs the core tools. That is the intended interaction, and it needs no prototype change.
- Neither substitutes for the parent spec's disconnected real-model acceptance.

## Not in scope

The app shell, packaging, model packs, surprisal, LAPD, the handbook and videos, any calibration, any new capability card or task surface, and any change to the three tools. Edits to `scripts/README.md` wait: that file is under another session's custody grant, so the usage section lives here and in the script's docstring.
