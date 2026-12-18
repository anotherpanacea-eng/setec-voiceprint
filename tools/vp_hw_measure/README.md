# VP-APP-1 hardware measurement harness

Fills the "Hardware" table of `specs/vp-offline-app.md` on one machine. The default `--phase all` covers the original tools. Run LAPD separately.

What it measures, per the spec's protocol:

- `voice_fingerprint` (LuAR), `surprisal_audit` (TinyLlama 1.1B), and the first-workflow core tools `voice_distance` and `punctuation_cadence_audit`;
- drafts of 1,000, 5,000 and 20,000 words of public-domain text, three repeats each;
- wall time and peak RAM per run, CPU only and then on the accelerator (`cuda:0` or `mps`), with the accelerator's peak memory where the backend reports one;
- bare model-load time (import, `from_pretrained`, move to device), CPU and accelerator, three repeats;
- the machine, OS, Python and package versions (`machine.json`).

## Running it

```
python3 tools/vp_hw_measure/measure.py --inputs INPUTS --out OUT --accelerator cuda:0
python3 tools/vp_hw_measure/measure.py --inputs INPUTS --out OUT --accelerator cuda:0 --summarize
python3 tools/vp_hw_measure/measure.py --inputs INPUTS --out LAPD_OUT --accelerator mps --phase lapd --lapd-pair qwen25_0_5b
```

- `--phase lapd` times each checkpoint load separately, then runs `lapd_audit --local-files-only` on each draft and device. Only the selected pair needs cached Hugging Face snapshots. Choose `--lapd-pair` from `smollm2_360m`, `qwen25_0_5b` (harness default), `olmo2_1b` (audit default), `qwen25_1_5b` or `smollm2_1_7b`. The default `--lapd-max-tokens 1024` scores up to 1,023 next-token predictions per draft. The minimum cap is 2.
- Give each LAPD pair and token cap its own output folder. Repeat the command with `--summarize` for the timing table. Case JSON also records LAPD, RAI, token counts, load mode, checkpoint IDs and loaded dtypes.
- On Apple silicon, LuAR fails on MPS, so do not run the default `--phase all` with `--accelerator mps`. Run `--phase load`, `--phase core` and `--phase surprisal` with `--accelerator mps`, and `--phase luar` with `--accelerator none`; the spec's Mac steps give the exact commands.
- `INPUTS` holds `baseline/` (the eight Oliphant excerpts, about 12,600 words) and `draft_1k.txt`, `draft_5k.txt`, `draft_20k.txt` (Oliphant, *Merkland*, Project Gutenberg #43811). Use the same files on every machine so the figures compare; Code-PC's set is in the Dropbox card folder `VP-APP-1/HARDWARE/inputs/`.
- Use a new `OUT` folder for each machine and configuration. A rerun into the same folder skips only cases that succeeded (exit 0 and an envelope with `available: true`) and retries the rest; the run exits 0 only when every planned case has succeeded. The first run writes `run_config.json`: each input file's size and modification time; the size and modification time of every script the cases can run and of the harness itself; for the main interpreter and for `--cpu-python`, read in each under the run's environment, each model's cached `main` snapshot and the installed versions of torch, transformers and the other packages the tools use; and the thread cap. A rerun whose values differ is refused with exit 2, as is a folder that has records but no `run_config.json`, so start a new folder after changing any of them. A model phase also refuses to start when either interpreter cannot read a cached snapshot. Plain sizes and times, not content hashes, are compared, so a same-size replacement that keeps its modification time is not noticed. The check is per folder, so a snapshot change for a model the current phase does not use also refuses; that is deliberate. The accelerator and phase are not part of it, since case names carry the device. Wall time is taken when the child exits, not at the next RAM sample. Each case keeps its stderr in `<case>.stderr.log`; `--case-timeout` (default 1,800 s) kills a stuck case.
- `--accelerator` is `cuda:0`, `mps` or `none` (only the first CUDA device is supported). Accelerator cases run before the CPU cases, as on Code-PC. Use `--phase load|core|luar|surprisal` to run one part at a time; the run resumes where it stopped.
- `--cpu-python PATH` runs the CPU-only model cases under another interpreter. Use it when the main interpreter's torch is a GPU build with a poor CPU path. On Code-PC the ROCm wheel has no MKL, and LuAR on its CPU path took 608 s for a 1,000-word draft against 27 s on a CPU torch build with MKL, so the CPU-only figures there come from a CPU torch build.
- `machine.json` records which cached snapshot each model's `main` resolves to; compare it with the revisions in the spec.
- Every case runs with `HF_HUB_OFFLINE=1`. LAPD needs `torch`, `transformers`, `huggingface_hub` and `psutil`. For `--phase all`, also install `einops` and `spacy` with `en_core_web_sm`, and cache `rrivera1849/LUAR-MUD` and `TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T`.

## Safety and limits

- One measured process at a time. A case does not start under 4 GB free RAM and is killed under 1 GB. Heavy cases are followed by a cooldown (30 s by default).
- Torch and BLAS threads are capped at 4 by default, because Code-PC has powered off under sustained all-core load. CPU figures are therefore for 4 threads, not the whole CPU. Pass `--threads` to change it and report the value.
- Peak RAM is the process's lifetime peak (Windows `peak_wset`; `ru_maxrss` elsewhere). On Apple silicon RAM and GPU memory are shared, and MPS reports only the driver allocation at exit, not a peak.
- "Cold" load needs an empty OS file cache (a fresh boot). The harness cannot empty it, so the first load in a session is only as cold as the file cache happens to be.
