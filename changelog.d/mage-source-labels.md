### Fixed

- Correct MAGE import to read 0 as machine and 1 as human. Check legacy manifests against the source and rebuild reversed imports. The earlier claim of eight direction changes between EditLens and MAGE is withdrawn.
- Skip invalid MAGE labels, including booleans, fractional numbers and strings other than a trimmed single 0 or 1. If no nonempty row has a valid label, the converter exits nonzero and leaves any previous manifest intact.
