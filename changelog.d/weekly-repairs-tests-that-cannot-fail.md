### Fixed

- Seven tests could not fail. Four checks that a threshold's provenance entry
  records its comparator class, judge and generator had been skipped on every
  run, because the fixture asked for a false positive rate of 0.01 from 15
  negatives and the test turned the refusal into a skip. They now run. Two
  confounder-audit tests and one image-conjunction test now check the result
  they describe. Tests only; no reported number changes.
