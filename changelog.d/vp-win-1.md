### Fixed

- **Tools no longer crash on Windows when their output is piped or saved to a
  file (VP-WIN-1).** Reports and `--help` text use marks such as `→`, `Δ` and `✓`,
  and repeat chapter titles and folder names. A Windows code page cannot encode
  all of those, so Python stopped with `UnicodeEncodeError`. Every command that
  prints a report, or prints non-ASCII help, now writes UTF-8, about 150 in all.
  `setec run` also asks each script for UTF-8 and reads it as UTF-8.
  `variance_audit` and `validation_harness` still have this fault and are fixed
  separately.
- `tools/run_textprims_characterization.py` finds its default fixture on a
  checkout without symbolic links.
