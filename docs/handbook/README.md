# Voiceprint offline handbook (draft sources)

The Markdown sources for the stylometry handbook planned in `specs/vp-offline-handbook.md` (card VP-HBK-1). Each tool gets one entry on that spec's nine-section template. A later build step renders the entries into offline HTML for the app.

**Status:** draft. Two alpha entries exist; the generator, search index and coverage check don't yet. `BUILD-PLAN.md` explains what was built, the gaps still open and the discrepancies found.

| Entry | Capability | Worked example |
|---|---|---|
| [Surprisal](entries/surprisal_audit.md) | `surprisal_audit` | Real TinyLlama runs on the Austen opening sentence and *Federalist* No. 10. The earlier illustrative version is kept, marked superseded. |
| [Style embeddings (LuAR)](entries/voice_fingerprint.md) | `voice_fingerprint` | Real LuAR runs on *The Federalist Papers* (public domain), in all three modes |

`examples/` holds the worked-example envelopes, and the script that makes the superseded illustrative one:

```bash
python3 docs/handbook/examples/surprisal_illustrative.py
```

The script loads no model.

**Rules for entries:**
- Worked examples use public-domain or synthetic text only.
- Every number comes from a stated run, or is labelled illustrative.
- The license block is quoted from a run's envelope.
- No entry treats any output as an AI or authorship verdict.
