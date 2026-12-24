# Which alternative explanations would complicate a comparison?

**In the example the top-ranked explanation is false.** The text is Federalist No. 70, which Hamilton wrote in 1788. The command said so with `--ai-status pre_ai_human`, and the tool still ranked `ai_smoothing` first. That flag adds a caveat to the claim license and does not change the ranking.

The ranking counts how many signals point the way each explanation predicts, with half credit where an explanation expects no particular direction. It is not a probability, and the top row is not an answer. Missing information about genre or language background leaves the alternative open.

**The missing-evidence list in the example is also wrong.** It says that no voice-distance comparison and no discourse report were provided. Both were. A signal in its middle range gets the same note as a report that was never supplied. Check `inputs_used` before acting on that list. It shows only that a file was passed, not that the file held usable values.

Two inputs have no effect with current reports: the part-of-speech divergence in a variance report, and the whole AIC pattern report. The tool looks for them under names those reports do not use.
