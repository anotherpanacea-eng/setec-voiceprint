### Fixed

- `zero_shot_provenance_read` keeps dialogue inside quoted evidence. A
  quotation is read up to the next field name and closes at the last closing
  mark before it, so `"He said, "No," and left."`, `“He said “stop” and
  left.”`, excerpts that cut through dialogue, and `“The road was closed."
  WHY:` all parse. `”…”` quotes and trailing punctuation are read too.
- Text after a quotation's closing mark (`"Stop," he said.`) is named in a
  warning. A quotation that never closes, with no closing mark later in the
  item, is read up to the next field, with a warning.
- A quotation whose end is unclear (a field name comes before any closing
  mark, and a closing mark follows later) is no longer guessed at: it and any
  later quote in the same observation are left out of the quote check, with a
  warning, so part of an invented quote can't be reported as found.
- The quote check strips curly marks (`“”‘’`) at fragment edges as well as
  straight ones, so `‘the keeper laughed’` is found in the target.
