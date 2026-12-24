# How can I read a profile and drift analysis together?

Trace each observation back to its input report. Shared source passages make the summaries dependent.

## Worked example

Use the public [Hamilton profile](voice_profile.html) as `profile.json`. With Voiceprint 1.133.0 the draft report summarized eight files and 17,168 words. It left eight interpretation markers. The character-trigram rows displayed question marks in place of feature names, so those rows could not identify particular trigrams. This Markdown output supplied no structured claim license.

```bash
python3 "$scripts/generate_voice_report.py" --voice-profile profile.json --author-name Hamilton --corpus-label Federalist --register policy_advocacy --out profile.md --allow-public-output
```
