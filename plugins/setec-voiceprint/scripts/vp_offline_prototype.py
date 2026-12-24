#!/usr/bin/env python3
"""vp_offline_prototype.py -- VP-APP-1 prototype of the offline first workflow.

"Does this draft still sound like the baseline?"  Pick a baseline folder of
earlier writing and a draft; this runs the existing first-workflow tools on
the local machine, with Hugging Face forced into offline mode, and writes a
plain-language report that states its limits.

    python3 vp_offline_prototype.py BASELINE_DIR DRAFT --out-dir DIR \\
        [--device cuda:0] [--skip-fingerprint]

DIR must not exist yet; the run creates it, so it holds only this run.

Tools run, unchanged, one subprocess at a time through their own launchers:

  * voice_fingerprint.py          LuAR style embedding (rrivera1849/LUAR-MUD)
  * voice_distance.py             core-tier stylometric distance
  * punctuation_cadence_audit.py  core-tier punctuation profile
  * explain.py                    plain-language renderer for each envelope

Outputs in DIR: each tool's JSON envelope, ``<tool>.explain.txt``,
``run.json`` (argv, exit codes, timings, effective offline variables) and
``report.md``.

Exit status: 0 every requested measure available; 1 some available;
3 none available; 2 input error (nothing was run).

This is a PROTOTYPE, not the app and not alpha acceptance. It computes no
measurement and no combined score; it only reads the tools' envelopes.
Surprisal and LAPD are not run (both are required for alpha). Spec:
``specs/vp-offline-prototype.md``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from setec.core.textprims import _normws as _collapse
from setec.paths import scripts_dir

FINGERPRINT = "voice_fingerprint"
DISTANCE = "voice_distance"
CADENCE = "punctuation_cadence_audit"
TOOL_ORDER = (FINGERPRINT, DISTANCE, CADENCE)

TOOL_TITLES = {
    FINGERPRINT: "LuAR style embedding (voice_fingerprint)",
    DISTANCE: "Stylometric voice distance (voice_distance)",
    CADENCE: "Punctuation cadence (punctuation_cadence_audit)",
}

# The producer identity each launcher's envelope must carry before its
# comparison fields are read: (tool, task_surface).
EXPECTED_PRODUCER = {
    FINGERPRINT: ("voice_fingerprint", "authorship_embedding"),
    DISTANCE: ("voice_distance", "voice_coherence"),
    CADENCE: ("punctuation_cadence_audit", "voice_coherence"),
}

OFFLINE_ENV = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}

FIXED_LIMITS = [
    "**Not alpha.** Surprisal (`surprisal_audit`) is not run, and LAPD is "
    "not a registered capability. Both are required for alpha, so this "
    "result can never stand in for an alpha run.",
    "**No verdict.** LuAR cosine is consistency on one model's learned "
    "style space. It is not evidence of authorship on its own, and a low "
    "value is not evidence of a different author.",
    "**No calibration.** No tool here has a calibrated same-author range "
    "for your register. The numbers mean most when compared with other "
    "drafts measured against the same baseline.",
    "**Baseline size and register.** A small baseline makes the "
    "voice-distance spreads unstable, and a register or genre change "
    "between baseline and draft moves every measure on its own.",
    "**Near-copies are not detected.** An exact copy of the draft in the "
    "baseline is refused. An edited version of the draft left in the "
    "baseline is not detected and can bias every comparison.",
    "**Offline loading only.** Hugging Face offline mode was forced for "
    "every tool; that is not proof that nothing left the machine.",
]


class InputError(Exception):
    """Bad inputs; nothing has been run."""


# --------------------------------------------------------------- inputs


def _baseline_files(baseline: Path) -> list[Path]:
    # Same convention as the tools: non-recursive *.txt then *.md.
    return sorted(baseline.glob("*.txt")) + sorted(baseline.glob("*.md"))


def validate_inputs(baseline: Path, draft: Path, out_dir: Path) -> list[Path]:
    if not baseline.is_dir():
        raise InputError(f"baseline folder not found: {baseline}")
    files = [p for p in _baseline_files(baseline) if p.is_file()]
    if not files:
        raise InputError(f"baseline folder has no .txt or .md files: {baseline}")
    if not draft.is_file():
        raise InputError(f"draft not found: {draft}")
    draft_resolved = draft.resolve()
    draft_text = _collapse(draft.read_text(encoding="utf-8", errors="ignore"))
    if not draft_text:
        raise InputError(f"draft is empty: {draft}")
    for p in files:
        if p.resolve() == draft_resolved:
            raise InputError(
                f"the draft is one of the baseline files: {p.name}. "
                "Move it out of the baseline folder."
            )
        if _collapse(p.read_text(encoding="utf-8", errors="ignore")) == draft_text:
            raise InputError(
                f"baseline file {p.name} has the same text as the draft. "
                "Remove it from the baseline folder."
            )
    if out_dir.exists():
        raise InputError(
            f"--out-dir must not exist yet (each run gets a new folder): {out_dir}"
        )
    return files


def prepare(baseline: Path, draft: Path, out_dir: Path) -> tuple[Path, Path, Path, int]:
    """Resolve paths before reserving a new output folder or launching tools."""
    try:
        baseline = baseline.expanduser().resolve()
        draft = draft.expanduser().resolve()
        out_dir = out_dir.expanduser()
        files = validate_inputs(baseline, draft, out_dir)
        resolved_out = out_dir.resolve()
        # exist_ok=False makes the folder this run's own: a second run
        # racing for the same folder fails here instead of mixing outputs.
        out_dir.mkdir(parents=True, exist_ok=False)
    except (OSError, RuntimeError) as exc:
        raise InputError(f"cannot use these paths: {exc}") from exc
    return baseline, draft, resolved_out, len(files)


# ------------------------------------------------------------ running


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(OFFLINE_ENV)  # forced, overriding any caller value
    env["PYTHONIOENCODING"] = "utf-8"  # we decode child output as UTF-8
    return env


def _tail(text: str | None, n: int = 15) -> str:
    lines = (text or "").strip().splitlines()
    return "\n".join(lines[-n:])


def run_tool(argv: list[str], env: dict[str, str]) -> dict[str, Any]:
    start = time.monotonic()
    try:
        proc = subprocess.run(
            argv, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        rc, stderr = proc.returncode, proc.stderr
    except OSError as exc:
        rc, stderr = 127, f"could not start: {exc}"
    return {
        "argv": argv,
        "exit_code": rc,
        "stderr_tail": _tail(stderr),
        "elapsed_seconds": round(time.monotonic() - start, 2),
    }


def tool_argv(tool: str, draft: Path, baseline: Path, out_path: Path,
              device: str | None) -> list[str]:
    argv = [
        sys.executable, str(scripts_dir() / f"{tool}.py"), str(draft),
        "--baseline-dir", str(baseline), "--json", "--out", str(out_path),
    ]
    if tool == FINGERPRINT and device:
        argv += ["--device", device]
    return argv


def load_envelope(path: Path) -> tuple[dict[str, Any] | None, str]:
    """(envelope, problem). A bad file is kept on disk for diagnosis."""
    if not path.is_file():
        return None, "no envelope was written"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"the envelope could not be read as JSON ({type(exc).__name__}); file kept"
    if not isinstance(data, dict):
        return None, "the envelope is not a JSON object; file kept"
    try:
        # JSON escapes can decode to lone surrogates, which no UTF-8 file
        # can hold; reject them here so the report and run record can
        # still be written for the other tools.
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        return None, "the envelope contains text that is not valid Unicode; file kept"
    return data, ""


def _d(x: Any) -> dict[str, Any]:
    return x if isinstance(x, dict) else {}


def _is_number(x: Any) -> bool:
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return False
    try:
        return math.isfinite(x)
    except OverflowError:  # a JSON integer too large for a float
        return False


def comparison_status(tool: str, env: dict[str, Any]) -> tuple[bool, str]:
    """Whether the envelope actually compares the draft with the baseline.

    Returns (available, reason). Reads fields only; computes nothing."""
    want_tool, want_surface = EXPECTED_PRODUCER.get(tool, (None, None))
    if env.get("tool") != want_tool or env.get("task_surface") != want_surface:
        return False, (f"the envelope came from tool {env.get('tool')!r} with "
                       f"surface {env.get('task_surface')!r}; expected tool "
                       f"{want_tool!r} with surface {want_surface!r}")
    if env.get("available") is not True:
        return False, str(env.get("reason") or env.get("error")
                           or "the tool did not report the run as available")
    license_block = _d(env.get("claim_license"))
    if license_block.get("task_surface", want_surface) != want_surface:
        return False, "claim_license.task_surface does not match the measure"
    for field in ("licenses", "does_not_license"):
        value = license_block.get(field)
        if not isinstance(value, str) or not value.strip():
            return False, f"missing or invalid claim_license.{field}"
    res = env.get("results")
    if not isinstance(res, dict):
        return False, "the envelope's results are malformed"
    if tool == FINGERPRINT:
        dist = _d(res.get("cosine_distribution"))
        if res.get("mode") != "two_corpus":
            return False, f"ran in mode {res.get('mode')!r}, not two_corpus"
        n = dist.get("n")
        if not (isinstance(n, int) and not isinstance(n, bool) and n > 0
                and _is_number(dist.get("mean"))):
            return False, "no cosine distribution against the baseline"
        return True, ""
    if tool == DISTANCE:
        overall = _d(res.get("overall"))
        if not _is_number(overall.get("weighted_delta")):
            if overall.get("band") == "Unavailable" and overall.get("interpretation"):
                return False, str(overall["interpretation"])
            return False, "no weighted distance against the baseline"
        return True, ""
    if tool == CADENCE:
        bc = _d(res.get("baseline_comparison"))
        if bc.get("available") is not True:
            return False, str(bc.get("reason") or "no baseline comparison")
        if not _is_number(bc.get("punctuation_distribution_distance")):
            return False, "no punctuation distribution distance against the baseline"
        return True, ""
    return False, "unknown tool"


# ------------------------------------------------------------ report


def _fmt(v: Any) -> str:
    if isinstance(v, bool) or v is None:
        return str(v)
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


def _measurements(tool: str, env: dict[str, Any]) -> list[str]:
    res = _d(env.get("results"))
    out: list[str] = []
    used = _d(env.get("baseline")).get("n_files")
    out.append(f"- Baseline files this tool used: {_fmt(used)} "
               "(each tool applies its own file rules, so counts can differ).")
    if tool == FINGERPRINT:
        d = _d(res.get("cosine_distribution"))
        out.append(f"- Model: `{res.get('model_id')}`, mode `{res.get('mode')}`, "
                   f"{res.get('n_windows')} draft windows against "
                   f"{res.get('n_baseline_windows')} baseline windows "
                   f"({_d(res.get('windowing')).get('strategy')} windows).")
        out.append("- Cosine similarity of each draft window to the baseline "
                   "voice centroid (1.0 = same direction in the model's style space):")
        out.append("")
        out.append("  | n | mean | sd | min | p10 | p50 | p90 |")
        out.append("  |---|---|---|---|---|---|---|")
        out.append("  | " + " | ".join(_fmt(d.get(k)) for k in
                   ("n", "mean", "sd", "min", "p10", "p50", "p90")) + " |")
    elif tool == DISTANCE:
        ov = _d(res.get("overall"))
        fams = _d(res.get("families"))
        caps = sorted({c for c in (_d(f).get("overall_delta_contribution_cap")
                                    for f in fams.values()) if _is_number(c)})
        cap = (_fmt(caps[0]) if len(caps) == 1
               else "the cap the tool reports per family")
        out.append(f"- Weighted distance from the baseline: "
                   f"{_fmt(ov.get('weighted_delta'))} (the tool's weighted "
                   "average of the per-family Burrows deltas below; larger "
                   f"is farther). Each family counts at most {cap} toward "
                   "this average (families above it are marked \"capped\" "
                   "below). Measured zeros count. Families without baseline "
                   "variation are excluded from the average.")
        band, note = ov.get("band"), ov.get("threshold_note")
        if band:
            label = f"- The tool's own provisional label: \"{band}\""
            if note and str(note) not in str(band):
                label += f" ({note})"
            out.append(label + ".")
        if fams:
            out.append("- Per feature family (families absent here were not computed):")
            out.append("")
            out.append("  | family | features | Burrows delta | cosine distance to baseline centroid |")
            out.append("  |---|---|---|---|")
            for name in sorted(fams):
                f = _d(fams[name])
                delta = _fmt(f.get("burrows_delta"))
                deviations = f.get("top_deviations")
                if isinstance(deviations, list) and not any(
                    _d(row).get("z") is not None for row in deviations
                ):
                    delta = "n/a (no baseline variation)"
                if f.get("capped_in_overall") is True:
                    delta += (" (capped at "
                              f"{_fmt(f.get('overall_delta_contribution_cap'))} "
                              "in the weighted distance)")
                out.append(f"  | {name} | {_fmt(f.get('n_features'))} | "
                           f"{delta} | "
                           f"{_fmt(f.get('cosine_distance_to_centroid'))} |")
    elif tool == CADENCE:
        dens = _d(res.get("densities_per_1k"))
        bc = _d(res.get("baseline_comparison"))
        zd = _d(bc.get("z_density"))
        out.append(f"- Punctuation distribution distance from the baseline: "
                   f"{_fmt(bc.get('punctuation_distribution_distance'))}.")
        out.append("- Draft densities per 1,000 words, with the tool's z value "
                   "against the baseline files (blank z: the baseline has no "
                   "spread for that mark):")
        out.append("")
        out.append("  | mark | draft per 1k | z vs baseline |")
        out.append("  |---|---|---|")
        for k in sorted(dens):
            z = zd.get(k)
            out.append(f"  | {k.replace('_per_1k', '')} | {_fmt(dens[k])} | "
                       f"{'' if z is None else _fmt(z)} |")
        zi = _d(bc.get("z_interruption"))
        if zi:
            out.append("- Interruption grammar z values: " + ", ".join(
                f"{k.replace('_per_1k', '')} {'n/a' if v is None else _fmt(v)}"
                for k, v in sorted(zi.items())) + ".")
    return out


def render_report(baseline: Path, draft: Path, n_baseline: int,
                  records: dict[str, dict[str, Any]],
                  skipped: list[str]) -> str:
    L: list[str] = []
    L.append("# Offline voice check (VP-APP-1 prototype)")
    L.append("")
    L.append(f"- Baseline folder: `{baseline}` ({n_baseline} candidate "
             ".txt/.md files; each measure below states how many it used)")
    L.append(f"- Draft: `{draft}`")
    L.append("- Network: Hugging Face offline mode forced "
             "(`HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`).")
    L.append("")
    L.append("This shows how the draft sits against the baseline on each "
             "measure. It gives no verdict and no combined score.")
    L.append("")
    L.append("## Which measures ran")
    L.append("")
    for tool in TOOL_ORDER:
        if tool in skipped:
            L.append(f"- {TOOL_TITLES[tool]}: **not run** (--skip-fingerprint).")
            continue
        r = records[tool]
        if r["available"]:
            L.append(f"- {TOOL_TITLES[tool]}: available.")
        else:
            L.append(f"- {TOOL_TITLES[tool]}: **absent**: {r['reason']} "
                     f"(exit code {r['exit_code']}).")
    for tool in TOOL_ORDER:
        if tool in skipped:
            continue
        r = records[tool]
        env = r.get("envelope")
        L.append("")
        L.append(f"## {TOOL_TITLES[tool]}")
        L.append("")
        if not r["available"]:
            L.append(f"This measure is absent: {r['reason']}.")
            if r.get("stderr_tail"):
                L.append("")
                L.append("```")
                L.append(r["stderr_tail"])
                L.append("```")
            if env is None:
                continue
        else:
            L.append("### Measurements")
            L.append("")
            L.extend(_measurements(tool, env))
        L.append("")
        L.append("### Warnings")
        L.append("")
        warns = env.get("warnings") or []
        if not isinstance(warns, list):
            warns = [warns]
        L.extend([f"- {w}" for w in warns] or ["- (none reported)"])
        cl = _d(env.get("claim_license"))
        L.append("")
        L.append("### What this measure can and cannot say")
        L.append("")
        if r["available"]:
            L.append(f"- **It reports:** {cl['licenses']}")
        else:
            L.append("- No baseline comparison is licensed for this measure.")
        L.append(f"- **It does not report:** {cl.get('does_not_license', '(no claim license)')}")
        caveats = cl.get("additional_caveats") or []
        for c in caveats if isinstance(caveats, list) else [caveats]:
            L.append(f"- Caveat: {c}")
        if r["available"]:
            if r.get("explain_problem"):
                L.append("")
                L.append(f"The plain-language explanation is missing: {r['explain_problem']}.")
            elif r.get("explain_text"):
                L.append("")
                L.append("### Plain-language explanation (explain.py)")
                L.append("")
                L.append(re.sub(r"^(#{1,4}) ", r"##\1 ", r["explain_text"].strip(), flags=re.MULTILINE))
    L.append("")
    L.append("## Limits of this prototype")
    L.append("")
    L.extend(f"- {x}" for x in FIXED_LIMITS)
    L.append("")
    return "\n".join(L)


# --------------------------------------------------------------- main


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="vp_offline_prototype",
        description=(
            "VP-APP-1 prototype: run the offline first workflow (LuAR "
            "voice_fingerprint, voice_distance, punctuation_cadence_audit, "
            "explain) on a baseline folder and a draft, and write a "
            "plain-language report with its limits. No verdict; not alpha."
        ),
    )
    p.add_argument("baseline_dir", help="folder of earlier writing (.txt/.md, non-recursive)")
    p.add_argument("draft", help="the draft to check (.txt/.md)")
    p.add_argument("--out-dir", required=True, help="output folder; must not exist yet")
    p.add_argument("--device", default=None,
                   help="device for LuAR, e.g. cuda:0. Use cpu on Apple silicon (MPS unsupported).")
    p.add_argument("--skip-fingerprint", action="store_true",
                   help="run only the two core tools (no LuAR model)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if not args.skip_fingerprint and (args.device or "").strip().lower().split(":")[0] == "mps":
            raise InputError(
                "LuAR fails during inference on Apple silicon with MPS. "
                "Use --device cpu or --skip-fingerprint."
            )
        baseline, draft, out_dir, n_files = prepare(
            Path(args.baseline_dir), Path(args.draft), Path(args.out_dir),
        )
    except InputError as exc:
        sys.stderr.write(f"vp_offline_prototype: {exc}\n")
        return 2

    env = child_env()
    skipped = [FINGERPRINT] if args.skip_fingerprint else []
    records: dict[str, dict[str, Any]] = {}
    for tool in TOOL_ORDER:
        if tool in skipped:
            continue
        out_path = out_dir / f"{tool}.json"
        sys.stderr.write(f"vp_offline_prototype: running {tool} ...\n")
        rec = run_tool(tool_argv(tool, draft, baseline, out_path, args.device), env)
        envelope, problem = load_envelope(out_path)
        rec["envelope"] = envelope
        if envelope is None:
            rec["available"], rec["reason"] = False, problem
        else:
            rec["available"], rec["reason"] = comparison_status(tool, envelope)
        if rec["exit_code"] != 0 and rec["available"]:
            rec["available"], rec["reason"] = False, f"tool exited {rec['exit_code']}"
        if envelope is not None:
            txt = out_dir / f"{tool}.explain.txt"
            ex = run_tool([sys.executable, str(scripts_dir() / "explain.py"),
                           str(out_path), "--out", str(txt)], env)
            rec["explain"] = ex
            if ex["exit_code"] != 0:
                rec["explain_problem"] = f"explain.py exited {ex['exit_code']}"
            else:
                try:
                    rec["explain_text"] = txt.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    rec["explain_problem"] = "explain.py wrote no text"
        records[tool] = rec

    report = render_report(baseline, draft, n_files, records, skipped)
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    run_record = {
        "prototype": "vp_offline_prototype",
        "python": sys.executable,
        "python_version": sys.version.split()[0],
        "offline_env": {k: env.get(k) for k in OFFLINE_ENV},
        "baseline_dir": str(baseline),
        "n_baseline_files": n_files,
        "draft": str(draft),
        "skipped": skipped,
        "tools": {
            t: {k: v for k, v in r.items() if k not in ("envelope", "explain_text")}
            for t, r in records.items()
        },
    }
    (out_dir / "run.json").write_text(json.dumps(run_record, indent=2) + "\n",
                                      encoding="utf-8")

    n_ok = sum(1 for r in records.values() if r["available"])
    sys.stderr.write(
        f"vp_offline_prototype: {n_ok}/{len(records)} measures available; "
        f"report at {out_dir / 'report.md'}\n"
    )
    if n_ok == len(records):
        return 0
    return 1 if n_ok else 3


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
