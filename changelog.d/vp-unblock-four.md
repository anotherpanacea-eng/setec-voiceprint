### Changed

**Four tools that read other reports are now listed.** `adversarial_robustness_card`, `before_after_restoration`, `confounder_audit` and `evidentiary_conditions_gate` move from `todo` to `heuristic`. They were held back because they could not read schema 1.0 reports, and that has been fixed. Each now has a full capability card and a handbook run record on a public-domain essay.

The cards and pages state known faults. `confounder_audit` ranked `ai_smoothing` first for an essay from 1788, reports some supplied evidence as missing, and does not pick up the part-of-speech divergence or AIC pattern values in current reports. `evidentiary_conditions_gate` gave `research_grade_validation` while the register match was unavailable. `before_after_restoration` cannot check phrase survival from a current `idiolect_detector` report. No tool code changes.
