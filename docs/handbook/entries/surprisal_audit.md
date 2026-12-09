<a id="surprisal_audit"></a>
# Surprisal (`surprisal_audit`)

> **Draft entry (VP-HBK-1).** Checked against setec-voiceprint `029bc444` (plugin 1.133.0). The worked example below is **illustrative**: no language model was run for it. A real run on the same public-domain text is still owed (see "Open items" at the end).

## 1. Question it answers

How predictable is this text to one particular language model, token by token, and how evenly is that predictability spread through the text?

## 2. Availability

- **Tier:** alpha candidate (planning spec, `specs/vp-offline-handbook.md`). It is not in an app build yet.
- **Card status:** `heuristic`. Card family `surprisal`, surface `smoothing_diagnosis`.
- **Compute tier:** `surprisal` (card). It runs one small causal language model, by default TinyLlama (`TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T`). Long texts are split into context-length chunks, one forward pass each. CPU works and a GPU is faster (card).
- **Install footprint,** measured on one Windows ROCm machine, 2026-12-09:

  | Part | Size |
  |---|---|
  | TinyLlama weights (cached `model.safetensors`, fp32) | 4.40 GB |
  | `torch` package folder (2.9.1, ROCm build; GPU runtime libraries may install separately and aren't counted) | 1.2 GB |
  | `transformers` package folder (5.5.4) | 97 MB |

  The card's "about 1.5 to 2 GB" covers the packages only. The default model adds about 4.4 GB more.
- **Offline:** the backend doesn't force cache-only loading today. On a machine without the cached weights, the first run tries to download them. Hermetic mode (CB-13) is the planned fix. With the weights cached, scoring runs locally.

## 3. Inputs

- **Target:** one `.txt` or `.md` file (card).
- **Optional flags:** `--model`, `--revision`, `--surprisal-dtype`, `--sliding-window`, `--window-size`, `--stride`, `--top-k`, `--json`, `--out` (card). Model aliases are listed in the scripts catalog, `plugins/setec-voiceprint/scripts/README.md`, section `surprisal_audit.py`.
- **Dtype:** `--surprisal-dtype auto` picks bf16 on a CUDA or ROCm GPU that supports it, fp16 on other CUDA or ROCm GPUs, and fp32 otherwise (CPU, Apple MPS).
- **Baseline:** none is read by the tool. The license says reading the numbers needs a user baseline: your own comparable writing, scored with the same model and revision.
- **Length:** the card sets no word floor (`length_floor_words: null`). The audit marks autocorrelation as undefined below 30 scored values. When the same signals feed `variance_audit` Tier 4, its threshold registry applies word floors of 300 (mean, SD) and 500 (lag-1 autocorrelation); the glossary prints the last one as 500 tokens.

```bash
python3 plugins/setec-voiceprint/scripts/surprisal_audit.py draft.txt --json --out audit.json
python3 plugins/setec-voiceprint/scripts/surprisal_audit.py draft.txt --sliding-window --window-size 200 --stride 100
```

## 4. Worked example (illustrative)

- **Text:** the first sentence of *Pride and Prejudice* (Jane Austen, 1813; Project Gutenberg eBook #1342, public domain):

  > It is a truth universally acknowledged, that a single man in possession of a good fortune must be in want of a wife.

  The punctuation follows the Gutenberg text; some editions put a comma after "fortune".

- **What was run:** `docs/handbook/examples/surprisal_illustrative.py`. It passes **22 hand-written values**, one per word after the first, to the real `audit_surprisal` code through its `score_fn` hook. The real backend also gives the first unit no value, because nothing comes before it.
- **The values are invented.** They show one possible pattern: a model may find a famous sentence predictable after its first few words, if the sentence was in its training data. They show nothing about what TinyLlama or any other model does with this sentence.
- **Words are not tokens.** A real run scores model tokens, and a tokenizer can split words and punctuation, so the real count and values would differ.
- **Output:** the full envelope is `docs/handbook/examples/surprisal_illustrative_austen.json`. The values are computed by the real summary code from the hand-written series.

| Reported field | Value (from invented inputs) |
|---|---|
| `mean_surprisal_bits` | 1.173 |
| `sd_surprisal_bits` | 1.793 |
| `skew` | 2.36 |
| `excess_kurtosis` | 4.82 |
| `autocorrelation.lag_1` ... `lag_10` | null (`series_too_short_for_acf: true`, 22 values < 30) |
| top surprising units | "truth" 7.4, "universally" 5.2, "is" 2.3 |
| provisional band | `indeterminate`, with flag `mean_surprisal_low` |

The envelope's `n_tokens_scored` (23) counts the hand-written values plus the unscored first word. It is not a token count for this sentence.

## 5. Reading the output

**Surprisal.** At each position the model gives a probability to every possible next token. Surprisal is minus the base-2 log of the probability it gave the token that actually came, measured in bits. A token the model rated 1 in 2 costs 1 bit, and one it rated 1 in 1,024 costs 10 bits.

The audit summarizes the series of those values:

- **Mean** (`results.summary.mean_surprisal_bits`; glossary signal `tier4.surprisal.mean`): average bits per token. Lower means the text was easier for this model to predict.
- **SD** (`sd_surprisal_bits`; glossary `tier4.surprisal.sd`): how uneven that predictability is. A low SD means the surprise is spread evenly; a high SD means predictable stretches broken by spikes.
- **Lag-1 autocorrelation** (`autocorrelation.lag_1`; glossary `tier4.surprisal.autocorrelation.lag_1`): whether a surprising token tends to follow another surprising one. Lags 2, 3, 5 and 10 are also reported.
- **Skew, excess kurtosis, position of the maximum, and the top-k most surprising tokens:** shape descriptors. The top-k list is the most useful thing to read by eye, because it points at the words that surprised the model.
- **Provisional band** (`results.band`): `smoothed`, `typical` or `indeterminate`. It takes two signals pointing the same way to leave `indeterminate`. The thresholds are fixture-derived heuristics: mean below 3.5 or SD below 1.5 bits, or lag-1 autocorrelation above 0.30, counts toward `smoothed`. The band always carries `provisional: true` and `calibration_anchor: user-baseline-required`.
- **Sliding windows** (`--sliding-window`): per-window mean, SD and lag-1 autocorrelation over token windows, to find low-surprise stretches. `sliding_window_heatmap` doesn't accept this output (card).

**Polarity.** The glossary marks mean and SD as "low = more AI-like", and lag-1 autocorrelation as "high = more AI-like". Read those arrows as the direction of smoothing. They don't mean a low number shows AI involvement (sections 6 to 8).

## 6. Failure modes

From the card's `do_not_use_when`, the license caveats and known confounds:

- **Memorization.** Text in the scoring model's training data can read as low-surprise (card: "memorization lowers surprisal"). Famous, quoted or widely copied text is the likeliest to be in that data, whoever wrote it. That a given text was in a given model's training data is usually unknown.
- **Register and genre.** The license names AI-edited prose, institutional-voice prose and formulaic genres as producing comparable patterns. Legal boilerplate, technical instructions and house style are predictable by design.
- **Topic.** How familiar a subject is to the model can move the numbers: a niche subject may read as higher-surprise, and a much-discussed one as lower.
- **Model, revision and tokenizer.** Values depend on all three, and comparisons across runs need the same model and revision (license). The model's training data may also contain AI-generated text (license).
- **Short text.** Below 30 scored values, autocorrelation is undefined, and every statistic is unstable on short inputs.
- **Comparator direction.** This repo's own 2026-05-18 polarity audit on the public MAGE 5K benchmark found the AI texts there ran **higher** surprisal mean and SD, and lower lag-1 autocorrelation, than its curated human texts. That is the reverse of the smoothing direction. The Tier 4 threshold registry keeps that finding as a per-comparator override (`compression_thresholds.py`). Which way the numbers point depends on what they are compared against.
- **Not installed.** The surprisal tier can't run without `transformers` and `torch` plus the model weights (card).

## 7. Calibration

- **Tool status (card):** `heuristic`.
- **Signal status (glossary):** `literature_anchored` for all three Tier 4 signals, provenance DivEye (Basani & Chen, TMLR 2026).
- **Threshold registry:** the Tier 4 entries for the same signal paths in `compression_thresholds.py` say `empirically_oriented`, provenance `mage_5k_polarity_audit_2026-05-18`. The glossary and the registry disagree; this entry reports both and changes neither.
- **Bands:** provisional and illustrative (card, license). No shipped threshold is load-bearing; anchored thresholds come from calibrating against your own corpus (`scripts/calibration/PROVENANCE.md`).

## 8. What it does not license

From the illustrative envelope (`examples/surprisal_illustrative_austen.json`). The block was built by the real license builder, but in a run with **no model** (`model: null`). Its first sentence describes scoring against a causal language model, which that run did not do. It stands in until a real run's envelope replaces it.

> **Reports:** Per-token surprisal series of the input against a causal language model, summarised as mean / SD / autocorrelation / skew / kurtosis / top-k surprising tokens. Surfaces *predictability uniformity*: how evenly the LM's surprise is distributed across the draft.
>
> **Does NOT report:** An AI-provenance verdict. Predictability uniformity is one signal among many; AI-edited prose, institutional-voice prose, and formulaic genres all produce comparable patterns. The audit does NOT license a claim that a draft is AI-generated based on surprisal stats alone.
>
> **Caveats:**
> - Bands are PROVISIONAL: thresholds are fixture-derived heuristics, not anchored to any labeled corpus. calibration_anchor: user-baseline-required. Users wanting load-bearing thresholds run the §6.4 fixture suite against their own baseline.
> - Surprisal values depend on tokenizer choice and model checkpoint. Comparisons across runs require the same model + revision; the backend identifier block records both for reproducibility.
> - The model's training data may have been contaminated by AI-generated web content (especially modern LMs). Older / smaller candidates (gpt2, tinyllama) are less likely to be contaminated; the operator chooses the trade-off via --model.

**Standing rule.** No Voiceprint output is an AI verdict or an authorship verdict. Predictability is a property of a text relative to one model. It doesn't say who or what wrote the text.

## 9. See also

- **Related tools:** `variance_audit` (its `--tier4` run computes the same three signals), `binoculars_audit` (a two-model discrimination surface with its own calibration step), `sliding_window_heatmap`.
- **Video:** VP-VID-1 V2, the surprisal explainer: a pilot made 2026-12-09, not yet bundled or published. Its transcript, captions and claims ledger ship with the video. This line becomes a link to the bundled transcript when the app packages the video.
- **CLI:** scripts catalog, `plugins/setec-voiceprint/scripts/README.md`, section `surprisal_audit.py`.
- **Signals:** glossary, `plugins/setec-voiceprint/references/signals-glossary.md`, section "Tier 4: Surprisal signals".

## Open items

- A real TinyLlama run on the Austen sentence, or a longer public-domain passage, to replace sections 4 and 8. It needs a model load, so it falls to the GPU seat.
- Sections 3, 6 and 7 are hand-quoted from the card and glossary at `029bc444`. The planning spec's generator would render them at build time.
- The card's install footprint leaves out the model weights.
