# Which register family best matches the available features?

Compare the proposed family with the declared one. A short-text refusal leaves the register unresolved.

## Worked example

This is a library call. With [Hamilton No. 70](examples.html) as `essay.txt`, Voiceprint 1.133.0 returned `first_person_essay` and a confidence score of 0.8875. A heuristic match can differ from the cataloguer’s description of a political essay. The return value has no claim license.

```python
from pathlib import Path
from register_classifier import classify_register
print(classify_register(Path("essay.txt").read_text(encoding="utf-8")))
```

Put the scripts directory on the Python import path first.
