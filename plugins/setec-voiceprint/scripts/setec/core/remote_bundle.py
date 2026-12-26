"""Local, standard-library file boundary for attended Colab jobs.

Never extract a member to a path supplied by an archive. Only canonical input
names cross this boundary. The original bundle is the local record of the job.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import secrets
import shutil
import zlib
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED


def _pin(alias, revision, license="Apache-2.0"):
    return dict(alias=alias, revision=revision, license=license)


ALLOWED_MODELS = {
    "openai-community/gpt2": _pin("gpt2", "607a30d783dfa663caf39e06633721c8d4cfcd7e", "MIT"),
    "TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T":
        _pin("tinyllama", "59f6f375b26bde864a6ca194a9a3044570490064"),
    "HuggingFaceTB/SmolLM2-360M": _pin("smollm2_360m", "f8027fd0eaeea54caa13c31d31b9fdc459c38b49"),
    "HuggingFaceTB/SmolLM2-360M-Instruct":
        _pin("smollm2_360m_instruct", "a10cc1512eabd3dde888204e902eca88bddb4951"),
    "Qwen/Qwen2.5-0.5B": _pin("qwen25_0_5b", "060db6499f32faf8b98477b0a26969ef7d8b9987"),
    "Qwen/Qwen2.5-0.5B-Instruct": _pin("qwen25_0_5b_instruct", "7ae557604adf67be50417f59c2c2f167def9a775"),
    "Qwen/Qwen2.5-1.5B": _pin("qwen25_1_5b", "8faed761d45a263340a0528343f099c05c9a4323"),
    "Qwen/Qwen2.5-1.5B-Instruct": _pin("qwen25_1_5b_instruct", "989aa7980e4cf806f80c7fef2b1adb7bc71aa306"),
    "HuggingFaceTB/SmolLM2-1.7B": _pin("smollm2_1_7b", "effd688a12921b4cc83e3312b6feb579f70f9c71"),
    "HuggingFaceTB/SmolLM2-1.7B-Instruct":
        _pin("smollm2_1_7b_instruct", "31b70e2e869a7173562077fd711b654946d38674"),
    "allenai/OLMo-2-0425-1B": _pin("olmo2_1b", "a1847dff35000b4271fa70afc5db10fd29fedbdf"),
    "allenai/OLMo-2-0425-1B-Instruct": _pin("olmo2_1b_instruct", "48d788eca847d4d7548f375ad03d3c9312f6139e"),
}
ALIASES = {p["alias"]: key for key, p in ALLOWED_MODELS.items()}
ALLOWED_LAPD_PAIRS = {
    alias: (model, ALIASES[alias + "_instruct"])
    for alias, model in ALIASES.items() if alias + "_instruct" in ALIASES
}
SURFACES = {
    "surprisal_audit": "smoothing_diagnosis",
    "binoculars_audit": "binoculars_discrimination",
    "lapd_audit": "lapd_alignment_discrepancy",
}
ROLES = {"surprisal_audit": ("backend",), "binoculars_audit": ("scorer", "observer"),
         "lapd_audit": ("base", "aligned")}
DTYPES = ("fp32", "bf16", "fp16")
PROVENANCE = ("public_domain", "synthetic")
REMOTE_WARNING = "Computed remotely on Google Colab; see result.json."
DESTINATION = "a Google Colab VM under your Google account, by your own upload"
RETENTION = "Google's Colab terms apply. The VM copy lasts until the runtime is deleted or reclaimed."
README = (f"This archive contains job.json and renamed text inputs for {DESTINATION}.\n"
          f"{RETENTION}\nUse Runtime > Disconnect and delete runtime. Delete local copies separately.\n")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _string(value):
    return isinstance(value, str) and bool(value.strip())


def _integer(value, minimum=1):
    return type(value) is int and value >= minimum


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _object(value, label):
    require(isinstance(value, dict), f"Expected object for {label}")
    return value


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "Duplicate JSON key")
    return obj


def parse_json(data):
    def number(s):
        n = float(s)
        require(math.isfinite(n), "Non-finite JSON number")
        return n

    return _object(json.loads(data, object_pairs_hook=_unique, parse_float=number,
                              parse_constant=number), "JSON document")


def dump(obj):
    return json.dumps(obj, indent=2, allow_nan=False) + "\n"


def resolve_model(model, revision=None):
    """Only an explicit alias may stand in for a revision at pack time."""
    if model in ALIASES:
        model = ALIASES[model]
        if revision is None:
            revision = ALLOWED_MODELS[model]["revision"]
    require(model in ALLOWED_MODELS, "Model not on allowlist")
    require(revision == ALLOWED_MODELS[model]["revision"], f"Missing or wrong revision for {model}")
    return {"id": model, "revision": revision}


def validate_config(tool, models, dtype, params):
    require(_string(tool) and tool in ROLES, "Unsupported tool")
    require(dtype in DTYPES, "Expected explicit dtype fp32, bf16 or fp16")
    require(set(_object(models, "models")) == set(ROLES[tool]), "Wrong model roles")
    for model in models.values():
        mid = _object(model, "model").get("id")
        require(_string(mid) and mid in ALLOWED_MODELS, "Model not on allowlist")
        require(model == resolve_model(mid, model.get("revision")), "Unexpected model fields")
    if tool == "lapd_audit":
        pair = tuple(models[r]["id"] for r in ROLES[tool])
        require(pair in ALLOWED_LAPD_PAIRS.values(), "Unapproved LAPD pair")
    checks = {
        "surprisal_audit": {"sliding_window": lambda x: type(x) is bool, "window_size": _integer,
                            "stride": _integer, "top_k": lambda x: _integer(x, 0)},
        "binoculars_audit": {},
        "lapd_audit": {"max_tokens": lambda x: _integer(x, 2),
                       "load_mode": lambda x: x in ("auto", "sequential", "simultaneous"),
                       "per_position": lambda x: type(x) is bool},
    }[tool]
    for key, value in _object(params, "params").items():
        require(key in checks and checks[key](value), f"Disallowed param or invalid value for {key}")


def _checked_paths(inputs, protected_list):
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    listing = Path(protected_list or config / "setec-voiceprint/protected-folders.txt").expanduser()
    protected = []
    try:
        listing.lstat()
    except FileNotFoundError:
        # Only the default location may be absent. A named list that is missing is a typo.
        if protected_list is not None:
            raise FileNotFoundError(f"Protected-folder list not found at {listing}. "
                                    "Correct the path. Pack does not run without a named list.") from None
        print(f"no protected-folder list found at {listing}")
    else:
        try:
            # utf-8-sig also accepts the byte-order mark of PowerShell 5.1's -Encoding UTF8.
            text = listing.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(f"Protected-folder list {listing} is not UTF-8. Save it as UTF-8 "
                             "(Windows PowerShell 5.1: Out-File -Encoding UTF8).") from None
        for line in text.splitlines():
            if line.strip():
                # A list may carry stray spaces, but a folder name may also begin or end with one.
                # Refuse an entry whose outer spaces decide which folder it names.
                readings = [listing.parent / Path(entry).expanduser() for entry in (line, line.strip())]
                found = {path.resolve(strict=True) for path in readings if path.exists()}
                require(len(found) < 2, f"Protected-folder entry {line!r} is ambiguous. With and without "
                        "its outer spaces it names different folders. Remove the spaces or rename one.")
                folder = found.pop() if found else readings[1].resolve(strict=True)
                require(folder.is_dir(), f"Invalid protected folder {folder}")
                protected.append(folder)
    paths = []
    for path in inputs:
        resolved = Path(path).expanduser().resolve(strict=True)
        require(resolved.is_file(), f"Expected a file at {resolved}")
        require(not any(parent.samefile(folder) for folder in protected for parent in resolved.parents),
                f"Refusing protected input {resolved}")
        paths.append(resolved)
    require(paths, "No inputs")
    return paths


def _utc():
    return datetime.now(timezone.utc).isoformat()


def pack_bundle(inputs, *, tool, models, provenance, setec_version, setec_commit=None,
                dtype="fp32", params=None, protected_list=None, output_dir=".",
                dry_run=False, confirm_fn=None):
    """Preview a single attested batch and return its zip path, or None on dry run."""
    params = {} if params is None else params
    require(provenance in PROVENANCE, "Only public_domain or synthetic provenance is allowed")
    validate_config(tool, models, dtype, params)
    job_id = secrets.token_hex(8)
    job = dict(job_id=job_id, created_utc=_utc(), setec_version=setec_version,
               setec_commit=setec_commit, tool=tool, models=models, params=params, dtype=dtype, inputs=[])
    payloads = {}
    for i, path in enumerate(_checked_paths(inputs, protected_list), 1):
        data = path.read_bytes()
        words = len(data.decode("utf-8").split())
        require(words > 0, f"No words to score in {path}")
        name = f"input-{i:03d}.txt"
        payloads[name] = data
        job["inputs"].append(dict(name=name, words=words, bytes=len(data), provenance=provenance))
        print(f"{str(path)!r} -> {name}  {words} words  {len(data)} bytes  {provenance}")
    print(f"Total {sum(map(len, payloads.values()))} bytes. Destination is {DESTINATION}.\n{RETENTION}")
    print(f"Job {job_id}  {tool}  {dtype}  {models}  {params}")
    if dry_run:
        return None
    answer = (confirm_fn or input)(f"Type {job_id} to create this local bundle: ")
    require(answer == job_id, "Confirmation did not match job id")
    job["consent"] = dict(confirmation=answer, confirmed_utc=_utc(), destination=DESTINATION)
    validate_job(job)
    out = Path(output_dir) / f"vp-remote-{job_id}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(out, "x", ZIP_DEFLATED) as archive:
        archive.writestr("job.json", dump(job))
        archive.writestr("README.txt", README)
        for name, data in payloads.items():
            archive.writestr("inputs/" + name, data)
    return out


def validate_job(job):
    require(set(job) == {"job_id", "created_utc", "setec_version", "setec_commit", "tool",
                         "models", "params", "dtype", "inputs", "consent"}, "Malformed job.json")
    require(_string(job["job_id"]) and re.fullmatch("[0-9a-f]{16}", job["job_id"]),
            "Invalid job id")
    require(_string(job["setec_version"]) and re.fullmatch(r"\d+\.\d+\.\d+", job["setec_version"]),
            "Invalid setec_version")
    commit = job["setec_commit"]
    require(commit is None or (_string(commit) and re.fullmatch("[0-9a-f]{40}", commit)),
            "Invalid setec_commit")
    consent = _object(job["consent"], "consent")
    require(consent.get("confirmation") == job["job_id"] and _string(consent.get("confirmed_utc"))
            and consent.get("destination") == DESTINATION, "Missing consent")
    validate_config(job["tool"], job["models"], job["dtype"], job["params"])
    require(isinstance(job["inputs"], list) and job["inputs"], "Missing inputs")
    for i, item in enumerate(job["inputs"], 1):
        require(_object(item, "input").get("name") == f"input-{i:03d}.txt"
                and item.get("provenance") in PROVENANCE and _integer(item.get("bytes"))
                and _integer(item.get("words")), "Invalid input metadata or provenance")


def _read(archive, name):
    try:
        return archive.read(name)
    except (BadZipFile, RuntimeError, EOFError, OSError, zlib.error) as exc:
        raise ValueError(f"Unreadable zip member {name}") from exc


def _members(archive):
    names = archive.namelist()
    require(len(set(names)) == len(names), "Duplicate zip member")
    return set(names)


def decode_input(data):
    """Return the text the shipped CLIs score for these bytes.

    They read with ``Path.read_text``, which translates CRLF and CR to LF.
    The bundle keeps the confirmed bytes unchanged.
    """
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()


def read_bundle(path):
    with ZipFile(path) as archive:
        names = _members(archive)
        require("job.json" in names, "Missing job.json")
        job = parse_json(_read(archive, "job.json"))
        validate_job(job)
        expected = {"inputs/" + item["name"] for item in job["inputs"]}
        require(names == expected | {"README.txt", "job.json"}, "Bundle files do not match job.json")
        texts = {}
        for item in job["inputs"]:
            data = _read(archive, "inputs/" + item["name"])
            text = decode_input(data)
            require(len(data) == item["bytes"] and len(text.split()) == item["words"],
                    "Input size or word count mismatch")
            texts[item["name"]] = text
    return job, texts


BIN_FIELDS = ("perplexity_ratio", "cross_perplexity_log_nats", "scorer_log_perplexity_nats")
LAPD_FIELDS = ("rai_sum_nats", "weighted_imprint_sum", "expected_weighted_imprint", "weighted_imprint_sd")
SUMMARY = ("mean_surprisal_bits", "sd_surprisal_bits", "min", "max")


def _numbers(obj, keys):
    for key in keys:
        require(_finite(obj.get(key)), f"Missing or non-finite {key}")


def _identity(block, pin, id_key="id"):
    require(_object(block, "model identity").get(id_key) == pin["id"]
            and block.get("revision") == pin["revision"], "Model or revision mismatch")


def _identifier(block, pin, dtype):
    """A backend identifier block. Both dtype fields are required, never defaulted."""
    _identity(block, pin)
    for key in ("dtype_requested", "dtype_loaded"):
        require(block.get(key) == dtype, f"Missing or mismatched {key}")


def validate_envelope_for_tool(envelope, job, name):
    """Raise ValueError on a result that cannot count as complete."""
    tool = job["tool"]
    require(_object(envelope, "envelope").get("schema_version") == "1.0", "Wrong schema_version")
    require(envelope.get("tool") == tool and envelope.get("task_surface") == SURFACES[tool],
            "Wrong tool or task_surface")
    path = _object(envelope.get("target"), "target").get("path")
    require(_string(path) and PureWindowsPath(path).name == name, "Wrong target.path")
    require(envelope.get("available") is True, "Audit unavailable")
    warnings = envelope.get("warnings")
    require(isinstance(warnings, list) and all(isinstance(w, str) for w in warnings), "Invalid warnings")
    license = _object(envelope.get("claim_license"), "claim_license")
    require(all(_string(license.get(k)) for k in ("licenses", "does_not_license")), "Empty claim_license")
    r = _object(envelope.get("results"), "results")
    for role, pin in job["models"].items():
        block = r.get(role)
        if role == "backend":
            _identifier(block, pin, job["dtype"])
        else:
            _identity(block, pin, "model_id")
            _identifier(block.get("identifier_block"), pin, job["dtype"])
    if tool == "surprisal_audit":
        require(_integer(r.get("series_length")) and _integer(r.get("n_tokens_scored"))
                and r["n_tokens_scored"] == r["series_length"] + 1, "Invalid token counts")
        _numbers(_object(r.get("summary"), "summary"), SUMMARY)
        return
    require(r.get("tokenizers_compatible") is True, "Incompatible tokenizers")
    if tool == "binoculars_audit":
        require(r.get("score_version") == "binoculars_cross_perplexity_v2",
                "Binoculars fallback (check tokenizer alignment and cross-perplexity)")
        _numbers(r, BIN_FIELDS)
        # v1 passes no threshold flags, so the producer always writes these values.
        require(r.get("thresholds") == {"low": None, "high": None}
                and r.get("verdict_band") == "uncalibrated", "Binoculars thresholds are not allowed in v1")
        licensed = _object(license.get("comparison_set"), "claim_license.comparison_set")
        require(all(k in licensed and licensed[k] is None for k in ("threshold_low", "threshold_high")),
                "Binoculars thresholds are not allowed in v1")
        return
    require(r.get("score_version") == "lapd_analytical_v1", "Wrong LAPD score_version")
    require(_integer(r.get("n_positions_scored")) and _integer(r.get("n_tokens_evaluated"))
            and r["n_positions_scored"] == r["n_tokens_evaluated"] - 1, "Invalid LAPD counts")
    _numbers(r, (*LAPD_FIELDS, "rai_mean_nats", "weighted_imprint_variance"))
    variance = r["weighted_imprint_variance"]
    require(variance >= 0 and r["weighted_imprint_sd"] >= 0, "Negative variance or SD")
    require("lapd_score" in r and (_finite(r["lapd_score"]) or
            (r["lapd_score"] is None and variance <= 1e-12)), "Invalid lapd_score")


def check_devices(devices, roles, kind="cuda"):
    require(set(_object(devices, "devices")) == set(roles), "Missing or unexpected device role")
    for role, value in devices.items():
        require(_string(value) and re.fullmatch(kind + r"(?::[0-9]+)?", value),
                f"Expected {kind} for {role}")


def envelope_name(name):
    return name.removesuffix(".txt") + ".json"


class RuntimeMismatch(ValueError):
    """A valid earlier session cannot be mixed with this runtime."""


def _check_manifest(manifest, job, runtime):
    for key in ("job_id", "setec_version", "tool"):
        require(manifest.get(key) == job[key], f"{key} mismatch")
    commit = manifest.get("setec_commit")
    require(_string(commit) and re.fullmatch("[0-9a-f]{40}", commit)
            and job["setec_commit"] in (None, commit), "setec_commit mismatch")
    execution = _object(manifest.get("execution"), "execution")
    require(execution.get("mode") == "remote_colab_notebook" and _string(execution.get("gpu"))
            and execution.get("parity") == "not_checked", "Malformed execution record")
    require(execution.get("dtype") == job["dtype"], "dtype mismatch")
    models = _object(execution.get("models"), "execution.models")
    require(set(models) == set(job["models"]), "Model roles mismatch")
    for role, pin in job["models"].items():
        info = _object(models[role], role)
        _identifier(info.get("identifier_block"), pin, job["dtype"])
        _object(info.get("tokenizer_identity"), "tokenizer_identity")
    entries = manifest.get("inputs")
    require(isinstance(entries, list), "Malformed manifest inputs")
    for lib in ("torch", "transformers"):
        require(_string(execution.get(lib)), f"Missing {lib} version")
    seen = set()
    allowed = {i["name"] for i in job["inputs"]}
    for entry in entries:
        name = _object(entry, "input").get("name")
        require(_string(name) and name in allowed and name not in seen, "Duplicate or unlisted input")
        seen.add(name)
        require(entry.get("status") in ("pending", "complete", "failed", "invalid"), "Invalid status")
        for key in ("torch", "transformers", "dtype"):
            require(entry.get(key, execution[key]) == execution[key], f"{key} mismatch")
    if runtime:
        for key in ("torch", "transformers", "dtype", "models"):
            if execution[key] != runtime[key]:
                raise RuntimeMismatch(f"Previous {key} differs from this runtime")
        if commit != runtime["setec_commit"]:
            raise RuntimeMismatch("Previous setec_commit differs from this runtime")
    entries.extend({"name": name, "status": "pending"} for name in sorted(allowed - seen))


def _validate_results(names, read, job, runtime):
    allowed = {envelope_name(i["name"]) for i in job["inputs"]}
    require("result.json" in names, "Missing result.json")
    require(names <= allowed | {"result.json"}, "Unexpected file in results")
    manifest = parse_json(read("result.json"))
    _check_manifest(manifest, job, runtime)
    valid = {}
    orphans = names - {"result.json"}
    for entry in manifest["inputs"]:
        if entry["status"] != "complete":
            continue
        name = entry["name"]
        filename = envelope_name(name)
        try:
            require(entry.get("envelope") == filename and filename in names, "Missing or misnamed envelope")
            orphans.discard(filename)
            check_devices(entry.get("devices"), job["models"])
            require(_string(entry.get("gpu")), "Missing GPU name")
            envelope = parse_json(read(filename))
            validate_envelope_for_tool(envelope, job, name)
        except (ValueError, OSError, BadZipFile, RuntimeError, OverflowError, EOFError) as exc:
            entry.update(status="invalid", reason=str(exc))
        else:
            valid[filename] = envelope
    for filename in sorted(orphans):
        print(f"Ignoring orphan {filename}")
    return manifest, valid


def validate_results_archive(path, job, *, runtime=None):
    """Validate the entire archive before returning any entries. Also accepts VM checkpoints."""
    path = Path(path)
    if path.is_dir():
        files = list(path.iterdir())
        require(all(p.is_file() and not p.is_symlink() for p in files), "Unexpected checkpoint member")
        return _validate_results({p.name for p in files}, lambda name: (path / name).read_bytes(), job, runtime)
    with ZipFile(path) as archive:
        return _validate_results(_members(archive), lambda name: _read(archive, name), job, runtime)


def import_results(results, *, bundle, output_dir="."):
    """Return the import folder and the number of envelopes imported."""
    job, _ = read_bundle(bundle)
    manifest, valid = validate_results_archive(results, job)
    out = Path(output_dir) / ("remote-" + job["job_id"])
    if out.exists():
        raise FileExistsError(f"{out} already exists. Choose a new --output-dir.")
    out.mkdir(parents=True)
    try:
        for filename, envelope in valid.items():
            envelope["warnings"].append(REMOTE_WARNING)
            (out / filename).write_text(dump(envelope), encoding="utf-8")
        notes = [REMOTE_WARNING]
        for entry in manifest["inputs"]:
            if entry["status"] != "complete":
                note = f"{entry['name']} not run ({entry.get('reason') or entry['status']})"
                print(note)
                notes.append(note)
        (out / "result.json").write_text(dump(manifest), encoding="utf-8")
        (out / "README.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")
    except BaseException:
        # Validation ended before the first write. Leave no partial folder after a write error.
        shutil.rmtree(out, ignore_errors=True)
        raise
    return out, len(valid)


def _compare_field(left, right, key, *, nullable=False):
    require(key in left and key in right, f"Missing {key}")
    a, b = left[key], right[key]
    if nullable and a is None and b is None:
        return
    require(_finite(a) and _finite(b), f"Invalid {key}")
    tolerance = 1e-6 if abs(a) < 1e-3 else abs(a) * 1e-3
    if key == "mean_surprisal_bits":
        tolerance = 1e-3
    require(abs(a - b) <= tolerance, f"{key} outside tolerance")


def compare_parity(cpu, gpu):
    """Check two one-fixture fp32 captures. Raise with the first failed criterion."""
    job = cpu.get("job")
    validate_job(_object(job, "job"))
    require(job == gpu.get("job") and job["dtype"] == "fp32" and len(job["inputs"]) == 1,
            "Expected the same single-input fp32 job")
    require(cpu.get("commit") == gpu.get("commit") and _string(cpu.get("commit"))
            and job["setec_commit"] in (None, cpu["commit"]), "Different Voiceprint commits")
    tool = job["tool"]
    for capture, kind in ((cpu, "cpu"), (gpu, "cuda")):
        require(all(_string(capture.get(lib)) for lib in ("torch", "transformers")),
                "Capture lacks torch or transformers version")
        check_devices(capture.get("devices"), job["models"], kind)
        validate_envelope_for_tool(capture.get("envelope"), job, job["inputs"][0]["name"])
        ids = capture.get("token_ids")
        require(isinstance(ids, list) and len(ids) >= 2 and all(_integer(t, 0) for t in ids),
                "Invalid token ids")
    require(cpu["token_ids"] == gpu["token_ids"], "Different token sequences")
    a, b = (side["envelope"]["results"] for side in (cpu, gpu))
    if tool == "lapd_audit":
        require(a["n_tokens_evaluated"] == b["n_tokens_evaluated"] ==
                min(len(ids), job["params"].get("max_tokens", 1024)), "Different LAPD token counts")
        for key in (*LAPD_FIELDS, "lapd_score"):
            _compare_field(a, b, key, nullable=key == "lapd_score")
    elif tool == "binoculars_audit":
        for role in job["models"]:
            key = role + "_series_length"
            require(_integer(a.get(key)) and _integer(b.get(key)) and a[key] == b[key],
                    "Different Binoculars token counts")
        for key in BIN_FIELDS:
            _compare_field(a, b, key)
    else:
        require(_integer(cpu.get("max_context"), 2) and _integer(gpu.get("max_context"), 2)
                and cpu["max_context"] == gpu["max_context"], "Different maximum contexts")
        require(a["series_length"] == b["series_length"] and all(
            isinstance(side.get("series"), list) and len(side["series"]) == a["series_length"]
            for side in (cpu, gpu)), "Different token counts")
        left, right = a["summary"], b["summary"]
        for key, typ in (("position_of_max", int), ("series_too_short_for_acf", bool)):
            require(type(left.get(key)) is typ and type(right.get(key)) is typ
                    and left[key] == right[key], f"Different {key}")
        for key in (*SUMMARY, "variance_surprisal_bits", "skew", "excess_kurtosis"):
            _compare_field(left, right, key, nullable=key in ("skew", "excess_kurtosis"))
        ac, bc = (_object(s.get("autocorrelation"), "autocorrelation") for s in (left, right))
        require(ac and ac.keys() == bc.keys(), "Different autocorrelation lags")
        for key in ac:
            _compare_field(ac, bc, key, nullable=True)
        for x, y in zip(cpu["series"], gpu["series"]):
            require(_finite(x) and _finite(y) and abs(x - y) < 1e-2, "Per-token difference >= 0.01")
    return True
