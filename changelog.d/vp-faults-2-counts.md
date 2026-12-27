### Fixed

- `document_layout_audit` counts a heading underlined with `===` or `---` as a
  heading, and no longer counts `* * *` or `- - -` as list items. **Section
  counts and lengths change for files with underlined headings.**
- `document_layout_audit` and `reference_ecology_audit` count a bare web address
  that follows an opening parenthesis, and count a Markdown link once however its
  address or label is written.
- `sound_texture_audit` gives a null `z` when the baseline has no spread, for
  example one file. It used to give 0.0, which read as no deviation.
- `paragraph_audit --json` includes the opening and closing counts that the
  Markdown report shows, and a per-paragraph list.
- `rank_turbulence_audit` reports the length of the text in `target.words`. It
  used to give the number of function words.
