#!/usr/bin/env python3
"""Write the desktop app's third-party license notice and CycloneDX SBOMs.

Covers the Rust crates in the Tauri shell (cargo-about, cargo-cyclonedx), the
python-build-standalone runtime and the libraries it bundles, and every Python
distribution installed in a staged runtime. Writes into OUT:

  THIRD_PARTY_LICENSES.txt   all notices, one file
  sbom-rust.cdx.json         cargo-cyclonedx output for the desktop crate
  sbom-python.cdx.json       Python distributions in the staged runtime

Needs cargo-about and cargo-cyclonedx on PATH and the crates already cached.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[1]
TAURI = DESKTOP / "src-tauri"
PBS_LICENSES = DESKTOP / "licenses" / "python-build-standalone"
RULE = "-" * 78

# Runs inside the staged interpreter, so it sees that runtime's site-packages.
INVENTORY = r"""
import importlib.metadata as md, json, sys
rows = []
for dist in md.distributions():
    meta = dist.metadata
    classifiers = [c.split(" :: ")[-1] for c in meta.get_all("Classifier") or []
                   if c.startswith("License ::")]
    texts = []
    for f in dist.files or []:
        name = f.name.upper()
        if any(k in name for k in ("LICEN", "COPYING", "NOTICE", "AUTHORS")):
            try:
                texts.append({"path": str(f), "text": f.read_text(encoding="utf-8")})
            except (OSError, UnicodeDecodeError):
                pass
    rows.append({"name": meta["Name"], "version": dist.version,
                 "expression": meta.get("License-Expression"),
                 "license": (meta.get("License") or "").strip(),
                 "classifiers": classifiers, "homepage": meta.get("Home-page"),
                 "texts": sorted(texts, key=lambda t: t["path"])})
json.dump(sorted(rows, key=lambda r: r["name"].lower()), sys.stdout)
"""


def runtime_python(runtime):
    for relative in ("bin/python3", "python.exe"):
        if (runtime / relative).is_file():
            return runtime / relative
    raise ValueError(f"No bin/python3 or python.exe in {runtime}.")


def python_inventory(runtime):
    out = subprocess.run([str(runtime_python(runtime)), "-I", "-B", "-c", INVENTORY],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def license_label(row):
    if row["expression"]:
        return row["expression"]
    # Some projects paste the whole license text into License; keep the first line.
    first = row["license"].splitlines()[0] if row["license"] else ""
    if first and len(first) <= 80 and "copyright" not in first.lower():
        return first
    return "; ".join(row["classifiers"]) or "see license text"


def rust_notice():
    env = {**os.environ, "CARGO_NET_OFFLINE": "true"}
    out = subprocess.run(["cargo", "about", "generate", "--frozen",
                          "--manifest-path", str(TAURI / "Cargo.toml"), str(TAURI / "about.hbs")],
                         capture_output=True, text=True, check=True, cwd=TAURI, env=env)
    return out.stdout


def rust_sbom(dest):
    env = {**os.environ, "CARGO_NET_OFFLINE": "true"}
    with tempfile.TemporaryDirectory() as scratch:
        # cargo-cyclonedx writes beside the manifest; move it out at once.
        name = "sbom-rust-" + Path(scratch).name
        subprocess.run(["cargo", "cyclonedx", "--manifest-path", str(TAURI / "Cargo.toml"),
                        "--format", "json", "--override-filename", name, "--no-build-deps"],
                       capture_output=True, text=True, check=True, cwd=TAURI, env=env)
        shutil.move(TAURI / f"{name}.json", dest)


def python_sbom(rows, dest):
    components = []
    for row in rows:
        component = {"type": "library", "name": row["name"], "version": row["version"],
                     "purl": f"pkg:pypi/{row['name'].lower().replace('_', '-')}@{row['version']}"}
        label = license_label(row)
        if row["expression"]:
            component["licenses"] = [{"expression": row["expression"]}]
        elif label != "see license text":
            component["licenses"] = [{"license": {"name": label}}]
        components.append(component)
    dest.write_text(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
                                "metadata": {"component": {"type": "application",
                                                           "name": "SETEC Voiceprint Python runtime"}},
                                "components": components}, indent=2) + "\n", encoding="utf-8")


def notice(rows, rust_text):
    parts = ["SETEC Voiceprint desktop: third-party notices", "=" * 46, "",
             "This app bundles the software listed below under the licenses shown.", ""]
    parts += [rust_text.rstrip(), "", "=" * 78, ""]
    parts += ["Python runtime (python-build-standalone build of CPython)",
              "=" * 57, "",
              "CPython and the libraries compiled into this build. Some files cover",
              "libraries that are present only on other platforms.", ""]
    for path in sorted(PBS_LICENSES.glob("*.txt")):
        parts += [RULE, path.stem.removeprefix("LICENSE."), "",
                  path.read_text(encoding="utf-8").rstrip(), ""]
    if rows:
        parts += ["=" * 78, "", "Python packages", "=" * 15, ""]
        parts += [f"{r['name']} {r['version']}: {license_label(r)}" for r in rows]
        parts.append("")
        for row in rows:
            parts += [RULE, f"{row['name']} {row['version']}: {license_label(row)}", ""]
            if row["texts"]:
                for text in row["texts"]:
                    parts += [f"[{text['path']}]", text["text"].rstrip(), ""]
            else:
                parts += ["No license file ships in this distribution; see "
                          + (row["homepage"] or "the project's PyPI page") + ".", ""]
    return "\n".join(parts) + "\n"


def generate(out_dir, runtime):
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = python_inventory(runtime) if runtime else []
    (out_dir / "THIRD_PARTY_LICENSES.txt").write_text(notice(rows, rust_notice()), encoding="utf-8")
    rust_sbom(out_dir / "sbom-rust.cdx.json")
    if runtime:
        python_sbom(rows, out_dir / "sbom-python.cdx.json")
    missing = [r["name"] for r in rows if not r["texts"]]
    return {"out_dir": str(out_dir), "python_distributions": len(rows),
            "python_without_license_file": missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--python-runtime", type=Path,
                        help="Staged runtime directory (the one holding bin/python3 or python.exe)")
    args = parser.parse_args()
    runtime = args.python_runtime.expanduser().resolve() if args.python_runtime else None
    try:
        print(json.dumps(generate(args.out_dir.expanduser().resolve(), runtime)))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", None)
        parser.error(f"{exc}\n{detail}" if detail else str(exc))


if __name__ == "__main__":
    sys.exit(main())
