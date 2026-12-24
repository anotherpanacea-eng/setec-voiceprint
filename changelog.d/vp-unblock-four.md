### Changed

**Three tools that read other reports are now listed.** `adversarial_robustness_card`, `before_after_restoration` and `evidentiary_conditions_gate` move from `todo` to `heuristic`. They were held back because they could not read schema 1.0 reports, and that has been fixed. Each now has a full capability card and a handbook run record on a public-domain essay.

`confounder_audit` stays `todo`, with an updated reason: two of its inputs still read field names that current reports no longer use, and on an essay from 1788 it ranked `ai_smoothing` first. It will be listed once those are fixed.

The cards and pages state known faults. `evidentiary_conditions_gate` gave `research_grade_validation` while the register match was unavailable. `before_after_restoration` cannot check phrase survival from a current `idiolect_detector` report. No tool code changes.
