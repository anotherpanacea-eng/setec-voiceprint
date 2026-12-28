### Fixed

- `binoculars_calibrate.py` checks explicit MAGE source labels against
  the imported status and operator class settings before subsampling,
  scoring or reusing a checkpoint. For reversed imports, check the source
  and rebuild the manifest using 0 for machine and 1 for human. Duplicate
  JSON keys and malformed rows now stop calibration with a line number.
