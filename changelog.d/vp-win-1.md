### Fixed

- **Tools no longer crash on Windows when their output is piped or saved to a
  file (VP-WIN-1).** Reports and `--help` text use marks such as `→`, `Δ` and `✓`,
  and repeat chapter titles and folder names. A Windows code page cannot encode
  all of those, so Python stopped with `UnicodeEncodeError`. The commands that
  could stop this way now write UTF-8, about 150 in all. `setec run`, the
  consumer client, the external mirror and the Gmail author pipeline also ask
  the scripts they start for UTF-8 and read it as UTF-8. Some acquisition tools
  that only write progress lines to stderr still use the local code page there;
  Python escapes what it cannot show, so they do not stop.
  `variance_audit`, `validation_harness` and the maintainer tool
  `tools/setec_remote.py` still have this fault and are fixed separately.
- **`near_dup_dedup` now prints names in other scripts as they are** in its
  summary on Windows, where it used to print codes such as `\u6f22`.
- **Consumers:** the vendored client, `setec/consumer_client.py`, changed with
  this, so its hash in the contract block changed too. A repository that vendors
  the client picks it up when it next syncs to a release.
