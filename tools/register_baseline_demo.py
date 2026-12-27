#!/usr/bin/env python3
"""Run the register-baseline tools end to end on 40 invented documents.

    python3 tools/register_baseline_demo.py [--out DIR]

Writes two invented genres of 20 documents, judges them through the real runner,
core judge and judge command with a scripted stand-in for Claude Code, re-judges 10%,
builds the baseline and compares the result with values worked out here from the
script. No model is called and no real document is read.

The stand-in hits a usage limit on its 15th call and cuts one reply off, so the run
also shows a clean stop, a resume and a refused reply. The first genre is built to
pass all seven checks. The second one's held-out documents argue differently, so it
must come out provisional. Exit code 0 when everything matches, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import random
import re
import statistics
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent
LIMIT_ON_CALL, CUT_ON_CALL = 15, 6
MODEL = "claude-invented-1-0"

ROLES = {"T": "thesis", "S": "support", "P": "proposal", "I": "implication"}
WORDS = ("harbor permit ledger bridge orchard council timber canal lantern quarry meadow signal "
         "furnace archive ferry granite pasture warden kiln beacon cistern trellis anvil parcel "
         "culvert mooring turbine hedgerow tariff spindle gantry levee").split()

# How a document argues, by letter: of 20 support paragraphs followed by something,
# how many lead to more support, how many to a proposal, and the argumentation share.
SHAPES = {"low": (10, 2, 0.60), "mid": (11, 3, 0.70), "high": (12, 4, 0.80), "far": (4, 12, 0.20)}
GENRES = {
    # Two low and two high of 14 set the band's edges; one held-out document of six
    # sits outside it, which is inside the 70-90% window.
    "invented_letter": (["low"] * 2 + ["mid"] * 10 + ["high"] * 2, ["mid"] * 5 + ["low"]),
    "invented_report": (["low"] * 2 + ["mid"] * 10 + ["high"] * 2, ["far"] * 6),
}


def roles_for(shape: str) -> str:
    """One letter per paragraph. Each run of S ends in a proposal or an implication."""
    more_support, to_proposal, _ = SHAPES[shape]
    runs = 20 - more_support
    lengths = [1 + more_support // runs + (i < more_support % runs) for i in range(runs)]
    return "T" + "".join("S" * n + ("P" if i < to_proposal else "I") for i, n in enumerate(lengths))


def expected_signals(shape: str) -> dict[str, float]:
    """Counted from the letters, not with the repository's own code."""
    roles = roles_for(shape)
    followed = len(re.findall("S(?=.)", roles))
    argued = round(SHAPES[shape][2] * len(roles))
    return {
        "support_to_proposal_rate": len(re.findall("S(?=P)", roles)) / followed,
        "support_to_support_rate": len(re.findall("S(?=S)", roles)) / followed,
        "argumentation_share": argued / len(roles),
    }


def write_documents(root: Path) -> Path:
    rng = random.Random(7)
    rows = []
    for genre, sides in GENRES.items():
        for side, shapes in zip(("build", "heldout"), sides):
            for i, shape in enumerate(shapes):
                roles = roles_for(shape)
                argued = round(SHAPES[shape][2] * len(roles))
                paragraphs = [
                    f"({ROLES[r]} / {'argumentation' if j < argued else 'exposition'}) "
                    + " ".join(rng.choices(WORDS, k=14)).capitalize() + "."
                    for j, r in enumerate(roles)
                ]
                name = f"{genre}-{side}-{i:02d}"
                path = root / "texts" / genre / f"{name}.txt"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("\n\n".join(paragraphs) + "\n", encoding="utf-8")
                rows.append({"id": name, "genre": genre, "group": f"{side}-{i // 2}", "split": side,
                             "date": f"20{10 + i % 10}-05-0{1 + i % 9}", "source": "invented",
                             "path": f"{genre}/{name}.txt"})
    split = root / "split.jsonl"
    split.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return split


def fake_claude() -> int:
    """Stand in for `claude -p --output-format stream-json`: one scripted reply."""
    counter = Path(os.environ["REGISTER_DEMO_COUNTER"])
    call = int(counter.read_text()) + 1 if counter.exists() else 1
    counter.write_text(str(call))
    prompt = sys.stdin.buffer.read().decode("utf-8")
    labels = re.findall(r"(?m)^\[(\d+)\] \((\w+) / (\w+)\)", prompt)
    reply = json.dumps({
        "paragraphs": [{"index": int(i), "role": role, "mode": mode, "guard_strength": None,
                        "claim_ref": None, "objection_strength": None} for i, role, mode in labels],
        "strongest_internal_objection_engaged": None})

    def message(number: int, text: str, **extra: object) -> dict:
        return {"type": "assistant", "message": {"id": f"m{call}-{number}", "model": MODEL,
                                                 "content": [{"type": "text", "text": text}]}, **extra}

    limited = call == LIMIT_ON_CALL
    result = {"type": "result", "subtype": "success", "is_error": limited, "num_turns": 1,
              "stop_reason": "end_turn", "api_error_status": 429 if limited else None,
              "result": "You've hit your session limit" if limited else reply,
              "usage": {"input_tokens": len(prompt) // 4, "output_tokens": 0 if limited else len(reply) // 3}}
    events = [{"type": "system", "subtype": "init", "tools": [], "mcp_servers": [], "apiKeySource": "none"},
              {"type": "rate_limit_event",
               "rate_limit_info": {"status": "rejected" if limited else "allowed", "isUsingOverage": False}}]
    if call == CUT_ON_CALL:
        # What the CLI really does at the output limit: it asks the model to carry on,
        # and the last piece alone arrives as a successful result.
        half = len(reply) // 2
        events += [message(1, reply[:half]), message(2, reply[half:])]
        result["result"] = reply[half:]
    elif not limited:
        events.append(message(1, reply))
    print("\n".join(json.dumps(event) for event in [*events, result]))
    return 1 if limited else 0


def demo(root: Path) -> list[str]:
    """Run everything under ``root``. Returns what did not match."""
    private = root / "ai-prose-baselines-private"
    private.mkdir(parents=True)
    split = write_documents(private)
    env = {**os.environ, "REGISTER_DEMO_COUNTER": str(root / "calls.txt"),
           "SETEC_CLAUDE_COMMAND": json.dumps([sys.executable, str(Path(__file__).resolve()), "--fake-claude"])}
    common = ["--split", str(split), "--text-root", str(private / "texts"), "--labels", str(private / "judged")]
    judge = [sys.executable, str(TOOLS / "judge_register_documents.py"), *common, "--model", MODEL, "--timeout", "60"]
    problems = []

    def step(title: str, argv: list[str], expected: int) -> str:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", env=env)
        last = (done.stdout.strip().splitlines() or [done.stderr.strip()[-500:]])[-1]
        print(f"{title}: exit {done.returncode}. {last}")
        if done.returncode != expected:
            problems.append(f"{title}: exit {done.returncode}, expected {expected}\n{done.stdout}{done.stderr}")
        return done.stdout

    def saved() -> int:
        return len(list((private / "judged" / "labels").glob("*/*.json")))

    step("Judge until the usage limit", judge, 75)
    if saved() != LIMIT_ON_CALL - 2:
        problems.append(f"{saved()} label files after the stop, expected {LIMIT_ON_CALL - 2}: "
                        "every call before the limit except the one cut off")
    step("Resume", judge, 0)
    if saved() != 40:
        problems.append(f"{saved()} label files after the resume, expected 40")
    step("Judge 10% again", [*judge, "--rejudge"], 0)
    calls = int((root / "calls.txt").read_text())
    if calls != 40 + 4 + 2:
        problems.append(f"{calls} calls, expected 46: 40 documents, 4 re-judged, 1 cut off, 1 at the limit")
    step("Build the baseline", [sys.executable, str(TOOLS / "build_register_baseline.py"), *common,
                                "--out-dir", str(private / "baseline"), "--corpus-slug", "invented-40"], 0)
    if problems:
        return problems

    import yaml
    page = (private / "baseline" / "RESULT.md").read_text(encoding="utf-8")
    table = yaml.safe_load((private / "baseline" / "argument_register_baselines.yaml").read_text(encoding="utf-8"))
    for genre, (build, _held) in GENRES.items():
        row = table["argument_register_baselines"][genre.replace("_", "-")]
        for key, body in row.items():
            values = [expected_signals(shape)[key] for shape in build]
            want = {"mean": round(statistics.mean(values), 4), "sd": round(statistics.stdev(values), 4), "n": 14}
            got = {k: body["human"][k] for k in want}
            if got != want:
                problems.append(f"{genre} {key}: {got}, expected {want}")
            passing = genre == "invented_letter"
            state = (body["status"], body["provisional"])
            if state != (("empirically_oriented", False) if passing else ("heuristic", True)):
                problems.append(f"{genre} {key}: written as {state}")
    if "## invented-letter: all seven checks passed" not in page:
        problems.append("the first genre did not pass all seven checks")
    if "## invented-report: PROVISIONAL: 3 held-out agreement, 4 band coverage failed" not in page:
        problems.append("the second genre did not fail exactly checks 3 and 4")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--out", type=Path, help="Keep the files in this new folder.")
    args = parser.parse_args(argv)
    if args.out:
        if args.out.exists():
            parser.error("--out must not exist yet")
        problems = demo(args.out)
    else:
        with tempfile.TemporaryDirectory(prefix="register-demo-") as scratch:
            problems = demo(Path(scratch))
    print("\n".join(problems) if problems else "Everything matches the script.")
    return 1 if problems else 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--fake-claude"]:
        sys.exit(fake_claude())
    sys.exit(main())
