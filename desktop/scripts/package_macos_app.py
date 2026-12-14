#!/usr/bin/env python3
"""Assemble a local macOS app from the offline Tauri build and optional Python runtime."""

import argparse
import json
import os
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile

DESKTOP = Path(__file__).resolve().parents[1]
TAURI = DESKTOP / "src-tauri"
PLUGIN = DESKTOP.parent / "plugins" / "setec-voiceprint"
EXECUTABLE = "setec-voiceprint-desktop"
IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc")
# The plugin's test suite and fixtures are not app content, and their deep
# paths overflow Windows' 260-character limit once copied into a bundle.
PLUGIN_IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", "tests")
SCRIPTS = DESKTOP / "scripts"


def assemble(out_dir, binary, runtime, licenses=False):
    config = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    name = config["productName"]
    app = out_dir / f"{name}.app"
    if app.exists() or app.is_symlink():
        raise ValueError(f"{app} already exists. Choose a fresh --out-dir.")
    if not binary.is_file():
        raise ValueError(f"Missing desktop executable: {binary}")
    sources = [(DESKTOP / "sidecar", "sidecar", IGNORE),
               (PLUGIN, "plugins/setec-voiceprint", PLUGIN_IGNORE)]
    if runtime:
        sources.append((runtime, "python", IGNORE))
    for source, _, _ in sources:
        if out_dir.is_relative_to(source):
            raise ValueError(f"Choose an output directory outside {source}.")

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_dir) as stage:
        contents = Path(stage) / "Contents"
        macos = contents / "MacOS"
        resources = contents / "Resources"
        macos.mkdir(parents=True)
        resources.mkdir()
        exe = macos / EXECUTABLE
        shutil.copy2(binary, exe)
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        shutil.copy2(TAURI / "icons/icon.icns", resources)
        for source, relative, ignore in sources:
            shutil.copytree(source, resources / relative, symlinks=True, ignore=ignore)
        if runtime:
            python = resources / "python/bin/python3"
            if not python.is_file() or not python.resolve().is_relative_to(resources / "python"):
                raise ValueError("Provide a relocatable Python runtime with bin/python3 inside it.")
            python.chmod(python.stat().st_mode | stat.S_IXUSR)
        if licenses:
            command = [sys.executable, str(SCRIPTS / "third_party_licenses.py"),
                       "--out-dir", str(resources / "licenses")]
            if runtime:
                command += ["--python-runtime", str(resources / "python")]
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL)

        (contents / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleName": name,
            "CFBundleIdentifier": config["identifier"],
            "CFBundleExecutable": EXECUTABLE,
            "CFBundleIconFile": "icon.icns",
            "CFBundlePackageType": "APPL",
            "CFBundleVersion": config["version"],
            "CFBundleShortVersionString": config["version"],
            "NSHighResolutionCapable": True,
        }))
        Path(stage).rename(app)

    return {
        "app": str(app),
        "executable": str(app / "Contents/MacOS" / EXECUTABLE),
        "resources": str(app / "Contents/Resources"),
        "python_runtime_bundled": runtime is not None,
        "licenses": str(app / "Contents/Resources/licenses") if licenses else None,
        "signing": "unsigned by assembler (input binary may be ad-hoc signed)",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DESKTOP / "dist")
    runtime = parser.add_mutually_exclusive_group()
    runtime.add_argument("--python-runtime", type=Path, help="Relocatable runtime with bin/python3")
    runtime.add_argument("--stage-python", action="store_true",
                         help="Stage a fresh runtime with stage_python_runtime.py and bundle it")
    parser.add_argument("--licenses", action="store_true",
                        help="Write THIRD_PARTY_LICENSES.txt and SBOMs to Resources/licenses "
                        "(needs cargo-about and cargo-cyclonedx)")
    parser.add_argument("--skip-cargo-build", action="store_true")
    parser.add_argument("--binary", type=Path, help="Prebuilt executable for --skip-cargo-build")
    args = parser.parse_args()
    if args.skip_cargo_build != bool(args.binary):
        parser.error("Use --skip-cargo-build and --binary PATH together.")
    binary = args.binary
    if not args.skip_cargo_build:
        subprocess.run(["cargo", "build", "--release", "--locked", "--offline",
                        "--features", "custom-protocol"], cwd=TAURI, check=True)
        binary = TAURI / os.getenv("CARGO_TARGET_DIR", "target") / "release" / EXECUTABLE
    try:
        with tempfile.TemporaryDirectory() as staging:
            runtime = args.python_runtime.expanduser().resolve() if args.python_runtime else None
            if args.stage_python:
                subprocess.run([sys.executable, str(SCRIPTS / "stage_python_runtime.py"),
                                "--out-dir", staging], check=True, stdout=subprocess.DEVNULL)
                runtime = Path(staging) / "python"
            summary = assemble(args.out_dir.expanduser().resolve(), binary.expanduser(),
                               runtime, args.licenses)
        print(json.dumps(summary))
    except (OSError, ValueError, shutil.Error, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
