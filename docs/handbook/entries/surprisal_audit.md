<a id="surprisal_audit"></a>
# Surprisal (`surprisal_audit`)

> **Draft entry (VP-HBK-1).** Checked against setec-voiceprint `029bc444` (plugin 1.133.0). The worked examples are real TinyLlama runs made on 2026-12-09. The first draft of this entry used an illustrative example with hand-written values; it is kept below, marked superseded, with what the real run changed.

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
- **Length:** the card sets no word floor (`length_floor_words: null`). The audit marks autocorrelation as undefined below 30 scored values. When the same signals feed `variance_audit` Tier 4, its threshold registry applies word floors of 300 (mean, SD) and 500 (lag-1 autocorrelation).

```bash
python3 plugins/setec-voiceprint/scripts/surprisal_audit.py draft.txt --json --out audit.json
python3 plugins/setec-voiceprint/scripts/surprisal_audit.py draft.txt --sliding-window --window-size 200 --stride 100
```

## 4. Worked example (real runs, 2026-12-09)

**The run:**
- Command: `surprisal_audit.py <file> --revision 59f6f375b26bde864a6ca194a9a3044570490064 --surprisal-dtype fp32 --json`, with `--top-k 30` for the short sentence and `--top-k 10 --sliding-window` for the long passage.
- Model: default `tinyllama` (`TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T`), loaded fp32 from cached weights with `HF_HUB_OFFLINE=1`.
- Device: a ROCm GPU. The backend picks the GPU when one is available, but the envelope doesn't record the device.
- The envelopes are shipped unedited in `docs/handbook/examples/`.

**Reading note.** In these envelopes `target.words` holds the `n_tokens_scored` counter, not a word count: 28 for a 23-word sentence. That counter is `series_length` plus one, added mechanically: 27 values for Austen. For a text that fits in one model context, as here, it equals the number of input tokens including the start token. For a longer text it does not (see 4b).

### 4a. A short, famous sentence

- **Text:** the first sentence of *Pride and Prejudice* (Jane Austen, first published 1813; Project Gutenberg eBook #1342, public domain), saved with no trailing newline:

  > It is a truth universally acknowledged, that a single man in possession of a good fortune must be in want of a wife.

  The punctuation follows the Gutenberg text; some editions put a comma after "fortune".
- **Output:** `examples/surprisal_tinyllama_austen_opening.json`. TinyLlama's tokenizer turns the sentence into 27 scored tokens; a start token is prepended, so even "It" gets a value. Each token's surprisal, in bits, from the envelope's top-k list (k = 30 covers them all):

  | It | is | a | truth | univers | ally | acknowled | ged | , | that | a | single | man | in |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|---|
  | 17.12 | 2.42 | 2.59 | 10.69 | 1.14 | 0.00 | 0.09 | 0.00 | 2.57 | 0.07 | 0.24 | 0.64 | 0.49 | 0.08 |

  | possession | of | a | good | fortune | must | be | in | want | of | a | wife | . |
  |---|---|---|---|---|---|---|---|---|---|---|---|---|
  | 0.04 | 0.01 | 0.08 | 0.28 | 0.49 | 1.70 | 0.02 | 0.01 | 0.02 | 0.01 | 0.03 | 0.12 | 0.38 |

  | Reported field | Value |
  |---|---|
  | `mean_surprisal_bits` | 1.531 |
  | `sd_surprisal_bits` | 3.766 |
  | `skew` / `excess_kurtosis` | 3.12 / 9.19 |
  | `autocorrelation.lag_1` ... `lag_10` | null (`series_too_short_for_acf: true`, 27 values < 30) |
  | provisional band | `indeterminate`, flag `mean_surprisal_low` |

- **What it shows:**
  - The opening word and "truth" are surprising.
  - After "truth", 20 of the next 23 tokens cost under 1 bit, and most cost under a tenth of one. A sentence written in 1813 reads to this model as almost fully predictable once it is under way.
  - One possible reason is that the sentence is famous and may appear in the model's training text. This run can't show that, or say why any one token spikes. It shows the kind of pattern the memorization caveat describes.
  - After "truth", the largest values are the comma after "acknowledged" (2.57 bits) and "must" (1.70 bits), which is where some editions have a comma.

### 4b. A longer passage

- **Text:** *The Federalist* No. 10 (Madison, 1787), the copy tracked in this repo at `plugins/setec-voiceprint/scripts/test_data/federalist_oracle/10_madison_federalist_10.txt`. It includes the paper's heading lines.
- **Output:** `examples/surprisal_tinyllama_federalist10.json`.

| Reported field | Value |
|---|---|
| scored values (`series_length`) | 4,340 (`n_tokens_scored` reads 4,341: the audit adds one to the series length mechanically, so it is not the input's token count here; see the note below the table) |
| `mean_surprisal_bits` | 2.949 |
| `sd_surprisal_bits` | 3.377 |
| `autocorrelation.lag_1` | -0.056 (the other reported lags, 2, 3, 5 and 10, run from -0.014 to 0.028) |
| `skew` / `excess_kurtosis` | 1.43 / 1.70 |
| top surprising tokens | "CA" (start of "CAUSES", printed in capitals) 19.95; the heading's "No" 18.55; "centre" 18.42; "conven" 17.27 |
| sliding windows (200 tokens, stride 100) | 43 windows, the last one 140 values long; window means range from 1.89 to 3.73 bits |
| provisional band | `typical`, flag `mean_surprisal_low` |

**Why 4,341 is not the token count.** TinyLlama's context is 2,048 positions, so the backend scored this text in three back-to-back chunks with no overlap. Within each chunk the first token has nothing before it, so it gets no surprisal value. The input was therefore 4,343 tokens (including the start token), giving 2,047 + 2,047 + 246 = 4,340 values, and each chunk restarts without the text before it.

**What it shows.** An eighteenth-century human text trips the low-mean flag: its mean of 2.95 bits is under the provisional 3.5-bit line. The band still comes out `typical`, because the SD (above 2.5) and the lag-1 autocorrelation (under 0.10) both point the other way. A provisional flag on human writing is why the band asks for two agreeing signals before it leaves `indeterminate`, and why reading any band needs a user baseline. The top tokens are mostly typography and spelling (capitals, a heading, British "centre"), so they point at the text's surface, not its author.

### 4c. Superseded: the first draft's illustrative example

The first version of this entry, made before any model run, used **22 hand-written values**, one per word after the first. They were run through the real summary code with `examples/surprisal_illustrative.py` (envelope `examples/surprisal_illustrative_austen.json`), and gave a mean of 1.173 bits, an SD of 1.793 and an `indeterminate` band. They are kept for the record.

What the real run changed:
- **Tokens:** the model scores 27 tokens, not 23 words. It splits "universally" and "acknowledged", and scores the comma and the full stop.
- **The first word:** the illustration assumed the first word gets no value. TinyLlama's tokenizer prepends a start token, so "It" is scored, at 17.1 bits, the highest value in the sentence.
- **The numbers:** the real tail is far flatter than the invented one (most values near 0), and the SD is about twice as large (3.77 against 1.79), because of the two big spikes. The illustration guessed high values on "truth" and "universally" before the values fell. The real run puts the spikes on "It" and "truth", and "universally" is already low (1.14 and 0.00 for its two tokens).

## 5. Reading the output

**Surprisal.** At each position the model gives a probability to every possible next token. Surprisal is minus the base-2 log of the probability it gave the token that actually came, measured in bits. A token the model rated 1 in 2 costs 1 bit, and one it rated 1 in 1,024 costs 10 bits.

The audit summarizes the series of those values:

- **Mean** (`results.summary.mean_surprisal_bits`; glossary signal `tier4.surprisal.mean`): average bits per token. Lower means the text was easier for this model to predict.
- **SD** (`sd_surprisal_bits`; glossary `tier4.surprisal.sd`): how uneven that predictability is. A low SD means the surprise is spread evenly; a high SD means predictable stretches broken by spikes.
- **Lag-1 autocorrelation** (`autocorrelation.lag_1`; glossary `tier4.surprisal.autocorrelation.lag_1`): whether a surprising token tends to follow another surprising one. Lags 2, 3, 5 and 10 are also reported.
- **Skew, excess kurtosis, position of the maximum, and the top-k most surprising tokens:** shape descriptors. The top-k list is the most useful thing to read by eye, because it points at the words that surprised the model.
- **Provisional band** (`results.band`): `smoothed`, `typical` or `indeterminate`. It takes two signals pointing the same way to leave `indeterminate`. The thresholds are fixture-derived heuristics: mean below 3.5 or SD below 1.5 bits, or lag-1 autocorrelation above 0.30, counts toward `smoothed`. The band always carries `provisional: true` and `calibration_anchor: user-baseline-required`.
- **Sliding windows** (`--sliding-window`): per-window mean, SD and lag-1 autocorrelation over token windows, to find low-surprise stretches. `sliding_window_heatmap` doesn't accept this output (card).

**Polarity.** The glossary describes smoothing as lower mean surprisal, lower SD and higher lag-1 autocorrelation. The MAGE comparison reverses all three directions. Compare similar writing in the same register using the same model and revision. These shifts cannot establish AI involvement.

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
- **Threshold registry:** the Tier 4 entries for the same signal paths in `compression_thresholds.py` say `empirically_oriented`, provenance `mage_5k_polarity_audit_2026-05-18`. The glossary describes the signals, while the registry describes the provisional thresholds.
- **Bands:** provisional and illustrative (card, license). No shipped threshold is load-bearing; anchored thresholds come from calibrating against your own corpus (`scripts/calibration/PROVENANCE.md`).

## 8. What it does not license

Quoted verbatim from the real Federalist No. 10 run's envelope (`examples/surprisal_tinyllama_federalist10.json`; model `TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T`, revision `59f6f375b26bde864a6ca194a9a3044570490064`). The comparison-context part of the block (model, revision, 4,341 tokens scored, 4,340-value series, band `typical`) is summarized here, not quoted; the envelope has it in full. The Austen run's block is the same apart from those values.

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
- **Video:** VP-VID-1 V2, the surprisal explainer: a pilot made 2026-12-09, not yet bundled or published. It was re-rendered with the real TinyLlama numbers above; the first, illustrative cut is kept as superseded. Its transcript, captions and claims ledger ship with the video. This line becomes a link to the bundled transcript when the app packages the video.
- **CLI:** scripts catalog, `plugins/setec-voiceprint/scripts/README.md`, section `surprisal_audit.py`.
- **Signals:** glossary, `plugins/setec-voiceprint/references/signals-glossary.md`, section "Tier 4: Surprisal signals".
- **Concepts:** [Surprisal and baseline comparison](../concepts/03-surprisal-and-baseline-comparison.md), Tier 4 section.

## Open items

- Sections 3, 6 and 7 are hand-quoted from the card and glossary at `029bc444`. The planning spec's generator would render them at build time.
- The card's install footprint leaves out the model weights.
- The envelope's `target.words` holds a token count for this surface; worth a fix or a note in the output schema.
