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
import tempfile

DESKTOP = Path(__file__).resolve().parents[1]
TAURI = DESKTOP / "src-tauri"
PLUGIN = DESKTOP.parent / "plugins" / "setec-voiceprint"
EXECUTABLE = "setec-voiceprint-desktop"
IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc")


def assemble(out_dir, binary, runtime):
    config = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    name = config["productName"]
    app = out_dir / f"{name}.app"
    if app.exists() or app.is_symlink():
        raise ValueError(f"{app} already exists. Choose a fresh --out-dir.")
    if not binary.is_file():
        raise ValueError(f"Missing desktop executable: {binary}")
    sources = [(DESKTOP / "sidecar", "sidecar"), (PLUGIN, "plugins/setec-voiceprint")]
    if runtime:
        sources.append((runtime, "python"))
    for source, _ in sources:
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
        for source, relative in sources:
            shutil.copytree(source, resources / relative, symlinks=True, ignore=IGNORE)
        if runtime:
            python = resources / "python/bin/python3"
            if not python.is_file() or not python.resolve().is_relative_to(resources / "python"):
                raise ValueError("Provide a relocatable Python runtime with bin/python3 inside it.")
            python.chmod(python.stat().st_mode | stat.S_IXUSR)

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
        "signing": "unsigned by assembler (input binary may be ad-hoc signed)",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=DESKTOP / "dist")
    parser.add_argument("--python-runtime", type=Path, help="Relocatable runtime with bin/python3")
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
        runtime = args.python_runtime.expanduser().resolve() if args.python_runtime else None
        print(json.dumps(assemble(args.out_dir.expanduser().resolve(), binary.expanduser(), runtime)))
    except (OSError, ValueError, shutil.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
