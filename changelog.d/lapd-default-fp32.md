### Fixed

**`lapd_audit` defaults to fp32.** With `--surprisal-dtype auto`, CUDA and ROCm
hosts loaded bf16 and `lapd_score` moved by 0.29 against fp32 on the same
input. fp32 on a GPU matches CPU and Apple-silicon results within 0.0007 on the
measured input, so
fp32 is now the default; `auto`, `fp16` and `bf16` remain available.
