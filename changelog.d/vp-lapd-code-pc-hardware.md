### Changed

- VP-APP-1 hardware (`specs/vp-offline-app.md`): LAPD (`lapd_audit`, `qwen25_0_5b`) is now measured on Code-PC (Windows x86, RX 7900 XT, ROCm) as well as Code-Mac. Each run takes 22 to 25 s at every draft size on the CPU and the GPU. Peak RAM is 4.9 GiB on the CPU; on the GPU at the new fp32 default it is 5.4 GiB of RAM plus 3.4 GiB of GPU memory. fp32 scores agree across both machines and all devices within 0.0006. The bf16 GPU figures from the old `auto` default are kept for comparison, since bf16 moved `lapd_score` by 0.29.
