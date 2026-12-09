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
| **Offline** (default) | Nothing to select | None at run time. Models load from the local store. | Every user, the offline app, the alpha acceptance bar |
| **Hermetic** | `setec_hermetic_backend=stub` | None, and no model import | Tests and CI. Model backends refuse; nothing is substituted. |
| **Remote** (this spec) | An explicit `setec remote ...` command, then a user action in a browser | The user uploads a job bundle and downloads results | Heavier surprisal jobs on a GPU the user controls |

Rules that keep them apart:

1. **No local scoring path ever goes remote.** `surprisal_audit`, `binoculars_audit` and the other surprisal-tier tools never contact a remote host. Remote work is a separate pair of commands (`setec remote pack`, `setec remote import`) around a notebook the user runs. A local run that fails for lack of a GPU fails as it does today. It never offers or falls back to remote.
2. **Remote output is labeled.** Every imported envelope carries an `execution` block (section 6) saying it ran remotely, on what hardware, at what versions. No envelope without that block can claim remote execution, and an envelope with it cannot be mistaken for an offline run.
3. **The offline app and its acceptance bar are unchanged.** VP-APP-1's disconnected acceptance never exercises remote mode, and an offline build may leave the remote commands out entirely. The remote notebook and commands are not alpha requirements.
4. **Hermetic mode keeps its meaning.** `pack` and `import` are stdlib file operations with no model import, so tests run them on synthetic input under the stub mode. The notebook never runs under the stub mode; it is the remote side and loads real models. The stub mode's guarantee ("no model, no provider") is untouched because pack and import call neither.

## 2. Routes compared

| Route | What it is | Unattended? | Account and billing | Fit for v1 |
|---|---|---|---|---|
| **A. User-started Colab notebook** | The user opens a notebook from this repo in Colab, picks a GPU, uploads a bundle, runs the cells, downloads a results zip | No. The user is present. | The user's own Google account; free tier or their compute units | **Chosen for v1.** Interactive notebook use is what Colab is built for. |
| **B. Google Colab CLI** (`google-colab-cli`) | Google's CLI: `colab new --gpu ...`, `colab exec -f`, `colab upload` / `download`, `colab stop`; OAuth or ADC login. Its README describes headless automation and agent use and says the Colab Terms of Service apply. Linux and macOS only. | Yes | Same consumer account and compute units | **Follow-up.** It is supported, and the fleet has used it from WSL on Code-PC. Long runs need a supervisor (fleet experience below). Windows users need WSL. |
| **C. Colab Enterprise** (`gcloud colab executions create`) | A managed notebook execution on a Google Cloud project: a notebook source (`--gcs-notebook-uri` or `--direct-content`), `--gcs-output-uri`, a runtime template and a service account or user email | Yes | A Google Cloud project with billing; data lands in a Cloud Storage bucket | **Follow-up**, for users who already run Google Cloud. Heavy setup for a writer. |
| **D. Other GPU hosts** (RunPod pod or serverless, a user's own GPU box) | The same job bundle run by a small runner script | Varies | The host's account | **Follow-up.** The bundle format (section 4) is host-neutral so these can reuse it. |

Colab's own FAQ shapes route A:
- Colab "prioritizes interactive compute", runtimes time out when idle, and free notebooks run "for at most 12 hours". Paid Pro+ allows up to 24 hours with enough compute units. Resources "are not guaranteed".
- Disallowed on all managed runtimes: "file hosting, media serving, or other web service offerings not related to interactive compute with Colab". Also listed: "connecting to remote proxies", and on free runtimes remote control such as SSH shells.
- So route A runs the job inside the notebook kernel and moves files through the notebook's own upload and download. It does not run a server, a tunnel or an SSH session, and it adds no anti-idle tricks.

Fleet experience (Code-PC, 2026-10 to 2026-12) that shapes the follow-ups:
- A background subprocess in the kernel does not count as activity; with no polling, Colab reclaimed the VM about 1.5 h into a run. A scheduled supervisor that polled `colab exec` kept a 12-hour run alive. The session ended near 12 h 50 m.
- Large GPUs (A100, H100, G4) are often unavailable. On 2026-12-08, 26 tries over a day got none, while T4 and CPU allocated at once. An A100 cost 5.30 compute units per hour on the owner's account.
- So v1 targets T4 and L4, which suffice for the jobs in section 3, and treats a big GPU as a bonus.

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
- the input is private and the user has not given the consent in section 5;
- the result must be compared with local calibration thresholds that have not been checked for remote parity (section 6);
- the user is offline, or does not want a Google account in the loop.

v1 covers `surprisal_audit` and `binoculars_audit` only. The others follow once v1's parity check passes.

## 4. The job bundle and handoff

**Account handoff.** There is none in software. The user signs in to Colab in their own browser and opens the notebook. Voiceprint never sees, stores or asks for Google credentials. A gated model (Llama 3.2) needs a Hugging Face token on the VM; the notebook reads it from Colab's Secrets panel, never from the bundle, and v1's default models are ungated.

**Bundle.** `setec remote pack` (stdlib) writes one ordinary zip the user can open and read:

```
vp-remote-<job_id>.zip
  job.json        what to run, pinned versions, the consent record
  inputs/         exactly the text files listed in job.json, nothing else
  README.txt      plain-language: what is inside, where it goes, how to delete it
```

`job.json` fields:
- `job_id` (random, no user data), `created_utc`, `setec_version` and `setec_commit` (the git commit the notebook installs);
- `tool` (`surprisal_audit` or `binoculars_audit`) and its arguments, using the same flags as the local CLI;
- `models`: for each model, `id`, `revision` (a Hugging Face commit SHA, **required** in remote mode; pack refuses `null`), `dtype` (explicit, default `fp32`), and the expected `tokenizer_identity.vocab_sha256` when the model is already cached locally;
- `inputs`: each file's name, word count and byte size, and the user's provenance label (`public_domain`, `synthetic` or `own_private`);
- `consent`: the record from section 5.

The bundle holds no absolute paths, user names, baseline folders, records caches or anything not listed. Pack prints the file list and total size before it writes the zip.

**Notebook.** One notebook in the repo, `notebooks/vp_remote_surprisal.ipynb`, opened in Colab from GitHub. Its cells, in order:
1. Show the GPU (`nvidia-smi`) and stop if none, with a message to pick a T4 or L4 runtime.
2. Install Voiceprint at `setec_commit` with the surprisal requirements. Keep Colab's preinstalled torch if its version is in the supported range, and record whatever version is used.
3. Upload the bundle with Colab's file upload, or read it from a Drive path the user types. Drive is optional and off by default.
4. Check the bundle: `job.json` parses, the files match the list, the tool is one v1 supports.
5. Run the tool once per input, writing each result as soon as it finishes (section 7).
6. Zip `results/` and offer it with Colab's download. Print how to delete the VM's copy (Runtime, then Disconnect and delete runtime).

The notebook is the only remote code. It reuses the shipped tool code; it adds no scoring logic.

## 5. Consent before files leave the machine

The shared model in section 9 applies. For Voiceprint:
- **Pack is the consent point.** Nothing leaves the machine at pack time; the user moves the zip themselves. So pack shows, before writing: each file, its word count, its provenance label, the destination ("a Google Colab VM under your Google account; Google Drive too if you choose it"), what Google's terms say about it, and that the VM copy lasts until the runtime is deleted or reclaimed.
- **The user confirms per bundle.** Interactive: a typed `yes`. Scripted: `--i-consent-to-upload` plus the job id printed by a dry run (`--dry-run` lists without writing). The confirmation and its time go into `job.json`.
- **v1 accepts only `public_domain` and `synthetic` inputs.** `own_private` is refused until the owner decides otherwise (decision 3). Pack never reads a protected corpus path or a baseline folder unless it is listed as an input, and the protected-corpus rules for the owner's private material stay absolute.
- **Results come back to the machine only by the user's download**, and import checks them (section 6).

## 6. Reproducibility and result return

**Pins.** A remote result is reproducible from `job.json` alone: Voiceprint commit, model id and revision SHA, dtype, deterministic mode, tool arguments. Pinning a revision is required here because a Colab VM always downloads fresh, while a local run reuses a cache.

**Tokenizer.** The notebook records `tokenizer_identity()` (class, vocab size, `vocab_sha256`, which the backend already computes). If `job.json` carries an expected `vocab_sha256` and it differs, the notebook stops before scoring. Binoculars keeps its existing two-tokenizer check.

**Dtype.** The local CLI's `auto` picks fp32 on CPU, fp16 on a T4 and bf16 on Ampere and newer. Remote mode replaces `auto` with an explicit value, default `fp32`, so a remote result can be compared with a local CPU run. A user may choose `fp16` or `bf16` for speed; the choice is recorded, and section 6's parity status then reads `not_checked`.

**The `execution` block.** Import adds this to each envelope's provenance, beside the backend's existing `identifier_block()`:

```json
"execution": {
  "mode": "remote_colab_notebook",
  "job_id": "...",
  "gpu": "Tesla T4",
  "torch": "...", "transformers": "...", "setec_commit": "...",
  "dtype_loaded": "fp32",
  "tokenizer_vocab_sha256": "...",
  "parity": "checked_within_tolerance | not_checked"
}
```

**Import.** `setec remote import <results.zip>` (stdlib) checks that the zip's `job_id` matches a bundle packed on this machine, that every envelope passes the existing schema check, that model ids, revisions and the Voiceprint commit match `job.json`, and that no unexpected files are present. It writes envelopes to the user's chosen folder. A mismatch fails with a plain message and imports nothing.

**Parity.** GPU results will not match a CPU run bit for bit. Before v1 ships, an authorized run scores one public-domain fixture (a Project Gutenberg text of about 5,000 words) with `gpt2` and `tinyllama` both locally on CPU in fp32 and in the notebook on a T4 in fp32, and records the largest per-token difference and the difference in document-level statistics. The spec's proposed tolerance is 1e-3 bits on document means; the measured numbers set the final value (decision 4). Until a tool and dtype pair passes, its remote envelopes say `parity: not_checked`, and any calibrated threshold from local runs is shown as not validated for that result.

## 7. Disconnects, retries, cost

**Disconnects.** The notebook writes each input's envelope to `results/` the moment it finishes. If Drive is opted in, it also copies there. Re-running cell 5 skips inputs whose envelope exists. If the VM is gone, the user starts a new runtime, uploads the same bundle and the partial results zip, and continues. No keepalive scripts, no background subprocesses, no automatic relaunch: v1 is attended.

**Sizing.** The notebook prints an estimate before cell 5 (inputs, tokens, model) and warns when a job looks longer than about one hour, suggesting a split into several bundles. The estimate's numbers come from the parity run's timings; until then it prints token counts only.

**Cost.** Voiceprint never spends money and never starts a runtime. The user picks the runtime type in Colab. The notebook prints the GPU type and reminds the user that paid runtimes use compute units and that the free tier has no guarantees. The README states that Colab's compute-unit rates change and that the user's Colab page shows their balance.

**Failures that must be visible:** no GPU, out of memory (suggest a smaller model, `fp16` with its parity note, or a shorter input), gated model without a token, revision not found, tokenizer mismatch, schema failure on import. Each stops with a message; none falls back to another model, dtype or host.

## 8. Milestones

| M | Scope | Needs |
|---|---|---|
| M0 | This spec, reviewed | Done when merged |
| M1 | `setec remote pack` / `import` (stdlib, tests on synthetic input under the stub mode), the notebook for `surprisal_audit`, README | A build card |
| M2 | Parity run on a public-domain fixture, T4 fp32 vs local CPU fp32; set the tolerance | Owner go for one Colab session (decision 4) |
| M3 | `binoculars_audit` in the notebook | M2 passes |
| Follow-ups | Route B (Colab CLI, attended or supervised), route C (Colab Enterprise), route D (RunPod or the user's own GPU box) reusing the bundle; batch calibration jobs; private inputs | Separate cards and owner decisions |

**Test contract for M1** (`plugins/setec-voiceprint/scripts/tests/test_remote_bundle.py`): pack refuses a null revision, an `auto` dtype left unresolved, an `own_private` input, and a path outside the listed inputs; pack's dry run writes nothing; the zip holds exactly the listed files and no absolute paths; import refuses a job id it did not pack, a changed model revision and an envelope that fails the schema; an imported envelope carries the `execution` block; none of this imports torch or transformers (checked under `setec_hermetic_backend=stub`).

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
| 2 | v1 tools | `surprisal_audit`, then `binoculars_audit` after parity |
| 3 | Private inputs remote | Refuse in v1. Revisit after M2 with a per-file confirmation. |
| 4 | Authorize the parity run (one Colab T4 session, public-domain text, free tier or under 2 compute units) | Yes, after M1 is built and reviewed |
| 5 | Drive as an optional channel | Allow, off by default |
| 6 | Remote dtype default | `fp32`, for parity with local CPU |

## Sources (read 2026-12-09)

- Colab FAQ: https://research.google.com/colaboratory/faq.html
- Google Colab CLI README: https://github.com/googlecolab/google-colab-cli and the announcement https://developers.googleblog.com/en/introducing-the-google-colab-cli/
- Colab Enterprise notebook executions: https://docs.cloud.google.com/sdk/gcloud/reference/colab/executions/create
- llama.cpp server at `master` `3a4d304` (2026-12-09): `tools/server/README.md` (`n_probs` "for each generated token"; `completion_probabilities` length is `n_predict`) and `tools/server/server-common.cpp` `oaicompat_completion_params_parse` (rejects `echo`): https://github.com/ggml-org/llama.cpp/tree/master/tools/server
- vLLM OpenAI-compatible server, `prompt_logprobs` extra parameter: https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/
- Code: `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py` (`score_text`, `score_text_with_distributions`, `identifier_block`, `tokenizer_identity`, `--surprisal-dtype auto`), `plugins/setec-voiceprint/scripts/setec/surfaces/surprisal_audit.py`, `plugins/setec-voiceprint/scripts/setec/surfaces/binoculars_audit.py`.
