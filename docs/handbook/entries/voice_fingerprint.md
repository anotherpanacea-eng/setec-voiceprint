<a id="voice_fingerprint"></a>
# Style embeddings: LuAR (`voice_fingerprint`)

> **Draft entry (VP-HBK-1).** Checked against setec-voiceprint `029bc444` (plugin 1.133.0). The worked examples are real LuAR runs on public-domain text, made on 2026-12-09, one for each mode.

## 1. Question it answers

Does this text read like the same writer as a baseline, on one learned model of writing style? More exactly: how close are its passages to the baseline's average style vector, and how spread out is that closeness?

## 2. Availability

- **Tier:** alpha candidate (planning spec, `specs/vp-offline-handbook.md`). The VP-APP-1 offline prototype runs it; it is not in an app build yet.
- **Card status:** `empirically_oriented`. Family `style-embedding`, surface `authorship_embedding`, handoff `experimental`.
- **Compute tier:** `optional` (card). It loads one frozen style encoder, CPU-feasible, with a GPU optional at under 2 GB of VRAM (card).
- **Default encoder:** LuAR, `rrivera1849/LUAR-MUD`. Others can be chosen with `--model`: `wegmann`, `styledistance`, `muar` (registered, but it has no public checkpoint and is refused), and `star` (its weights declare no license, so it is for private research use only). The default stays LuAR.
- **Install footprint,** measured on one Windows ROCm machine, 2026-12-09:

  | Part | Size |
  |---|---|
  | LUAR-MUD weights (cached `model.safetensors`) | 330 MB |
  | `transformers` package folder (5.5.4) | 97 MB |
  | `torch` package folder (2.9.1, ROCm build; GPU runtime libraries may install separately and aren't counted) | 1.2 GB |

  The card's `cost_note` says "~0.5–1.4 GB" for the encoder. The LuAR file measured smaller, so the range likely covers the other encoders.
- **Offline:** the 2026-12-09 run below used Hugging Face offline mode with cached weights. Loading doesn't force cache-only mode on its own, so a machine without the cached weights will try to download them. Hermetic mode (CB-13) is the planned fix. LuAR loads custom model code from its repository (`trust_remote_code`).

## 3. Inputs

- **Target:** one UTF-8 text file. Card length floor: 500 words.
- **Modes,** chosen by the folders you pass:

  | Mode | Flags | What it compares |
  |---|---|---|
  | `single` | none | The target's own windows with each other (internal consistency) |
  | `two_corpus` | `--baseline-dir` | Each target window with the baseline's centroid (consistency with a voice) |
  | `n_way` | `--baseline-dir` **and** `--impostor-dir` | Target vs candidate centroid, beside target vs each impostor's centroid. Descriptive only. `--impostor-dir` without `--baseline-dir` is an error. |

- **Baseline:** a folder of `.txt`/`.md` prose by the writer you compare against. It should share the target's register.
- **Windowing:** `--window-strategy paragraph` (default) or `fixed-token` with `--window-size` (default 200).
- **Other flags:** `--model`, `--device`, `--json` (JSON is the only output format), `--out`.

```bash
python3 plugins/setec-voiceprint/scripts/voice_fingerprint.py draft.txt --baseline-dir prior_work/ --json --out fp.json
```

## 4. Worked examples (real runs)

### 4a. Two-corpus mode

- **Run:** VP-APP-1 offline prototype, 2026-12-09, on Code-PC.
  - Code: base commit `029bc444` (`voice_fingerprint` unchanged on the prototype branch).
  - Model `rrivera1849/LUAR-MUD`, mode `two_corpus`, paragraph windows, device `cuda:0`, `HF_HUB_OFFLINE=1`.
  - The prototype's write-up is `specs/vp-offline-prototype.md` on its branch.
- **Texts:** *The Federalist Papers*, Project Gutenberg eBook #18 (public domain).
  - **Baseline:** eight Hamilton papers, Nos. 6, 7, 8, 11, 12, 13, 15 and 16 (17,129 words, 99 windows).
  - **Same-author draft:** Hamilton, No. 70.
  - **Other-author draft:** Madison, No. 10.
- **Envelopes:** both are shipped unedited as `docs/handbook/examples/voice_fingerprint_federalist_hamilton70.json` and `..._madison10.json`.

| Draft vs Hamilton baseline | windows | mean | sd | min | p10 | p50 | p90 |
|---|---|---|---|---|---|---|---|
| Hamilton No. 70 | 22 | 0.904 | 0.058 | 0.741 | 0.846 | 0.919 | 0.959 |
| Madison No. 10 | 22 | 0.881 | 0.086 | 0.656 | 0.769 | 0.916 | 0.962 |

**What this shows.** Hamilton's own paper sits slightly closer on the mean, by 0.023. The medians differ by only 0.003, and Madison's p90 is the higher one. The ranges overlap heavily: Madison's windows run from 0.656 to 0.965, and Hamilton's from 0.741 to 0.968 (from `per_window`). These are two men writing the same kind of essay, for the same series, within months of each other (No. 10 in November 1787, No. 70 in March 1788), and the encoder sees them as close. That is the honest result, and it is why the tool reports a distribution and no verdict. One pair, no calibration and no repeat sampling: this example shows how to read the output. It isn't evidence of accuracy.

### Reproducing the 4a and 4b runs

The input files ship with this handbook in `docs/handbook/examples/federalist_luar_inputs/`. They were copied from the run's own input folder after the runs, so they are the files the envelopes were made from (the repo stores them with LF line endings):
- `hamilton_baseline/`: the eight Hamilton papers (the 4a baseline and the 4b candidate);
- `madison_impostors/`: the eight Madison papers (the 4b impostors);
- `drafts/`: `same_author_hamilton_70.txt` and `other_author_madison_10.txt`.

Each file is one paper's body from Project Gutenberg eBook #18, from the salutation "To the People of the State of New York" up to, not including, the closing signature "PUBLIUS.", so the paper heading, the author line and the Gutenberg header and footer are left out, and the paragraph breaks are kept. Two files keep a quirk of the source text: No. 15's salutation ends in a period rather than a colon, and No. 37 ends with "PUBLIUS" (the source has no period there, so the cut did not find it). The word counts match the envelopes (17,129 for the Hamilton set, 23,609 for the Madison set, 3,068 and 3,003 for the drafts).

The encoder is `rrivera1849/LUAR-MUD`. The tool loads whatever the Hugging Face cache's `main` ref points to and records no revision in the envelope, so the revision of the original runs is inferred, not recorded: they loaded the `main` of the same offline cache that the VP-APP-1 hardware run, on the same machine and the same day, recorded as `f1db50251805ed69b43cf4f72ea2f0e231f36a1c`. To rerun on that snapshot, first check that the file `models--rrivera1849--LUAR-MUD/refs/main` in your Hugging Face hub cache reads that SHA (a different `main` means a different encoder). Then, from the repo root, with `HF_HUB_OFFLINE=1`:

```bash
S=plugins/setec-voiceprint/scripts/voice_fingerprint.py
I=docs/handbook/examples/federalist_luar_inputs
python3 $S $I/drafts/same_author_hamilton_70.txt --baseline-dir $I/hamilton_baseline --device cuda:0 --json --out h70.json
python3 $S $I/drafts/other_author_madison_10.txt --baseline-dir $I/hamilton_baseline --device cuda:0 --json --out m10.json
python3 $S $I/drafts/same_author_hamilton_70.txt --device cuda:0 --json --out h70_single.json
python3 $S $I/drafts/same_author_hamilton_70.txt --baseline-dir $I/hamilton_baseline --impostor-dir $I/madison_impostors --device cuda:0 --json --out h70_nway.json
```

Line endings do not matter: the tool reads text files in Python's text mode, which turns Windows line endings into plain newlines before windowing. A different GPU or a CPU run can move the last digits.

### 4b. Single-text mode and `n_way` mode

**The runs** were made 2026-12-09 for this entry:
- Code at `029bc444`, model `rrivera1849/LUAR-MUD`, paragraph windows, `--device cuda:0`, `HF_HUB_OFFLINE=1`.
- The texts are the same Federalist fixtures as 4a.
- The envelopes are shipped unedited as `examples/voice_fingerprint_federalist_hamilton70_single.json` and `..._nway.json`.

**Single-text mode,** Hamilton No. 70 alone:
- 22 windows give 231 pairwise cosines (every pair of windows).
- Results: mean 0.836, sd 0.074, min 0.616, p10 0.725, p50 0.848, p90 0.925.
- The mean and percentiles sit lower than the two-corpus ones in 4a, and the spread is wider (sd 0.074 against 0.058). Each value compares two single passages, while 4a compares each passage with an average over 99 baseline windows. The two modes' numbers aren't on the same footing, so don't compare them.

**`n_way` mode:**
- Hamilton No. 70 is the target. The eight Hamilton papers from 4a are the candidate, and the eight Madison papers (Nos. 14 and 37 to 43, 23,609 words) are the impostors.
- The candidate is one comparison (one centroid over all eight Hamilton papers). Each impostor **file** is its own comparison, with its own centroid, so the run makes nine comparisons: the candidate and eight impostors (the envelope's `n_impostors: 8`).

| Comparison | n | mean | p50 |
|---|---|---|---|
| Target vs Hamilton (candidate) | 22 | 0.904 | 0.919 |
| Target vs all Madison papers (pooled) | 176 | 0.891 | 0.909 |
| Target vs Madison No. 37 | 22 | 0.905 | 0.912 |
| Target vs Madison No. 38 | 22 | 0.904 | 0.929 |
| Target vs Madison No. 43 (lowest) | 22 | 0.869 | 0.884 |

Each per-paper row pairs the target's 22 windows with one centroid (the Hamilton baseline's, or one Madison paper's). The pooled row gathers all 176 Madison values. The candidate distribution matches the 4a two-corpus run exactly, as it should with the same inputs. The candidate comes out slightly above the pooled impostors, but single Madison papers match or beat it: Nos. 37 and 38 on the mean (0.905 and 0.9044 against 0.9038), and Nos. 38 and 41 on the median (0.929 and 0.924 against 0.919). On this model, one Hamilton paper reads about as close to some of Madison's papers as to Hamilton's own. That is why `n_way` mode reports distributions and gives no win/loss call. Read where the candidate sits among the impostors, not whether it "won".

## 5. Reading the output

- **`results.cosine_distribution`:** n, mean, sd, min, p10, p50 and p90 of the per-window cosine similarities.
  - Cosine runs from -1 to 1, and higher means closer on this model's style space.
  - In `two_corpus` mode each value compares one target window with the baseline centroid.
  - Read the whole distribution. A wide spread, or a long low tail, says some passages sit far from the baseline. That is worth reading by hand, but it doesn't make the passage suspect.
- **Per-window values,** for finding which passages sit far from the baseline. Where they sit depends on the mode:
  - In `two_corpus` mode, `results.per_window` has one value per target window, in text order.
  - In `single` mode, `results.per_window` has one value per **pair** of windows, so it doesn't map onto passages one-to-one.
  - In `n_way` mode, the target's series is `results.target_vs_candidate.per_window`.
- **`results.model_id`:** the encoder. Compare cosines from the same encoder revision and windowing setup. Verify the revision separately, because the envelope records only `model_id`.
- **`n_way` mode** adds `target_vs_candidate` and `target_vs_impostors` (pooled and per impostor). Compare where the candidate distribution sits against the impostors'. It gives no win/loss proportion; use `general_imposters` for that.
- **Signals:** the glossary has no signal row for this cosine yet. It is mentioned only in the `embedding_attribution` note. `cosine_explanation` puts the cosine beside named, inspectable features.

## 6. Failure modes

From the card's `do_not_use_when`, the license caveats and known confounds:

- **Register and topic.** LuAR was trained on Reddit and social-media authorship data, so its style space carries register skew: two registers can read as divergent for reasons of register or topic, not authorship (license). One VP-APP-1 probe shows why the numbers need care. Against an Oliphant fiction baseline, a Hamilton essay scored 0.798, above a Mayne Reid novel at 0.704. That probe changes author, register and document at once, so it can't separate their effects. It does show that a cross-register comparison is no simple reading of authorship.
- **Short windows.** Style embeddings are unstable under about 100 tokens (card, license). Read the distribution, not single windows.
- **Different encoders.** Cosines from LuAR, Wegmann, StyleDistance, mUAR or any two models aren't comparable (license).
- **Wrong question.** It gives no identity verdict and no AI-vs-human call, and `n_way` is no general-imposters replacement (card).
- **Not installed.** Without `transformers` the tool stops with an install hint, not a result.

## 7. Calibration

- **Tool status (card):** `empirically_oriented`.
- **License:** "PROVISIONAL — cosine distances are absolute measurements; any consistent/divergent banding is illustrative and uncalibrated. Calibration (a per-register impostor-pool study giving an empirical same-author cosine distribution) is future work."
- There is no threshold for any encoder.

## 8. What it does not license

Quoted verbatim from the worked-example run's envelope (`examples/voice_fingerprint_federalist_hamilton70.json`; model `rrivera1849/LUAR-MUD`, mode `two_corpus`). The comparison-context and references parts of the block are left out here; the envelope has them in full.

This block is the `two_corpus` run's. The real `single` and `n_way` runs (4b) produced the same reports, refusals and caveats word for word; only the comparison context's `mode` field differs (`single`, `n_way`). Their envelopes are in `examples/`. Other encoders change the content-control caveat.

> **Reports:** These passages are stylistically consistent / divergent at the reported cosine distance D under model `rrivera1849/LUAR-MUD`'s learned style manifold. Reports the cosine-similarity DISTRIBUTION (mean, sd, min, p10, p50, p90) across windows — internal consistency (single), consistency with a baseline voice centroid (two-corpus), or where the target's candidate-similarity falls relative to an impostor pool (n-way, descriptive only).
>
> **Does NOT report:** That these passages are by the SAME PERSON. That they are by a DIFFERENT AUTHOR. That the text is AI-generated or human-written. The surface emits no binary call and no threshold: a high cosine is consistency evidence on this model's manifold, not an identity verdict; a low cosine is divergence evidence, not a different-author verdict. The n-way mode reports distributions, NOT a general-imposters win/loss proportion — it is the embedding analogue, not a GI replacement.
>
> **Caveats:**
> - Content control: LUAR (`rrivera1849/LUAR-MUD`) is trained on Reddit / social-media authorship data, so its style manifold carries REGISTER SKEW — cosines between two registers (e.g., literary fiction vs. an email) may read as 'divergent' on topic/register grounds rather than authorship. The Wegmann (`AnnaWegmann/Style-Embedding`) cross-check is more content-controlled but, per its own STEL analysis, captures mostly punctuation / casing / contraction style — a narrower notion of voice.
> - Short-text fragility: style embeddings are unstable on short windows. Treat per-window cosines from <~100-token windows as noisy; prefer the distribution over any single window's value.
> - Cross-model incomparability: cosines from LUAR, Wegmann, StyleDistance and mUAR (or any two models) are NOT directly comparable. Compare like model to like model. The recorded `model_id` is the provenance that makes a later cross-encoder comparison flag itself rather than silently mix manifolds.

**Standing rule.** No Voiceprint output is an AI verdict or an authorship verdict.

## 9. See also

- **Related tools:** `cosine_explanation` (puts the cosine beside named features), `embedding_attribution` (abstains on real text today: it has no production fit), `voice_distance`, `general_imposters`.
- **Video:** VP-VID-1 V1 (planned, not made).
- **Specs:** `specs/02-voice-fingerprint-embedding.md`, `specs/28-styledistance-encoder-upgrade.md`.
- **CLI:** the scripts catalog has no `voice_fingerprint.py` section yet; the script's `--help` is the reference.
- **Concepts:** [Surprisal and baseline comparison](../concepts/03-surprisal-and-baseline-comparison.md), voice-distance section (Burrows Delta and cosine, the feature-based counterparts to LuAR).

## Open items

- The glossary has no signal row for the LuAR cosine.
- The scripts catalog has no `voice_fingerprint.py` section.
- The card doesn't record that `--impostor-dir` needs `--baseline-dir`, and its footprint range is wider than the measured LuAR weights.
- Sections 3, 6 and 7 are hand-quoted from the card at `029bc444`. The planning spec's generator would render them.
