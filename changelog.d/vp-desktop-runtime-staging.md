### Added

**Relocatable Python runtime and third-party notices for the desktop app (VP-APP-1).**
`desktop/scripts/stage_python_runtime.py` stages the pinned python-build-standalone
CPython 3.12.16 build (SHA-256 checked) for macOS arm64 or Windows x64 and installs
the core requirements, `en_core_web_sm` and the model tier (torch, transformers,
einops; `desktop/requirements-models.txt`) with that interpreter. `package_macos_app.py`
gains `--stage-python` and `--licenses`. `desktop/scripts/third_party_licenses.py` writes
`THIRD_PARTY_LICENSES.txt` and CycloneDX SBOMs for the Rust crates (cargo-about,
cargo-cyclonedx), the CPython build and its bundled libraries, and every installed
Python package. The assembler no longer copies the plugin's `tests/` tree
(7.9 MB of fixtures whose paths overflow Windows' 260-character limit). The shell now runs the sidecar with `-B` so a signed bundle is never
written to, a nonempty `SETEC_PYTHON` now overrides the bundled runtime, and the desktop crate declares `GPL-3.0-or-later`.
