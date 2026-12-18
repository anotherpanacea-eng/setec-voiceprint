### Fixed

- `zero_shot_provenance_read` keeps dialogue and literal field names inside
  quoted evidence. A quotation closes at the first closing mark followed by
  the next field or the end of the item, so `"He said, "No," and left."`,
  excerpts that cut through dialogue, and `“The road was closed." WHY:` all
  parse. `”…”` quotes and trailing punctuation are read too.
- A quotation that closes before other text (`"Stop," he said.`) is checked
  up to its closing mark, and the text after it is named in a warning. A
  quotation that never closes is read up to the next field, with a warning.
  Every cited quote still reaches the quote check, and the read is no longer
  refused over quote marks.
- The quote check strips curly marks (`“”‘’`) at fragment edges as well as
  straight ones, so `‘the keeper laughed’` is found in the target.
