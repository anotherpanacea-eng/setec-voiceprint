# How can I read a profile and drift analysis together?

Trace each observation back to its input report. Shared source passages make the summaries dependent.

## Worked example

Save the full JSON of the [Hamilton profile](voice_profile.html) as `profile.json` and of the [idiolect run](idiolect_detector.html) as `idiolect.json`.

```bash
python3 "$scripts/generate_voice_report.py" --voice-profile profile.json --idiolect-n1 idiolect.json --author-name Hamilton --corpus-label Federalist --register policy_advocacy --out profile.md --allow-public-output
```

On Voiceprint 2.1.0 the draft report (script 1.0) summarized eight files and 17,168 words and left ten interpretation markers for a person to fill in. Check two things before using it.

- Every row in the stable-feature tables shows a question mark in place of the feature name, so the report cannot say which features were stable. Look the names up in `profile.json`.
- The vocabulary section says the phrases were compared with “general English (NLTK Brown reference corpus)”. That sentence is fixed text. This run compared Hamilton with eight Madison papers.

The output is Markdown with no structured claim license, so there is no evidence record for this tool.
