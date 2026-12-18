# SETEC Voiceprint desktop

[VP-APP-1](../specs/vp-offline-app.md), Option A, with separate local model packs.
This local development build includes the Python sidecar and Voiceprint
plugin. Supply a prepared interpreter and dependencies on the host or stage
a relocatable runtime in the macOS bundle. There is no HTTP server, package downloader, updater or JS shell.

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

The shell uses a nonempty `SETEC_PYTHON` first, so your own environment
(for example one with torch already installed) overrides the bundled runtime.
Otherwise it uses `python/bin/python3` in app resources (`python/python.exe`
on Windows), then `python3` (`python` on Windows). An override environment
needs the core dependencies too. It runs the sidecar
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
"$SETEC_PYTHON" "$vp" verify-manifest
"$SETEC_PYTHON" "$vp" verify-manifest --pack luar_mud --pack-dir "$HF_HUB_CACHE"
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

The bridge dispatches checks through `setec_run.py`, including
`surprisal_audit` with TinyLlama. Stub mode deliberately returns
`missing_dependency` for model checks. Unset `setec_hermetic_backend` to run
with an installed local pack. LAPD defaults to the Qwen 0.5B pair with a
1,024-token cap. The tool picker filters on installed dependencies, dispatcher
registration and pack presence. It excludes live judges.

## Local packs and verification

[pack_manifest.json](sidecar/pack_manifest.json) pins the Route b Apache-2.0
packs. Model files stay in the local Hugging Face hub cache, outside the app.

| Pack key | Pinned files | Approximate size |
| --- | --- | --- |
| `luar_mud` | LuAR-MUD weights, `config.py`, `model.py` | 330 MB |
| `tinyllama_1_1b` | TinyLlama intermediate weights | 4.4 GB |
| `lapd_qwen25_0_5b` | Qwen2.5 base and instruct weights | 1.98 GB |

Set `HF_HUB_CACHE` before launch to change the runtime cache. Picking a folder
in **Model Packs** or using `--pack-dir PATH` only changes the inspection root.
Paths follow `models--ORG--NAME/snapshots/REVISION/FILENAME`.

- **Check local files** checks for nonempty files. Expand a filename for its
  path, expected size and SHA-256. **Use for verification** fills in the single
  file form.
- **Verify all pinned files** streams the listed files and checks size and
  SHA-256. The CLI equivalent is `verify-manifest`. Pass `--pack KEY` for one
  pack. Inspect the JSON `ok` fields for the overall, pack and file results.
- The default desktop model checks request pinned revisions and cache-only
  loading. Before a non-stub LuAR run, the bridge checks both Python files
  and uses a fresh Transformers modules cache. Missing or altered code stops
  the launch. Standalone `voice_fingerprint.py` accepts `--revision` and
  `--local-files-only` (also `SETEC_LOCAL_FILES_ONLY=1`). It reports a requested
  revision in `results`. The automatic code check belongs to the desktop bridge.

Use a trusted cache. Weight verification is manual. The manifest covers the
listed files only. Tokenizers, other configuration, Python dependencies and
actual model readiness require separate checks.

## Assemble a macOS app locally

From the repository root, with crates already cached, run

```sh
python3 desktop/scripts/package_macos_app.py
```

The assembler runs a locked offline release build with `custom-protocol`
and writes `desktop/dist/SETEC Voiceprint.app`. Its JSON summary includes
the executable and resources paths, runtime presence and signing status.
Use a fresh `--out-dir` for another build. To reuse an existing executable
and include a prepared runtime with its dependencies, run

```sh
python3 desktop/scripts/package_macos_app.py --out-dir desktop/dist/with-python \
  --skip-cargo-build --binary desktop/src-tauri/target/release/setec-voiceprint-desktop \
  --python-runtime "$RELOCATABLE_PYTHON"
```

The runtime must contain `bin/python3` that resolves inside the copied tree.
Symlinks are preserved. A host virtual environment linked to a system Python
is unsuitable. The assembler performs no signing or notarization. The input
executable may already carry a linker-generated ad-hoc signature.

### Stage a relocatable runtime

[stage_python_runtime.py](scripts/stage_python_runtime.py) downloads the
pinned python-build-standalone CPython 3.12 build, checks its SHA-256, and
installs the core requirements, the `en_core_web_sm` pipeline and
[requirements-models.txt](requirements-models.txt) (torch, transformers and
einops for LuAR, surprisal and LAPD) with that interpreter's own pip. Run it on the platform you stage for: macOS arm64, or
Windows x64 (where the runtime holds `python.exe`). `--archive PATH` uses an
already downloaded archive, and `--requirements FILE` (repeatable) replaces
both requirements files, for example to stage the core runtime alone. The download uses the OS trust store when
`truststore` is installed, or `certifi`; if it fails with
`CERTIFICATE_VERIFY_FAILED` (seen on Windows), install one of them first.

```sh
python3 desktop/scripts/stage_python_runtime.py --out-dir "$STAGING"
python3 desktop/scripts/package_macos_app.py --python-runtime "$STAGING/python" --licenses
```

`package_macos_app.py --stage-python` does both steps in one run, staging
into a temporary directory. On macOS arm64 the runtime is about 980 MB with
torch and 300 MB without, and the assembled app about 1 GB. Model weights stay
in the Hugging Face cache, outside the app.
The shell runs the sidecar with `-I -B`, so the bundle is never written to.

### Third-party notices and SBOMs

`--licenses` runs [third_party_licenses.py](scripts/third_party_licenses.py),
which writes `Resources/licenses/THIRD_PARTY_LICENSES.txt`,
`sbom-rust.cdx.json` and `sbom-python.cdx.json`. Rust crates come from
`cargo about` ([about.toml](src-tauri/about.toml)) and `cargo cyclonedx`, so
install both and cache the crates first. The CPython and bundled-library
licenses for the pinned build are in
[licenses/python-build-standalone](licenses/python-build-standalone). Python
packages are read from the staged runtime's installed metadata. Run the
script directly with `--out-dir` to inspect the notices without assembling.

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

The last command builds a local debug executable. The release assembler
above embeds the frontend in the executable and copies the sidecar and plugin
as resources. Source trees should contain only files intended for the app.

Before alpha acceptance, stage and validate the platform runtimes, review the
generated notices, complete Code-PC LAPD measurement, sign and
notarize as applicable, and run the disconnected acceptance procedure with
real models and network monitoring. Offline flags and stub tests alone cannot
establish zero outbound connections.
