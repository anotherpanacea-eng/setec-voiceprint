# VP-COLAB-1: optional Google Colab GPU for local-model jobs (design spec)

> An opt-in way to run Voiceprint's heavier surprisal jobs on a Colab GPU the user starts themselves, with explicit consent before any file leaves the machine, kept separate from offline and hermetic modes.

- **Status:** Draft, design only. Fleet card VP-COLAB-1 (stage: idea).
- **Tier:** near-term (notebook route); the unattended routes are follow-ups.
- **GPU required:** inference-optional. Every job this spec covers already runs locally on CPU or a local GPU.
- **Authority:**
  - **Owner, 2026-12-09:** "Design an opt-in Colab notebook workflow for heavier surprisal jobs. Keep remote compute separate from offline mode."
  - **The card:** optional remote GPU, outside the offline acceptance bar. Notebook-first. Do not assume a consumer Colab login gives a supported unattended job API. Unattended integration and other GPU providers are follow-ups. Start with public-domain input.
- **Linked specs:** `vp-offline-app.md` (VP-APP-1, the offline app and its acceptance bar), `svp-hermetic-mode-amendment.md` (CB-6, built) and the CB-13 construction-sites spec on branch `claude/cb13-hermetic-boundary-20261209` (the stub mode). The companion design for APODICTIC is `docs/remote-model-server-spec.md` in `apodictic-tauri` (AP-REMOTE-1); section 9 below is shared with it.
- **This card authorizes no build, no model run, no Colab or RunPod session, and no spend.**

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
- the result must be compared with local calibration thresholds that have not been checked for remote parity (section 6);
- the user is offline, or does not want a Google account in the loop.

v1 covers `surprisal_audit`, then `binoculars_audit` once its own parity run passes (M3). The others follow later.

## 4. The job bundle and handoff

**Account handoff.** There is none in software. The user signs in to Colab in their own browser and opens the notebook. Voiceprint never sees, stores or asks for Google credentials. A gated model (Llama 3.2) needs a Hugging Face token on the VM; v1 allows ungated models only, so no token is needed (decision 2).

**The notebook is pinned first.** One notebook lives in the repo, `notebooks/vp_remote_surprisal.ipynb`. The user opens it from a tagged Voiceprint release on GitHub. The notebook's first cell names that release's commit as its supported Voiceprint commit. Every bundle carries the commit `pack` ran from, and the notebook refuses a bundle whose commit differs, with a message naming the release to open instead. So the notebook knows what to install before it reads any bundle.

**Bundle.** `setec remote pack` (stdlib) writes one ordinary zip the user can open and read. Pack names it `vp-remote-<job_id>.zip`; `job_id` is random and holds no user data.

```
vp-remote-<job_id>.zip
  job.json        the pinned run configuration and the consent record
  inputs/         the listed text files, renamed input-001.txt, input-002.txt, ...
  README.txt      plain-language: what is inside, where it goes, how to delete it
```

`job.json` is the single authority for the run. Its fields:
- `job_id`, `created_utc`, `setec_commit`;
- `tool`: `surprisal_audit` or `binoculars_audit`;
- `models`: for `surprisal_audit`, one entry `{id, revision}`; for `binoculars_audit`, a `scorer` and an `observer` entry, each `{id, revision}`. `revision` is a Hugging Face commit SHA and is **required**; pack refuses a missing one. Both tools already accept these (`--model`/`--revision`; `--scorer`/`--observer` with `--scorer-revision`/`--observer-revision`);
- `dtype`: one value for the whole job (Binoculars uses one `--surprisal-dtype` for both models), explicit, default `fp32`;
- `params`: an allowlist only. `surprisal_audit`: `sliding_window`, `window_size`, `stride`, `top_k`. `binoculars_audit`: none in v1. No output paths, no threshold flags, no claim-license text overrides. The runner owns every path;
- `inputs`: for each file, its bundle name, word count, byte size and the user's provenance label (`public_domain`, `synthetic` or `own_private`). Labels are the user's attestation, recorded as such. Original file names and paths are not included;
- `consent`: the record from section 5.

The bundle holds nothing else: no absolute paths, user names, baseline folders, records caches or caller-supplied text other than the inputs.

**Notebook cells**, in order:
1. Show the GPU and stop if none, asking for a T4 or L4 runtime.
2. Upload the bundle with the notebook's file upload. Check it with stdlib code: `job.json` parses, the commit matches the notebook's, the tool and params are allowed, the files match the list.
3. Install Voiceprint at that commit with the surprisal requirements. Keep Colab's preinstalled torch if its version is in the supported range; record whichever version is used.
4. Build the backends from `job.json` and record, per model role, `identifier_block()` and `tokenizer_identity()` before scoring. Loading the tokenizer this way also loads the model, which the next cell needs anyway; the same backend instances do the scoring.
5. Run the tool once per input with the runner's own output path. Each finished envelope is written to a temporary name and renamed when complete, and `results/result.json` gains one entry for it (section 6).
6. Zip `results/` and offer it for download. A "download partial results" cell does the same at any point. Print how to delete the VM's copy (Runtime, then Disconnect and delete runtime).

The notebook adds no scoring logic; it calls the shipped tools.

## 5. Consent before files leave the machine

The shared model in section 9 applies. For Voiceprint:
- **Pack is the consent point.** Nothing leaves the machine at pack time; the user uploads the zip themselves in the browser. Before writing, pack shows each file, its word count and provenance label, the total size, the destination ("a Google Colab VM under your Google account, by your own upload"), that Google's Colab terms govern it there, and that the VM copy lasts until the runtime is deleted or reclaimed.
- **The user confirms per bundle by typing the job id** pack shows. There is no scripted consent flag in v1. The confirmation and its time go into `job.json`. `--dry-run` shows the same listing and writes nothing.
- **v1 accepts only `public_domain` and `synthetic` inputs.** `own_private` is refused until the owner decides otherwise (decision 3).
- **Protected material is refused outright**, whether listed or relabeled. Pack refuses any input under a path on the user's protected list (a plain text file of folder paths, one per line, in the Voiceprint config folder). On Code-PC that list names the owner's private corpora, whose existing rule keeps them local.
- **Drive is out of v1.** Uploads and downloads go through the browser only. A Drive channel would be a separate decision with its own consent for destination, copies, retention and deletion.
- **Results come back only by the user's download**, and import checks them (section 6).

## 6. Reproducibility and result return

**What is pinned.** `job.json` is the pinned run configuration: Voiceprint commit, model ids and revisions, dtype, deterministic mode (the backend default) and params. With the bundle and the recorded runtime versions, a run can be replayed. A revision pin matters more remotely, since a Colab VM always downloads fresh while a local run reuses a cache.

**Tokenizers.** Each model role's `tokenizer_identity()` (class, vocab size, `vocab_sha256`) is recorded. That hash checks the token-to-id table. Binoculars additionally checks that both models produce the same token sequence for the input, as it does locally. v1 does no local fingerprint lookup at pack time; comparing two remote runs, or a remote and a local run, is done by comparing the recorded identities.

**Dtype.** The local CLI's `auto` resolves fp32 on CPU and MPS, bf16 on CUDA when PyTorch reports bf16 support, and fp16 on other CUDA devices. Remote mode replaces `auto` with an explicit value, default `fp32`, so a remote result can be compared with a local CPU run. Choosing `fp16` or `bf16` is recorded, and parity for that run reads `not_checked`.

**Result manifest.** The notebook writes `results/result.json`:

```json
{
  "job_id": "...", "setec_commit": "...", "tool": "surprisal_audit",
  "execution": {"mode": "remote_colab_notebook", "gpu": "Tesla T4",
                "torch": "...", "transformers": "...", "dtype": "fp32",
                "models": {"<role>": {"identifier_block": {...}, "tokenizer_identity": {...}}},
                "parity": "not_checked"},
  "inputs": [{"name": "input-001.txt", "status": "complete", "envelope": "input-001.json"}]
}
```

Envelopes stay exactly as the tool produced them. Today's surfaces have no shared provenance field to extend, so the execution record lives in the manifest.

**Import.** `setec remote import <results.zip> --bundle <the original bundle zip>` (stdlib). The original bundle is the job record; there is no local job registry. Import checks that the job ids match, that the manifest's commit, models, revisions and dtype equal `job.json`, that every entry marked `complete` has an envelope passing the existing schema check, and that no unexpected files are present. It writes a folder named `remote-<job_id>/` holding the envelopes, `result.json` and a `README.txt` saying they were computed remotely. It adds one string to each envelope's existing `warnings` list: "Computed remotely on Google Colab; see result.json." A mismatch fails with a plain message and imports nothing. A partial results zip imports its complete entries and lists the rest as not run.

**Parity (M2).** GPU results will not match CPU bit for bit. The authorized run compares one pinned configuration at a time and reports parity only for that configuration:
- **Surprisal:** one public-domain text of about 5,000 words (a Project Gutenberg work), `gpt2` and `tinyllama` at pinned revisions, fp32, local CPU against a Colab T4. `surprisal_audit --top-k 0 --json` on both sides; compare the envelope's document-level statistics, and for per-token differences use `SurprisalBackend.score_text` directly on the same input in the same session. Report the largest per-token and per-statistic differences. The proposed tolerance is 1e-3 bits on document means; the measured numbers set the final value (decision 4).
- **Binoculars (M3):** its own pinned scorer/observer pair, a short input sized so both models' full distributions fit in host RAM (the full-distribution path keeps vocab-sized lists for every position), no threshold flags, comparing the ratio and its two components.

Until a configuration passes, its manifest says `parity: not_checked`, and no calibrated threshold from local runs is applied to it.

## 7. Disconnects, retries, cost

**Disconnects.** Each envelope is complete when renamed into `results/` and listed `complete` in `result.json`; a half-written file is never listed. The user can download partial results at any time. Re-running the scoring cell skips complete entries. If the VM is gone, the user starts a new runtime, uploads the same bundle and, if they have one, the partial results zip; the notebook restores the complete entries and runs the rest. If the VM vanished before any download, the bundle runs again from the start. No keepalive scripts, no background subprocesses, no automatic relaunch: v1 is attended.

**Sizing.** Before scoring, the notebook prints the input count, token counts and model, and warns when a job looks longer than about one hour, suggesting several smaller bundles. Timing estimates come from the M2 run; until then it prints token counts only.

**Cost.** Voiceprint never spends money and never starts a runtime. The user picks the runtime type in Colab. The notebook prints the GPU type, says that paid runtimes use compute units at rates Colab shows on the user's own Colab page, that the free tier has no guarantees, and how to end the runtime. For the M2 run, the operator reads the current rate before starting, counts setup and model download in the budget, and deletes the runtime as soon as the results zip is downloaded.

**Failures that must be visible:** no GPU, commit mismatch, disallowed param, out of memory (suggest a smaller model or shorter input; `fp16` only with its parity note), revision not found, tokenizer mismatch between Binoculars models, schema failure on import. Each stops with a message; none falls back to another model, dtype or host.

## 8. Milestones

| M | Scope | Needs |
|---|---|---|
| M0 | This spec, reviewed | Done when merged |
| M1 | `setec remote pack` / `import` (stdlib, tests on synthetic input under the stub mode), the notebook for `surprisal_audit`, README | A build card |
| M2 | Surprisal parity run on a public-domain text, T4 fp32 against local CPU fp32; set the tolerance | Owner go for one Colab session (decision 4) |
| M3 | `binoculars_audit` in the notebook, with its own parity run | M2 passes; owner go |
| Follow-ups | Route B (the Colab CLI's headless commands), route C (Colab Enterprise), route D (RunPod or the user's own GPU box) reusing the bundle; Drive; batch calibration jobs; private inputs | Separate cards and owner decisions |

**Test contract for M1** (`plugins/setec-voiceprint/scripts/tests/test_remote_bundle.py`): pack refuses a missing revision, a disallowed param (an output path, a threshold, license text), an `own_private` input, and an input under a protected path even when relabeled; pack's dry run writes nothing; the zip holds exactly `job.json`, `README.txt` and the renamed inputs, with no absolute paths or original names; import requires the original bundle and refuses a different job id, a changed revision or dtype, an envelope failing the schema, and an unexpected file; a partial results zip imports only complete entries; imported envelopes gain exactly one warning string; pack and import make no network call (socket creation patched to fail) and import no torch or transformers (checked under `setec_hermetic_backend=stub`).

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

Building anything; running models; starting Colab, RunPod or any paid compute; unattended integrations; other GPU providers; private-text remote runs; changes to the offline app or its acceptance bar; changes to hermetic mode.

## Decisions for the owner

| # | Decision | Recommendation |
|---|---|---|
| 1 | v1 route | A, the user-started notebook. B (Colab CLI) as the first follow-up. |
| 2 | v1 tools and models | `surprisal_audit`, then `binoculars_audit` after its own parity run; ungated models only (no Hugging Face token on the VM) |
| 3 | Private inputs remote | Refuse in v1. Revisit after M2 with a per-file confirmation. Protected corpora stay refused regardless. |
| 4 | Authorize the parity run (one Colab T4 session, public-domain text, free tier or under 2 compute units) | Yes, after M1 is built and reviewed |
| 5 | Drive as a channel | Leave out of v1; browser upload and download only |
| 6 | Remote dtype default | `fp32`, for parity with local CPU |

## Sources (read 2026-12-09)

- Colab FAQ: https://research.google.com/colaboratory/faq.html
- Google Colab CLI README: https://github.com/googlecolab/google-colab-cli and the announcement https://developers.googleblog.com/en/introducing-the-google-colab-cli/
- Colab Enterprise notebook executions: https://docs.cloud.google.com/sdk/gcloud/reference/colab/executions/create
- llama.cpp server at `master` `3a4d304` (2026-12-09): `tools/server/README.md` (`n_probs` "for each generated token"; `completion_probabilities` length is `n_predict`) and `tools/server/server-common.cpp` `oaicompat_completion_params_parse` (rejects `echo`): https://github.com/ggml-org/llama.cpp/tree/master/tools/server
- vLLM OpenAI-compatible server, `prompt_logprobs` extra parameter: https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/
- Code: `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py` (`score_text`, `score_text_with_distributions`, `identifier_block`, `tokenizer_identity`, `--surprisal-dtype auto`), `plugins/setec-voiceprint/scripts/setec/surfaces/surprisal_audit.py`, `plugins/setec-voiceprint/scripts/setec/surfaces/binoculars_audit.py`.
