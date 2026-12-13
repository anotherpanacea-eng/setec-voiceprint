# How to reproduce the examples

The new measurements use Voiceprint 1.133.0, source revision `cc8371a6`, on Linux x86-64 with Python 3.12.14. The two earlier worked entries identify their own source revision and hardware. Each example retains its script version. The JSON excerpts select fields from `results` by dotted path, using zero-based list positions. Claim licenses are complete, including comparison context and caveats. Examples illustrate these particular inputs only.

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

## Measured model and application costs

The repository’s offline app measurements (`specs/vp-offline-app.md`, revision `cc8371a6`) used cached models. The following are CPU peak RAM observations across 1,000, 5,000 and 20,000 words, in GiB.

| Tool | Windows Ryzen 7 7800X3D | Apple M3, 16 GiB |
|---|---|---|
| LuAR fingerprint | 3.1 to 6.5 | 3.5 to 5.9 |
| TinyLlama surprisal | 5.0 to 5.6 | 5.0 to 5.8 |
| Voice distance | 0.7 to 1.1 | 0.5 to 1.0 |
| Punctuation cadence | under 0.05 | under 0.05 |

On that Mac the runtime occupied 566 MiB for torch, 52 MiB for transformers, 22 MiB for spaCy and 15 MiB for the English parser. LuAR loaded on MPS but failed during inference. Use CPU for LuAR on that setup. On the Windows GPU the LuAR run reserved 3.1 to 5.5 GiB of GPU memory. The size of a weights file alone understates the memory needed. These figures do not measure the separate cosine explanation command or LAPD.
