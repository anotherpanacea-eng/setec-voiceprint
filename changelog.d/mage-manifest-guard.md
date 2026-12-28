### Fixed

- Reject explicit MAGE labels that are invalid or contradict the imported class. Check all supplied rows before calibration, including on cache hits. A failed manifest or fingerprint check stops cache reuse. Check source labels before interpreting a polarity warning.
