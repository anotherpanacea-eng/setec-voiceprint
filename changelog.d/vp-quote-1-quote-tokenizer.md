### Fixed

- `zero_shot_provenance_read` no longer guesses where a quoted passage ends.
  The answer format uses the same marks and field names for quoted text and
  for structure, so a quotation holding a field name or dialogue could be
  cut short and part of an invented quote reported as found. Now every field
  name in an answer is structure. If the target itself contains a field
  name (LEANS:, POINTS TO:, STRENGTH:, QUOTE:, WHY:), the line that starts an
  observation or idea, a REASONING line or a PART 2 line, the quote check is
  skipped for that read with a warning; the reader's stated answer still
  stands. The parser and the target check share one set of patterns.
- An observation is read only when its fields follow the prompt's order
  (LEANS or POINTS TO, STRENGTH, one or more QUOTEs, WHY), each but QUOTE at
  most once, so a field name invented inside a quote cannot set LEANS,
  STRENGTH or WHY. Any other observation is refused whole, left out of the
  quote check, and named in a warning.
- A quote counts as found when its words occur in the target as an unbroken
  run, in order (fragments split at an ellipsis must also come in order).
  Quotation marks, apostrophes and backslashes are removed from both sides
  the same way before splitting into words, so mark style and escapes do not
  matter, and `’tis` is not found inside "artist" or "Tissue". A quote with
  no words left (an ellipsis alone) is not checked and not counted.
- Known limits: a reader that invents `QUOTE:` inside a quotation splits it,
  and each real piece counts as found; punctuation is not compared, so "its"
  and "it's" match; a one-word quote of a common word is found easily; a
  quote cut in the middle of a word is not found.
- On 60 real answers from three readers on non-fiction texts (59 readable),
  this read every observation (the earlier strict design refused 7 of
  1,190, all sound quotes that begin or end with dialogue) and found 2,168
  of 2,170 quotes checked; every verdict outside those 7 observations was
  unchanged.
- The warning about missing quotes counts only the quotes checked.
