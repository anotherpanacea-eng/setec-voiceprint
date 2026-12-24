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
  “stop” and left.”`) and mixed quote styles still parse. On 59 real
  answers from three readers on non-fiction texts, 7 of 1,190 observations
  were refused, all sound quotes that begin or end with dialogue; fiction,
  interviews and other dialogue-heavy targets may lose more.
- A single-quoted QUOTE (`‘the keeper laughed’`) is read when it closes with
  a single mark, and its observation is refused when it does not.
- The quote check treats every quotation-mark style as equal and ignores a
  backslash before a mark, so a reader's `\"stop\"` or `'court.'` is found
  where the target has `"stop"` or `"court."`; on the 59 real answers this
  turned 8 false "not found" verdicts into correct ones and changed no other.
  It trims only double marks at fragment edges, so a word's own apostrophe
  stays (`’tis` is no longer found inside "artist"), and a fragment that is
  only an ellipsis no longer matches every target.
- The warning about missing quotes counts only the quotes checked.
