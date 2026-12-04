### Removed

- The restoration side of the plugin is gone: the `craft-restoration` and
  `metric-targeted-restoration` skills, the `restoration_packet` surface (script, capability entry, golden and
  tests), and the `rhetorical-countermoves.md`, `metric-targeted-restoration.md`
  and `source-triage.md` references. setec-voiceprint now measures; it does not
  write revision instructions. With them goes `setec_run_set`'s
  `restoration_handoff` next-action key, replaced by `post_check_handoff`, which
  carries only the `before_after_restoration` template.
