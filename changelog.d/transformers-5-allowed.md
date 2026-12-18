### Changed

**The surprisal tier now accepts transformers 5.x.** `requirements-surprisal.txt`
allows `transformers>=4.40,<6` and `tokenizers>=0.20,<0.24`. On native-Windows ROCm,
transformers 4.x fails at import because that torch build has no
`torch.distributed`; 5.x loads. On Apple silicon, transformers 5.27.1 reproduced
4.55.4's `voice_fingerprint` (LuAR), `surprisal_audit` and `lapd_audit` outputs
exactly, and CPU `lapd_audit` scores on Code-PC were bit-identical across 4.55.4
and 5.8.1.
