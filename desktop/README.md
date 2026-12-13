# SETEC Voiceprint desktop

[VP-APP-1](../specs/vp-offline-app.md), Option A, with separate local model packs.
This is a development scaffold. Tauri bundles the Python sidecar **source** and
the Voiceprint plugin. It still needs an installed Python interpreter and its
dependencies. There is no HTTP server, package downloader, updater or JS shell.

## Run locally

Use a prepared Voiceprint Python environment with PyYAML and the core
[dependencies](../plugins/setec-voiceprint/requirements.txt), a Rust toolchain
compatible with the lockfile, Tauri v2 system prerequisites and cached crates.
The following commands start in the repository root. Select the actual Python
executable in your environment. On Windows use its corresponding executable.

```sh
export SETEC_PYTHON="$(command -v python3)"
export setec_hermetic_backend=stub
"$SETEC_PYTHON" desktop/sidecar/vp_sidecar.py health
cargo run --offline --manifest-path desktop/src-tauri/Cargo.toml
```

The shell otherwise uses `python3` (`python` on Windows). It runs the sidecar
with isolated Python and passes the bundled plugin root explicitly. The
standalone CLI uses `--plugin-root PATH` before the subcommand, then
`SETEC_PLUGIN_ROOT`, then the repository plugin. Health reads plugin metadata.
It does not test model readiness.

Choose a folder of earlier UTF-8 .txt or .md files and a separate draft.
Leave **Skip spaCy grammar features** checked for model-free comparison.
With the stub set, the optional LuAR step returns a refusal. On Apple silicon
LuAR always uses CPU because MPS fails during scoring. The first workflow
also selects CPU for LuAR on other platforms.

The static frontend needs no npm install. Opening `frontend/index.html` in a
browser shows the preview message and disabled native controls. Some browsers
block ES modules on file URLs. The desktop app loads the assets internally.
With the strict CSP, Tauri may report a blocked IPC fetch and use its native
postMessage fallback.

## Inspect the bridge

```sh
vp=desktop/sidecar/vp_sidecar.py
"$SETEC_PYTHON" "$vp" model-packs
"$SETEC_PYTHON" "$vp" verify-pack --file "$FILE" --expected-sha256 "$DIGEST"
"$SETEC_PYTHON" "$vp" recommend --situation "Has my punctuation changed?"
"$SETEC_PYTHON" "$vp" run-tool --tool punctuation_cadence_audit --draft "$DRAFT"
"$SETEC_PYTHON" "$vp" run-first-workflow --draft "$DRAFT" --baseline-dir "$EARLIER" --no-spacy
```

Each command prints JSON. Invalid requests exit 2. For a completed check read
`envelope.available` and, on refusal, `envelope.reason`. The workflow returns
a `results` array of the same records. Warnings, the complete claim license and
the explanation travel with the original envelope. The desktop adds no rating.
A completed checksum comparison returns `ok: false` on mismatch.

The bridge uses only `setec_run.py`, `explain.py` and `capabilities.py`.
At the train base `4dc548e8`, `surprisal_audit` has no `json_delivery` in its
capability. It therefore returns the dispatcher's unknown-surface refusal,
including in stub mode. Enabling it requires a producer contract change.
LAPD defaults to the Qwen 0.5B pair, local files only and a 1,024-token cap.
Recommendations use installed dependencies, the desktop allowlist, dispatcher
registration and local weight presence. They exclude live judges.

## Local weights and limits

`model-packs --pack-dir PATH` inspects a Hugging Face hub cache containing
`models--ORG--NAME/snapshots/REVISION/model.safetensors`. Set `HF_HUB_CACHE`
before launch to use a different runtime cache. Picking a folder for inspection
does not change the runtime cache. The inventory checks for nonempty files,
including both Qwen files. It does not load models or validate tokenizers,
custom code or file contents. The verifier streams one selected file and
compares its digest with the supplied hex value. Only the Qwen files have
reference hashes here. Verification is separate from execution.

Default Qwen and TinyLlama requests specify the catalog revisions. LuAR's
current CLI uses cached `main` and cannot pin its custom code by revision.
Use only a trusted cache. Enforcing a verified release manifest and binding
all model loads to it are still open. Offline environment flags and stub tests
alone cannot demonstrate zero outbound connections.

## Test and build

From the repository root with the prepared environment above, run

```sh
"$SETEC_PYTHON" -m pytest plugins/setec-voiceprint/scripts/tests/test_vp_desktop_sidecar.py \
  plugins/setec-voiceprint/scripts/tests/test_vp_offline_prototype.py \
  plugins/setec-voiceprint/scripts/tests/test_lapd_audit.py
node --check desktop/frontend/app.js
cd desktop/src-tauri
cargo check --locked --offline
cargo test --locked --offline
cargo build --locked --offline --features custom-protocol
```

The last command builds a local executable. For a development bundle, use
`CARGO_NET_OFFLINE=true cargo tauri build` from `desktop/` with the Tauri v2
CLI and packaging tools already installed. Build from a clean checkout since
resource directories are copied recursively. The cross-target lockfile includes
Tauri's mobile dependencies. Check the actual desktop graph with
`cargo tree --offline -i reqwest` in `src-tauri/`.

Before alpha, bundle platform-specific Python, spaCy and torch dependencies,
verify redistribution rights and pack integrity, complete Code-PC LAPD
measurement, sign and notarize as applicable, and run the full disconnected
acceptance procedure with real models and network monitoring. No alpha
acceptance or release is implied.
