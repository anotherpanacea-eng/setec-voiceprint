### Added

Draft spec for fleet card CB-13, in `specs/svp-hermetic-construction-sites.md`: routing the model and provider construction sites that `setec_hermetic_backend=stub` does not yet cover.

- **Inventory:** eleven sites checked against main, found by searching for model constructions and for every model-library import, install probes included. Five are new to the hermetic amendment's §2 (Neurobiber, the Chronologic checkpoints, the headless storyscope CLI, the `torch` probes in three surprisal launchers and `dependency_check`), and two existing rows gained a construction it missed (the STAR encoder and the Gemini replication client). The searches also cover subprocess launches, HTTP calls and module names read from the environment; the host-judge transport (`SETEC_HOST_JUDGE`, `SETEC_HOST_JUDGE_CMD`) is accounted for behind the judge factory's check. Every hit is accounted for against a backend check, a routed site or a stated exclusion.
- **`variance_audit`:** the import-time `HAS_ST` flag becomes a call-time check, so turning the mode on after import still takes the absent-dependency path.
- **Boundary:** one predicate in `setec.core`, and two rules: required model paths refuse with their existing error; optional ones behave exactly as if the dependency were absent. Nothing is substituted.
- **Offline method tiers:** LuAR, surprisal and LAPD (still unregistered), plus core, other style encoders, sentence embeddings, local classifier checkpoints and live API tools, each with what a hermetic test can and cannot claim.
- **Acceptance:** a poison-package subprocess check per launcher (the `google.genai` poison is a namespace portion, so other `google.*` packages are untouched), an in-process check that sets the mode after import, mode-off parity, and unchanged CB-6 zero-install cases.

Nothing is built.
