# Attended Voiceprint jobs on Colab

M1 provides the workflow for three audits. **GPU parity is untested.** The M2
and M3 sessions require owner approval. Nothing here starts a runtime, uploads
automatically, or changes how a local audit runs.

## Prepare locally

In this zero-install checkout, run `setec remote` as `python3 tools/setec_remote.py`
from the repository root. Use UTF-8 public-domain or synthetic text only.
List protected directories one per line in
`${XDG_CONFIG_HOME:-~/.config}/setec-voiceprint/protected-folders.txt`
(on Windows without `XDG_CONFIG_HOME`,
`%USERPROFILE%\.config\setec-voiceprint\protected-folders.txt`)
or pass `--protected-list FILE`. A named list must exist. UTF-8 with or without a
byte-order mark is accepted. Windows PowerShell 5.1's `>` and `Out-File` write
UTF-16 unless given `-Encoding UTF8`, and pack refuses such a list.
Relative entries resolve beside that file. An entry whose outer spaces change
which folder it names is refused.
Check the preview if the default list is missing. The guard follows links and junctions.
It cannot recognize copied text, hard links outside the listed folders, or a
file replaced between the path check and the read.

```sh
python3 tools/setec_remote.py allowlist
python3 tools/setec_remote.py pack sample.txt --provenance synthetic \
  --tool surprisal_audit --model gpt2 --params '{"top_k":0}' --dry-run
python3 tools/setec_remote.py pack sample.txt --provenance synthetic \
  --tool surprisal_audit --model gpt2 --params '{"top_k":0}'
```

Choose one provenance per bundle. Supply multiple files together if appropriate.
Aliases include the pinned revision. A full model ID needs the matching
`--revision` or role-specific revision flag. Two other examples are

```sh
python3 tools/setec_remote.py pack short.txt --provenance public_domain \
  --tool binoculars_audit --scorer smollm2_360m_instruct --observer smollm2_360m
python3 tools/setec_remote.py pack short.txt --provenance public_domain \
  --tool lapd_audit --pair smollm2_360m --params '{"max_tokens":512,"load_mode":"sequential"}'
```

Check the list of files and type the displayed job ID. Keep the original
`vp-remote-<job_id>.zip` for import. It contains the text in plaintext, consent,
configuration and deletion instructions. Review the text itself for sensitive
material. Renaming a file does nothing to redact its contents.

## Run only in an approved session

1. Open [the notebook](vp_remote_surprisal.ipynb) at the reviewed commit.
   Paste that full SHA into cell 1. A pilot bundle must come from that checkout.
2. Select a GPU and run the cells in order. Upload the original bundle through
   the browser. Start small on T4 or L4. Binoculars retains full distributions in RAM. LAPD's
   sequential mode parks inactive weights in host RAM. Keep both inputs and
   batches small until timing measurements exist.
3. A version or commit mismatch, a missing revision or a model found off the GPU
   stops the run. For memory pressure use smaller inputs or models. A new bundle
   with `--dtype fp16` or `bf16` cannot establish fp32 parity.
   So does any failure while the models load, including running out of memory
   there. No input has been scored yet, so there may be nothing to download.
4. Once scoring starts, any other failure, such as an incompatible tokenizer or an
   out-of-memory error, is recorded for that input and the run moves on. The cell
   then stops with the list of failures. Rerun cell 5 to retry them, or download
   the rest. After an interruption use the partial download
   cell. On a new VM upload the partial zip alongside the original bundle.
   A change in runtime libraries forces a fresh run. Watch the progress output.
5. Download `results.zip`, wait for the transfer, then choose **Runtime →
   Disconnect and delete runtime**. Delete local copies separately.

## Check the return locally

```sh
python3 tools/setec_remote.py import results.zip --bundle 'vp-remote-<job_id>.zip'
```

Replace the placeholder with the original filename. Import exits nonzero when no
envelope was valid, and leaves no folder if it fails partway. Choose a new
`--output-dir` for a subsequent import of the same job. Inspect
`remote-<job_id>/result.json` and `README.txt` for entries that did not run.
Only validated complete envelopes appear alongside them. The manifest records
execution details. It cannot authenticate an untrusted sender.

## Owner-gated parity

Use a fresh single-input fp32 job (surprisal uses `top_k` zero). Enable
`PARITY_CAPTURE` in cell 5 before scoring. Download the separate `gpu.json`
as well. Token IDs can reconstruct text, so handle captures like the input.
On the matching local checkout with the pinned weights already cached, use

```sh
python3 tools/setec_remote.py parity --bundle job.zip --parity-output cpu.json
python3 tools/setec_remote.py parity --cpu cpu.json --gpu gpu.json
```

Here `job.zip` denotes the same original bundle. A nonzero exit reports a
failed comparison. A pass prints each side's torch and transformers versions. A pass applies only to that fixture and configuration.
Neither captures nor thresholds enter the results archive. See
[the criteria](../specs/vp-colab-remote-gpu.md#6-reproducibility-and-result-return).
