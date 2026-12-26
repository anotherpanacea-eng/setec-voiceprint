### Added

Draft spec for fleet card CB-13, in `specs/svp-hermetic-construction-sites.md`: routing the model and provider construction sites that `setec_hermetic_backend=stub` does not yet cover.

- **Inventory:** twelve sites checked against main, found by searching for model constructions and for every model-library import, install probes included. Five are new to the hermetic amendment's §2 (Neurobiber, the Chronologic checkpoints, the headless storyscope CLI, the `torch` probes in three surprisal launchers and `dependency_check`), and two existing rows gained a construction it missed (the STAR encoder and the Gemini replication client). A twelfth, the book-scale semantic lens's dtype probe, came in with a later merge. The searches also cover subprocess launches, HTTP calls and module names read from the environment; the host-judge transport (`SETEC_HOST_JUDGE`, `SETEC_HOST_JUDGE_CMD`) is accounted for behind the judge factory's check. Every hit is accounted for against a backend check, a routed site or a stated exclusion.
- **`variance_audit`:** the import-time `HAS_ST` flag becomes a call-time check, so turning the mode on after import still takes the absent-dependency path.
- **Boundary:** one predicate in `setec.core`, and two rules: required model paths refuse with their existing error; optional ones behave exactly as if the dependency were absent. Nothing is substituted.
- **Offline method tiers:** LuAR, surprisal and LAPD (`lapd_audit`, with its own check), plus core, other style encoders, sentence embeddings, local classifier checkpoints and live API tools, each with what a hermetic test can and cannot claim.
- **Scope:** spaCy's own `thinc` probe of torch is named as the one transitive import outside the goal.
- **Acceptance:** a subprocess check per launcher with an import-intercepting hook and positive controls, an in-process check that sets the mode after import, a lifetime rule for models built before the mode is set, mode-off parity, and unchanged CB-6 zero-install cases.

The spec records what the build drafts built for sites 1 to 11; site 12 is still to build.
