### Fixed

- **Tools no longer crash on Windows when their output is piped or saved to a
  file (VP-WIN-1).** Reports and `--help` text use marks such as `→`, `Δ` and `✓`,
  which a Windows code page cannot encode, so Python stopped with
  `UnicodeEncodeError`. Fifteen tools failed on `--help`, and about 35 more could fail
  while printing a report. They now write UTF-8, or plain ASCII in two cases.
  `setec run` also asks each script for UTF-8 and reads it as UTF-8.
  `variance_audit` and `validation_harness` still have this fault and are fixed
  separately.
- `tools/run_textprims_characterization.py` finds its default fixture on a
  checkout without symbolic links.
