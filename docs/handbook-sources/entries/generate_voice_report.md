# How can I read a profile and drift analysis together?

Trace each observation back to its input report. Shared source passages make the summaries dependent.

## Worked example

Run the command on the [Hamilton profile](voice_profile.html) page and save its full JSON as `profile.json`. With Voiceprint 1.133.0 the draft report summarized eight files and 17,168 words. It left eight interpretation markers. Every row in the stable-feature tables displayed a question mark in place of the feature name, so the report could not say which features were stable. Look the names up in `profile.json`. This Markdown output supplied no structured claim license.

```bash
python3 "$scripts/generate_voice_report.py" --voice-profile profile.json --author-name Hamilton --corpus-label Federalist --register policy_advocacy --out profile.md --allow-public-output
```
