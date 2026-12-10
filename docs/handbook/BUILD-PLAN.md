# VP-HBK-1 build plan: first handbook entries

> Which existing sources are sound, which gaps to fill first, and what this first build does and does not do. It follows `specs/vp-offline-handbook.md` (the planning spec) and does not change it.

- **Card:** VP-HBK-1. Companion card VP-VID-1 (`specs/vp-explainer-videos.md`).
- **Owner instruction, Dec 9:** start with the existing handbook material, keep the sound entries, fill the gaps, and flag private-primer passages before any public reuse.
- **Owner ruling, Dec 9 (later):** reuse the primer broadly as the handbook's foundation, after checking it for private-corpus material and fixing the flagged factual problems.
- **Base:** setec-voiceprint `origin/main` at `029bc444`, plugin version 1.133.0.

## What "the existing handbook" is today

Before this card there was no `docs/handbook/`. The handbook material that existed was spread over four public sources and one private one:

| Source | State for the alpha entries | Kept as |
|---|---|---|
| Capability cards `surprisal_audit`, `voice_fingerprint`, `cosine_explanation` | Sound. Purpose, `use_when`, `do_not_use_when` and inputs match the surface code at this base. Two footprint notes are wrong or incomplete (see "Discrepancies"). | Authoritative for each entry's tool metadata, quoted not retyped |
| Signals glossary, Tier 4 section | Sound for the three surprisal signals' paths and definitions. Their status reads `literature_anchored` (DivEye), while the Tier 4 threshold registry that uses the same paths says `empirically_oriented` (see "Discrepancies"). There is no signal row for the LuAR cosine; the glossary mentions it only inside the `embedding_attribution` note. | The signal index for surprisal. LuAR's signal row is a gap. |
| Scripts catalog, `surprisal_audit.py` section | Mostly sound. Two claims conflict with the code (see "Discrepancies"). There is no `voice_fingerprint.py` section. | Linked for CLI detail |
| Claim-license builders in the surface code | Sound. They are the only source for section 8. | Quoted verbatim from a run's envelope |
| The maintainer's private primer | Long-form teaching prose for most signal families, with no LuAR section. After the owner's reuse ruling, it was checked for private-corpus material and the few passages that drew on it were dropped. | Adapted into the five `concepts/` pages. Every number was rechecked against the code or glossary. Detector framing, unsourced illustrative numbers, "partial AI involvement" readings, maintainer-only pointers and revision advice were removed. The exclusion list is kept outside the repo. |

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
  - Surprisal now meets it too. The first build loaded no model and used an illustrative, hand-written series. A follow-up on 2026-12-09 made real TinyLlama runs: on the Austen sentence, and on Federalist No. 10 for a longer passage. The entry shows them and keeps the illustrative version, marked superseded, with what the real run changed. The main correction: the first word is scored, because the tokenizer prepends a start token.
- **Section 8 (license).** Both entries now meet it. LuAR quotes the `two_corpus` run's block, and real `single` and `n_way` runs (2026-12-09) produced the same text apart from the `mode` field; all three envelopes ship. Surprisal quotes the real Federalist No. 10 run.
- **Sections 3, 6 (in part) and 7** quote the card and glossary by hand for now. The planning spec renders them from the card and glossary at build time; that generator and the freshness check are not part of this build, so the requirement stays open.
- **Section 2's footprint** comes from measured package and model sizes, as the planning spec asks.
- **Footprints** were measured on Code-PC (Windows, ROCm) and are labelled as one machine's figures.

## Concepts pages

`concepts/01` to `concepts/05` carry the signal-level teaching: an introduction, then one page per signal family group. They map to the planning spec's concepts material, not to the nine-section tool template; the tool entries link to them. Each signal keeps its metadata line from the glossary, the shipped threshold where one exists, and a statement where the glossary and the code disagree.

## Discrepancies found (reported, not fixed here)

- `surprisal_audit` card: the `do_not_use_when` footprint, "about 1.5 to 2 GB" for transformers and torch, leaves out the default model's weights. TinyLlama's cached safetensors file is 4.40 GB (fp32) on Code-PC.
- `voice_fingerprint` card: `cost_note` says the encoder is "~0.5–1.4 GB". The cached LUAR-MUD `model.safetensors` is 330 MB. The range may be meant to cover the other encoders. Worth a check by the card's owner.
- Scripts catalog, `surprisal_audit.py`: "Aliases without a local cache trigger an offline-mode error rather than a silent download." The backend sets no offline flag; the card's "weights download on first use" matches the code. CB-13 (hermetic mode) is the work that would make the catalog's sentence true.
- Scripts catalog, `surprisal_audit.py`: `--surprisal-dtype auto` is described as "CUDA bf16". The backend picks bf16 only when the GPU supports it, and fp16 on other CUDA devices.
- Length floors live in three layers. The glossary prints 300 words for mean and SD, and 500 **tokens** for lag-1 ACF. The Tier 4 threshold registry (`compression_thresholds.py`) applies 300 and 500 as word floors inside `variance_audit`. Standalone `surprisal_audit` applies no word floor (the card's `length_floor_words` is null); it only marks autocorrelation undefined below 30 scored values. The entry states each layer.
- Status: the card calls the tool `heuristic`. The glossary calls the three signals `literature_anchored` (DivEye), while the threshold registry entries for the same paths say `empirically_oriented`, with provenance from this repo's 2026-05-18 MAGE 5K polarity audit. That audit found the AI-detection direction against a curated-human comparator runs opposite to the smoothing default. The entry shows the card's and glossary's statuses, as the planning spec asks, and reports the registry's.
- `voice_fingerprint` card: both directory flags are listed as optional, but `--impostor-dir` without `--baseline-dir` is an error (n-way mode needs a candidate). The entry states the dependency.
- The scripts catalog has no `voice_fingerprint.py` section.
- Found while adapting the concepts pages (each is also stated on the page concerned):
  - the glossary's status table adds up to 104, against its stated 105;
  - `comma_period_share`: the glossary formula ((periods + semicolons) over (periods + semicolons + commas)) and the code's quantity ((commas + periods) over all seven marks) are different measures;
  - `adjacent_cosine.mean`: the glossary says up-polarity and `heuristic`; the registry has 0.60 less-than, `empirically_oriented`, MAGE provenance;
  - length floors differ between the glossary (stated in tokens or sentences) and the registry (word counts, checked against `n_words`) for `sentence_length_sd` (200 tokens vs 5000 words), `mdd_sd` (200 tokens vs 300 words) and the adjacent-cosine signals;
  - per-1,000 units: several glossary rows say tokens where the code divides by words (stance, interruption grammar, AIC-7);
  - `pos_bigram_entropy`: the glossary's "typically 7-9 bits" exceeds the maximum (about 8.17 bits) for the 17 coarse tags the code uses;
  - professional parallel stack: glossary "2+ adjacent paragraphs", code requires 3 or more;
  - phraseology list sizes: slot frames 12 in code vs about 20 in the glossary; stance frames 7 vs about 8;
  - mimicry survival rate is a fraction of distinct phrases (at most 1) in code; the default cutoff is 0.6;
  - Burrows Delta: the glossary describes a Euclidean or Mahalanobis-style norm; the code averages absolute z-scores and skips zero-SD features;
  - POV voice-collapse verdict: the glossary describes a Boolean per pair; the code emits a sparse list of rows for pairs strictly under the threshold;
  - punctuation bigrams: the glossary says all adjacent pairs; the code counts only the leading pair of each punctuation run.

## Not in this build

No generator or search index, no edits to cards, glossary or scripts catalog, and no publication. The only model loads were the 2026-12-09 follow-up runs that produced the worked examples (TinyLlama and LuAR, on cached weights in offline mode).
