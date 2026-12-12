# Did the same benchmark values change after a software update?

Hold the benchmark files fixed. Compare the measurement and its threshold separately to identify which moved.

The snapshot and check used the same eight baseline essays and software stack, with Tier 2 disabled. Make the snapshot with `python3 "$scripts/calibration_drift_monitor.py" snapshot --benchmark-dir baseline --no-tier2 --out snapshot.json` before running the check. The 925 stable values are comparisons across benchmark files, not independent tests of accuracy. This tool returns top-level fields and a rendered license.
