# VP-HBK-1 build plan: first handbook entries

> Which existing sources are sound, which gaps to fill first, and what this first build does and does not do. It follows `specs/vp-offline-handbook.md` (the planning spec) and does not change it.

- **Card:** VP-HBK-1. Companion card VP-VID-1 (`specs/vp-explainer-videos.md`).
- **Owner instruction, Dec 9:** start with the existing handbook material, keep the sound entries, fill the gaps, and flag private-primer passages before any public reuse.
- **Base:** setec-voiceprint `origin/main` at `029bc444`, plugin version 1.133.0.

## What "the existing handbook" is today

There is no `docs/handbook/` yet. The handbook material that exists is spread over four public sources and one private one:

| Source | State for the alpha entries | Kept as |
|---|---|---|
| Capability cards `surprisal_audit`, `voice_fingerprint`, `cosine_explanation` | Sound. Purpose, `use_when`, `do_not_use_when` and inputs match the surface code at this base. Two footprint notes are wrong or incomplete (see "Discrepancies"). | Authoritative for each entry's tool metadata, quoted not retyped |
| Signals glossary, Tier 4 section | Sound for the three surprisal signals' paths and definitions. Their status reads `literature_anchored` (DivEye), while the Tier 4 threshold registry that uses the same paths says `empirically_oriented` (see "Discrepancies"). There is no signal row for the LuAR cosine; the glossary mentions it only inside the `embedding_attribution` note. | The signal index for surprisal. LuAR's signal row is a gap. |
| Scripts catalog, `surprisal_audit.py` section | Mostly sound. Two claims conflict with the code (see "Discrepancies"). There is no `voice_fingerprint.py` section. | Linked for CLI detail |
| Claim-license builders in the surface code | Sound. They are the only source for section 8. | Quoted verbatim from a run's envelope |
| The maintainer's private primer | Partial. It has surprisal teaching prose and no LuAR section. Several passages can't be reused as they stand. | Not reused. The passage-by-passage flag list is kept outside the repo, because it quotes private text. |

## Gap list, alpha first

Alpha candidates are LuAR, surprisal and LAPD (the planning spec's tier table and VP-APP-1).

1. **`surprisal_audit` entry.** Built here. Written fresh from the card, glossary, code and public literature.
2. **`voice_fingerprint` (LuAR) entry.** Built here. Its worked example is a real LuAR run on public-domain Federalist papers, made by the VP-APP-1 prototype on 2026-12-09 at this same base commit.
3. **LAPD.** Not built. It is not a registered capability, so the planning spec gives it no entry until VP-APP-1 registers it.
4. **`cosine_explanation`.** Next. It is the LuAR companion the alpha tier names. It needs a worked example that runs the named-feature side by side on real text, which needs LuAR again; the precomputed `--inputs-json` path labels itself non-production, so it suits an illustration only.
5. **The two chapters** the alpha tier names: "How to read any result" and "No verdicts". Next after `cosine_explanation`.
6. **Signal-index rows for LuAR** (`authorship_embedding` cosine distribution) in the glossary. That file is under another session's custody today, so this build only records the gap.
7. **Everything else** in the in-set, by the planning spec's coverage rule, after alpha.

## How these two entries meet the template, and where they fall short

- Every entry follows the nine sections in order.
- **Section 4 (worked example).** The template asks for real output from a stated version.
  - LuAR meets it. The VP-APP-1 prototype ran `voice_fingerprint.py` for real on 2026-12-09: base commit `029bc444` (`voice_fingerprint` unchanged on that branch), model `rrivera1849/LUAR-MUD`, two-corpus mode, `cuda:0`, Hugging Face offline mode. The input was Federalist No. 70 against eight other Hamilton papers. The entry ships that run's envelope unedited as `examples/voice_fingerprint_federalist_hamilton70.json` and quotes from it.
  - Surprisal does not yet. This build loads no model, and no saved TinyLlama run on public text exists in the repo or on the build machine. The entry runs the real `surprisal_audit` summary code on a per-word series that is **illustrative**: written by hand to show a pattern, not produced by any model. The entry labels it that way where it appears. A real TinyLlama run on the same public-domain text is owed, and the entry says so.
- **Section 8 (license).** LuAR meets it for `two_corpus` mode only: the block is quoted verbatim from the real run's envelope. The entry also documents `single` and `n_way` modes, and the template asks for a quoted run for each, so those stay open. Surprisal does not yet. Its block comes from the real license builder, but inside the illustrative envelope, and it is labelled that way. That text describes scoring against a causal LM, which this run did not do. Its `comparison_set` shows `model: null` and an `n_tokens_scored` of 23 that counts hand-written values plus the unscored first word, not tokens. Section 8 stays open until a real run replaces it.
- **Sections 3, 6 (in part) and 7** quote the card and glossary by hand for now. The planning spec renders them from the card and glossary at build time; that generator and the freshness check are not part of this build, so the requirement stays open.
- **Section 2's footprint** comes from measured package and model sizes, as the planning spec asks.
- **Footprints** were measured on Code-PC (Windows, ROCm) and are labelled as one machine's figures.

## Discrepancies found (reported, not fixed here)

- `surprisal_audit` card: the `do_not_use_when` footprint, "about 1.5 to 2 GB" for transformers and torch, leaves out the default model's weights. TinyLlama's cached safetensors file is 4.40 GB (fp32) on Code-PC.
- `voice_fingerprint` card: `cost_note` says the encoder is "~0.5–1.4 GB". The cached LUAR-MUD `model.safetensors` is 330 MB. The range may be meant to cover the other encoders. Worth a check by the card's owner.
- Scripts catalog, `surprisal_audit.py`: "Aliases without a local cache trigger an offline-mode error rather than a silent download." The backend sets no offline flag; the card's "weights download on first use" matches the code. CB-13 (hermetic mode) is the work that would make the catalog's sentence true.
- Scripts catalog, `surprisal_audit.py`: `--surprisal-dtype auto` is described as "CUDA bf16". The backend picks bf16 only when the GPU supports it, and fp16 on other CUDA devices.
- Length floors live in three layers. The glossary prints 300 words for mean and SD, and 500 **tokens** for lag-1 ACF. The Tier 4 threshold registry (`compression_thresholds.py`) applies 300 and 500 as word floors inside `variance_audit`. Standalone `surprisal_audit` applies no word floor (the card's `length_floor_words` is null); it only marks autocorrelation undefined below 30 scored values. The entry states each layer.
- Status: the card calls the tool `heuristic`. The glossary calls the three signals `literature_anchored` (DivEye), while the threshold registry entries for the same paths say `empirically_oriented`, with provenance from this repo's 2026-05-18 MAGE 5K polarity audit. That audit found the AI-detection direction against a curated-human comparator runs opposite to the smoothing default. The entry shows the card's and glossary's statuses, as the planning spec asks, and reports the registry's.
- `voice_fingerprint` card: both directory flags are listed as optional, but `--impostor-dir` without `--baseline-dir` is an error (n-way mode needs a candidate). The entry states the dependency.
- The scripts catalog has no `voice_fingerprint.py` section.

## Not in this build

No model loads, no generator or search index, no edits to cards, glossary or scripts catalog, no publication.
