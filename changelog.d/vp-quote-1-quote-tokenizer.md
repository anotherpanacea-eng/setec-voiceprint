### Fixed

- `zero_shot_provenance_read` keeps nested quotations and literal field names
  inside quoted evidence. It rejects ambiguous or unfinished quotations before
  they can absorb the next field.
