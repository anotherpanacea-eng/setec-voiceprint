### Fixed

- `zero_shot_provenance_read` keeps dialogue, nested quotations and literal
  field names inside quoted evidence. A quotation closes at the mark followed
  by the next field or the end of the item, so `"He said, "No," and left."`
  and `“The road was closed." WHY:` both parse. `”…”` quotes, trailing
  punctuation and `"a" and "b"` are read too.
- A quote that could close in two places, or never closes, now drops only
  that item's quotes, with a warning naming the item. The rest of the read is
  kept. Text after a closed quotation is dropped with a warning.
- A quote wrapped in two sets of marks (`"“…”"`) is now found in the target.
