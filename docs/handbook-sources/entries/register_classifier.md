# Which register family best matches the available features?

Compare the proposed family with the declared one. A short-text refusal leaves the register unresolved.

## Worked example

This is a library call. Put the scripts directory on the Python import path first. The inputs are in the [example directory](examples.html).

```python
from pathlib import Path
from register_classifier import classify_register, register_match
for name in ("essay.txt", "other.txt", "hours.txt"):
    print(name, classify_register(Path(name).read_text(encoding="utf-8")))
print(register_match("first_person_essay", ["policy_advocacy"] * 8))
```

On Voiceprint 2.1.0 both Federalist papers came back as `first_person_essay`, No. 70 with a score of 0.8875 and No. 10 with 0.7941. The library passage has 63 words, under the floor of 100, so the answer was `unknown` with the refusal reason `short_text`.

The last line compares that proposed family with eight papers catalogued as policy advocacy. It reported a `mismatch`, because `policy_advocacy` belongs to the family `formal_legal_policy`. A heuristic match can differ from the cataloguer’s description of a political essay. The scores are not probabilities.

The return values carry no claim license, so there is no evidence record for this tool.
