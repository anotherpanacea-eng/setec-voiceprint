### Fixed

- `zero_shot_provenance_read` no longer guesses where a quoted passage ends.
  The answer format uses the same marks and field names for quoted text and
  for structure, so a quotation holding a field name or dialogue could be
  cut short and part of an invented quote reported as found. An observation
  is now read only when its fields follow the prompt's order (LEANS or
  POINTS TO, STRENGTH, one or more QUOTEs, WHY), each but QUOTE at most
  once, and every QUOTE is one quotation whose inner marks pair up. Any
  other observation is refused whole, metadata included: it is marked
  `refused`, left out of the quote check, and named in a warning. Dialogue
  copied inside a cited passage (`"He said, "No," and left."`, `“He said
  “stop” and left.”`) and mixed quote styles still parse.
- The quote check strips curly marks (`“”‘’`) at fragment edges as well as
  straight ones, so `‘the keeper laughed’` is found in the target.
