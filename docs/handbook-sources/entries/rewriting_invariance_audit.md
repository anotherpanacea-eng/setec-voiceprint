# How much survives a particular rewriting instruction?

Read the actual rewrite alongside the source. A conservative instruction or a refusal can yield very little change, and a summary can yield a great deal.

## Worked example

The command itself calls a paid API. The script also accepts a rewriting function from Python, and this run passed it a model on the local machine. The steps are in the [reproduction chapter](examples.html), and the three rewrites are in `rewrites/` in the samples.

Llama 3.2 3B Instruct rewrote the opening of Federalist No. 70 (667 words) three times. On Voiceprint 2.1.0 the script (1.0) reported a mean edit distance of 0.937 and a mean token-overlap distance of 0.688.

The number needs two cautions.

- The model did not follow the instruction to keep the length. The rewrites have 315, 333 and 389 words, so much of the distance is missing text.
- The edit distance uses a default setting in Python’s `difflib` that ignores common characters in texts of 200 characters or more. With that setting off, the same three rewrites score 0.51, 0.50 and 0.73 instead of 0.95, 0.90 and 0.96.

The claim license below warns that each trial is a billed call. That applies to the command’s own API route, not to this run.
