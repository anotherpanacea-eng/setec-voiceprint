#!/usr/bin/env python3
"""Judge the documents of a frozen split, one at a time, and keep the labels.

    python3 tools/judge_register_documents.py --split SPLIT.jsonl --text-root DIR \\
        --labels DIR --model claude-sonnet-5-5 [--sample 10 | --rejudge]

Each document goes through the `agent_host` judge and tools/claude_host_judge.py.
Its labels are saved as soon as they arrive, so stopping loses at most the document
in progress: run the same command again and finished documents are skipped.

  (no option)   every admitted document
  --sample N    N build documents only, spread over genres and lengths, to try the
                setup; their labels count if the settings stay the same
  --rejudge     a second reading of 10% of each genre, drawn by --seed, once every
                document has had its first reading
  --dry-run     count what this command would judge, then stop; nothing is written

A reply is saved only when it is complete: one JSON object with one entry per
paragraph, numbered in order. Anything else is written to `failures/` and tried again
on the next run. Labels outside the role and mode lists are kept as the model wrote
them; the audit and the builder read them as null.

The run stops at a usage limit (exit 75), at the wrong model, at an API-key or
isolation problem, and after three failures in a row. The model, effort and prompt of
the first label are fixed for the folder: a run with others is refused.

A document whose labels would need more than --leave-out-over output tokens is not
sent. It is recorded in `left-out/` and counts against coverage.

Under --labels: `labels/`, `rejudge/`, `failures/` and `left-out/`, each
`<genre>/<id>.json`, with `settings.json` and `rejudge-sample.json`. A label file also
works as `argument_decision_audit --judge manifest --judge-manifest FILE`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import random
import shlex
import subprocess
import sys
import tempfile
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "tools") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tools"))

import build_register_baseline as brb  # noqa: E402  (also puts the plugin on sys.path)
from claude_host_judge import EFFORTS, EXIT_LIMIT, RECEIPT_ENV  # noqa: E402

from setec.core.acquisition_primitives import check_output_privacy, compute_content_hash  # noqa: E402
from setec.core.argument_judge import (  # noqa: E402
    JudgeError, build_judge, fingerprint_prompt, validate_labels,
)
from setec.core.textprims import split_paragraphs_blanklines  # noqa: E402

TOKENS_PER_PARAGRAPH = 54  # one label entry with every optional field, on the high side
TOKENS_PER_DOCUMENT = 21
# Problems with the setup, not with one document: going on would repeat them.
STOP_NOW = {"wrong_model", "billing", "not_isolated", "not_started"}
MAX_FAILURES_IN_A_ROW = 3


def write_json(path: Path, value: Any) -> None:
    """Write whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(partial, path)


def hold_folder(folder: Path) -> Any:
    """Keep a second runner out. The lock ends with the process, however it ends."""
    handle = open(folder / "runner.lock", "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise brb.BuildError("another run is using this --labels folder") from None
    return handle


def estimated_output(paragraphs: int) -> int:
    return TOKENS_PER_PARAGRAPH * paragraphs + TOKENS_PER_DOCUMENT


def spread_sample(documents: list[dict[str, Any]], size: int) -> list[dict[str, Any]]:
    """``size`` build documents: genres in equal parts, shortest to longest in each."""
    genres = sorted({d["row"]["genre"] for d in documents})
    chosen = []
    for i, genre in enumerate(genres):
        pool = sorted((d for d in documents if d["row"]["genre"] == genre and d["row"]["split"] == "build"),
                      key=lambda d: (d["n"], d["row"]["id"]))
        want = min(size // len(genres) + (i < size % len(genres)), len(pool))
        # Middles of equal slices, so neither the shortest nor the longest outlier is forced in.
        chosen += [pool[int((k + 0.5) * len(pool) / want)] for k in range(want)]
    return chosen


def rejudge_sample(documents: list[dict[str, Any]], labels: Path, *, seed: int) -> dict[str, Any]:
    """10% of each genre's admitted documents, drawn from those with labels."""
    ids = {}
    for genre in sorted({d["row"]["genre"] for d in documents}):
        mine = [d["row"] for d in documents if d["row"]["genre"] == genre]
        judged = sorted(row["id"] for row in mine if brb.document_file(labels / "labels", row).is_file())
        size = min(math.ceil(brb.REJUDGE_SHARE * len(mine) - 1e-9), len(judged))
        ids[genre] = sorted(random.Random(f"{seed}:{genre}").sample(judged, size))
    return {"seed": seed, "ids": ids}


def judge_command(model: str, effort: str, timeout: float) -> str:
    argv = [sys.executable, str(REPO_ROOT / "tools" / "claude_host_judge.py"),
            "--model", model, "--effort", effort, "--timeout", f"{timeout:g}"]
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def judge_one(judge: Any, paragraphs: list[str], receipt_path: Path) -> tuple[dict | None, dict[str, Any]]:
    """``(values, receipt)``; values is None when there is nothing fit to save."""
    receipt_path.unlink(missing_ok=True)
    try:
        values, error = judge(paragraphs).values, None
    except JudgeError as exc:
        values, error = None, str(exc)
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        # The command died before it could report, or the core stopped it.
        return None, {"outcome": "no_receipt", "detail": error or "the judge command left no receipt"}
    if values is None:
        if receipt["outcome"] == "judged":
            receipt.update(outcome="core_error", detail=error)
        return None, receipt
    entries = values.get("paragraphs")
    numbers = [e.get("index") if isinstance(e, dict) else None for e in entries] if isinstance(entries, list) else None
    # The type matters: 0.0 and False both equal 0, and validation reads neither as an index.
    if numbers != list(range(len(paragraphs))) or any(type(n) is not int for n in numbers):
        receipt.update(outcome="incomplete", detail=(
            f"{'no list' if numbers is None else len(numbers)} entries for {len(paragraphs)} paragraphs, "
            "or not numbered in order"))
        return None, receipt
    return values, receipt


def pending(documents: list[dict[str, Any]], folder: Path) -> Iterator[dict[str, Any]]:
    """Documents without labels in ``folder``. Refuses labels made for another text or document."""
    for document in documents:
        path = brb.document_file(folder, document["row"])
        if not path.is_file():
            yield document
            continue
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))["document"]
            current = (stored["id"], stored["text_sha256"]) == (
                document["row"]["id"], compute_content_hash(document["text"]))
        except (ValueError, KeyError, TypeError):
            current = False
        if not current:
            raise brb.BuildError(
                f"{path} does not hold labels for this document's present text; "
                "move that file out of the labels folder and run again to judge it afresh")


def run(args: argparse.Namespace) -> int:
    rows = brb.load_split(args.split, status_field=args.status_field)
    documents = []
    for row in rows:
        text = brb.read_text(args.text_root, row, args.path_field)
        paragraphs = split_paragraphs_blanklines(text)
        documents.append({"row": row, "text": text, "paragraphs": paragraphs, "n": len(paragraphs)})

    settings = {"model": args.model, "effort": args.effort, "prompt_fingerprint_sha256": fingerprint_prompt()}
    settings_path = args.labels / "settings.json"
    if settings_path.is_file() and any((args.labels / "labels").glob("*/*.json")):
        fixed = json.loads(settings_path.read_text(encoding="utf-8"))
        if fixed != settings:
            changed = ", ".join(k for k in settings if fixed.get(k) != settings[k]) or "settings"
            raise brb.BuildError(f"this folder was started with another {changed}; use a new --labels folder")

    folder = args.labels / ("rejudge" if args.rejudge else "labels")
    for document in documents:
        note = brb.document_file(args.labels / "left-out", document["row"])
        needs = estimated_output(document["n"])
        document["left_out"] = needs > args.leave_out_over
        if brb.document_file(args.labels / "labels", document["row"]).is_file():
            document["left_out"] = False
        if args.dry_run:
            continue
        if document["left_out"]:
            write_json(note, {"paragraphs": document["n"], "estimated_output_tokens": needs,
                              "limit": args.leave_out_over})
        else:
            note.unlink(missing_ok=True)
    left_out = sum(d["left_out"] for d in documents)
    work = [d for d in documents if not d["left_out"]]
    # A fixed shuffle: an interrupted run then holds a mix of genres and sides.
    random.Random(args.seed).shuffle(work)

    if args.sample:
        work = spread_sample(work, args.sample)
    if args.rejudge:
        waiting = [d for d in pending(work, args.labels / "labels")
                   if not brb.document_file(args.labels / "failures", d["row"]).is_file()]
        if waiting:
            raise brb.BuildError(f"{len(waiting)} documents still need their first reading")
        sample_path = args.labels / "rejudge-sample.json"
        if sample_path.is_file():
            sample = json.loads(sample_path.read_text(encoding="utf-8"))
        else:
            sample = rejudge_sample(documents, args.labels, seed=args.seed)
            if not args.dry_run:
                write_json(sample_path, sample)
        chosen = {(genre, doc) for genre, ids in sample["ids"].items() for doc in ids}
        work = [d for d in work if (d["row"]["genre"], d["row"]["id"]) in chosen]

    todo = list(pending(work, folder))
    print(f"{len(work) - len(todo)} of {len(work)} already done; {left_out} left out as too long", flush=True)
    if args.dry_run:
        for genre in sorted({d["row"]["genre"] for d in todo}):
            sizes = sorted(d["n"] for d in todo if d["row"]["genre"] == genre)
            print(f"would judge {len(sizes)} {genre}, {sizes[0]} to {sizes[-1]} paragraphs, "
                  f"about {sum(map(estimated_output, sizes)):,} output tokens at most")
    if args.dry_run or not todo:
        return 0
    write_json(settings_path, settings)

    failures_folder = args.labels / "failures" / ("rejudge" if args.rejudge else "")
    in_a_row = failed = done = 0
    with tempfile.TemporaryDirectory(prefix="setec-runner-") as scratch:
        receipt_path = Path(scratch) / "receipt.json"
        os.environ.pop("SETEC_HOST_JUDGE", None)  # it would win over the command
        os.environ.update({
            "SETEC_HOST_JUDGE_CMD": judge_command(args.model, args.effort, args.timeout),
            # The command stops itself first and cleans up; this is the backstop.
            "SETEC_HOST_JUDGE_TIMEOUT": f"{args.timeout + 120:g}",
            "SETEC_HOST": "claude-code", "SETEC_HOST_MODEL": args.model,
            RECEIPT_ENV: str(receipt_path),
        })
        judge = build_judge("agent_host", model=args.model, max_tokens=args.max_tokens)
        for position, document in enumerate(todo, 1):
            row = document["row"]
            values, receipt = judge_one(judge, document["paragraphs"], receipt_path)
            outcome = receipt["outcome"]
            progress = f"{position}/{len(todo)} {row['genre']} {document['n']} paragraphs: {outcome}"
            if outcome == "usage_limit":
                print(f"{progress}. Stopped cleanly with {done} saved in this run; run again after the reset.",
                      flush=True)
                return EXIT_LIMIT
            failure_path = brb.document_file(failures_folder, row)
            if values is None:
                failed, in_a_row = failed + 1, in_a_row + 1
                print(f"{progress} ({receipt.get('detail')})", flush=True)
                if outcome in STOP_NOW:
                    print("Stopped: the setup is wrong, so every document would fail the same way.", flush=True)
                    return 1
                write_json(failure_path, receipt)
                if in_a_row >= MAX_FAILURES_IN_A_ROW:
                    print(f"Stopped: {in_a_row} failures in a row.", flush=True)
                    return 1
                continue
            _labels, warnings = validate_labels(values, n_paragraphs=document["n"])
            write_json(brb.document_file(folder, row), {
                "document": {"id": row["id"], "genre": row["genre"], "paragraphs": document["n"],
                             "text_sha256": compute_content_hash(document["text"])},
                "judge_identity": {"kind": "agent_host", "host": "claude-code", **settings,
                                   **{k: v for k, v in receipt.items() if k not in ("outcome", "detail")}},
                "values": values,
                "validation_warnings": warnings,
            })
            failure_path.unlink(missing_ok=True)
            done, in_a_row = done + 1, 0
            tokens = receipt.get("tokens") or {}
            print(f"{progress}, {tokens.get('output')} output tokens, {receipt.get('seconds')} s"
                  + (f", {len(warnings)} label warnings" if warnings else ""), flush=True)
    print(f"Finished: {done} saved, {failed} failed.", flush=True)
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    brb.add_split_arguments(parser)
    parser.add_argument("--labels", type=Path, required=True, help="Output folder; resumed when it exists.")
    parser.add_argument("--model", required=True, help="Full model id, such as claude-sonnet-5-5.")
    parser.add_argument("--effort", choices=EFFORTS, default="low")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--sample", type=int, metavar="N", help="Judge only N build documents.")
    which.add_argument("--rejudge", action="store_true", help="Second reading of a 10%% sample.")
    parser.add_argument("--dry-run", action="store_true", help="Count the work and stop.")
    parser.add_argument("--max-tokens", type=int, default=64_000,
                        help="Output limit of one call (default 64000; the audit's own default is 4096).")
    parser.add_argument("--leave-out-over", type=int, default=32_000, metavar="TOKENS",
                        help="Do not send documents estimated above this many output tokens (default 32000).")
    parser.add_argument("--timeout", type=float, default=1800, help="Seconds for one document (default 1800).")
    parser.add_argument("--seed", type=int, default=20261222, help="Order and re-judging draw.")
    args = parser.parse_args(argv)
    if args.sample is not None and args.sample < 1:
        parser.error("--sample needs a positive number")
    if args.leave_out_over > args.max_tokens:
        parser.error("--leave-out-over cannot be above --max-tokens")
    check_output_privacy([args.labels], allow_public=args.allow_public_output, tool="judge_register_documents")
    try:
        if args.dry_run:
            return run(args)
        args.labels.mkdir(parents=True, exist_ok=True)
        with hold_folder(args.labels):
            return run(args)
    except (brb.BuildError, JudgeError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
