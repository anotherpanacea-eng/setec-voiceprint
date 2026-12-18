#!/usr/bin/env python3
"""Stage a relocatable CPython runtime with Voiceprint's core dependencies.

The runtime is python-build-standalone's install_only_stripped build, pinned by
release and SHA-256. Run it on the platform you stage for (macOS arm64 or
Windows x64): dependencies are installed with the staged interpreter's own pip.
The result is OUT/python, ready for package_macos_app.py --python-runtime.
"""

import argparse
import hashlib
import json
import platform
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[1]
PLUGIN = DESKTOP.parent / "plugins" / "setec-voiceprint"
RELEASE = "20261211"
PYTHON_VERSION = "3.12.16"
URL = "https://github.com/astral-sh/python-build-standalone/releases/download/{release}/{name}"
TARGETS = {
    "macos-arm64": {
        "triple": "aarch64-apple-darwin",
        "sha256": "3bd0bed8be496ce15ab7cd4e6d0426a43d72c238c3e101a618f078b8204ce937",
        "python": "bin/python3",
    },
    "windows-x64": {
        "triple": "x86_64-pc-windows-msvc",
        "sha256": "7e10570ab4d0c7b21560f86ddf8b2214f4192a9ec4428c57b8250adab68755cd",
        "python": "python.exe",
    },
}
# Matches spaCy 3.8.x. The desktop's grammar features use this pipeline.
SPACY_MODEL = ("https://github.com/explosion/spacy-models/releases/download/"
               "en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"
               "#sha256=1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85")


def host_target():
    machine = platform.machine().lower()
    if sys.platform == "darwin" and machine == "arm64":
        return "macos-arm64"
    if sys.platform == "win32" and machine in {"amd64", "x86_64"}:
        return "windows-x64"
    return None


def archive_name(target):
    return f"cpython-{PYTHON_VERSION}+{RELEASE}-{TARGETS[target]['triple']}-install_only_stripped.tar.gz"


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tls_context():
    # Some Windows Pythons verify against no CA store and fail with
    # CERTIFICATE_VERIFY_FAILED. Prefer the OS trust store, then certifi.
    # The archive's SHA-256 is checked either way.
    try:
        import truststore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        pass
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return None


def fetch(target, archive, workdir):
    if archive is None:
        archive = workdir / archive_name(target)
        url = URL.format(release=RELEASE, name=archive_name(target))
        with urllib.request.urlopen(url, context=tls_context()) as response, open(archive, "wb") as out:
            shutil.copyfileobj(response, out)
    actual = sha256(archive)
    if actual != TARGETS[target]["sha256"]:
        raise ValueError(f"{archive} has SHA-256 {actual}, expected {TARGETS[target]['sha256']}.")
    return archive


def extract(archive, out_dir):
    with tarfile.open(archive) as tar:
        tar.extractall(out_dir, filter="data")
    runtime = out_dir / "python"
    if not runtime.is_dir():
        raise ValueError(f"{archive} did not contain a top-level python/ directory.")
    return runtime


def install(python, requirements, spacy_model):
    pip = [str(python), "-I", "-m", "pip", "install", "--no-cache-dir",
           "--disable-pip-version-check", "--only-binary=:all:"]
    subprocess.run(pip + [arg for path in requirements for arg in ("-r", str(path))], check=True)
    if spacy_model:
        subprocess.run(pip + [SPACY_MODEL], check=True)


def prune(runtime):
    """Drop test suites and build-only tools that the desktop never runs."""
    for pattern in ("**/__pycache__", "**/site-packages/*/tests", "**/site-packages/*/*/tests"):
        for path in runtime.glob(pattern):
            if path.is_dir():
                shutil.rmtree(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", type=Path, required=True,
                        help="Fresh directory; the runtime lands in OUT/python")
    parser.add_argument("--target", choices=sorted(TARGETS), default=host_target(),
                        help="Defaults to this host")
    parser.add_argument("--archive", type=Path,
                        help="Use an already downloaded archive instead of fetching it")
    parser.add_argument("--requirements", type=Path, action="append",
                        help="Requirements file (repeatable); default: the plugin's core "
                        "requirements plus desktop/requirements-models.txt (torch, transformers)")
    parser.add_argument("--no-spacy-model", action="store_true",
                        help="Skip the en_core_web_sm pipeline")
    args = parser.parse_args()
    if args.target is None:
        parser.error("This host has no default target. Pass --target.")
    if args.target != host_target():
        parser.error(f"Stage {args.target} on a {args.target} host: dependencies are "
                     "installed with the staged interpreter.")
    out_dir = args.out_dir.expanduser().resolve()
    if out_dir.exists() and any(out_dir.iterdir()):
        parser.error(f"{out_dir} is not empty. Choose a fresh --out-dir.")
    requirements = args.requirements or [PLUGIN / "requirements.txt",
                                          DESKTOP / "requirements-models.txt"]

    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory() as work:
            archive = fetch(args.target, args.archive, Path(work))
            runtime = extract(archive, out_dir)
        python = runtime / TARGETS[args.target]["python"]
        install(python, requirements, not args.no_spacy_model)
        prune(runtime)
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "runtime": str(runtime),
        "python": str(python),
        "target": args.target,
        "python_build_standalone": {"release": RELEASE, "python": PYTHON_VERSION,
                                    "archive": archive_name(args.target),
                                    "sha256": TARGETS[args.target]["sha256"]},
        "requirements": [str(path) for path in requirements],
        "spacy_model": None if args.no_spacy_model else SPACY_MODEL,
    }))


if __name__ == "__main__":
    main()
