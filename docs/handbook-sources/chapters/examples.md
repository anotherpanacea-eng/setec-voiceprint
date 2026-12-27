# How to reproduce the examples

Most measurements use Voiceprint 1.133.0, source revision `cc8371a6`, on Linux x86-64 with Python 3.12.14. Later runs name their own release and are described from "Runs recorded on Voiceprint 2.1.0" onward. The two earlier worked entries identify their own source revision and hardware. Each example retains its script version. The JSON excerpts select fields from `results` by dotted path, using zero-based list positions. Claim licenses are complete, including comparison context and caveats. Examples illustrate these particular inputs only.

## Prepare a scratch directory

From the repository root, set `scripts` to the absolute path of `plugins/setec-voiceprint/scripts`. Run the commands below in a disposable copy, since some tools write reports next to their inputs.

```bash
scripts="$PWD/plugins/setec-voiceprint/scripts"
source_dir="$PWD/docs/handbook/examples/federalist_luar_inputs"
samples="$PWD/docs/handbook-sources/samples"
work=$(mktemp -d)
cd "$work"
cp "$source_dir/drafts/same_author_hamilton_70.txt" essay.txt
cp "$source_dir/drafts/other_author_madison_10.txt" other.txt
cp -R "$source_dir/hamilton_baseline" baseline
cp -R "$source_dir/madison_impostors" background
cp -R "$samples"/* .
mkdir collections
cp -R baseline background collections/
```

These are the public-domain Federalist papers from Project Gutenberg eBook 18. The [LuAR entry](voice_fingerprint.html) describes the cuts. The library argument and glove story are synthetic. Their labels were supplied for teaching, with no live judge. Both are short and the story labels deliberately incomplete. A mock judge only demonstrates an interface. Disregard its assignments.

```python
import json
from pathlib import Path
essay = Path("essay.txt").read_text(encoding="utf-8")
other = Path("other.txt").read_text(encoding="utf-8")
Path("chapters.md").write_text("# Chapter 1\n\n"+essay+"\n\n# Chapter 2\n\n"+other, encoding="utf-8")
Path("revised.txt").write_text(essay.replace(";", "."), encoding="utf-8")
Path("drafts.json").write_text(json.dumps([
    {"label":"original","path":"essay.txt"},
    {"label":"periods","path":"revised.txt"}]))
Path("scores.txt").write_text("".join(f"{i/10}\n" for i in range(1,101)))
def pool(folder):
    return "".join(json.dumps(dict(id=f.stem, text=f.read_text(encoding="utf-8")))+"\n"
                   for f in sorted(Path(folder).glob("*.txt")))
Path("pool.jsonl").write_text(pool("baseline"))
Path("pool16.jsonl").write_text(pool("baseline")+pool("background"))
```

For the toy watermark probe, put the scripts directory on Python’s import path and enumerate the sorted unique `watermark_probe.word_tokens(essay)` from zero. Save that word-to-integer dictionary as JSON in `vocab.json`. The key in the command is an example number.

For derived inputs, redirect the full JSON output of [variance](variance_audit.html) to `windows.json`, [voice distance](voice_distance.html) to `voice.json`, and [idiolect](idiolect_detector.html) to `idiolect.json`. Only the public samples above should be used with the public-output option.

## What was measured

The machine had a four-CPU quota and a 16 GiB memory limit. Those are test conditions, not minimum requirements. Installed file sizes below sum the package’s own distribution records, excluding bytecode, on this Linux host. They exclude other distributions and caches. The model figures on the two earlier entries are separate Windows measurements.

| Distribution | Version | Bytes |
|---|---|---|
| NumPy | 2.3.5 | 57,548,074 |
| SciPy | 1.17.0 | 113,801,798 |
| scikit-learn | 1.8.0 | 30,298,551 |
| statsmodels | 0.15.0 | 41,866,719 |
| spaCy | 3.8.21 | 20,295,633 |
| en_core_web_sm | 3.8.0 | 15,252,425 |
| PyYAML | 6.0.3 | 2,904,622 |
| Mistune (build only) | 3.4.0 | 215,199 |

Some examples ran before spaCy and its English model were installed. In particular the LuAR replay, voice distance, phrase and construction counts use the lighter environment. Parser-dependent examples, the 600-word window run and its derivatives used the installed parser. Dependency availability, platform and tokenization can change a result. No other model size, full installation cost or peak memory requirement follows from these figures.

## Additional inputs

The remaining library examples use `hours.txt` and the supplied annotation files. The certainty and cross-document exercises lower the word floor to 20 to demonstrate the mechanics. The text is too short for a dependable comparison. In the certainty example, check how the machine treats “may” against the reading supplied to the move scan. Keep the disagreement visible.

For the validation, viewpoint and drift examples, copy `federalist_oracle/`, `federalist_pov_manifest.jsonl` and `federalist_drift_manifest.jsonl` from the scripts directory’s `test_data/` into the scratch directory. The two writers stand in for fictional viewpoints. The date split separates the writers as well as the periods. It cannot demonstrate a change within one writer.

For agreement, pair the characters in `1111100000` and `1111000001` in order. Save ten JSON lines in `labels.jsonl`, each with the first string’s character as `framework` and the second’s as `human`. These are synthetic labels.

For the editor example make copies of the first three baseline files in filename order, replacing every semicolon with a period. Name them `edited0.txt` to `edited2.txt` and do the same for the target as `edited3.txt`. In `pairs.json` store a JSON list of the three training pairs with `before` and `after` file paths. Run `python3 "$scripts/known_editor_profile.py" learn --pairs-json pairs.json --out profile.json`. Keep the target out of the profile.

## Runs recorded on Voiceprint 2.1.0

Seven of the later examples load no transformer or embedding model: book-scale coherence, house-style decomposition, S5 distance, embedding attribution, period LM contrast, period ruler and zero-shot provenance read. Two of them load the spaCy parser `en_core_web_sm`: the period ruler, for its architecture features, and embedding attribution, when it prepares the named features. They ran on Voiceprint 2.1.0, source revision `18391c1c`, on Windows 11 x86-64 with Python 3.12.10, spaCy 3.8.14 and en_core_web_sm 3.8.0. torch, transformers and sentence-transformers were made unimportable for these runs. The house-style run was repeated later; see "Runs repeated after a wording correction" below. Start from the scratch directory prepared above, then add the inputs below.

The S5 request is the test suite's synthetic fixture: copy `tests/fixtures/s5_distance_request.json` from the scripts directory to `s5_request.json`.

The Python snippets below import from the scripts directory, so run them with it on the import path, for example `PYTHONPATH="$scripts" python3 snippet.py` from the scratch directory.

The house-style ladder is the script's own synthetic worked example, written out as files with a manifest:

```python
import json, shutil
from pathlib import Path
from house_style_decomposition import _build_worked_example_fixture
fx = _build_worked_example_fixture()
shutil.copy(fx["target_path"], "target.txt")
with open("baseline.jsonl", "w", encoding="utf-8") as f:
    for e in fx["entries"]:
        name = Path(e.resolved_path).name
        shutil.copy(e.resolved_path, name)
        f.write(json.dumps({"id": e.id, "level": e.level, "author_id": e.author_id,
                            "org_id": e.org_id, "text_path": name}) + "\n")
```

For embedding attribution, build `first.txt`, `twelfth.txt` and `pair.json` as `docs/handbook-sources/cosine.py --replay` does: paragraph windows 1 and 12 of Hamilton No. 70, the LuAR cosine stored at `per_window[10]` of the earlier single-document run, and the named features of both windows. The named features need spaCy. Set `examples` to the absolute path of `docs/handbook/examples` first. The cosine is replayed, so the run is injected.

```python
import json, os
from pathlib import Path
from semantic_trajectory_audit import split_windows
from cosine_explanation import _named_features
examples = Path(os.environ["examples"])
windows = split_windows(Path("essay.txt").read_text(encoding="utf-8"), "paragraph")
pair = [windows[0], windows[11]]
for name, passage in zip(("first.txt", "twelfth.txt"), pair):
    Path(name).write_text(passage, encoding="utf-8")
run = examples / "voice_fingerprint_federalist_hamilton70_single.json"
cosine = json.loads(run.read_text(encoding="utf-8"))["results"]["per_window"][10]
left, right = map(_named_features, pair)
Path("pair.json").write_text(json.dumps({"cosine": cosine,
    "features": {k: [v, right[k]] for k, v in left.items() if k in right}}), encoding="utf-8")
```

The period LM contrast uses `period_passages.jsonl` and `period_reference.jsonl` from the samples. The candidates are six synthetic modern sentences and the reference rows are the first six paragraph windows of Hamilton No. 70. Every bits-per-byte value in both files was invented for the example. No model scored them.

For the period ruler, write each of the 16 baseline and background papers to `ruler_reference.jsonl` as a reference row `{id, text, year, group, author}`, with the file stem as `id` and `group`, the author from the file name, and the publication year (1787 for Nos. 6 to 16, 1788 for Nos. 37 to 43). Write `essay.txt` (id `federalist_70_hamilton`, target year 1788) and `other.txt` (id `federalist_10_madison`, target year 1787) as candidate rows `{id, text, target_year}` in `ruler_candidates.jsonl`. Only the architecture channel ran. It parses with spaCy and needs no date or authenticity scores.

For the zero-shot read, run `python3 "$scripts/zero_shot_provenance_read.py" essay.txt --emit-prompt` and keep its `rendered_sha256`. The saved answer in `zs_response.txt` was written by the Claude model that recorded the examples, answering that prompt. It recognized the paper, so the read is not blind.

## Runs with local models

Eleven more examples ran on Voiceprint 2.1.0, source revision `18391c1c`, on the same Windows machine. General Imposters loads no model. The others used torch 2.9.1 (a ROCm build), transformers 5.5.4 and sentence-transformers 5.5.1, with weights already in the local cache and `HF_HUB_OFFLINE=1`. Each record names its models, their revisions and licenses. Where it says “cached revision”, the command did not pin one, and the revision was read from the local cache. All ran on an AMD GPU except intrinsic dimension, which ran on the CPU. The language-model examples took 15 to 26 seconds each, including loading. The shuffle, spectral and intrinsic-dimension runs were repeated later on another machine; see "Runs repeated after a wording correction" below.

The Binoculars, Fast-DetectGPT, LAPD, rank-space, spectral and shuffle examples read `passage.txt`, the first eight paragraphs of Hamilton No. 70 after the salutation. The snippet below also writes the manifest for General Imposters.

```python
import json
from pathlib import Path
paras = Path("essay.txt").read_text(encoding="utf-8").split("\n\n")
Path("passage.txt").write_text("\n\n".join(paras[1:9]) + "\n", encoding="utf-8")
with open("imposters.jsonl", "w", encoding="utf-8") as out:
    for f in sorted(Path("imposters").glob("*.txt")):
        who = f.stem.split("_")[0]
        if who == "disputed":
            continue
        row = {"id": f.stem, "path": f"imposters/{f.name}", "author": who, "persona": who,
               "register": "policy_advocacy", "ai_status": "pre_ai_human",
               "corpus_role": "identity_baseline" if who == "madison" else "impostor"}
        if who != "madison":
            row["impostor_for"] = ["madison"]
        out.write(json.dumps(row) + "\n")
```

### Binoculars calibration

The machine-written half is `calibration_generated.jsonl` in the samples. Qwen2.5-0.5B-Instruct wrote two paragraphs on each of 16 topics, from the prompts "Write one plain paragraph of about 150 words in favor of caution about {topic}. Do not use headings or lists." and the same with "that explains {topic}". Settings were seed 1787, temperature 0.8, top-p 0.95 and at most 260 new tokens, and each answer was cut at its last full sentence. The human half takes two passages of at least 120 words from each of the 16 baseline and background papers:

```python
import json, re
from pathlib import Path
Path("calib").mkdir(exist_ok=True)
rows = []
def add(name, text, status):
    Path("calib", name + ".txt").write_text(text + "\n", encoding="utf-8")
    rows.append({"id": name, "path": f"calib/{name}.txt", "ai_status": status,
                 "register": "policy_advocacy"})
for folder in ("baseline", "background"):
    for f in sorted(Path(folder).glob("*.txt")):
        paras = [" ".join(p.split()) for p in f.read_text(encoding="utf-8").split("\n\n")][1:]
        for part, start in (("a", 0), ("b", len(paras) // 2)):
            text = ""
            for sentence in re.split(r"(?<=[.?!]) ", " ".join(paras[start:])):
                text = (text + " " + sentence).strip()
                if len(text.split()) >= 120:
                    break
            add(f"{f.stem}_{part}", text, "pre_ai_human")
for line in Path("calibration_generated.jsonl").read_text(encoding="utf-8").splitlines():
    row = json.loads(line)
    add(row["id"], row["text"], "ai_generated")
Path("calib_manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
```

This set shows how the tool works and nothing more. Its human half is eighteenth-century and its machine half is modern, so the cutoffs would not carry over to any real use. The Hamilton passage in the [Binoculars entry](binoculars_audit.html) shows the danger. Its ratio of 0.61 is below the low cutoff of 0.67, on the side the tool treats as machine-written, although it is a human text from 1788.

### General Imposters

The texts in `imposters/` come from Project Gutenberg eBooks 18 (*The Federalist*), 3742 (Paine, *Rights of Man*, part 2), 47111 (Dickinson, *Letters from a Farmer*), 44416 (Webster, *A Collection of Essays*) and 15679 (Burke, *Reflections*). Each is a cut of whole paragraphs, about 2,000 words or the full piece if it is shorter, without headings, footnotes or indented quotations.

Hamilton is the other writer claimed for No. 51, and he is among the comparison writers. The same texts were also run with other targets, using 1,000 rounds each. Nos. 12, 41 and 43 are the files in `baseline/` and `background/`, and No. 70 is `essay.txt`. For the Hamilton rows, change every `madison` in the manifest snippet to `hamilton`, so that Madison's papers join the comparison writers.

| Target | Candidate | Rounds won | Tool’s label |
|---|---|---|---|
| No. 51, disputed | Madison | 921 | consistent |
| No. 51, disputed | Hamilton | 49 | inconsistent |
| No. 41, Madison | Madison | 838 | consistent |
| No. 43, Madison | Madison | 839 | consistent |
| No. 12, Hamilton | Madison | 4 | inconsistent |
| No. 70, Hamilton | Madison | 120 | inconsistent |
| No. 70, Hamilton | Hamilton | 365 | gray zone, no call |

The last row matters most. Hamilton wrote No. 70, yet with three of his papers as the sample the method could not say so. A win rate describes this pool of writers and these cuts. It does not prove who wrote a paper.

### Meaning and shape

`meaning_pairs.jsonl` holds two short passages from No. 70 and five rewrites written for the example: a faithful paraphrase, a reversed meaning, a changed number, a dropped clause and an unrelated text. On this ROCm build, sentence-transformers failed while choosing a device for itself. Passing `--device cuda` fixed that for the two embedding tools that accept it. Intrinsic dimension has no such option, so the GPU was hidden from it by setting `HIP_VISIBLE_DEVICES=-1`.

## Local continuations and rewrites

These two examples also ran on Voiceprint 2.1.0 on the same Windows machine, at source revision `a734cac5`. The text came from two models in the local cache, run in half precision on the GPU with `HF_HUB_OFFLINE=1`: Llama 3.2 3B Instruct (revision `0cb88a4f764b`, Llama 3.2 Community License) and Qwen2.5-0.5B-Instruct (revision `7ae557604adf`, Apache-2.0). Sampling can differ on another machine, so the samples include what the models wrote. Save this helper as `local_chat.py`.

```python
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

class LocalChat:
    def __init__(self, model_id, revision):
        self.tok = AutoTokenizer.from_pretrained(model_id, revision=revision)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_id, revision=revision, dtype=torch.float16).to("cuda").eval()

    def __call__(self, prompt, seed, max_new_tokens):
        inputs = self.tok.apply_chat_template(
            [{"role": "user", "content": prompt}], add_generation_prompt=True,
            return_dict=True, return_tensors="pt").to("cuda")
        torch.manual_seed(seed)
        with torch.no_grad():
            out = self.model.generate(**inputs, do_sample=True, temperature=0.7, top_p=0.95,
                                      max_new_tokens=max_new_tokens)
        return self.tok.decode(out[0, inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()
```

### External mirror

Lay out the run, then add the saved continuations.

```bash
python3 "$scripts/external_mirror/workflow.py" prepare essay.txt --run-id fed70 --families llama_3_2_3b,qwen_2_5_0_5b --genre-descriptor "eighteenth-century political essay"
cp -R mirror/* runs/fed70/outputs/
```

Each saved file is one model’s answer to `runs/fed70/prompts/fed70/window_N.md`, from `LocalChat` with seed 1787 + N and at most 300 new tokens. Nothing was trimmed. One Llama answer stops in mid-sentence at the token limit, and one Qwen answer ends with a remark about its own response. Each `family.json` leaves out the training cutoff, because it was not checked, and marks the blinding as partial. Both choices appear as warnings.

The next snippet saves what Hamilton wrote in each window, using the positions in the run’s manifest.

```python
import json
from pathlib import Path
from setec.external_mirror.build_prompts import normalize_text, slice_words, tokenize
run = Path("runs/fed70")
manifest = json.loads((run / "prompts/fed70/MANIFEST.json").read_text(encoding="utf-8"))
text = normalize_text((run / "target.txt").read_text(encoding="utf-8"))
tokens = tokenize(text)
actual = [{"window": w["window_index"], "continuation": slice_words(
    text, tokens, w["continuation_start_word"], w["continuation_end_word"])} for w in manifest["windows"]]
(run / "target_continuation.json").write_text(json.dumps(actual), encoding="utf-8")
```

Scoring used the default embedding model, mxbai-embed-large-v1 (cached revision `b33106f585b9`, Apache-2.0), on the CPU with the GPU hidden by `HIP_VISIBLE_DEVICES=-1`. The run has no passage by a second human writer, so it cannot say how far a human continuation would fall.

### Rewriting invariance

The command’s `--judge` option calls a paid API. The script’s `main` also takes a rewriting function, which is how this run used a local model. The samples hold the three rewrites, exactly as the model wrote them, in `rewrites.json`. This version replays them.

```python
import json
from pathlib import Path
import rewriting_invariance_audit as audit
rewrites = json.loads(Path("rewrites.json").read_text(encoding="utf-8"))
def rewrite(text, *, trial):
    # The recorded run called LocalChat here:
    # chat(audit.render_prompt(text), seed=1787 + trial, max_new_tokens=1400)
    return rewrites[trial]
audit.main(["passage.txt", "--judge", "meta-llama/Llama-3.2-3B-Instruct", "--json",
            "--out", "rewriting.json"], rewrite_fn=rewrite)
```

## Tools the registry marks as blocked

Five tools are marked blocked, and their pages show the registry’s reason instead of a run. All five were run on Voiceprint 2.1.0, source revision `a734cac5`, with no language model. The results are here because the handbook does not accept a run record for a blocked tool.

The reason shown for the first four says that they cannot read current reports, which keep their values under `results`. The code has since changed to unwrap those reports, and the runs below confirm that it does. The registry entries have not been updated.

This snippet makes the altered copy. It ends a sentence at each semicolon or colon that is followed by a word, 25 places in all, and capitalizes that word.

```python
import re
from pathlib import Path
essay = Path("essay.txt").read_text(encoding="utf-8")
split = re.sub(r"[;:](\s+)(\w)", lambda m: "." + m[1] + m[2].upper(), essay)
Path("split.txt").write_text(split, encoding="utf-8")
```

```bash
for name in essay revised split; do
  python3 "$scripts/variance_audit.py" $name.txt --no-tier3 --baseline-dir baseline --json > variance_$name.json
done
python3 "$scripts/paragraph_audit.py" essay.txt --baseline-dir baseline --json > paragraph.json
python3 "$scripts/agency_abstraction_audit.py" essay.txt --baseline-dir baseline --json > agency.json
python3 "$scripts/discourse_move_signature.py" essay.txt --json > discourse.json
python3 "$scripts/voice_distance.py" essay.txt --baseline-dir baseline --json > voice.json
python3 "$scripts/adversarial_robustness_card.py" --base variance_essay.json --fixture periods:variance_revised.json --fixture split_sentences:variance_split.json --ai-status pre_ai_human --json > robustness.json
python3 "$scripts/before_after_restoration.py" --before-variance-json variance_essay.json --after-variance-json variance_split.json --original-text essay.txt --revised-text split.txt --diff-only --out restoration.md --json-out restoration.json
python3 "$scripts/confounder_audit.py" --variance-json variance_essay.json --voice-distance-json voice.json --paragraph-json paragraph.json --discourse-json discourse.json --agency-json agency.json --target-text essay.txt --ai-status pre_ai_human --json > confounder.json
python3 "$scripts/evidentiary_conditions_gate.py" --variance-json variance_essay.json --voice-distance-json voice.json --paragraph-json paragraph.json --discourse-json discourse.json --agency-json agency.json --confounder-json confounder.json --target-text essay.txt --json > gate.json
cp "$scripts/test_data/federalist_voice_validation_manifest.jsonl" .
cp -R "$scripts/test_data/federalist_oracle" .
python3 "$scripts/voice_validation_harness.py" --manifest federalist_voice_validation_manifest.jsonl --use voice_validation --bootstrap-seed 0 --json pairs_report.json --md pairs_report.md
```

- **[Robustness card](adversarial_robustness_card.html).** It read nine signals. Changing semicolons to periods without new capitals moved none of them, because the sentence splitter saw the same sentences. Splitting the sentences lowered `sentence_length_sd` by 21% and `fkgl_sd` by 20%, which the card labels `moderate`. Six signals were `stable` under both changes. `compression_fraction` was zero throughout, so its overall label is `unknown`.
- **[Before and after](before_after_restoration.html).** For the split copy, `sentence_length_sd` fell from 19.25 to 15.20, `fkgl_sd` from 7.89 to 6.32 and `mdd_sd` from 1.10 to 0.98, each past the tool’s noise threshold. With no packet there are no verdicts.
- **[Confounder audit](confounder_audit.html).** It took five observations from the reports and ranked nine explanations. `ai_smoothing` came first with 0.8 (four matches, one contradiction), ahead of `legal_or_policy_memo_style` and `house_style_enforcement` at 0.75. Hamilton wrote the essay in 1788, so the top explanation is false. The missing-evidence list also said that no voice-distance or discourse report was provided. Both were. The tool uses the same note for a signal it read but did not count as high or low.
- **[Evidentiary conditions](evidentiary_conditions_gate.html).** It counted five audit reports, a confounder report and eight baseline files, and returned `research_grade_validation`. It did so with the register match `unavailable`, since a plain folder of baseline files carries no register labels. The label takes no account of the false explanation at the top of the confounder report.
- **[Voice validation](voice_validation_harness.html).** The registry’s reason still holds for a large manifest. This one took about 50 seconds. It has six papers and makes 15 pairs, six by the same author. Cosine distance on function words separated the pairs best, with an AUC of 0.81 and an interval from 0.50 to 1.00. The weighted total had an AUC of 0.63 and an interval from 0 to 1, which rules out nothing. The tool’s own note calls a set this small a sanity check, not a calibration study. Without `--bootstrap-seed` the intervals change from run to run.

Each report carries a claim license. The robustness card covers only these two alterations and does not say whether a signal is robust in general. The before-and-after report does not license a claim that a revision is better. The confounder audit does not license a verdict on which explanation is correct. The evidentiary label is not a confidence score, and even its highest level refuses a final claim about authorship. The validation report does not certify authorship for any document or generalize beyond its manifest.

## Measured model and application costs

The repository’s offline app measurements (`specs/vp-offline-app.md`, revision `cc8371a6`) used cached models. The following are CPU peak RAM observations across 1,000, 5,000 and 20,000 words, in GiB.

| Tool | Windows Ryzen 7 7800X3D | Apple M3, 16 GiB |
|---|---|---|
| LuAR fingerprint | 3.1 to 6.5 | 3.5 to 5.9 |
| TinyLlama surprisal | 5.0 to 5.6 | 5.0 to 5.8 |
| Voice distance | 0.7 to 1.1 | 0.5 to 1.0 |
| Punctuation cadence | under 0.05 | under 0.05 |

On that Mac the runtime occupied 566 MiB for torch, 52 MiB for transformers, 22 MiB for spaCy and 15 MiB for the English parser. LuAR loaded on MPS but failed during inference. Use CPU for LuAR on that setup. On the Windows GPU the LuAR run reserved 3.1 to 5.5 GiB of GPU memory. The size of a weights file alone understates the memory needed. These figures do not measure the separate cosine explanation command or LAPD.

## Runs repeated after a wording correction

Voiceprint's claim licenses were corrected after the 2.1.0 release, with no change to any calculation. Thirteen examples were run again so that each page quotes the license its own run printed. They used source revision `b50a2254`, which is version 2.1.0 plus the corrections, on Linux x86-64 with Python 3.13.18. An installed 2.1.0 prints the older wording. For the shuffle check, that older wording states the direction backwards.

- Argument decision, edit magnitude, fallacy scan, function-word adjacency, narrative decision, token cohesiveness, voice verifier, warrant probe, watermark probe and house-style decomposition load no model. Their selected results matched the earlier runs exactly.
- Structural shuffle, spectral and intrinsic dimension used the same model revisions as before, on a CPU, with torch 2.16.0, transformers 5.27.1 and sentence-transformers 6.3.0. Their numbers agree with the earlier runs to at least four significant figures.
