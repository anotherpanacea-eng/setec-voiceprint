### Changed

- VP-APP-1 hardware (`specs/vp-offline-app.md`): LAPD (`lapd_audit`, `qwen25_0_5b`) is now measured on Code-PC (Windows x86, RX 7900 XT, ROCm) as well as Code-Mac. Each run takes 21 to 25 s at every draft size, on the CPU and the GPU, with peak RAM 4.9 GiB on the CPU and 2.5 GiB plus 2.6 GiB GPU memory on the GPU. The spec now records that the default `auto` dtype loads bf16 on CUDA/ROCm and moves `lapd_score` by 0.29 against fp32, which matches across machines within 0.0006, and that fp32 everywhere or per-dtype calibration must be chosen before alpha.
