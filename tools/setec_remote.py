#!/usr/bin/env python3
"""Attended Colab handoff. Only run and explicit CPU parity capture load models."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN = REPO_ROOT / "plugins/setec-voiceprint"
sys.path.insert(0, str(PLUGIN / "scripts"))

from setec.core import remote_bundle as rb
from setec.core.hermetic import stub_active
from setec.core.surprisal_backend import SurprisalBackend


def installed():
    version = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
    commit = None
    if (REPO_ROOT / ".git").exists():
        commit = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    return version, commit


def pack(args):
    roles = rb.ROLES[args.tool]
    supplied = {k for k in ("backend", "scorer", "observer", "base", "aligned")
                if getattr(args, k) or getattr(args, k + "_revision") is not None}
    if args.pair:
        rb.require(args.tool == "lapd_audit" and not supplied, "Use --pair alone for LAPD")
        models = {role: rb.resolve_model(mid, rb.ALLOWED_MODELS[mid]["revision"])
                  for role, mid in zip(roles, rb.ALLOWED_LAPD_PAIRS[args.pair])}
    else:
        rb.require(supplied == set(roles), f"Expected model roles {roles}")
        models = {role: rb.resolve_model(getattr(args, role), getattr(args, role + "_revision"))
                  for role in roles}
    version, commit = installed()
    return rb.pack_bundle(args.inputs, tool=args.tool, models=models, provenance=args.provenance,
                          params=rb.parse_json(args.params), dtype=args.dtype,
                          setec_version=version, setec_commit=commit, output_dir=args.output_dir,
                          protected_list=args.protected_list, dry_run=args.dry_run)


class JobBackend(SurprisalBackend):
    """One resident checkpoint per role. LAPD calls unload even in simultaneous mode.

    In sequential mode park inactive weights in host RAM between passes, and
    check placement again before the next forward. Never run inference there.
    """
    sequential = False
    parked = False
    ids = None  # Token IDs for parity capture: the preview or the scoring call sets them.

    def placement(self):
        """The one device the weights are on now, or None if missing or mixed.

        A parked model keeps the device it was last checked on.
        """
        if not self.parked:
            devices = {str(p.device) for p in self._model.parameters()}
            # Record even a wrong placement, so the run loop can stop on it.
            self.actual = devices.pop() if len(devices) == 1 else None
        return self.actual

    def _load(self):
        model, tokenizer = super()._load()
        if self.parked:
            model.to(self.device)
            self.parked = False
        rb.require(self.placement(), f"Missing or mixed parameter devices for {self.model_id}")
        rb.check_devices({"model": self.actual}, ["model"], self.device)
        return model, tokenizer

    def unload(self):
        if self.sequential and not self.parked and self._model is not None:
            # Check before parking, since the next load moves the weights back.
            rb.check_devices({"model": self.placement()}, ["model"], self.device)
            self._model.to("cpu")
            self.parked = True
            cuda = getattr(sys.modules.get("torch"), "cuda", None)
            if cuda is not None and cuda.is_available() and callable(getattr(cuda, "empty_cache", None)):
                cuda.empty_cache()

    def inspect_tokenizer_and_config(self):
        # Reuse the exact tokenizer and context loaded for this checkpoint.
        return self.inspection

    def score_text(self, text, **kwargs):
        result = super().score_text(text, **kwargs)
        self.series = result[0] if isinstance(result, tuple) else result
        return result

    def score_text_with_distributions(self, text):
        result = super().score_text_with_distributions(text)
        self.ids = result[2]
        return result


def prepare(job, texts, device):
    rb.require(not stub_active(), "Hermetic mode disables scoring")
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    import torch
    import transformers

    if device == "cuda":
        rb.require(torch.cuda.is_available(), "CUDA required. Select a T4, L4 or A100 GPU runtime.")
        if job["dtype"] == "bf16":
            rb.require(torch.cuda.get_device_capability()[0] >= 8 and torch.cuda.is_bf16_supported(), "This GPU does not support bf16")
    execution = dict(mode="remote_colab_notebook", gpu=torch.cuda.get_device_name() if device == "cuda" else None,
                     torch=str(torch.__version__), transformers=transformers.__version__,
                     dtype=job["dtype"], models={}, parity="not_checked")
    backends = {}
    lapd = job["tool"] == "lapd_audit"
    print(f"{len(texts)} input(s), {device}, {job['dtype']}", flush=True)
    for role, pin in job["models"].items():
        print(f"{role} {pin['id']} @ {pin['revision']}", flush=True)
        backend = JobBackend(pin["id"], revision=pin["revision"], dtype=job["dtype"],
                             device=device, local_files_only=device == "cpu")
        backend.sequential = lapd and job["params"].get("load_mode") != "simultaneous"
        model, tokenizer = backend._load()
        identity = backend.tokenizer_identity()
        rb.require(identity.get("vocab_sha256"), f"Missing tokenizer fingerprint for {role}")
        backend.inspection = dict(tokenizer=tokenizer, tokenizer_identity=identity,
                                  max_position_embeddings=backend._context_limit(model.config))
        identifier = backend.identifier_block()
        rb.require(identifier["dtype_loaded"] == job["dtype"], "Loaded dtype mismatch")
        execution["models"][role] = dict(identifier_block=identifier, tokenizer_identity=identity)
        for name, text in texts.items():
            try:
                if lapd:
                    ids = tokenizer(text, add_special_tokens=False, truncation=False)["input_ids"]
                else:
                    ids = tokenizer(text, return_tensors="pt")["input_ids"][0].tolist()
            except Exception as exc:
                # Only a preview. If scoring meets the same failure, it records it for this input.
                print(f"  {name}  no token count ({type(exc).__name__}: {exc})", flush=True)
                continue
            print(f"  {name}  {len(ids)} tokens", flush=True)
            if len(texts) == 1:
                backend.ids = ids
        backend.unload()
        backends[role] = backend
    return execution, backends


def score(job, name, text, backends):
    from setec.core.textprims import count_words_alpha_lower
    from setec.surfaces import binoculars_audit, lapd_audit, surprisal_audit

    params = job["params"]
    if job["tool"] == "surprisal_audit":
        audit = surprisal_audit.audit_surprisal(text, **backends, **params)
        rb.require(audit["available"], audit.get("reason", "Surprisal unavailable"))
        audit["backend"] = backends["backend"].identifier_block()
        return surprisal_audit.build_audit_payload(audit, target_path=Path(name))
    if job["tool"] == "lapd_audit":
        surface = lapd_audit
        ids = tuple(backends[r].model_id for r in ("base", "aligned"))
        alias = next((k for k, pair in surface.LAPD_MODEL_PAIRS.items() if pair == ids), None)
        results = surface.audit(text, **backends, pair_alias=alias, **params)
    else:
        surface = binoculars_audit
        results = surface.audit(text, **backends, use_cross_perplexity=True)
    return surface.compose_envelope(target_path=Path(name), target_words=count_words_alpha_lower(text),
                                    results=results)


def write_atomic(path, obj):
    # Outside results/ so an interrupted temporary write never becomes an archive member.
    with NamedTemporaryFile(dir=path.parent.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(rb.dump(obj).encode("utf-8"))
    tmp.replace(path)


def download(folder, job):
    manifest, valid = rb.validate_results_archive(folder, job)
    out = folder.parent / "results.zip"
    with ZipFile(out, "w", ZIP_DEFLATED) as archive:
        archive.writestr("result.json", rb.dump(manifest))
        for filename, envelope in valid.items():
            archive.writestr(filename, rb.dump(envelope))
    return out


def restore(folder, partial, job, commit, execution):
    manifest = dict(job_id=job["job_id"], tool=job["tool"], setec_version=job["setec_version"],
                    setec_commit=commit, execution=execution,
                    inputs=[dict(name=i["name"], status="pending") for i in job["inputs"]])
    source = folder if (folder / "result.json").exists() else partial
    valid = {}
    if source:
        try:
            previous, valid = rb.validate_results_archive(
                source, job, runtime=dict(execution, setec_commit=commit))
        except rb.RuntimeMismatch as exc:
            print(f"{exc}. Starting fresh.", flush=True)
        else:
            manifest["inputs"] = previous["inputs"]
    folder.mkdir(parents=True, exist_ok=True)
    for entry in manifest["inputs"]:
        filename = rb.envelope_name(entry["name"])
        path = folder / filename
        if entry["status"] == "complete":
            if source != folder:
                write_atomic(path, valid[filename])
            continue
        if "reason" in entry:
            print(f"Retrying {entry['name']} ({entry['reason']})", flush=True)
        path.unlink(missing_ok=True)
        name = entry["name"]
        entry.clear()
        entry.update(name=name, status="pending")
    write_atomic(folder / "result.json", manifest)
    return manifest


def capture(path, job, commit, backends, envelope, execution):
    first = next(iter(backends.values()))
    rb.require(all(b.ids is not None for b in backends.values()), "No token IDs to record for parity")
    rb.require(all(b.ids == first.ids for b in backends.values()), "Different token sequences")
    data = dict(job=job, commit=commit, envelope=envelope, token_ids=first.ids,
                devices={r: b.placement() for r, b in backends.items()},
                torch=execution["torch"], transformers=execution["transformers"])
    if job["tool"] == "surprisal_audit":
        data.update(series=first.series, max_context=first.inspection["max_position_embeddings"])
    path.write_text(rb.dump(data), encoding="utf-8")


def run(args, device="cuda"):
    job, texts = rb.read_bundle(args.bundle)
    version, commit = installed()
    rb.require(version == job["setec_version"], f"Open Voiceprint {job['setec_version']} for this bundle")
    rb.require(commit and job["setec_commit"] in (None, commit), "Wrong or missing setec_commit")
    if args.parity_output:
        rb.require(len(texts) == 1 and job["dtype"] == "fp32", "Parity requires one fp32 input")
    if device == "cpu":
        execution, backends = prepare(job, texts, device)
        name, text = next(iter(texts.items()))
        envelope = score(job, name, text, backends)
        rb.validate_envelope_for_tool(envelope, job, name)
        capture(args.parity_output, job, commit, backends, envelope, execution)
        return args.parity_output

    folder = args.work_dir / "results"
    if args.download_only:
        return download(folder, job)
    if args.parity_output:
        rb.require(not args.resume and not folder.exists(), "Parity capture requires a fresh work directory")
    execution, backends = prepare(job, texts, device)
    manifest = restore(folder, args.resume, job, commit, execution)
    failures = []
    try:
        for n, entry in enumerate(manifest["inputs"], 1):
            name = entry["name"]
            if entry["status"] == "complete":
                print(f"Already complete {name}", flush=True)
                continue
            print(f"[{n}/{len(texts)}] Scoring {name}", flush=True)
            try:
                envelope = score(job, name, texts[name], backends)
                rb.validate_envelope_for_tool(envelope, job, name)
                devices = {r: b.placement() for r, b in backends.items()}
                rb.check_devices(devices, job["models"])
                if args.parity_output:
                    capture(args.parity_output, job, commit, backends, envelope, execution)
                filename = rb.envelope_name(name)
                write_atomic(folder / filename, envelope)
            except Exception as exc:
                # Record the failure and go on, so one bad input cannot block the rest.
                entry.update(status="failed", reason=f"{type(exc).__name__}: {exc}")
                write_atomic(folder / "result.json", manifest)
                print(f"{name} failed: {entry['reason']}", flush=True)
                failures.append(f"{name} ({entry['reason']})")
                # A model off the GPU fails every input alike, so it stops the run. Check the
                # weights themselves: surprisal_audit reports a backend ValueError as unavailable.
                rb.check_devices({r: b.placement() for r, b in backends.items()}, job["models"])
                continue
            entry.update(status="complete", envelope=filename, devices=devices,
                         gpu=execution["gpu"], torch=execution["torch"], transformers=execution["transformers"])
            write_atomic(folder / "result.json", manifest)
    finally:
        out = download(folder, job)
    if failures:
        raise RuntimeError(f"{len(failures)} of {len(texts)} inputs failed: " + "; ".join(failures))
    return out


def out_of_memory(message):
    """True only for a real allocation failure, not for advice text that mentions memory."""
    return bool(re.search(r"\b(?:MemoryError|OutOfMemoryError)\b|CUDA out of memory", message))


def main(argv=None):
    # File imports and -P launches may omit tools/ from sys.path. Load the
    # sibling without consulting the caller's import path or process argv.
    spec = importlib.util.spec_from_file_location("_console", REPO_ROOT / "tools/_console.py")
    console = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(console)
    console.enable_utf8_stdio()
    parser = argparse.ArgumentParser(prog="setec remote")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pack", allow_abbrev=False)
    p.add_argument("inputs", nargs="+", type=Path)
    p.add_argument("--tool", choices=rb.ROLES, required=True)
    p.add_argument("--provenance", choices=rb.PROVENANCE, required=True)
    p.add_argument("--dtype", choices=rb.DTYPES, default="fp32")
    p.add_argument("--params", default="{}", help="JSON object of tool-specific options")
    p.add_argument("--pair", choices=rb.ALLOWED_LAPD_PAIRS)
    for role in ("backend", "scorer", "observer", "base", "aligned"):
        p.add_argument("--model" if role == "backend" else "--" + role, dest=role)
        p.add_argument("--revision" if role == "backend" else f"--{role}-revision", dest=role + "_revision")
    p.add_argument("--protected-list", type=Path)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--output-dir", type=Path, default=Path("."))
    p = sub.add_parser("import")
    p.add_argument("results", type=Path)
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, default=Path("."))
    p = sub.add_parser("run")
    p.add_argument("bundle", type=Path)
    p.add_argument("--work-dir", type=Path, default=Path("."))
    p.add_argument("--resume", type=Path, help="Partial results zip for a new runtime")
    p.add_argument("--download-only", action="store_true")
    p.add_argument("--parity-output", type=Path, help="Record a fresh single-input fp32 run separately")
    p = sub.add_parser("parity")
    p.add_argument("--bundle", type=Path, help="Capture local CPU scores using cached weights")
    p.add_argument("--parity-output", type=Path)
    p.add_argument("--cpu", type=Path)
    p.add_argument("--gpu", type=Path)
    sub.add_parser("allowlist")
    args = parser.parse_args(argv)
    try:
        if args.command == "allowlist":
            print(rb.dump(dict(models=rb.ALLOWED_MODELS, lapd_pairs=rb.ALLOWED_LAPD_PAIRS)))
        elif args.command == "pack":
            out = pack(args)
            if out:
                print(out)
        elif args.command == "import":
            out, imported = rb.import_results(args.results, bundle=args.bundle, output_dir=args.output_dir)
            print(out)
            if not imported:
                print("import failed: no complete envelope was imported. See README.txt there.",
                      file=sys.stderr)
                return 1
        elif args.command == "run":
            print(run(args))
        elif args.bundle and args.parity_output and not (args.cpu or args.gpu):
            print(run(args, "cpu"))
        elif args.cpu and args.gpu and not (args.bundle or args.parity_output):
            cpu, gpu = rb.parse_json(args.cpu.read_bytes()), rb.parse_json(args.gpu.read_bytes())
            rb.compare_parity(cpu, gpu)
            print("Parity passed for this fixture and configuration only.")
            for side, data in (("CPU", cpu), ("GPU", gpu)):
                print(f"{side}: torch {data['torch']}, transformers {data['transformers']}")
        else:
            parser.error("Use --bundle and --parity-output, or --cpu and --gpu")
    except (OSError, BadZipFile, ValueError, RuntimeError, EOFError, ImportError,
            subprocess.CalledProcessError, MemoryError, OverflowError) as exc:
        print(f"{args.command} failed: {exc}", file=sys.stderr)
        if isinstance(exc, MemoryError) or out_of_memory(str(exc)):
            print("Try a shorter input or smaller model. fp16 has no parity check.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
