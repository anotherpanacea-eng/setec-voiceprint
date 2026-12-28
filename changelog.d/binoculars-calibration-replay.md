### Fixed

**`binoculars_calibrate` and `binoculars_audit` preserve the calibration settings on replay.** The POSIX example carries full-precision cutoffs, the score version used by the scored rows, model revisions when specified and the requested precision. An explicit v2 audit that falls back to v1 reports the ratio and withholds the band. Earlier examples rounded cutoffs and omitted settings. Recheck those against the saved calibration evidence before using them.
