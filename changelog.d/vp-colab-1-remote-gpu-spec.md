### Added

Design spec for optional remote GPU on Google Colab (fleet card VP-COLAB-1), in `specs/vp-colab-remote-gpu.md`.

- **Modes:** offline (default), hermetic (tests) and remote (opt-in) stay separate; no local scoring path ever goes remote and the offline acceptance bar is unchanged.
- **Route:** a user-started Colab notebook for v1. The Google Colab CLI, Colab Enterprise and other GPU hosts are compared and left as follow-ups.
- **Jobs:** `surprisal_audit` first, then `binoculars_audit`; local stays preferable for small models, short inputs, cheap tools and private text.
- **Handoff:** a readable job bundle with pinned model revisions and explicit dtype, consent recorded at pack time, labeled results checked on import, and a public-domain parity check before ship.
- **Shared section** with the APODICTIC remote model server design (AP-REMOTE-1).

Nothing is built.
