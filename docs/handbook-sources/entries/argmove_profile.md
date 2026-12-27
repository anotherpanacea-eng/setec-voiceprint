# How do stance and argument markers differ between collections?

Compare distributions across documents. A repeated marker can do different argumentative work in different contexts.

## Worked example

From the [example directory](examples.html), profile one collection, then compare two.

```bash
python3 "$scripts/argmove_profile.py" baseline --json moves.json
python3 "$scripts/argmove_profile.py" --compare baseline background --json compare.json
```

On Voiceprint 2.1.0 the script (0.1.0) included eight Hamilton papers and skipped none. For `agd.abusive_assuring_per_1k` the mean was 0.169 and the median 0.0. Read the latter as a reminder that some essays have no matches. The marker name cannot tell you whether the assurance was warranted.

The comparison put eight Hamilton papers beside eight by Madison. The widest gap was `agd.argument_marker_per_1k`, with means of 16.2 and 22.3 and a Cliff’s delta of -1.0, so every Madison paper had a higher rate than every Hamilton paper. The marker list includes “for” and “as”, which often do no arguing. The two sets also differ in subject, so the gap does not show who argues more.

Neither report supplies a claim license, so there is no evidence record for this tool.
