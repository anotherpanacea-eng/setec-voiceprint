### Fixed

**Handbook pages checked against their tools.** Each entry and operator page was read beside the code it describes, and wording the code contradicts was corrected. Examples: `near_dup_dedup` rewrites the manifest in place unless `--dry-run` or `--out` is given; `shard_runner` pulls and pushes its state file when the run folder is inside a git repository; `calibration_drift_monitor` does not compare Tier 2 values one by one. No tool code changes.
