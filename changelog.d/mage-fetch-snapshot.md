### Fixed

- `fetch_mage.py` now verifies the selected files against a single Hub
  revision before publishing them together. Its notice records the license
  check without asserting redistribution rights. Existing nonempty folders
  are protected, including with `--refresh`. Use `--snapshot-name second`
  to fetch into a fresh `mage-second` directory beside the original.
