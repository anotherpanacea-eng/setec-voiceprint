# VP-COLAB-1: optional Google Colab GPU for local-model jobs (design spec)

> An opt-in way to run Voiceprint's heavier surprisal jobs on a Colab GPU the user starts themselves, with explicit consent before any file leaves the machine, kept separate from offline and hermetic modes.

- **Status:** M1 built locally (2026-12-13) for `surprisal_audit`, `binoculars_audit` and `lapd_audit`. [Operator guide](../notebooks/README.md). M2 and M3 remain gated on owner-approved Colab sessions. No GPU parity claim.
- **Tier:** near-term (notebook route); the unattended routes are follow-ups.
- **GPU required:** inference-optional. Every job this spec covers already runs locally on CPU or a local GPU.
- **Authority:**
  - **Owner, 2026-12-09:** "Design an opt-in Colab notebook workflow for heavier surprisal jobs. Keep remote compute separate from offline mode."
  - **The card:** optional remote GPU, outside the offline acceptance bar. Notebook-first. Do not assume a consumer Colab login gives a supported unattended job API. Unattended integration and other GPU providers are follow-ups. Start with public-domain input.
- **Linked specs:** `vp-offline-app.md` (VP-APP-1, the offline app and its acceptance bar), `svp-hermetic-mode-amendment.md` (CB-6, built) and the CB-13 construction-sites spec on branch `claude/cb13-hermetic-boundary-20261209` (the stub mode). The companion design for APODICTIC is `docs/remote-model-server-spec.md` in `apodictic-tauri` (AP-REMOTE-1); section 9 below is shared with it.
- **The owner authorized the M1 implementation and synthetic offline tests only. Model runs, Colab or RunPod sessions and spend remain outside that authorization.**

## 1. Three modes, kept apart

| Mode | How it is selected | Network | What it is for |
|---|---|---|---|
| **Offline** | VP-APP-1's offline runtime (models from the app's local store, networking off) | None at run time | The offline app and its alpha acceptance bar |
| **Hermetic** | `setec_hermetic_backend=stub` | None, and no model import | Tests and CI. Model backends refuse; nothing is substituted. |
| **Remote** (this spec) | The separate `setec remote ...` commands, then a user action in a browser | The user uploads a job bundle and downloads results | Heavier surprisal jobs on a GPU the user controls |

Ordinary CLI use today is none of these: `SurprisalBackend._load` calls `from_pretrained` without `local_files_only`, so a first run may download weights from Hugging Face. That download is outside this card. The local-store guarantee belongs to VP-APP-1's offline runtime, and this spec does not widen or narrow it.

Rules that keep the modes apart:

1. **No local scoring path ever goes remote.** `surprisal_audit`, `binoculars_audit` and the other surprisal-tier tools never upload text or contact a remote compute host. Remote work is a separate pair of commands (`setec remote pack`, `setec remote import`) around a notebook the user runs. A local run that fails for lack of a GPU fails as it does today. It never offers or falls back to remote.
2. **`pack` and `import` make no network call and launch no browser.** They read and write local files only. The user moves files to and from Colab by hand.
3. **Remote output is labeled** (section 6), so an imported result cannot be mistaken for a local run.
4. **The offline app and its acceptance bar are unchanged.** VP-APP-1's disconnected acceptance never runs the remote commands or uses imported results, and an offline build may leave the remote commands out entirely. Nothing remote is an alpha requirement.
5. **Hermetic mode keeps its meaning.** `pack` and `import` are stdlib file operations with no model import and no network, so tests run them on synthetic input under the stub mode. The notebook is the remote side and loads real models; it never runs under the stub mode.

## 2. Routes compared

| Route | What it is | Unattended? | Account and billing | Fit for v1 |
|---|---|---|---|---|
| **A. User-started Colab notebook** | The user opens a notebook from this repo in Colab, picks a GPU, uploads a bundle, runs the cells, downloads a results zip | No. The user is present. | The user's own Google account; free tier or their compute units | **Chosen for v1.** Interactive notebook use is what Colab is built for. |
| **B. Google Colab CLI** (`google-colab-cli`) | Google's CLI: `colab new --gpu ...`, `colab exec -f`, `colab upload` / `download`, `colab stop`; OAuth or ADC login. Its README describes headless automation and agent use and says the Colab Terms of Service apply. Linux and macOS only. | Yes | Same consumer account and compute units | **Follow-up.** Google documents it for headless use, so it is the natural unattended route. Windows users need WSL. |
| **C. Colab Enterprise** (`gcloud colab executions create`) | A managed notebook execution on a Google Cloud project: a notebook source (`--gcs-notebook-uri` or `--direct-content`), `--gcs-output-uri`, a runtime template and a service account or user email | Yes | A Google Cloud project with billing; data lands in a Cloud Storage bucket | **Follow-up**, for users who already run Google Cloud. Heavy setup for a writer. |
| **D. Other GPU hosts** (RunPod pod or serverless, a user's own GPU box) | The same job bundle run by a small runner script | Varies | The host's account | **Follow-up.** The bundle format (section 4) is host-neutral so these can reuse it. |

Colab's own FAQ shapes route A:
- Colab "prioritizes interactive compute", runtimes time out when idle, and free notebooks run "for at most 12 hours". Paid Pro+ allows up to 24 hours with enough compute units. Resources "are not guaranteed".
- Disallowed on all managed runtimes: "file hosting, media serving, or other web service offerings not related to interactive compute with Colab". Also listed: "connecting to remote proxies", and on free runtimes remote control such as SSH shells.
- So route A runs the job inside the notebook kernel and moves files through the notebook's own upload and download. It does not run a server, a tunnel or an SSH session, and it adds no anti-idle tricks.

Fleet experience (Code-PC, 2026-10 to 2026-12), which informs the follow-ups but is not a product requirement:
- A background subprocess in the kernel does not count as activity; with no polling, Colab reclaimed the VM about 1.5 h into a run. A scheduled supervisor that polled `colab exec` kept a 12-hour run alive. The session ended near 12 h 50 m.
- Large GPUs (A100, H100, G4) are often unavailable. On 2026-12-08, 26 tries over a day got none, while T4 and CPU allocated at once. An A100 cost 5.30 compute units per hour on the owner's account.
- So v1 targets T4 and L4 (examples of commonly available GPUs) and treats a larger GPU as a bonus.

## 3. Which jobs benefit

The surprisal tier does one teacher-forced forward pass per chunk (`SurprisalBackend.score_text`), or keeps full vocabulary distributions (`score_text_with_distributions`, used by Binoculars). Cost grows with model size, token count and the number of models.

| Job | Remote helps when | Stay local when |
|---|---|---|
| `surprisal_audit` with a 3B or larger model (`llama32_3b`, `Qwen/Qwen3-4B-Base` by full id) | The local machine has no usable GPU and the input is long | The default `tinyllama` or `gpt2` on one document of a few thousand words |
| `binoculars_audit` (two models, full distributions at every position) | Two models do not fit locally, or many documents | One short document with the small default pair |
| `fast_detect_curvature` | Large scorer models or many documents | Small models, single documents |
| Batch runs: `binoculars_calibrate`, scoring a baseline folder or a calibration corpus | Hundreds of documents | Always prefer local when a local GPU exists |
| `variance_audit` surprisal tier, `rank_space_audit`, `specdetect_audit`, `structural_shuffle_audit` | Same pattern as `surprisal_audit` | Same |
| Core stylometry (spaCy, stdlib), `voice_fingerprint` (LUAR, about 330 MB) | Never in v1 | Always. These are cheap and are the offline app's first workflow. |

**Local stays preferable** whenever any of these holds:
- a local GPU or Apple-silicon accelerator can run the job;
- the local estimate is under roughly 15 minutes (upload, setup and model download on Colab usually take longer than that; this threshold is a proposal, unmeasured);
- the input is private (v1 refuses private inputs; section 5);
- the result must be read against calibrated thresholds from local runs (v1 never transfers local thresholds to remote results; section 6);
- the user is offline, or does not want a Google account in the loop.

M1 covers the three named audits. LAPD uses matched base and aligned checkpoints. Its default sequential mode moves inactive weights to host RAM to limit GPU residency while reusing one backend and one loaded checkpoint per role. Other tools follow later.

## 4. The job bundle and handoff

**Account handoff.** There is none in software. The user signs in to Colab in their own browser and opens the notebook. Voiceprint never sees, stores or asks for Google credentials. v1 accepts only models on a small allowlist shipped with the release: ungated models with their revision SHAs (GPT-2, TinyLlama and the five base/aligned pairs that `lapd_audit --pair` curates, listed by `python3 tools/setec_remote.py allowlist`; a pair joins only after it loads with the shipped causal-LM loader and the pinned transformers range). Pack and the notebook both check it, and the notebook loads models with no Hugging Face token set. Gated models (Llama 3.2) are out of v1 (decision 2).

**The notebook is pinned first.** One notebook lives in the repo, `notebooks/vp_remote_surprisal.ipynb`. A commit cannot name its own SHA, and a version string kept in the notebook would need a hand edit at every release cut, so the notebook holds neither. The **commit** comes from the release notes on GitHub, written after the release commit exists: they link to the notebook at that commit (a URL that names the commit, not the tag) and print the commit, which the user pastes into the first cell's commit field. The notebook fetches exactly the pasted commit and never resolves a tag at run time, so a tag moved later cannot change what an open notebook installs; a mistyped commit fails at the fetch. `pack` records the installed Voiceprint version (`setec_version`) and, when run from a git checkout, its commit (`setec_commit`, otherwise `null`). The runner at the pasted commit refuses a bundle whose `setec_version` differs from that commit's `plugin.json`, naming the release to open instead. When the bundle carries a commit, it must equal the pasted commit, whether the bundle came from a release or a checkout; a same-version checkout at another commit is refused. So the notebook knows what to install before it reads any bundle. For the M2 pilot, which runs before a release, the commit field takes one exact reviewed commit, and the bundle must carry that same commit.

**Bundle.** `setec remote pack` (stdlib) writes one ordinary zip the user can open and read. Pack names it `vp-remote-<job_id>.zip`; `job_id` is random and holds no user data.

```
vp-remote-<job_id>.zip
  job.json        the pinned run configuration and the consent record
  inputs/         the listed text files, renamed input-001.txt, input-002.txt, ...
  README.txt      plain-language: what is inside, where it goes, how to delete it
```

`job.json` is the single authority for the run. Its fields:
- `job_id`, `created_utc`, `setec_version` (always), `setec_commit` (the git commit pack ran from, or `null` outside a checkout; required for the M2 pilot bundle);
- `tool` is `surprisal_audit`, `binoculars_audit` or `lapd_audit`;
- `models` maps each role to `{id, revision}`. Surprisal uses `backend`, Binoculars uses `scorer` and `observer`, and LAPD uses `base` and `aligned` from an approved pair. A full id requires the exact allowlisted SHA. Pack resolves known aliases (including LAPD `--pair`) to the full pins before writing. No floating revisions.
- `dtype`: one value for the whole job (Binoculars uses one `--surprisal-dtype` for both models), explicit, default `fp32`;
- `params`: an allowlist only. `surprisal_audit`: `sliding_window`, `window_size`, `stride`, `top_k`. `binoculars_audit` takes no params. `lapd_audit` accepts integer `max_tokens` of at least 2, `load_mode` (auto, sequential or simultaneous) and Boolean `per_position`. No output paths, no threshold flags, no claim-license text overrides. The runner owns every path;
- `inputs`: for each file, its bundle name, word count, byte size and the user's provenance label (`public_domain` or `synthetic`). Labels are the user's attestation, recorded as such. Original file names and paths are not included;
- `consent`: the record from section 5.

The bundle holds nothing else: no absolute paths, user names, baseline folders, records caches or caller-supplied text other than the inputs.

**Notebook cells** after the overview and commit cell, in order:
1. Show the GPU and stop if none, asking for a T4 or L4 runtime.
2. Upload the bundle with the notebook's file upload.
3. Fetch Voiceprint at the pasted commit. Before installing anything, check the bundle with that commit's stdlib validator (`remote_bundle.read_bundle`, which the runner also uses): `job.json` parses, the tool, params and models are on the allowlists, the files match the list, and its `setec_commit`, when present, equals the pasted commit (required for the pilot). Then install the surprisal requirements. Keep Colab's preinstalled torch if its version is in the supported range; record whichever version is used. If `job.json` asks for `bf16` and the GPU reports no bf16 support, stop here.
4. Run `setec remote run` (a small runner module added in M1 and shipped in the release) on the bundle. It builds the backends once from `job.json` with the device set explicitly to `cuda` on each backend (never left to auto-detect or to `SETEC_SURPRISAL_DEVICE`), stops if CUDA is not available inside that process, records per model role `identifier_block()`, `tokenizer_identity()` and the device the model's parameters are actually on (this loads the model, which scoring needs anyway), and then scores every input with those same backend instances. A model found anywhere but on a CUDA device, at load or after any input, stops the run; nothing is scored on the CPU and labeled as GPU work.
5. For each input the runner calls the tool's existing audit and envelope-building functions with the loaded backends, rather than the tool's command line, which would build new backends per call. An input counts as failed, never complete, if `surprisal_audit` returns `available: false`, or if `binoculars_audit` reports any `score_version` other than `binoculars_cross_perplexity_v2` or a non-finite `perplexity_ratio`, `cross_perplexity_log_nats` or `scorer_log_perplexity_nats`. That covers both of its fallbacks to the older perplexity ratio: tokenizers that disagree, and an undefined cross-perplexity with matching tokens, which today still sets `available: true`. A failed input is recorded with its reason and the runner continues with the next, unless a model has left the GPU (step 4); the run exits nonzero if any input failed, and a rerun scores only the inputs not yet complete. Pack refuses an input with no words. Each input is scored as the text `Path.read_text` yields for its bytes (CRLF and CR become LF), which is what the shipped command lines score; the bundle keeps the confirmed bytes unchanged.
6. Zip `results/` and offer it for download. A "download partial results" cell does the same at any point. Print how to delete the VM's copy (Runtime, then Disconnect and delete runtime).

The same checks apply to LAPD, including its tokenizer preflight and section 6 variance rule. The runner adds no scoring logic; it calls the shipped tools' functions. Writing results is covered in section 7.

## 5. Consent before files leave the machine

The shared model in section 9 applies. For Voiceprint:
- **Pack is the consent point.** Nothing leaves the machine at pack time; the user uploads the zip themselves in the browser. Before writing, pack shows each file, its word count and provenance label, the total size, the destination ("a Google Colab VM under your Google account, by your own upload"), that Google's Colab terms govern it there, and that the VM copy lasts until the runtime is deleted or reclaimed.
- **The user confirms per bundle by typing the job id** pack shows. There is no scripted consent flag in v1. The confirmation and its time go into `job.json`. `--dry-run` shows the same listing and writes nothing.
- **v1 accepts only `public_domain` and `synthetic` inputs.** `own_private` is refused until the owner decides otherwise (decision 3).
- **Protected folders are refused by path.** Pack refuses any input whose fully resolved path (following symlinks and Windows junctions) lies under a folder on the user's protected list (a plain text file of folder paths, one per line, in the Voiceprint config folder, also resolved), whatever provenance label it carries. The check runs before the file is read. If the list exists but cannot be read, a listed folder cannot be resolved, or an input's own path cannot be fully resolved, pack refuses the whole bundle rather than skipping the check. A list named with `--protected-list` must exist; a missing one refuses the bundle, so a mistyped path cannot disable the check. The list is read as UTF-8 with an optional byte-order mark (Windows PowerShell 5.1 writes one with `-Encoding UTF8`), and each line is stripped. A list in another encoding, such as the UTF-16 that PowerShell 5.1's `>` and `Out-File` write by default, refuses the bundle with a message naming the list. On Windows without `XDG_CONFIG_HOME` the default list is `%USERPROFILE%\.config\setec-voiceprint\protected-folders.txt`. A missing default list means no protected folders; pack says so in its preview ("no protected-folder list found at ...") before the confirmation, so a deleted or renamed list is visible at the consent point. On Code-PC that list names the owner's private corpora, whose existing rule keeps them local.
  - **What this does not catch.** The check is about where a path points, not what bytes a file holds. A hard link or a copy of a protected file placed outside the protected folders is a different path and passes, as does a file swapped in between the check and the read. Keeping protected text out of other folders is the user's job; the check stops the ordinary mistakes (picking a file inside a protected folder directly or through a link), and the per-file preview and typed confirmation are the last look before anything is packed. v1 adds no content matching against protected corpora.
- **The bytes confirmed are the bytes packed.** Pack reads each input once into memory, builds the preview from that copy, and writes the zip from the same copy after the confirmation.
- **Drive is out of v1.** Uploads and downloads go through the browser only. A Drive channel would be a separate decision with its own consent for destination, copies, retention and deletion.
- **Results come back only by the user's download**, and import checks them (section 6).

## 6. Reproducibility and result return

**What is pinned.** `job.json` is the pinned run configuration: Voiceprint commit, model ids and revisions, dtype, deterministic mode (the backend default) and params. With the bundle and the recorded runtime versions, a run can be replayed. A revision pin matters more remotely, since a Colab VM always downloads fresh while a local run reuses a cache.

**Tokenizers.** Each model role's `tokenizer_identity()` (class, vocab size, `vocab_sha256`) is recorded. That hash checks the token-to-id table. Binoculars additionally checks that both models produce the same token sequence for the input, as it does locally. v1 does no local fingerprint lookup at pack time; comparing two remote runs, or a remote and a local run, is done by comparing the recorded identities.

**Dtype.** The local CLI's `auto` resolves fp32 on CPU and MPS, bf16 on CUDA when PyTorch reports bf16 support, and fp16 on other CUDA devices. Remote mode replaces `auto` with an explicit value, default `fp32`, so a remote result can be compared with a local CPU run. Choosing `fp16` or `bf16` is recorded, and parity for that run reads `not_checked`.

**Result manifest.** The notebook writes `results/result.json`:

```json
{
  "job_id": "...", "setec_version": "...", "setec_commit": "...", "tool": "surprisal_audit",
  "execution": {"mode": "remote_colab_notebook", "gpu": "Tesla T4",
                "torch": "...", "transformers": "...", "dtype": "fp32",
                "models": {"<role>": {"identifier_block": {...}, "tokenizer_identity": {...}}},
                "parity": "not_checked"},
  "inputs": [{"name": "input-001.txt", "status": "complete", "envelope": "input-001.json",
              "gpu": "Tesla T4", "devices": {"<role>": "cuda:0"}}]
}
```

`setec_version` and `setec_commit` are the version and commit the notebook installed (its first cell), so they can be checked against `job.json`. Today's surfaces have no shared provenance field to extend, so the execution record lives in the manifest. Import changes envelopes in exactly one way, described below. The GPU name and, per model role, the device the model's parameters were on (`devices`) are recorded per entry, since a resumed job may run on a different runtime; an entry whose `devices` lacks a role or names anything but a CUDA device is not complete; library versions and dtype must match across a job (section 7).

**Import.** `setec remote import <results.zip> --bundle <the original bundle zip>` (stdlib). The original bundle is the job record; there is no local job registry. Import and the notebook's resume step share one stdlib validator. It checks that the job ids match; that the manifest's `setec_version` equals `job.json`'s and its `setec_commit` equals the bundle's commit whenever the bundle carries one; that models, revisions and dtype equal `job.json`; that each manifest entry names a distinct input listed in the bundle; that every file is `result.json`, an envelope named by a manifest entry, or an **orphan**: a file whose name is the canonical envelope name (`input-NNN.json`) of an input listed in the bundle but which no `complete` entry names, as an interrupted run can leave. Orphans are reported and ignored, never imported; any other file is unexpected. For each entry marked `complete`, the validator also checks that its envelope is a well-formed result for the job's tool:
- it parses as a JSON object with `schema_version` the string `"1.0"`; `tool` is the job's tool and `task_surface` that tool's own (`smoothing_diagnosis` for `surprisal_audit`, `binoculars_discrimination` for `binoculars_audit`, `lapd_alignment_discrepancy` for `lapd_audit`); `target` is an object whose `path` has the entry's input name as its file name; `available` is the literal `true`; `results` is an object; `warnings` is a list of strings (import appends to it); and `claim_license` is an object whose `licenses` and `does_not_license` are non-empty strings;
- **`surprisal_audit`:** `results` holds `n_tokens_scored` and `series_length` as positive integers with `n_tokens_scored` equal to `series_length` + 1, as the producer writes it, and a `summary` object whose `mean_surprisal_bits`, `sd_surprisal_bits`, `min` and `max` are finite numbers; `results.backend.id` and `results.backend.revision` equal `job.json`'s model;
- **`binoculars_audit`:** `results.score_version` is `binoculars_cross_perplexity_v2`, `perplexity_ratio` (the headline score), `cross_perplexity_log_nats` and `scorer_log_perplexity_nats` are finite numbers, `tokenizers_compatible` is `true`, and `results.scorer.model_id` and `.revision` and `results.observer.model_id` and `.revision` equal `job.json`'s.
- **`lapd_audit`** requires `lapd_analytical_v1`, literal true tokenizer compatibility, the pinned base and aligned ids and revisions, and positive integer positions equal to evaluated tokens minus one. RAI sum and mean, weighted imprint sum, expected weighted imprint, variance and SD must be finite. Variance and SD must be nonnegative. The LAPD score must be finite or null, with null permitted only at variance ≤ 1e-12.

The runner also records torch and transformers versions on complete entries. Import checks agreement with the execution record. The original local bundle cannot predict the VM's library versions. Resume additionally compares the current runtime with the previous one.

Failures come in two kinds:
- **Archive failures** reject the whole results zip and import nothing: an unreadable or malformed `result.json`, a job id, version, commit, model, revision, dtype or library-version mismatch, a duplicate or unlisted input in the manifest, or an unexpected file.
- **Entry failures** invalidate one entry: its envelope is missing or fails the checks above. Import skips that envelope, lists the input as not run with the reason, and writes the imported `result.json` with that entry's `status` changed to `invalid` and the reason added, so the imported manifest never marks a missing result complete. Resume deletes the envelope and scores that input again.

So an envelope such as `{"schema_version": "1.0", "available": true, "results": {"junk": 1}}`, or a valid one whose `warnings` is a string, is never counted as complete or skipped on resume. There is no general envelope validator in `output_schema.py` today (it builds envelopes and checks numeric bounds), so M1 writes these checks for the three v1 surfaces. The exact required fields are pinned in M1's tests against envelopes the shipped tools produce, so a field rename fails the tests rather than the user's import. It writes a folder named `remote-<job_id>/` holding the envelopes, `result.json` and a `README.txt` saying they were computed remotely. It adds one string to each envelope's existing `warnings` list: "Computed remotely on Google Colab; see result.json." An archive failure stops with a plain message and imports nothing. The imported envelopes are the tool's output plus that one warning. A partial results zip imports its complete entries and lists the rest as not run.

**Parity (M2, M3).** GPU results will not match CPU bit for bit. Each authorized run compares one pinned configuration on one fixture and reports parity only for that configuration and fixture. Pass criteria are fixed in this spec, ratified by the owner before the run (decision 4), and never adjusted from the run being judged:
- **Surprisal:** one public-domain text of about 5,000 words (a Project Gutenberg work), `gpt2` and `tinyllama` at pinned revisions, fp32, local CPU against a Colab T4. The GPU side runs through `setec remote run`, so its CUDA assertion and the recorded `devices` cover the envelope; the CPU side runs `surprisal_audit --top-k 0 --json` with `SETEC_SURPRISAL_DEVICE=cpu`. *M1 departure, recorded 2026-12-15:* the CPU side is `setec_remote.py parity --bundle` on the same bundle. It sets the device to `cpu` explicitly and calls the same `audit_surprisal` and `build_audit_payload` functions the command line calls, on the same newline-translated text the command line reads (section 4, step 5), so one capture holds both the envelope and the per-token record. Each capture also records its torch and transformers versions, and a pass prints them. Compare the envelopes' document-level statistics. For alignment and per-token differences, a small parity script (part of M1) builds one backend per side with the device set explicitly (`cuda` on the VM, `cpu` locally), asserts the model's parameters are on that device, records the token ids from the backend's own tokenizer call on the input and the model's maximum context, and calls `SurprisalBackend.score_text` on the same input. Since chunk boundaries follow from the token count and the maximum context, equal token id lists and equal maximum context fix the scored positions. Before any value is compared, both sides must have the same `n_tokens_scored` and `series_length`, the same token ids in the same order, the same maximum context, and the recorded device must be CUDA on the GPU side and CPU on the local side; any difference fails the run. Pass, field by field over `results.summary`:
  - `mean_surprisal_bits`: absolute difference within 1e-3 bits;
  - `sd_surprisal_bits`, `variance_surprisal_bits`, `min`, `max`, `skew`, `excess_kurtosis` and each `autocorrelation.lag_k`: within 1e-3 relative to the CPU value, or within 1e-6 absolute when the CPU value is under 1e-3 in magnitude;
  - `position_of_max` and `series_too_short_for_acf`: exactly equal (an integer and a Boolean, so no tolerance);
  - a field that is `null` on one side must be `null` on the other;
  - per-token: the largest absolute difference over the paired series under 1e-2 bits. A failed run is reported as failed; a new tolerance would need a new decision and a fresh run.
- **Binoculars (M3):** its own pinned scorer/observer pair, a short input sized so both models' full distributions fit in host RAM (the full-distribution path keeps vocab-sized lists for every position), no threshold flags, comparing `perplexity_ratio` (the headline score), `cross_perplexity_log_nats` and `scorer_log_perplexity_nats`. Pass: `score_version` is `binoculars_cross_perplexity_v2` on both sides, the token sequences are identical (from `score_text_with_distributions`, which returns them), the recorded devices are as for surprisal, and each of the three values is finite and within 1e-3 relative to the CPU value, or within 1e-6 absolute when the CPU value is under 1e-3 in magnitude (including zero).
- **LAPD (M3)** uses a pinned pair and a single fp32 fixture. Require valid analytical envelopes, identical token sequences, evaluated token and position counts, CPU and CUDA placement as above, and matching nulls. Compare `lapd_score`, `rai_sum_nats`, `weighted_imprint_sum`, `expected_weighted_imprint` and `weighted_imprint_sd` within 1e-3 relative to CPU, or 1e-6 absolute for CPU magnitudes below 1e-3.

Until a configuration passes, its manifest says `parity: not_checked`. Even after it passes, v1 applies no calibrated threshold from local runs to remote results; threshold transfer would be its own card.

## 7. Disconnects, retries, cost

**Writing results.** The runner writes `result.json`, with every input listed as `pending`, before it scores anything. For each input it then writes the envelope to a temporary name and renames it, then rewrites `result.json` the same way (temporary file, then rename) with that entry marked `complete`. An entry is complete only when both are done and its envelope passes the shared validator. On start or resume, the runner deletes any envelope that has no `complete` entry or fails the validator (for example one renamed into place just before the VM stopped) and runs that input again. The download cells zip only `result.json` and the envelopes its `complete` entries name, so an orphan from an interrupted write never reaches import; if one does arrive in a hand-made zip, import reports and ignores it as an orphan (above).

**Disconnects.** A half-written file is never listed. The user can download partial results at any time. Re-running the scoring cell skips complete entries. If the VM is gone, the user starts a new runtime, uploads the same bundle and, if they have one, the partial results zip; the notebook checks the partial results with the shared validator, requires the same Voiceprint commit, torch and transformers versions and dtype as the recorded entries (otherwise it starts the job fresh and says why), restores the complete entries and runs the rest. If the VM vanished before any download, the bundle runs again from the start. No keepalive scripts, no background subprocesses, no automatic relaunch: v1 is attended.

**Sizing.** Before scoring, the notebook prints the input count, token counts and model, and warns when a job looks longer than about one hour, suggesting several smaller bundles. Timing estimates come from the M2 run; until then it prints token counts only.

**Cost.** Voiceprint never spends money and never starts a runtime. The user picks the runtime type in Colab. The notebook prints the GPU type, says that paid runtimes use compute units at rates Colab shows on the user's own Colab page, that the free tier has no guarantees, and how to end the runtime. For the M2 run, the operator reads the current rate before starting the paid runtime, computes the stop time that keeps the total under the cap including setup and model download, sets a reminder for it, and deletes the runtime at that time or as soon as the results zip is downloaded, whichever comes first.

**Failures that must be visible:** no GPU, version or commit mismatch, model not on the allowlist, disallowed param, `bf16` requested without GPU support, `available: false`, Binoculars tokenizer fallback, out of memory (suggest a smaller model or shorter input; `fp16` only with its parity note), revision not found, tokenizer mismatch between Binoculars models, a model not on a CUDA device, an archive failure on import. Each stops with a message; an entry failure is reported per input and that input is rescored or listed as not run; none falls back to another model, dtype or host.

## 8. Milestones

| M | Scope | Needs |
|---|---|---|
| M0 | This spec, reviewed | Done when merged |
| M1 | `setec remote pack` / `import` (stdlib, tests on synthetic input under the stub mode), the shared validator, the model allowlist, `setec remote run`, the notebook for all three tools, parity capture and comparison, README | Built locally, offline tests only |
| M2 | Surprisal parity run on a public-domain text, T4 fp32 against local CPU fp32, judged by the section 6 criteria ratified beforehand | Owner go for one Colab session (decision 4) |
| M3 | Separate Binoculars and LAPD parity runs | M2 passes; owner go |
| Follow-ups | Route B (the Colab CLI's headless commands), route C (Colab Enterprise), route D (RunPod or the user's own GPU box) reusing the bundle; Drive; batch calibration jobs; private inputs | Separate cards and owner decisions |

**Test contract for M1** (`plugins/setec-voiceprint/scripts/tests/test_remote_bundle.py`): pack refuses a missing revision, a model off the allowlist, a disallowed param (an output path, a threshold, license text), an `own_private` input, and an input under a protected folder even when relabeled or reached through a symlink or junction (hard links and copies outside the folders are documented as not caught); the zip's input bytes equal the previewed bytes; pack's dry run writes nothing; the zip holds exactly `job.json`, `README.txt` and the renamed inputs, with no absolute paths or original names; import requires the original bundle and refuses a different job id, a changed revision or dtype, an envelope for the wrong tool or input, an envelope with `available: false`, a structurally malformed envelope marked complete (for example `results: {"junk": 1}`), a Binoculars envelope on the v1 fallback score, a manifest whose `setec_version` or `setec_commit` differs from `job.json`, and an unexpected file; an envelope built by each v1 tool's own envelope-building function from fixed synthetic audit output, placed in a manifest shaped as the runner writes it, passes (the hermetic suite exercises all three real audit builders using synthetic backend outputs and simulated placement. Actual CUDA placement and numerical parity require owner-approved sessions); a manifest entry with a non-CUDA `devices` value is refused; an entry failure leaves the other entries importable and marks the failed entry `invalid` in the imported `result.json`; an orphan with a canonical envelope name is ignored while any other extra file rejects the archive; an envelope without a `complete` manifest entry is ignored, including one left between the envelope rename and the manifest rewrite; the same malformed envelope is rescored on resume rather than skipped; protected-path refusal fails closed when the protected list cannot be read; a partial results zip imports only complete entries; imported envelopes gain exactly one warning string; pack and import make no network call (socket creation patched to fail) and import no torch or transformers (checked under `setec_hermetic_backend=stub`). Added after the PR 893 review: the remote LAPD pairs equal `LAPD_MODEL_PAIRS`; the runner scores the text `Path.read_text` yields; a named protected list that is missing refuses the bundle, and a list with a byte-order mark works; pack refuses a zero-word input; a failing input does not stop the inputs after it; an envelope or manifest without both dtype fields or a Binoculars/LAPD `identifier_block` is refused, as is a Binoculars envelope with thresholds or a band other than `uncalibrated`; a failed import leaves no folder and an import with nothing valid exits nonzero. Added after the PR 903 review: the notebook checks a bundle with the pasted commit's validator and installs nothing for a refused one; a model that leaves the GPU mid-run stops the run at that input; a protected list that is not UTF-8 is refused by name; a rerun scores only the inputs not yet complete.

## 9. Shared remote-compute model (Voiceprint and APODICTIC)

This section appears in both VP-COLAB-1 and AP-REMOTE-1. The two products have different needs and keep separate code; they share these rules so a user sees one consistent model.

1. **Local is the default and stays complete.** No remote path is required for any offline feature, and no local failure falls back to a remote host.
2. **Remote is opt-in per destination and visible per job.** A user names a destination (a Colab notebook session, an endpoint URL). The product shows where text will go before it goes.
3. **Consent names the destination, the content and the retention.** It is recorded with the job or request. Text to the user's own machine (loopback) needs no extra consent.
4. **No silent fallback.** A remote failure is reported with its category. Nothing switches to another host, provider, model or precision.
5. **Credentials stay in the user's tools.** Google sign-in stays in the browser; endpoint keys stay in the product's existing secret store; nothing goes into bundles, URLs, logs or envelopes.
6. **Results are labeled with where they ran.**
7. **Demonstrations use invented or public-domain text.**

What differs: Voiceprint needs per-token log-probabilities over a fixed, pinned tokenizer, for text the user supplies. APODICTIC needs chat generation over long context. Generic OpenAI-compatible servers mostly serve the second. llama.cpp's server, for example, rejects `echo` on `/v1/completions` ("Only no echo is supported") and returns `n_probs` only for generated tokens, so it cannot return prompt-token log-probabilities in one request. So Voiceprint ships its own runner (the notebook) and does not use AP-REMOTE-1's endpoint connection. A later card could revisit this for servers that return prompt log-probabilities (vLLM documents a `prompt_logprobs` parameter), with the tokenizer check still required.

## Out of scope

Running models; starting Colab, RunPod or any paid compute; unattended integrations; other GPU providers; private-text remote runs; changes to the offline app or its acceptance bar; changes to hermetic mode.

## Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| 1 | v1 route | A, the user-started notebook. B (Colab CLI) as the first follow-up. |
| 2 | v1 tools and models | M1 includes all three tools with pinned ungated models. Test each configuration separately. |
| 3 | Private inputs remote | Refuse in v1. Revisit after M2 with a per-file confirmation. Protected corpora stay refused regardless. |
| 4 | Ratify the parity pass criteria in section 6, and authorize the M2 run (one Colab T4 session, public-domain text, free tier or under 2 compute units) | Yes to both, after M1 is built and reviewed |
| 5 | Drive as a channel | Leave out of v1; browser upload and download only |
| 6 | Remote dtype default | `fp32`, for parity with local CPU |

## Sources (read 2026-12-09)

- Colab FAQ: https://research.google.com/colaboratory/faq.html
- Google Colab CLI README: https://github.com/googlecolab/google-colab-cli and the announcement https://developers.googleblog.com/en/introducing-the-google-colab-cli/
- Colab Enterprise notebook executions: https://docs.cloud.google.com/sdk/gcloud/reference/colab/executions/create
- llama.cpp server at `master` `3a4d304` (2026-12-09): `tools/server/README.md` (`n_probs` "for each generated token"; `completion_probabilities` length is `n_predict`) and `tools/server/server-common.cpp` `oaicompat_completion_params_parse` (rejects `echo`): https://github.com/ggml-org/llama.cpp/tree/master/tools/server
- vLLM OpenAI-compatible server, `prompt_logprobs` extra parameter: https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/
- Code: `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py` (`score_text`, `score_text_with_distributions`, `identifier_block`, `tokenizer_identity`, `--surprisal-dtype auto`), `plugins/setec-voiceprint/scripts/setec/surfaces/surprisal_audit.py`, `plugins/setec-voiceprint/scripts/setec/surfaces/binoculars_audit.py`.
