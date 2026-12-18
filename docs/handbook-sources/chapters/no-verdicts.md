# No verdicts

A score does not record how a page was written.

In the [surprisal example](surprisal_audit.html), TinyLlama gave *Federalist* No. 10 a mean of 2.949 bits. That tripped `mean_surprisal_low`. The provisional band was `typical`. The essay dates to 1787. The flag tells us something about predictability under this model. It cannot establish AI authorship.

In the [LuAR comparison](voice_fingerprint.html), the median cosine against the Hamilton baseline was 0.919 for Hamilton No. 70 and 0.916 for Madison No. 10. These are similarities between vectors for the passages chosen, in one encoder. Neither number is a probability that two pieces share an author.

## Three readings can share one problem

Imagine comparing a scene of clipped dialogue to a chapter of exposition. Sentence lengths, punctuation and vocabulary may all change with the proportion of speech. Counting them as three independent votes would miss the common confound. Try comparing dialogue with dialogue and exposition with exposition.

Report the observation, the uncertainty and the alternatives you checked. If you cannot separate a change of register from a change of style, say so. Never use these scores as a misconduct finding.

[How to read any result](reading.html) gives a way to record what you found and what you decided to do about it.
