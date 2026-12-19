#!/usr/bin/env python3
"""VP-APP-1 hardware measurement harness (specs/vp-offline-app.md, "Hardware").

Measures the alpha tools that exist today on one machine: wall time, peak
RAM, accelerator memory, CPU only versus an accelerator, at 1,000 / 5,000 /
20,000 words, three repeats each, plus bare model-load timings. Use
--phase lapd separately to measure one cached base/aligned pair.

    python3 tools/vp_hw_measure/measure.py --inputs DIR --out DIR \\
        --accelerator cuda:0|mps|none [--threads 4] [--phase all]
    python3 tools/vp_hw_measure/measure.py --inputs DIR --out DIR \
        --accelerator SAME_AS_RUN [--phase SAME] [--repeats SAME] --summarize

INPUTS must hold ``baseline/`` (.txt files) and ``draft_1k.txt``,
``draft_5k.txt``, ``draft_20k.txt`` (public-domain text; see README).
Use a fresh OUT folder per machine and configuration.

Safety: one measured process at a time; free RAM must be >= 4 GiB before a
case; a case is killed if free RAM drops below 1 GiB or it exceeds
--case-timeout; a cooldown follows each heavy case; torch/BLAS threads are
capped (default 4). Resumable: only cases that succeeded are skipped, and a
rerun is refused (exit 2) when the inputs, the scripts, the cached model
snapshots or package versions, the thread cap or --cpu-python differ from the folder's
``run_config.json``, so one folder never pools two configurations.
Exit status 0 only when every planned case has succeeded.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import re
import runpy
import statistics
import subprocess
import sys
import time
from pathlib import Path

SIZES = ("1k", "5k", "20k")
MODELS = {"luar": "rrivera1849/LUAR-MUD",
          "tinyllama": "TinyLlama/TinyLlama-1.1B-intermediate-step-1431k-3T"}
DEFAULT_SCRIPTS = Path(__file__).resolve().parents[2] / "plugins" / "setec-voiceprint" / "scripts"
DEFAULT_LAPD_PAIR = "qwen25_0_5b"
DEFAULT_LAPD_MAX_TOKENS = 1024
GIB = 2**30


# ------------------------------------------------------------- child side


def _peak_rss_bytes() -> int | None:
    try:
        import psutil
        mi = psutil.Process().memory_info()
        if getattr(mi, "peak_wset", None):  # Windows: lifetime peak working set
            return mi.peak_wset
    except ImportError:
        pass
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r if sys.platform == "darwin" else r * 1024  # macOS bytes, Linux KiB
    except ImportError:
        return None


def _accel_memory(device: str) -> dict:
    """Accelerator memory for the device this case was asked to use only."""
    torch = sys.modules.get("torch")
    if torch is None:
        return {}
    rec: dict = {"torch_version": torch.__version__, "torch_threads": torch.get_num_threads()}
    try:
        if device.startswith("cuda") and torch.cuda.is_initialized():
            rec["accel_name"] = torch.cuda.get_device_name(0)
            rec["accel_peak_allocated_bytes"] = torch.cuda.max_memory_allocated(0)
            rec["accel_peak_reserved_bytes"] = torch.cuda.max_memory_reserved(0)
        elif device == "mps":
            torch.mps.synchronize()
            # MPS has no peak counter. These are readings at exit, after the
            # tool may already have released its model: NOT a peak.
            rec["accel_name"] = "mps"
            rec["mps_driver_allocated_at_exit_bytes"] = torch.mps.driver_allocated_memory()
            rec["mps_current_allocated_at_exit_bytes"] = torch.mps.current_allocated_memory()
    except Exception as exc:  # recorded, never hidden
        rec["accel_probe_error"] = repr(exc)
    return rec


def _write_json(path: Path, rec: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def child_tool(result: str, device: str, launcher: str, tool_args: list[str]) -> int:
    t0 = time.perf_counter()
    # run_path does not set sys.path[0] as a direct script launch would.
    scripts = Path(launcher).resolve().parent
    if scripts.parts[-2:] == ("setec", "surfaces"):
        scripts = scripts.parents[1]
    sys.path.insert(0, str(scripts))
    sys.argv = [launcher, *tool_args]
    code = 0
    try:
        runpy.run_path(launcher, run_name="__main__")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    rec = {"exit_code": code, "inner_seconds": round(time.perf_counter() - t0, 3),
           "peak_rss_bytes": _peak_rss_bytes(), **_accel_memory(device)}
    _write_json(Path(result), rec)
    return 0


def child_load(result: str, which: str, device: str, model_id: str | None = None) -> int:
    t_start = time.perf_counter()
    import torch
    import transformers
    t_import = time.perf_counter()
    mid = model_id or MODELS[which]
    if which == "luar":
        transformers.AutoTokenizer.from_pretrained(mid, trust_remote_code=True)
        model = transformers.AutoModel.from_pretrained(mid, trust_remote_code=True)
        dtype = "float32"
    else:  # the surprisal backend's `auto` rule; LAPD pins fp32 like lapd_audit
        if device.startswith("cuda") and not which.startswith("lapd_"):
            dt = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        else:
            dt = torch.float32
        dtype = str(dt).replace("torch.", "")
        options = {"local_files_only": True} if which.startswith("lapd_") else {}
        transformers.AutoTokenizer.from_pretrained(mid, **options)
        # `torch_dtype`, as the surprisal backend passes it (accepted by transformers 4.x and 5.x)
        model = transformers.AutoModelForCausalLM.from_pretrained(mid, torch_dtype=dt, **options)
    t_load = time.perf_counter()
    model.to(device)
    model.eval()
    if device.startswith("cuda"):
        torch.cuda.synchronize()
    elif device == "mps":
        torch.mps.synchronize()
    t_dev = time.perf_counter()
    placed = str(next(model.parameters()).device)
    rec = {"exit_code": 0, "model": mid, "device": device, "placed_on": placed, "dtype": dtype,
           "import_seconds": round(t_import - t_start, 3),
           "from_pretrained_seconds": round(t_load - t_import, 3),
           "to_device_seconds": round(t_dev - t_load, 3),
           "load_total_seconds": round(t_dev - t_import, 3),
           "peak_rss_bytes": _peak_rss_bytes(), **_accel_memory(device)}
    _write_json(Path(result), rec)
    return 0


def child_machine(result: str, accel: str, *model_ids: str) -> int:
    rec = {"platform": platform.platform(), "machine": platform.machine(),
           "processor": platform.processor(), "python": sys.version.split()[0],
           "executable": sys.executable, "cpu_count_logical": os.cpu_count()}
    try:
        import psutil
        rec["ram_total_bytes"] = psutil.virtual_memory().total
        rec["cpu_count_physical"] = psutil.cpu_count(logical=False)
    except ImportError:
        pass
    for mod in ("torch", "transformers", "tokenizers", "safetensors", "spacy", "scipy", "einops"):
        try:
            rec[f"{mod}_version"] = __import__(mod).__version__
        except Exception:
            rec[f"{mod}_version"] = None
    try:
        import torch
        if accel.startswith("cuda") and torch.cuda.is_available():
            rec["accel_name"] = torch.cuda.get_device_name(0)
            rec["accel_total_bytes"] = torch.cuda.get_device_properties(0).total_memory
        rec["mps_available"] = bool(getattr(torch.backends, "mps", None)
                                   and torch.backends.mps.is_available())
    except Exception as exc:
        rec["torch_probe_error"] = repr(exc)
    try:  # which cached snapshot the loaders will resolve (refs/main)
        from huggingface_hub import constants
        hub = Path(constants.HF_HUB_CACHE)
        for mid in model_ids:
            ref = hub / ("models--" + mid.replace("/", "--")) / "refs" / "main"
            rec[f"cached_main_{mid}"] = ref.read_text().strip() if ref.is_file() else None
    except Exception as exc:
        rec["hf_cache_probe_error"] = repr(exc)
    _write_json(Path(result), rec)
    return 0


# ------------------------------------------------------------ parent side


def _free_ram() -> int:
    import psutil
    return psutil.virtual_memory().available


def _tag(dev: str) -> str:
    return "cpu" if dev == "cpu" else ("gpu" if dev.startswith("cuda") else dev)


def _lapd_pairs() -> dict[str, tuple[str, str]]:
    # Read the surface's own table in the parent only, outside measured children.
    sys.path.insert(0, str(DEFAULT_SCRIPTS))
    try:
        from setec.surfaces.lapd_audit import LAPD_MODEL_PAIRS
        return LAPD_MODEL_PAIRS
    finally:
        sys.path.pop(0)


def _models(lapd_pair: str | None) -> dict[str, str]:
    if lapd_pair is None:
        return MODELS
    base, aligned = _lapd_pairs()[lapd_pair]
    return {"lapd_base": base, "lapd_aligned": aligned}


def cases(inputs: Path, accel: str, repeats: int, phase: str,
          lapd_pair: str = DEFAULT_LAPD_PAIR,
          lapd_max_tokens: int = DEFAULT_LAPD_MAX_TOKENS) -> list[dict]:
    # Accelerator first, then CPU, as on Code-PC (it affects which case meets
    # a warm OS file cache).
    devices = ([accel] if accel != "none" else []) + ["cpu"]
    base = str(inputs / "baseline")
    out: list[dict] = []
    if phase in ("all", "load", "lapd"):
        for model, mid in _models(lapd_pair if phase == "lapd" else None).items():
            for dev in devices:
                for r in range(1, repeats + 1):
                    out.append({"kind": "load", "name": f"load_{model}_{_tag(dev)}_r{r}",
                                "device": dev, "model": model, "model_id": mid})
    for size in SIZES:
        d = str(inputs / f"draft_{size}.txt")
        for r in range(1, repeats + 1):
            if phase in ("all", "core"):
                out.append({"kind": "core", "name": f"punct_{size}_r{r}", "device": "cpu",
                            "script": "punctuation_cadence_audit.py",
                            "args": [d, "--baseline-dir", base, "--json"]})
                out.append({"kind": "core", "name": f"vdist_{size}_r{r}", "device": "cpu",
                            "script": "voice_distance.py",
                            "args": [d, "--baseline-dir", base, "--json"]})
            for dev in devices:
                if phase in ("all", "luar"):
                    out.append({"kind": "luar", "name": f"luar_{_tag(dev)}_{size}_r{r}",
                                "device": dev, "script": "voice_fingerprint.py",
                                "args": [d, "--baseline-dir", base, "--device", dev, "--json"]})
                if phase in ("all", "surprisal"):
                    out.append({"kind": "surprisal", "name": f"surp_{_tag(dev)}_{size}_r{r}",
                                "device": dev, "script": "surprisal_audit.py",
                                "args": [d, "--json"]})
                if phase == "lapd":
                    out.append({"kind": "lapd", "name": f"lapd_{_tag(dev)}_{size}_r{r}",
                                "device": dev, "lapd_pair": lapd_pair,
                                "script": "setec/surfaces/lapd_audit.py",
                                "args": [d, "--pair", lapd_pair, "--max-tokens",
                                         str(lapd_max_tokens), "--device", dev,
                                         "--local-files-only", "--json"]})
    return out


PROBED_PACKAGES = ("torch", "transformers", "tokenizers", "safetensors", "huggingface_hub",
                   "spacy", "en_core_web_sm", "einops")


def child_env_probe(result: str, *model_ids: str) -> int:
    """Run inside each interpreter the cases use, under the run's env: which
    cached snapshot each model's ``main`` resolves to there, and the
    installed package versions (read from metadata; nothing is imported
    beyond huggingface_hub's constants)."""
    from importlib import metadata
    rec: dict = {"model_snapshots": {}, "packages": {}}
    try:
        from huggingface_hub import constants
        hub = Path(constants.HF_HUB_CACHE)
        rec["hf_hub_cache"] = str(hub)
        for mid in model_ids:
            ref = hub / ("models--" + mid.replace("/", "--")) / "refs" / "main"
            rec["model_snapshots"][mid] = (ref.read_text(encoding="utf-8").strip()
                                           if ref.is_file() else None)
    except Exception as exc:
        rec["model_snapshots"] = {mid: None for mid in model_ids}
        rec["hf_probe_error"] = repr(exc)
    for name in PROBED_PACKAGES:
        try:
            rec["packages"][name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            rec["packages"][name] = None
    _write_json(Path(result), rec)
    return 0


def _probe_interpreter(py: str, out: Path, label: str, threads: str, model_ids: list[str]) -> dict:
    tmp = out / f"env_probe.{label}.tmp.json"
    try:
        subprocess.run([py, __file__, "--child-env-probe", str(tmp), *model_ids],
                       env=child_env("cpu", threads), check=False, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": f"probe failed: {exc!r}"}
    if not tmp.is_file():
        return {"error": "probe failed: no output"}
    rec = json.loads(tmp.read_text(encoding="utf-8"))
    tmp.unlink()
    return rec


def _tree_files(root: Path) -> dict:
    """Size and modification time of every .py file the cases can run
    (tests excluded), so an in-place edit between runs is noticed."""
    files = {}
    for f in sorted(root.rglob("*.py")):
        rel = f.relative_to(root).as_posix()
        if "/tests/" in f"/{rel}" or "__pycache__" in rel:
            continue
        st = f.stat()
        files[rel] = [st.st_size, st.st_mtime_ns]
    return files


def run_config(inputs: Path, scripts: Path, threads: int, cpu_python: str,
               out: Path, lapd_pair: str | None = None,
               lapd_max_tokens: int = DEFAULT_LAPD_MAX_TOKENS) -> dict:
    """What every case in one OUT folder must share. Plain fields, no hashes:
    each input and script file's size and modification time, and, per
    interpreter the cases use, each model's cached ``main`` snapshot and
    the package versions. The accelerator and phase are not here: case
    names carry the device, so one folder may hold several phases."""
    files = {}
    base = inputs / "baseline"
    for f in sorted(base.glob("*.txt")) + sorted(base.glob("*.md")):
        st = f.stat()
        files[f"baseline/{f.name}"] = [st.st_size, st.st_mtime_ns]
    for size in SIZES:
        f = inputs / f"draft_{size}.txt"
        st = f.stat()
        files[f.name] = [st.st_size, st.st_mtime_ns]
    tstr = str(threads)
    model_ids = list(_models(lapd_pair).values())
    interpreters = {"main": _probe_interpreter(sys.executable, out, "main", tstr, model_ids)}
    if os.path.abspath(cpu_python) != os.path.abspath(sys.executable):
        interpreters["cpu_python"] = _probe_interpreter(cpu_python, out, "cpu_python", tstr, model_ids)
    lapd = {} if lapd_pair is None else {"lapd_pair": lapd_pair, "lapd_max_tokens": lapd_max_tokens}
    return {**lapd, "inputs": str(inputs.resolve()), "input_files": files,
            "interpreters": interpreters, "measure_py": _tree_files(Path(__file__).parent),
            "scripts": str(scripts.resolve()), "script_files": _tree_files(scripts),
            "device_visibility": {
                name: os.environ.get(name)
                for name in ("CUDA_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES")
            },
            "threads_cap": threads, "cpu_python": cpu_python}


def snapshot_problem(config: dict, phase: str) -> str | None:
    """Model phases need a readable cached snapshot in every interpreter."""
    if phase == "core":
        return None
    required = _models(config["lapd_pair"] if phase == "lapd" else None)
    for label, rec in config["interpreters"].items():
        snaps = rec.get("model_snapshots") or {}
        missing = [mid for mid in required.values() if not snaps.get(mid)]
        if rec.get("error") or missing:
            return (f"cannot read the cached model snapshot in the {label} interpreter "
                    f"({rec.get('error') or ', '.join(missing)}); download the models "
                    "while online first")
    return None


def check_run_config(out: Path, config: dict) -> str | None:
    """Record the config on a fresh folder; on a rerun, name what changed."""
    path = out / "run_config.json"
    if not path.is_file():
        # machine.json counts too: a folder from the older harness may hold
        # only that, and the new cases must not inherit its machine record.
        has_records = any(not p.name.endswith((".child.json", ".envelope.json", ".tmp.json"))
                          for p in out.glob("*.json"))
        if has_records:
            return ("this folder has records but no run_config.json, so a "
                    "resume cannot be checked; use a new --out folder")
        _write_json(path, config)
        return None
    old = json.loads(path.read_text(encoding="utf-8"))
    changed = sorted(k for k in set(old) | set(config) if old.get(k) != config.get(k))
    if changed:
        return ("this folder was run with different " + ", ".join(changed) +
                " (see run_config.json); use a new --out folder")
    return None


def child_env(device: str, threads: str) -> dict:
    env = dict(os.environ)
    env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                "PYTHONIOENCODING": "utf-8", "OMP_NUM_THREADS": threads,
                "MKL_NUM_THREADS": threads, "OPENBLAS_NUM_THREADS": threads,
                "VECLIB_MAXIMUM_THREADS": threads, "RAYON_NUM_THREADS": threads,
                "SETEC_SURPRISAL_DEVICE": device})
    return env


def succeeded(rec: dict) -> bool:
    child = rec.get("child") or {}
    if rec.get("returncode") != 0 or rec.get("aborted") or child.get("exit_code") != 0:
        return False
    if rec["kind"] != "load" and rec.get("tool_available") is not True:
        return False
    # An alternate --scripts checkout can assign the same alias to other IDs.
    if rec["kind"] == "lapd":
        measured = (rec.get("base_model_id"), rec.get("aligned_model_id"))
        return measured == _lapd_pairs()[rec["lapd_pair"]]
    # The punctuation audit stays "available" with an empty baseline; without a
    # baseline comparison it did less work than the case claims, so retry it.
    if (rec.get("script") == "punctuation_cadence_audit.py"
            and rec.get("comparison_available") is not True):
        return False
    return True


def run_case(case: dict, out: Path, scripts: Path, threads: str, cpu_python: str,
             case_timeout: float) -> dict:
    import psutil
    py = cpu_python if (case["device"] == "cpu" and case["kind"] != "core") else sys.executable
    child_json = out / f"{case['name']}.child.json"
    envelope = out / f"{case['name']}.envelope.json"
    stderr_log = out / f"{case['name']}.stderr.log"
    for stale in (child_json, envelope):  # a failed earlier attempt must not leak in
        if stale.exists():
            stale.unlink()
    if case["kind"] == "load":
        argv = [py, __file__, "--child-load", str(child_json), case["model"], case["device"],
                case["model_id"]]
    else:
        argv = [py, __file__, "--child-tool", str(child_json), case["device"],
                str(scripts / case["script"]), *case["args"], "--out", str(envelope)]
    free_before = _free_ram()
    t0 = time.perf_counter()
    with open(stderr_log, "w", encoding="utf-8", errors="replace") as err:
        proc = subprocess.Popen(argv, env=child_env(case["device"], threads),
                                stdout=subprocess.DEVNULL, stderr=err)
        min_free, aborted = free_before, None
        t_end = None
        try:
            min_free = min(min_free, psutil.virtual_memory().available)
            if min_free < GIB:
                aborted = "free RAM under 1 GiB"
                proc.kill()
            while not aborted:
                try:
                    # wait() returns as soon as the child exits, so the wall
                    # time does not include the RAM-sampling interval
                    proc.wait(timeout=0.25)
                    t_end = time.perf_counter()
                    if t_end - t0 > case_timeout:
                        aborted = f"exceeded --case-timeout {case_timeout:.0f} s"
                    break
                except subprocess.TimeoutExpired:
                    pass
                avail = psutil.virtual_memory().available
                min_free = min(min_free, avail)
                if avail < GIB:
                    aborted = "free RAM under 1 GiB"
                elif time.perf_counter() - t0 > case_timeout:
                    aborted = f"exceeded --case-timeout {case_timeout:.0f} s"
                if aborted:
                    proc.kill()
                    break
        finally:
            if proc.poll() is None:  # interrupted: never leave a model process behind
                proc.kill()
            proc.wait()
    if t_end is None:
        t_end = time.perf_counter()
    rec = {**case, "argv": argv, "outer_wall_seconds": round(t_end - t0, 3),
           "returncode": proc.returncode, "aborted": aborted, "cpu_python_used": py,
           "system_free_ram_before_bytes": free_before, "system_min_free_ram_bytes": min_free,
           "threads_cap": threads, "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    if child_json.is_file():
        rec["child"] = json.loads(child_json.read_text(encoding="utf-8"))
    if case["kind"] != "load":
        try:
            env = json.loads(envelope.read_text(encoding="utf-8"))
            rec["tool_available"] = env.get("available")
            res = env.get("results") if isinstance(env.get("results"), dict) else {}
            comparison = res.get("baseline_comparison")
            if isinstance(comparison, dict):
                rec["comparison_available"] = comparison.get("available")
            backend = res.get("backend") if isinstance(res.get("backend"), dict) else {}
            if case["kind"] == "surprisal":
                rec["n_tokens_scored"] = res.get("n_tokens_scored")
                rec["dtype_loaded"] = backend.get("dtype_loaded")
                rec["model_id"] = backend.get("id")
            if case["kind"] == "lapd":
                for key in ("lapd_score", "rai_sum_nats", "n_tokens_total",
                            "n_tokens_evaluated", "n_positions_scored", "load_mode"):
                    rec[key] = res.get(key)
                for role in ("base", "aligned"):
                    checkpoint = res.get(role) or {}
                    rec[f"{role}_model_id"] = checkpoint.get("model_id")
                    identifier = checkpoint.get("identifier_block") or {}
                    rec[f"{role}_dtype_loaded"] = identifier.get("dtype_loaded")
            if case["kind"] == "luar":
                rec["n_windows"] = res.get("n_windows")
                rec["n_baseline_windows"] = res.get("n_baseline_windows")
        except (OSError, ValueError):
            rec["tool_available"] = None
    rec["succeeded"] = succeeded(rec)
    _write_json(out / f"{case['name']}.json", rec)
    return rec


# --------------------------------------------------------------- summary


def summarize(out: Path, planned: list[dict] | None = None) -> str:
    wanted = {c["name"] for c in planned} if planned else None
    recs = {}
    for p in sorted(out.glob("*.json")):
        if (p.name.endswith((".child.json", ".envelope.json"))
                or p.name in ("machine.json", "run_config.json")):
            continue
        r = json.loads(p.read_text(encoding="utf-8"))
        if wanted is None or r.get("name") in wanted:  # only cases in the current plan
            recs[r["name"]] = r
    groups: dict[str, list[dict]] = {}
    for r in recs.values():
        groups.setdefault(r["name"].rsplit("_r", 1)[0], []).append(r)
    lines = ["Wall seconds from process start to exit; median and range over the successful",
             "repeats; spread = (max - min) / median. Memory columns are maxima over",
             "repeats, in GiB. MPS figures are readings at exit, not peaks.", "",
             "| case | ok/planned | wall median (min to max) | spread | peak RAM GiB | "
             "peak accel reserved GiB | MPS at exit GiB |",
             "|---|---|---|---|---|---|---|"]
    planned_counts: dict[str, int] = {}
    for c in planned or []:
        k = c["name"].rsplit("_r", 1)[0]
        planned_counts[k] = planned_counts.get(k, 0) + 1
    for key in sorted(set(groups) | set(planned_counts)):
        rs = groups.get(key, [])
        ok = [r for r in rs if r.get("succeeded")]
        n_plan = planned_counts.get(key, len(rs))
        if not ok:
            lines.append(f"| {key} | 0/{n_plan} | no successful run | | | | |")
            continue
        walls = [r["outer_wall_seconds"] for r in ok]
        med = statistics.median(walls)
        ch = [r.get("child") or {} for r in ok]

        def mx(field: str) -> str:
            vals = [c[field] for c in ch if isinstance(c.get(field), (int, float))]
            return f"{max(vals) / GIB:.2f}" if vals else "n/a"

        lines.append(f"| {key} | {len(ok)}/{n_plan} | {med:.1f} ({min(walls):.1f} to "
                     f"{max(walls):.1f}) | {(max(walls) - min(walls)) / med:.1%} | "
                     f"{mx('peak_rss_bytes')} | {mx('accel_peak_reserved_bytes')} | "
                     f"{mx('mps_driver_allocated_at_exit_bytes')} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--child-tool"]:
        return child_tool(argv[1], argv[2], argv[3], argv[4:])
    if argv[:1] == ["--child-load"]:
        return child_load(*argv[1:])
    if argv[:1] == ["--child-machine"]:
        return child_machine(*argv[1:])
    if argv[:1] == ["--child-env-probe"]:
        return child_env_probe(*argv[1:])
    p = argparse.ArgumentParser(prog="measure", description=__doc__.split("\n\n")[0])
    p.add_argument("--inputs", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--accelerator", default="none",
                   help="cuda:0, mps, or none (default). Only the first CUDA device is supported.")
    p.add_argument("--scripts", default=str(DEFAULT_SCRIPTS))
    p.add_argument("--threads", type=int, default=4, help="torch/BLAS thread cap (default 4)")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--phase", default="all", choices=("all", "load", "core", "luar", "surprisal", "lapd"))
    p.add_argument("--lapd-pair", default=DEFAULT_LAPD_PAIR, choices=_lapd_pairs())
    p.add_argument("--lapd-max-tokens", default=DEFAULT_LAPD_MAX_TOKENS, type=int)
    p.add_argument("--cooldown", type=float, default=30.0)
    p.add_argument("--case-timeout", type=float, default=1800.0,
                   help="kill a case after this many seconds (default 1800)")
    p.add_argument("--cpu-python", default=sys.executable,
                   help="interpreter for CPU-only model cases (default: this one). On a "
                        "machine whose torch is a GPU build with a poor CPU path, point "
                        "this at a CPU torch build, as a CPU-only user would install.")
    p.add_argument("--summarize", action="store_true", help="only write summary.md, for the plan given by the same --accelerator, --phase and --repeats as the run")
    a = p.parse_args(argv)
    if not re.fullmatch(r"cuda:0|mps|none", a.accelerator):
        p.error("--accelerator must be cuda:0, mps or none")
    if a.threads < 1 or a.repeats < 1:
        p.error("--threads and --repeats must be positive")
    if a.lapd_max_tokens < 2:
        p.error("--lapd-max-tokens must be at least 2")
    if not (math.isfinite(a.case_timeout) and a.case_timeout > 0):
        p.error("--case-timeout must be a positive number of seconds")
    if not (math.isfinite(a.cooldown) and a.cooldown >= 0):
        p.error("--cooldown must be zero or more seconds")
    inputs, out = Path(a.inputs), Path(a.out)
    planned = cases(inputs, a.accelerator, a.repeats, a.phase, a.lapd_pair, a.lapd_max_tokens)
    out.mkdir(parents=True, exist_ok=True)
    if a.summarize:
        (out / "summary.md").write_text(summarize(out, planned), encoding="utf-8")
        print(f"wrote {out / 'summary.md'}")
        return 0
    missing = ([str(inputs / "baseline")] if not (inputs / "baseline").is_dir() else []) + [
        str(inputs / f"draft_{s}.txt") for s in SIZES if not (inputs / f"draft_{s}.txt").is_file()]
    if missing:
        p.error("inputs missing: " + ", ".join(missing))
    lapd_pair = a.lapd_pair if a.phase == "lapd" else None
    config = run_config(inputs, Path(a.scripts), a.threads, a.cpu_python, out,
                        lapd_pair, a.lapd_max_tokens)
    problem = snapshot_problem(config, a.phase) or check_run_config(out, config)
    if problem:
        print(f"REFUSED: {problem}", flush=True)
        return 2
    threads = str(a.threads)
    if not (out / "machine.json").is_file():  # probed in a child, under the run's env
        machine = {}
        for label, py in (("main", sys.executable), ("cpu_python", a.cpu_python)):
            tmp = out / f"machine.{label}.tmp.json"
            try:
                subprocess.run([py, __file__, "--child-machine", str(tmp), a.accelerator,
                                *_models(lapd_pair).values()],
                               env=child_env(a.accelerator, threads), check=False, timeout=600)
            except subprocess.TimeoutExpired:
                pass
            machine[label] = (json.loads(tmp.read_text(encoding="utf-8"))
                              if tmp.is_file() else {"error": "probe failed"})
            if tmp.is_file():
                tmp.unlink()
        machine["threads_cap"] = a.threads
        _write_json(out / "machine.json", machine)
    failures = 0
    for case in planned:
        prev = out / f"{case['name']}.json"
        if prev.is_file() and json.loads(prev.read_text(encoding="utf-8")).get("succeeded"):
            continue
        if _free_ram() < 4 * GIB:
            print(f"STOP: under 4 GiB free RAM before {case['name']}", flush=True)
            return 4
        rec = run_case(case, out, Path(a.scripts), threads, a.cpu_python, a.case_timeout)
        status = "ok" if rec["succeeded"] else f"FAILED ({rec.get('aborted') or 'see stderr log'})"
        print(f"{case['name']}: {status} wall={rec['outer_wall_seconds']}s", flush=True)
        failures += 0 if rec["succeeded"] else 1
        if case["kind"] != "core" or rec["outer_wall_seconds"] > 30:
            time.sleep(a.cooldown)
    print("done" if not failures else f"done with {failures} failed case(s); rerun to retry",
          flush=True)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
