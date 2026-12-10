#!/usr/bin/env python3
"""VP-APP-1 hardware measurement harness (specs/vp-offline-app.md, "Hardware").

Measures the alpha tools that exist today on one machine: wall time, peak
RAM, peak GPU memory, CPU-only versus an accelerator, at 1,000 / 5,000 /
20,000 words, three repeats each, plus bare model-load timings. LAPD is
not registered, so it is not measured (and nothing stands in for it).

    python3 tools/vp_hw_measure/measure.py --inputs DIR --out DIR \\
        --accelerator cuda:0|mps|none [--threads 4] [--phase all]

INPUTS must hold ``baseline/`` (.txt files) and ``draft_1k.txt``,
``draft_5k.txt``, ``draft_20k.txt`` (public-domain text; see README).
Results: one JSON per case in OUT, then ``summary.md`` via --summarize.

Safety: one measured process at a time; free RAM must be >= 4 GB before a
case; a case is killed if free RAM drops below 1 GB; a cooldown follows
each heavy case; torch/BLAS threads are capped (default 4). Resumable:
cases with a result file are skipped.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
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


# ------------------------------------------------------------- child side


def _peak_rss_bytes() -> int | None:
    try:
        import psutil
        mi = psutil.Process().memory_info()
        if getattr(mi, "peak_wset", None):  # Windows: lifetime peak
            return mi.peak_wset
    except ImportError:
        pass
    try:
        import resource
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r if sys.platform == "darwin" else r * 1024  # macOS bytes, Linux KiB
    except ImportError:
        return None


def _accel_memory() -> dict:
    torch = sys.modules.get("torch")
    if torch is None:
        return {}
    rec: dict = {"torch_version": torch.__version__, "torch_threads": torch.get_num_threads()}
    try:
        if torch.cuda.is_available() and torch.cuda.is_initialized():
            rec["accel_name"] = torch.cuda.get_device_name(0)
            rec["accel_peak_allocated_bytes"] = torch.cuda.max_memory_allocated(0)
            rec["accel_peak_reserved_bytes"] = torch.cuda.max_memory_reserved(0)
        elif getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            # MPS exposes no peak counter: this is the driver allocation at exit.
            rec["accel_name"] = "mps"
            rec["accel_driver_allocated_at_exit_bytes"] = torch.mps.driver_allocated_memory()
    except Exception as exc:  # recorded, never hidden
        rec["accel_probe_error"] = repr(exc)
    return rec


def child_tool(result: str, launcher: str, tool_args: list[str]) -> int:
    t0 = time.perf_counter()
    sys.argv = [launcher, *tool_args]
    code = 0
    try:
        runpy.run_path(launcher, run_name="__main__")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    rec = {"exit_code": code, "inner_seconds": round(time.perf_counter() - t0, 3),
           "peak_rss_bytes": _peak_rss_bytes(), **_accel_memory()}
    Path(result).write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return 0


def child_load(result: str, which: str, device: str) -> int:
    t_start = time.perf_counter()
    import torch
    import transformers
    t_import = time.perf_counter()
    mid = MODELS[which]
    if which == "luar":
        transformers.AutoTokenizer.from_pretrained(mid, trust_remote_code=True)
        model = transformers.AutoModel.from_pretrained(mid, trust_remote_code=True)
        dtype = "float32"
    else:  # the surprisal backend's `auto` dtype rule
        if device.startswith("cuda"):
            dt = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        else:
            dt = torch.float32
        dtype = str(dt).replace("torch.", "")
        transformers.AutoTokenizer.from_pretrained(mid)
        model = transformers.AutoModelForCausalLM.from_pretrained(mid, dtype=dt)
    t_load = time.perf_counter()
    model.to(device)
    model.eval()
    if device.startswith("cuda"):
        torch.cuda.synchronize()
    t_dev = time.perf_counter()
    rec = {"model": mid, "device": device, "dtype": dtype,
           "import_seconds": round(t_import - t_start, 3),
           "from_pretrained_seconds": round(t_load - t_import, 3),
           "to_device_seconds": round(t_dev - t_load, 3),
           "load_total_seconds": round(t_dev - t_import, 3),
           "peak_rss_bytes": _peak_rss_bytes(), **_accel_memory()}
    Path(result).write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return 0


# ------------------------------------------------------------ parent side


def _free_ram() -> int:
    import psutil
    return psutil.virtual_memory().available


def cases(inputs: Path, accel: str, repeats: int, phase: str) -> list[dict]:
    devices = ["cpu"] + ([accel] if accel != "none" else [])
    base = str(inputs / "baseline")
    out: list[dict] = []
    if phase in ("all", "load"):
        for model in MODELS:
            for dev in devices:
                for r in range(1, repeats + 1):
                    out.append({"kind": "load", "name": f"load_{model}_{_tag(dev)}_r{r}",
                                "device": dev, "model": model})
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
    return out


def _tag(dev: str) -> str:
    return "cpu" if dev == "cpu" else ("gpu" if dev.startswith("cuda") else dev)


def run_case(case: dict, out: Path, scripts: Path, threads: str, cpu_python: str) -> dict:
    import psutil
    py = cpu_python if (case["device"] == "cpu" and case["kind"] != "core") else sys.executable
    child_json = out / f"{case['name']}.child.json"
    if case["kind"] == "load":
        argv = [py, __file__, "--child-load", str(child_json),
                case["model"], case["device"]]
    else:
        envelope = out / f"{case['name']}.envelope.json"
        argv = [py, __file__, "--child-tool", str(child_json),
                str(scripts / case["script"]), *case["args"], "--out", str(envelope)]
    env = dict(os.environ)
    env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
                "PYTHONIOENCODING": "utf-8", "OMP_NUM_THREADS": threads,
                "MKL_NUM_THREADS": threads, "OPENBLAS_NUM_THREADS": threads,
                "VECLIB_MAXIMUM_THREADS": threads,
                "SETEC_SURPRISAL_DEVICE": case["device"]})
    free_before = _free_ram()
    t0 = time.perf_counter()
    proc = subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace")
    min_free, aborted = free_before, False
    while proc.poll() is None:
        avail = psutil.virtual_memory().available
        min_free = min(min_free, avail)
        if avail < 2**30:
            proc.kill()
            aborted = True
            break
        time.sleep(0.25)
    _, stderr = proc.communicate()
    rec = {**case, "argv": argv, "outer_wall_seconds": round(time.perf_counter() - t0, 3),
           "returncode": proc.returncode, "aborted_low_ram": aborted,
           "system_free_ram_before_bytes": free_before, "system_min_free_ram_bytes": min_free,
           "threads_cap": threads, "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "stderr_tail": "\n".join((stderr or "").strip().splitlines()[-8:])}
    if child_json.is_file():
        rec["child"] = json.loads(child_json.read_text(encoding="utf-8"))
    (out / f"{case['name']}.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return rec


def machine_record() -> dict:
    rec = {"platform": platform.platform(), "machine": platform.machine(),
           "processor": platform.processor(), "python": sys.version.split()[0],
           "cpu_count_logical": os.cpu_count()}
    try:
        import psutil
        rec["ram_total_bytes"] = psutil.virtual_memory().total
        rec["cpu_count_physical"] = psutil.cpu_count(logical=False)
    except ImportError:
        pass
    for mod in ("torch", "transformers", "spacy", "tokenizers", "safetensors"):
        try:
            rec[f"{mod}_version"] = __import__(mod).__version__
        except Exception:
            rec[f"{mod}_version"] = None
    try:
        import torch
        rec["cuda_available"] = torch.cuda.is_available()
        if torch.cuda.is_available():
            rec["accel_name"] = torch.cuda.get_device_name(0)
            rec["accel_total_bytes"] = torch.cuda.get_device_properties(0).total_memory
        rec["mps_available"] = bool(getattr(torch.backends, "mps", None)
                                   and torch.backends.mps.is_available())
    except Exception:
        pass
    return rec


# --------------------------------------------------------------- summary


def summarize(out: Path) -> str:
    recs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(out.glob("*.json"))
            if not p.name.endswith((".child.json", ".envelope.json")) and p.name != "machine.json"]
    groups: dict[tuple, list[dict]] = {}
    for r in recs:
        key = (r["kind"], r.get("script") or r.get("model"), r["device"],
               r["name"].rsplit("_r", 1)[0])
        groups.setdefault(key, []).append(r)
    gb = 2**30
    lines = ["| case | n ok | wall s median (min to max) | peak RAM GB max | peak accel GB max |",
             "|---|---|---|---|---|"]
    for key in sorted(groups):
        rs = groups[key]
        ok = [r for r in rs if r["returncode"] == 0 and (r.get("child") or {}).get("exit_code", 0) == 0]
        walls = [r["outer_wall_seconds"] for r in ok]
        rss = [(r.get("child") or {}).get("peak_rss_bytes") or 0 for r in ok]
        acc = [(r.get("child") or {}).get("accel_peak_reserved_bytes")
               or (r.get("child") or {}).get("vram_peak_reserved_bytes")
               or (r.get("child") or {}).get("accel_driver_allocated_at_exit_bytes") or 0 for r in ok]
        if walls:
            w = f"{statistics.median(walls):.1f} ({min(walls):.1f} to {max(walls):.1f})"
            lines.append(f"| {key[3]} | {len(ok)}/{len(rs)} | {w} | {max(rss)/gb:.2f} | "
                         f"{max(acc)/gb:.2f} |")
        else:
            lines.append(f"| {key[3]} | 0/{len(rs)} | failed | | |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--child-tool"]:
        return child_tool(argv[1], argv[2], argv[3:])
    if argv[:1] == ["--child-load"]:
        return child_load(argv[1], argv[2], argv[3])
    p = argparse.ArgumentParser(prog="measure", description=__doc__.split("\n\n")[0])
    p.add_argument("--inputs", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--accelerator", default="none", help="cuda:0, mps, or none")
    p.add_argument("--scripts", default=str(DEFAULT_SCRIPTS))
    p.add_argument("--threads", default="4", help="torch/BLAS thread cap (default 4)")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--phase", default="all", choices=("all", "load", "core", "luar", "surprisal"))
    p.add_argument("--cooldown", type=float, default=30.0)
    p.add_argument("--cpu-python", default=sys.executable,
                   help="interpreter for CPU-only model cases (default: this one). On a "
                        "machine whose torch is a GPU build without a tuned CPU path, point "
                        "this at a CPU torch build, as a CPU-only user would install.")
    p.add_argument("--summarize", action="store_true", help="only write summary.md")
    a = p.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.summarize:
        (out / "summary.md").write_text(summarize(out), encoding="utf-8")
        print(f"wrote {out / 'summary.md'}")
        return 0
    if not (out / "machine.json").is_file():
        rec = machine_record()
        rec["cpu_python"] = a.cpu_python
        (out / "machine.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    for case in cases(Path(a.inputs), a.accelerator, a.repeats, a.phase):
        if (out / f"{case['name']}.json").is_file():
            continue
        if _free_ram() < 4 * 2**30:
            print(f"STOP: under 4 GB free RAM before {case['name']}", flush=True)
            return 4
        rec = run_case(case, out, Path(a.scripts), a.threads, a.cpu_python)
        print(f"{case['name']}: rc={rec['returncode']} wall={rec['outer_wall_seconds']}s", flush=True)
        if case["kind"] != "core" or rec["outer_wall_seconds"] > 30:
            time.sleep(a.cooldown)
    print("done", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
