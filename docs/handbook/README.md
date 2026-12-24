# Voiceprint offline handbook (draft sources)

This folder holds the two pilot entries, their worked examples and five concept chapters for the [offline handbook](../../specs/vp-offline-handbook.md) (VP-HBK-1).

The handbook is a draft. `tools/build_handbook.py` combines these pages with the [additional sources](../handbook-sources/README.md) to generate offline HTML and a local search index. `tools/check_docs_freshness.py` checks entry coverage and validates supplied run records. See the [build instructions](../handbook-sources/README.md#read-it) and the [original pilot plan](BUILD-PLAN.md).

| Entry | Capability | Worked example |
|---|---|---|
| [Surprisal](entries/surprisal_audit.md) | `surprisal_audit` | Real TinyLlama runs on the Austen opening sentence and *Federalist* No. 10. The earlier illustrative version is kept, marked superseded. |
| [Style embeddings (LuAR)](entries/voice_fingerprint.md) | `voice_fingerprint` | Real LuAR runs on *The Federalist Papers* (public domain), in all three modes |

Concepts pages, adapted from the maintainer's signals primer with every number rechecked against the shipped code or glossary:

| Page | Covers |
|---|---|
| [Introduction and variance](concepts/01-introduction-and-variance.md) | What stylometry measures, status labels, Tier 1 variance signals |
| [Syntax, cohesion and AIC patterns](concepts/02-syntax-cohesion-and-aic-patterns.md) | Tier 2 syntactic, Tier 3 cohesion and trajectory, AIC pattern densities |
| [Surprisal and baseline comparison](concepts/03-surprisal-and-baseline-comparison.md) | Tier 4 surprisal, voice distance, drift, POV voice, mimicry |
| [Preservation, phraseology, punctuation](concepts/04-preservation-phraseology-punctuation.md) | Semantic preservation, phraseology, punctuation cadence |
| [Stance and decomposition](concepts/05-stance-and-decomposition.md) | Stance and modality, bigram-KL and repetition decomposition |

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
