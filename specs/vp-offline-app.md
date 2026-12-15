# VP-APP-1: a usable offline Voiceprint app (planning spec)

> A desktop app that runs Voiceprint's tools on the user's own machine, picks the right tool for a question, and explains the result, with no network and no Claude in the loop.

- **Status:** Draft, planning only. Fleet card VP-APP-1.
- **Authority:**
  - **Owner, Nov 6:** a usable offline app rather than a toolkit users must point Claude at. LuAR, LAPD and surprisal are minimum alpha requirements, not the full arsenal or final acceptance. Unresolved readiness blocks alpha acceptance; it does not move a required tool to Future.
  - **The card's gate:** planning only. No model runs, paid services, private-text egress, implementation, publication or release. Architecture and final alpha acceptance remain owner decisions. The owner later authorized the decision-4 hardware measurement run (2026-12-09), on public-domain text only.
- **Linked specs:**
  - VP-HBK-1, `vp-offline-handbook.md`, the handbook
  - VP-VID-1, `vp-explainer-videos.md`, the videos
  - CB-13, the hermetic construction-site groundwork, building on the built `svp-hermetic-mode-amendment.md`

## Users and the first usable workflow

A writer, editor or teacher who wants to check prose they hold locally, without sending it anywhere.

**The first workflow:** *"Does this draft still sound like me?"*
1. The user picks a folder of their own earlier writing (the baseline) and a draft.
2. The app runs the alpha set's style-embedding consistency check (`voice_fingerprint`, card tier `optional`) and the `core`-tier voice-distance and punctuation-cadence profiles.
3. It shows the results with plain-language explanations and their limits.

It never gives a verdict, only how the draft sits against the baseline and what each measure can't say. This uses tools that already exist and already refuse verdicts, and it needs no impostor corpus.

**Tool selection** after that: the app offers the existing `capabilities.py recommend --situation …` routing as a question-first picker, and lists only tools that can run offline in the installed tiers.

**Interpretation:** `explain.py` (spec 16) supplies plain-language section names and the license text, but on its own it shows no measurements and omits warnings and `claim_license.additional_caveats`. So the app's result view shows four things, then links to the handbook entry and video:
- the measurements themselves: for the first workflow, the baseline-consistency cosine distribution and the voice-distance and cadence figures against the baseline;
- every warning in the envelope;
- the claim license with its additional caveats;
- the `explain.py` text.

## The arsenal by app tier

The full inventory is the capability entries in `capabilities.d/` (147 at this spec's base commit). Their public coverage, minus the owner-hidden and internal entries, is set in the handbook spec. The app tiers describe product scope; readiness is tracked separately. LuAR, LAPD and surprisal are required for alpha. The first workflow alone does not satisfy that minimum.

| Tier | Rule | Members (proposed) |
|---|---|---|
| **Alpha** | Required scope. Before alpha acceptance, every member must run fully offline on the target hardware, have verified redistribution rights where needed, and have no unresolved implementation or registration blocker | **LuAR** (`voice_fingerprint`, `cosine_explanation`; card tier `optional`), **surprisal** (`surprisal_audit`; card tier `surprisal`), **LAPD** (`lapd_audit`, registered under Spec 84; see below), and the `core`-tier tools the first workflow uses (`voice_distance`, `punctuation_cadence_audit`) |
| **Optional** | Offline, but a heavier install or a narrower use | Other `surprisal`-tier tools (`variance_audit`, `binoculars_audit`, `fast_detect_curvature`), the StyleDistance encoder for `voice_fingerprint`, and the rest of the `core` tools |
| **Future** | Outside the required alpha scope and not yet ready: an unreleased checkpoint or an unverified license | `muar` (no public checkpoint, `_UNRELEASED_MODEL_IDS`), STAR (no license; private research only), Wegmann (no license tag) |
| **Not offline** | Needs a live API | Live-judge modes of `api_llm` tools. Their precomputed-manifest modes stay offline (handbook spec). |

### The three minimum alpha requirements

| Requirement | What exists | Model and license | Weights on disk | Ready? |
|---|---|---|---|---|
| **LuAR** | `voice_fingerprint`, surface `authorship_embedding`, default encoder `luar` → `rrivera1849/LUAR-MUD` | Apache-2.0 (from the model's Hugging Face license tag, read 2026-11-06) | about 330 MB (`model.safetensors`) | Yes, pending the hardware measurement below |
| **Surprisal** | `surprisal_audit`, surface `smoothing_diagnosis`, default backend `tinyllama` → `TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T` | Apache-2.0 (Hugging Face tag, read 2026-11-06) | about 4.4 GB (`model.safetensors`) | Yes, but heavy: the largest currently quantified download, and needs the `surprisal` dependency tier (torch, transformers) |
| **LAPD** | Registered (`lapd_audit`, surface `lapd_alignment_discrepancy`, Spec 84; clean-room from arXiv:2604.16923v2) | Lean verified pair `qwen25_0_5b` → `Qwen/Qwen2.5-0.5B` (`060db6499f32...`) + `Qwen/Qwen2.5-0.5B-Instruct` (`7ae557604adf...`), Apache-2.0 (`LICENSE` verified in-repo 2026-12-12); larger curated Apache-2.0 pairs (`olmo2_1b`, `qwen25_1_5b`, `smollm2_1_7b`) and arbitrary `--base`/`--aligned` HF pairs also supported | about 1.98 GB total (`988 MB` × 2 `model.safetensors`, no duplicate `.bin`) | **Partial:** Code-Mac measured offline 2026-12-12 and Code-PC 2026-12-13; disconnected real-model acceptance remains open. The default dtype is fp32 on every device, because bf16 on CUDA/ROCm shifted the score (see Hardware). |

The license tags are read from each model's own Hugging Face metadata. Before any packaging, the builder re-verifies them against the model card and repository license, and records the result with the release. StyleDistance (`StyleDistance/styledistance`) carries an MIT tag and about 249 MB of weights.

### Reconciling LAPD

LAPD becomes an app tool only through the normal capability path:
1. a spec naming its method, inputs, outputs and claim license;
2. a registered surface and `capabilities.d` entry;
3. verified weights and license.

All three steps are done: Spec 84 names the method, `lapd_audit` is registered with its surface and `capabilities.d` entry, and the lean pair `qwen25_0_5b` has verified weights and Apache-2.0 licenses (table above). It has been measured offline on Code-Mac and Code-PC (Hardware). LAPD is required for alpha, and what remains is the disconnected real-model acceptance below; alpha cannot be accepted without it, and only an explicit owner scope change could remove that requirement.

## Installation and model setup

- **Install:**
  - The app ships the Python runtime, Voiceprint, and the `core` dependency group with its spaCy model. The alpha set also needs the `surprisal` group (torch, transformers); `voice_fingerprint` needs `transformers` too (its card), and the LUAR checkpoint loads with `trust_remote_code` and `einops` (CHANGELOG, spec 02).
  - Model weights install separately, by tier. Alpha needs LUAR-MUD (about 330 MB), TinyLlama (about 4.4 GB) and the LAPD pair `qwen25_0_5b` (about 1.98 GB, two `model.safetensors`). LAPD needs only the `surprisal` group's torch and transformers.
- **Two install routes** (owner decision 2):
  - **(a) Offline bundle:** everything in one installer. The alpha weights come to roughly 6.7 GB (LUAR-MUD 0.33, TinyLlama 4.4, the LAPD pair 1.98), before the Python runtime and installer overhead.
  - **(b) Base app plus model packs:** a model pack is downloaded once, or copied from a file for machines that stay offline. The app verifies each pack's sha256 against the release manifest before use.
- **Runtime:** no network. Models load from the app's local store only, never a remote hub at run time.
- **Testing without models:** the built hermetic mode (`setec_hermetic_backend=stub`) already refuses the judge, embedding and surprisal backends before import, and CB-13 closes the remaining construction sites. App CI uses it. Hermetic tests prove refusals and plumbing, not real-model behavior.

## Hardware (Code-PC measured 2026-12-09, LAPD 2026-12-13; Apple silicon measured 2026-12-10, LAPD 2026-12-12)

The owner authorized the measurement run (decision 4) on 2026-12-09. Code-PC, the Windows x86 reference machine, is measured below. The Apple-silicon laptop (Code-Mac) is measured in its own section below. LAPD was measured later on both machines, once `lapd_audit` existed. Figures are wall time per run (process start to exit), median of three repeats, with 4 CPU threads (see the notes). Memory is in GiB (2^30 bytes), the maximum over the repeats.

| Tool | Disk | Peak RAM (Code-PC) | Time per 1,000 words, CPU only (Code-PC) | Reference machines |
|---|---|---|---|---|
| `voice_fingerprint` (LUAR-MUD) | weights 330 MB (`model.safetensors`; the cache also holds a 330 MB `pytorch_model.bin` the tool does not need), plus the runtime | CPU: 3.1 GiB at 1,000 and 5,000 words, 6.5 GiB at 20,000. GPU: 1.1 GiB RAM and 3.1 to 5.5 GiB GPU memory | about 1.8 s per added 1,000 draft words, plus about 25 s fixed (a straight-line fit to the three medians; the fixed part covers start-up, model load and embedding the 12,600-word baseline) | Code-PC and Code-Mac measured |
| `surprisal_audit` (TinyLlama 1.1B) | weights 4.4 GB (fp32 `model.safetensors`), plus the runtime | CPU: 5.0 to 5.6 GiB. GPU: 6.7 GiB RAM and 2.8 to 3.5 GiB GPU memory | about 11 s per 1,000 words, plus about 8 s fixed (straight-line fit; 1,000 words of this text is about 1,600 tokens) | Code-PC and Code-Mac measured |
| LAPD (`lapd_audit`, `qwen25_0_5b`) | weights 1.98 GB (`988 MB` × 2 safetensors, Apache-2.0), plus the runtime | CPU: 4.9 GiB. GPU (fp32): 5.4 GiB RAM and 3.4 GiB GPU memory (Code-Mac CPU 3.6–3.8 GiB) | 22 to 25 s per run (medians) at every size at `--max-tokens 1024`, CPU and GPU alike (bounded prefix; flat compute cost, only preflight tokenization grows with length; Code-Mac CPU 10.2–22.3 s) | Code-Mac measured 2026-12-12; Code-PC measured 2026-12-13 |
| first-workflow `core` tools | `voice_distance`: spaCy 90 MB plus `en_core_web_sm` 15 MB. `punctuation_cadence_audit`: standard library only | `voice_distance` 0.7 to 1.1 GiB; `punctuation_cadence_audit` under 0.05 GiB | `voice_distance` (recomputes stylometric features for draft and baseline; no neural model) about 0.4 s per added 1,000 draft words plus about 23 s fixed (straight-line fit); `punctuation_cadence_audit` 0.3 s per run at every size | Code-PC and Code-Mac measured |

### Code-PC results

**Machine:** Ryzen 7 7800X3D (8 cores, 16 threads), 31 GB RAM, Radeon RX 7900 XT (20 GB), Windows 11 (10.0.26300). GPU runs: Python 3.12.10, torch 2.9.1 ROCm build (rocmsdk 2026-01-16), transformers 5.5.4. CPU-only model runs: Python 3.13.14, torch 2.12.0 CPU build, transformers 5.8.1. spaCy 3.8.14 with `en_core_web_sm` 3.8.0. Every run used `HF_HUB_OFFLINE=1` and loaded from the local cache.

**Inputs:** public-domain text only. Drafts of exactly 1,000, 5,000 and 20,000 words from Oliphant's *Merkland* (Project Gutenberg #43811). Baseline for the two-corpus tools: eight excerpts from four other Oliphant novels (12,614 words), the same baseline as the prototype run.

**Per run, median of three repeats (wall seconds, from process start to exit; memory is the maximum over repeats, GiB). Where both devices were measured, the GPU case ran first, then the CPU case, for each size and repeat:**

| Tool | Device | 1,000 words | 5,000 words | 20,000 words | Peak RAM (GiB, by size) | Peak GPU memory reserved (GiB) |
|---|---|---|---|---|---|---|
| `voice_fingerprint` | CPU | 26.8 | 34.4 | 61.9 | 3.1 / 3.1 / 6.5 | |
| `voice_fingerprint` | GPU | 15.5 | 15.8 | 18.5 | 1.1 | 3.1 / 3.5 / 5.5 |
| `surprisal_audit` | CPU | 18.8 | 62.9 | 227.8 | 5.0 / 5.5 / 5.6 | |
| `surprisal_audit` | GPU | 14.5 | 15.0 | 16.3 | 6.7 | 2.8 / 3.5 / 3.5 |
| `voice_distance` | CPU | 23.1 | 25.3 | 31.1 | 0.7 / 0.8 / 1.1 | |
| `punctuation_cadence_audit` | CPU | 0.3 | 0.3 | 0.3 | under 0.05 | |
| `lapd_audit` (`qwen25_0_5b`, 1,024-tok cap) | CPU | 25.1 | 23.9 | 24.1 | 4.86 / 4.88 / 4.73 | |
| `lapd_audit` (`qwen25_0_5b`, 1,024-tok cap) | GPU (fp32, the default since `5b8a18b`) | 23.0 | 23.3 | 22.1 | 5.35 (5.26 to 5.35) | 3.41 |
| `lapd_audit` (`qwen25_0_5b`, 1,024-tok cap) | GPU (bf16, the old `auto` default) | 24.0 | 21.2 | 23.8 | 2.52 | 2.58 |

All 54 tool runs of the 2026-12-09 run exited 0 with `available: true`. Their repeats agreed within 7 percent (spread = (max - min) / median of the wall times), with two exceptions: the first `punctuation_cadence_audit` run (0.5 s against 0.3 s, interpreter start-up) and one CPU `surprisal_audit` run at 20,000 words (302 s against 225 and 228 s), while other sessions' jobs shared the machine; the causes were not isolated. The tool envelopes record that `surprisal_audit` scored 1,621, 8,081 and 31,890 tokens at the three sizes (`results.n_tokens_scored`) and loaded TinyLlama in bf16 on the GPU and fp32 on the CPU (`results.backend.dtype_loaded`).

**Model load alone** (import, `from_pretrained`, move to device; three separate processes each; times are end-to-end process wall time):

| Model | Device | First load in the session | Later loads | Peak RAM (GiB) | Peak GPU memory reserved (GiB) |
|---|---|---|---|---|---|
| LUAR-MUD | GPU | 19.2 s | 14.0, 14.5 s | 0.9 | 0.34 |
| LUAR-MUD | CPU build | 18.8 s | 6.8, 6.8 s | 0.4 | |
| TinyLlama | GPU (bf16) | 38.1 s | 26.5, 14.0 s | 6.7 | 2.1 |
| TinyLlama | CPU build (fp32) | 6.3 s | 6.3, 6.3 s | 0.5 | |
| `Qwen/Qwen2.5-0.5B` (LAPD base) | GPU (fp32, 2026-12-15) | median 18.5 s (17.7 to 20.2) | | 3.32 | 1.95 |
| `Qwen/Qwen2.5-0.5B` (LAPD base) | GPU (bf16; history, see below) | median 16.3 s (16.1 to 20.3) | | 1.50 | 0.97 |
| `Qwen/Qwen2.5-0.5B` (LAPD base) | CPU build (fp32) | median 9.1 s (8.3 to 21.7) | | 3.2 | |
| `Qwen/Qwen2.5-0.5B-Instruct` (LAPD aligned) | GPU (fp32, 2026-12-15) | median 17.8 s (17.7 to 18.3) | | 3.32 | 1.95 |
| `Qwen/Qwen2.5-0.5B-Instruct` (LAPD aligned) | GPU (bf16; history, see below) | median 16.6 s (16.0 to 17.0) | | 1.50 | 0.97 |
| `Qwen/Qwen2.5-0.5B-Instruct` (LAPD aligned) | CPU build (fp32) | median 10.7 s (10.0 to 12.0) | | 3.2 | |

The CPU TinyLlama load figures understate the real cost, possibly because the fp32 weights are memory-mapped and read only when inference touches them (the probes record no paging evidence); the full CPU runs above, at 5.0 to 5.6 GiB, show the cost. The GPU load peaks at 6.7 GiB of RAM, consistent with the fp32 file being read and converted to bf16 in RAM before the move; the probes record the requested dtype and the peak, not the phases. "First load in the session" is not a true cold start: the weights may already have been in the OS file cache, and emptying that cache needs a reboot. Every tool run is a fresh process; importing torch and transformers took 6.6 to 10.2 s in the later GPU load probes.

**LAPD Code-PC measurement details (2026-12-13):** Measured twice via `tools/vp_hw_measure/measure.py --accelerator cuda:0 --phase lapd --lapd-pair qwen25_0_5b --repeats 3 --cpu-python <CPU build>`: first at train commit `4dc548e` (GPU in bf16 under the old `auto` default), then at `5b8a18b`, which defaults `lapd_audit` to fp32. The CPU and fp32 GPU rows come from the second run, and the CPU figures agree between the two runs within 1.3 s and 0.15 GiB. Both runs used the stacks above (GPU: Python 3.12.10, torch 2.9.1 ROCm, transformers 5.5.4; CPU: Python 3.13.14, torch 2.12.0 CPU build, transformers 5.8.1), 4 threads, `HF_HUB_OFFLINE=1`, the same Oliphant inputs. The rows for LAPD loads above are medians of three, with the range in brackets, not first and later loads; they come from the first run. The GPU rows are bf16 loads, made before the harness's bare-load probe switched `lapd_*` models to fp32 (`038dbe8`); the tool no longer loads that way by default. The fp32 GPU rows come from a third run on 2026-12-15 at train `1d0ea47` (30/30 ok, scores bit-identical to the second run): fp32 doubles the load's GPU memory (0.97 to 1.95 GiB) and raises its RAM from 1.50 to 3.32 GiB, with wall time about the same. The second run's CPU loads were 11.1 s base and 10.7 s aligned. In each run, all 30 runs (12 bare loads + 18 scoring runs) exited 0 with `available: true`. Snapshots and `model.safetensors` hashes matched Code-Mac's exactly (`060db6499f32...`, `sha256:88c14255...`; `7ae557604adf...`, `sha256:fdf756fa...`). Scored positions matched too (1,023 of 1,416 / 7,130 / 28,410 tokens). Within each device all 9 repeats were bit-exact. Both runs gave the same fp32 CPU score: `lapd_score = -1.6137326305875945`, `rai_sum_nats = -70.21808603065438` (Code-Mac CPU differs by 0.00040 and 0.024, with transformers 5.8.1 here and 5.9.0 there). Every LAPD figure on both machines comes from transformers 5.x (5.5.4, 5.8.1, 5.9.0), outside the `transformers>=4.40,<5` pin in `requirements-surprisal.txt`; a runtime built from that pin would run 4.x. A 2026-12-15 CPU run with transformers 4.55.4 (the newest the pin allows; tokenizers 0.21.4, same Python 3.13.14 and torch 2.12.0 CPU build) gave exactly the same scores as 5.8.1, bit-exact across 9 repeats, so transformers does not explain the 0.00040 gap to Code-Mac CPU. Its wall times were lower (14 to 18 s) but it also ran from a venv rather than the Windows Store interpreter, so the speed-up is not attributed. On native-Windows ROCm, transformers 4.55.4 cannot be imported at all: it imports `torch.distributed.tensor` unconditionally, and the Windows ROCm torch build has no distributed support (`ModuleNotFoundError: torch._C._distributed_c10d`). GPU LAPD on Windows therefore needs transformers 5.x, and the `<5` pin has to be relaxed or made per-platform before acceptance.

- **The old GPU score differed because of the dtype, not the hardware.** Under the old `auto` default, `lapd_audit` loaded both models in bf16 on CUDA/ROCm, and the first run's GPU cases scored `lapd_score = -1.3264532834076708`, `rai_sum_nats = -68.50253323750803`, 0.287 away from fp32. The train now defaults to fp32 (`5b8a18b`), and the second run's GPU cases scored `-1.6139471902099298` / `-70.22270872374065` (`dtype_loaded` fp32 for both models), bit-exact across 9 repeats, within 0.00022 of Code-PC CPU, 0.00004 of Code-Mac MPS and 0.00062 of Code-Mac CPU; the four fp32 results (two machines, three devices) span 0.00065, so they agree within 0.0007, not a tolerance. bf16 stays selectable, but its scores are not comparable with fp32 ones. fp32 costs memory, not time, on the GPU: peak RAM 2.5 to 5.4 GiB and GPU memory 2.6 to 3.4 GiB, with wall time unchanged.
- LAPD scoring repeats spread more than the 2026-12-09 tools: up to 9.8 percent (fp32 GPU) and 7.7 percent (CPU) at 20,000 words in the second run, 10.1 and 8.1 percent in the first. Differences of a second or two between LAPD rows, such as the GPU's 22.1 s against 23.3 s, are within that noise.
- CPU peak RAM (4.9 GiB) runs about 1.1 GiB above Code-Mac's CPU figure; the cause was not isolated.
- `lapd_audit` envelopes record `revision: null`, since the tool loads each model's cached `main`; `machine.json` records which snapshot `main` resolved to.

**Runtime disk** (installed size on Code-PC, from `du`, MiB): CPU torch build 528; ROCm torch build 1,209 plus 3,430 of ROCm SDK libraries; transformers about 100; spaCy 90 plus `en_core_web_sm` 15; numpy, SciPy and scikit-learn about 195.

**Notes and limits.**
- CPU figures use 4 threads (`OMP_NUM_THREADS=4`), half the physical cores, because this machine has powered off under sustained all-core load. A full-thread CPU run would likely be faster.
- **The GPU torch build was far slower on the CPU in the one case tried.** A single `voice_fingerprint` run at 1,000 words on the ROCm build's CPU path took 608 s, against a 26.8 s median on the CPU torch build. The two stacks also differ in Python (3.12 and 3.13) and transformers (5.5.4 and 5.8.1); the ROCm build reports "MKL not found" in its build configuration, a candidate cause that was not isolated. That is why the CPU-only rows use a separate CPU torch build, as a CPU-only user would install. Packaging should plan a CPU-tuned torch for machines without a supported GPU and check this before relying on a GPU build's CPU path.
- `voice_fingerprint` and `voice_distance` re-read and re-embed the whole baseline on every run, so their fixed cost grows with the baseline. The per-1,000-word figures in the table above are the extra time for a longer draft.
- GPU memory is the torch allocator's peak reservation. The driver's own overhead is not included.
- Other sessions' CPU-light jobs ran on the machine during the measurements, as normal on this box. One set of load timings, taken while a disk-size scan ran, was discarded and repeated.
- **A later check gave longer times.** A one-repeat check of the committed harness (`tools/vp_hw_measure`), about an hour later, covered the core and surprisal phases while two test suites and several other jobs ran. Every peak-memory figure matched within 0.01 GiB. Wall times were longer: surprisal by 39 to 117 percent (CPU at 20,000 words, 316 s against the 228 s median), `voice_distance` by 34 to 53 percent, and punctuation 0.3 to 0.8 s. The driver and the concurrent workload both differed, so the cause is not isolated. The table above is from the earlier, quieter run.

### Code-Mac (Apple silicon) results

**Machine:** Apple M3 (8 cores), 16 GiB unified memory, macOS 27.3. Python 3.12.15, torch 2.15.0 (default macOS wheel, CPU and MPS in one), transformers 4.55.4 (follows the `<5` pin), tokenizers 0.21.4, spaCy 3.8.21 with `en_core_web_sm`. Cached `main` of both models matched Code-PC. Same inputs and harness, `HF_HUB_OFFLINE=1`, 4 threads.

**Per run, median of three repeats (wall seconds; memory is the maximum over repeats, GiB):**

| Tool | Device | 1,000 words | 5,000 words | 20,000 words | Peak RAM (GiB, by size) | MPS allocated at exit (GiB; not a peak) |
|---|---|---|---|---|---|---|
| `voice_fingerprint` | CPU | 12.5 | 14.8 | 24.2 | 3.5 / 4.5 / 5.9 | |
| `voice_fingerprint` | MPS | fails | fails | fails | | |
| `surprisal_audit` | CPU | 20.5 | 31.5 | 87.3 | 5.0 / 5.7 / 5.8 | |
| `surprisal_audit` | MPS | 11.4 | 17.1 | 44.4 | 0.4 (MPS memory not in RSS) | 5.0 / 6.0 / 6.0 |
| `lapd_audit` (`qwen25_0_5b`, 1,024-tok cap) | CPU | 12.3 | 10.2 | 22.3 | 3.68 / 3.63 / 3.76 | |
| `lapd_audit` (`qwen25_0_5b`, 1,024-tok cap) | MPS | 15.8 | 11.0 | 17.9 | 3.34 / 3.34 / 3.86 | 1.41 / 1.41 / 1.41 |
| `voice_distance` | CPU | 5.7 | 6.2 | 8.6 | 0.5 / 0.6 / 1.0 | |
| `punctuation_cadence_audit` | CPU | 0.3 | 0.3 | 0.3 | under 0.05 | |

**Model load alone:** LUAR-MUD 5.5 s CPU, 5.7 s MPS; TinyLlama 7.3 s CPU, 11.4 s MPS (fp32; 5.0 GiB MPS at exit); `Qwen/Qwen2.5-0.5B` (base) 5.7 s CPU, 7.0 s MPS (fp32; 3.20 GiB RSS, 2.56 GiB MPS at exit); `Qwen/Qwen2.5-0.5B-Instruct` (aligned) 5.2 s CPU, 5.6 s MPS (fp32; 3.20 GiB RSS, 2.56 GiB MPS at exit). Load-phase RSS (0.4 GiB) understates the cost, as on Code-PC.

**LAPD Code-Mac measurement details (2026-12-12):** Measured via `tools/vp_hw_measure/measure.py --accelerator mps --phase lapd --lapd-pair qwen25_0_5b --repeats 3` on the same Apple M3 (16 GiB, macOS 27.3), using `.venv` (Python 3.13.7, torch 2.12.0, transformers 5.9.0, tokenizers 0.22.2, safetensors 0.7.0), `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `--local-files-only`, 4 threads, sequential fp32 loading, and the same Oliphant *Merkland* 1k/5k/20k inputs. All 30 runs (12 bare loads + 18 scoring runs) exited 0 with `available: true`. Verified snapshots: `Qwen/Qwen2.5-0.5B` `060db6499f32faf8b98477b0a26969ef7d8b9987` (`model.safetensors` `988,097,824` bytes, `sha256:88c142557820ccad55bb59756bfcfcf891de9cc6202816bd346445188a0ed342`, Apache-2.0) and `Qwen/Qwen2.5-0.5B-Instruct` `7ae557604adf67be50417f59c2c2f167def9a775` (`model.safetensors` `988,097,824` bytes, `sha256:fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe`, Apache-2.0). At default `--max-tokens 1024`, all three nested Oliphant prefixes evaluate the same 1,024 tokens (1,023 scored positions out of 1,416 / 7,130 / 28,410 raw tokens). Within-device outputs were bit-exact across all 9 repeats (`lapd_score = -1.6133320985484711`, `rai_sum_nats = -70.19417299004272` on CPU; `lapd_score = -1.613981261999379`, `rai_sum_nats = -70.22304295914364` on MPS; cross-device `|Δ lapd_score| = 0.000649`). Sequential loading kept peak RSS under 3.9 GiB on 16 GiB unified memory.

**Notes and limits.**
- **LUAR-MUD does not run on MPS.** Its remote model code (the model repo's own `mean_pooling` function) calls `.type(token_embeddings.type())`, which raises `ValueError: invalid type: 'torch.mps.FloatTensor'` on the first forward pass; load succeeds. All three MPS cases failed; the CPU path works. Packaging must either run LuAR on the CPU on Macs or ship a patched copy of that file (`.to(token_embeddings.dtype)`).
- `surprisal_audit` loads fp32 on MPS (bf16 on the Radeon), and its memory comes out of the shared 16 GiB; process RSS does not show it. Tokens scored matched Code-PC (1,621 / 8,081 / 31,890).
- In the first one-repeat smoke run, the harness's 1 GiB free-memory stop killed the TinyLlama MPS load and the LuAR 20,000-word MPS case on this 16 GiB machine with ordinary apps open; the full run had no stops.
- `snapshot_download` of either repo fetches both `model.safetensors` and `pytorch_model.bin` (TinyLlama 8.2 GB, LuAR 634 MB in cache); a model pack should fetch the safetensors only.
- Runtime disk: torch 566 MiB, transformers 52, spaCy 22 plus `en_core_web_sm` 15.
- Plan coverage: load, core and surprisal with `--accelerator mps` and LuAR with `--accelerator none` each exited 0 with three successful repeats of every case.

**Still needed before the table is complete:**
- **Apple-silicon laptop (Code-Mac class): done 2026-12-10, results above; steps kept for reruns.** Exactly:
  1. Copy the inputs from the Dropbox card folder `VP-APP-1/HARDWARE/inputs/` (`baseline/` with eight files and 12,614 words, and the three drafts of exactly 1,000, 5,000 and 20,000 words; the folder's MANIFEST.txt lists the files and word counts to check against).
  2. Install `plugins/setec-voiceprint/requirements.txt` and `requirements-surprisal.txt`, plus `einops`, `psutil` and `en_core_web_sm`. Code-PC ran transformers 5.x although `requirements-surprisal.txt` pins `<5`; record which one the Mac uses.
  3. While online, download both models into the Hugging Face cache. The tools load each model's `main`, which on Code-PC resolved to `rrivera1849/LUAR-MUD` at `f1db50251805ed69b43cf4f72ea2f0e231f36a1c` (it runs custom model code) and `TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T` at `59f6f375b26bde864a6ca194a9a3044570490064`. The harness records the cached `main` of each in its machine record; if either differs, note it with the results.
  4. Offline, smoke-test first: `python3 tools/vp_hw_measure/measure.py --inputs INPUTS --out OUT-smoke --accelerator mps --repeats 1 --phase load`, then the same command with `--phase core` and `--phase surprisal`, and LuAR on the CPU only: `--accelerator none --repeats 1 --phase luar` (LuAR fails on MPS; see the notes above).
  5. Then the full run into a new folder, as the same four phase commands without `--repeats 1`: `--accelerator mps` with `--phase load`, `--phase core` and `--phase surprisal`, and `--accelerator none --phase luar`. Rerun each until it exits 0 (three successful repeats of every case). The harness refuses a rerun into a folder whose inputs, scripts, cached model snapshots or package versions, thread cap or `--cpu-python` changed (`run_config.json`; see the harness README); start a new folder instead. Then summarize each phase with its own command plus `--summarize` (for example `--accelerator none --phase luar --summarize`). A summary covers only the plan its flags describe and overwrites `summary.md`, so copy each one aside before the next.
  MPS has no peak memory counter. The harness records the MPS allocations at exit, which are not peaks, and RAM and GPU memory are shared on Apple silicon.
- **LAPD**: done on Code-Mac (2026-12-12) and Code-PC (2026-12-13) for `qwen25_0_5b`. The default is now fp32 on every device and the GPU scoring rows were rerun at it; the bare-load probe loads `lapd_*` models in fp32 since `038dbe8`, and the bf16 GPU load rows are kept as history. Still open: relaxing the transformers `<5` pin, which Windows ROCm cannot run under (details above).
- A true cold-start load (after a reboot) on each machine, if the owner wants it; not measured here.

**Measurement protocol** (followed above):
- public-domain text only, at 1,000, 5,000 and 20,000 words;
- three repeats each;
- peak resident memory and wall time, CPU only, then GPU or Apple-silicon acceleration where present;
- reported with the machine, OS, Python and package versions.

## Disconnected real-model acceptance (the alpha bar, for the owner to ratify)

**Prerequisite (met):** LAPD is registered and implemented, and the weights and licenses of its `qwen25_0_5b` pair are verified. A LuAR-plus-surprisal subset is not an accepted alpha.

On a clean machine with networking **disabled** before install:
1. Install by the chosen route.
2. Run the first workflow on a public-domain fixture.
3. Run each alpha tool once, including LuAR, LAPD and surprisal. An unavailable required tool blocks acceptance rather than being skipped.

**Pass** when four things hold:
- every run returns a valid `build_output()` envelope with its claim license;
- outputs match the reference envelopes recorded on the build machine, **after machine-specific fields are normalized**. Path-bearing fields such as `target.path` and any other input path are reduced to the file's name, and timestamps and run ids are dropped. Then deterministic measurements and claim licenses must match exactly, and model measurements within a stated tolerance;
- a network monitor records zero outbound connections;
- the user's text never leaves the app's data folder.

## Packaging options (owner decision 1)

| Option | Shape | For | Against |
|---|---|---|---|
| **A. Desktop shell with a Python sidecar** | A Tauri app (as `apodictic-tauri`) with Voiceprint as a bundled sidecar | The fleet already ships one; native installers; a small UI layer | Must bundle a Python runtime and torch per platform; signing and notarization (as AP-SIGN) |
| **B. Local web app** | `pip install` or a packaged runtime; the app serves a page on localhost | Simplest build; one codebase | Install friction for non-technical users; "a page on localhost" can feel unlike an app |
| **C. CLI plus handbook only** | Today's toolkit, packaged | Least work | Not what the owner asked for: users would still need to know which tool to run |

**Proposed:** A, reusing the `apodictic-tauri` sidecar pattern, with B as the development harness.

## Decisions for the owner

| # | Decision | Proposed |
|---|---|---|
| 1 | Packaging | A, a desktop shell with a Python sidecar |
| 2 | Install route | (b) base app plus model packs, with an offline file option |
| 3 | Additional alpha membership | Minimum fixed by the owner: LuAR, LAPD and surprisal. Proposed additions: the first workflow's core tools. Resolve LAPD readiness before alpha acceptance; it is not deferred. |
| 4 | Authorize the hardware measurement run | **Decided 2026-12-09: authorized.** Code-PC measured 2026-12-09 and Code-Mac (Apple silicon) 2026-12-10, with LuAR on the Mac measured on the CPU only, since it fails on MPS (see Hardware). LAPD (`qwen25_0_5b`) measured on Code-Mac 2026-12-12 and Code-PC 2026-12-13. |
| 5 | Acceptance bar | Disconnected real-model acceptance as above |

## Not in scope

- Building the app.
- Running models, beyond the authorized decision-4 measurement run.
- Registering LAPD (done under Spec 84, not by this spec).
- Writing handbook entries or videos.
- Publishing or releasing anything.
