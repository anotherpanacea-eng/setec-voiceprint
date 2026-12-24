#!/usr/bin/env python3
"""Turn judged documents into an operator-local argument register baseline.

    python3 tools/build_register_baseline.py --split SPLIT.jsonl --text-root DIR \\
        --labels DIR --out-dir DIR

Reads the frozen split and one label manifest per document (written by
tools/judge_register_documents.py), computes each genre's `human:` rows from the
build side only, runs the seven checks below, and writes to --out-dir:

  argument_register_baselines.yaml   rows for `argument_decision_audit --baseline-dir`
  RESULT.md                          one page of totals; no ids and no text

The checks, fixed before any document was judged:

  1 coverage            at least 90% of admitted documents give all three signals
  2 mean precision      bootstrap 95% interval of the build mean, half-width <= 0.03
  3 held-out agreement  held-out mean within build mean +/- max(2 SE, 0.03)
  4 band coverage       the build 10th-90th percentile band holds 70-90% of held-out
  5 judge reliability   10% judged twice: role kappa >= 0.6, median change <= 0.05
  6 hygiene             near-duplicates < 5% within build, none across the split
  7 human basis         every admitted document dated on or before the cutoff

A genre that passes all seven is written `empirically_oriented`, `provisional:
false`. A genre that fails any is written `heuristic`, `provisional: true`: the
audit reports a row's status but not its provisional flag, so the status has to
carry the caution. The band stays `uncalibrated` either way, and no row says
anything about whether a text is human or machine-written.

Split rows need `id`, `genre`, `group`, `split` (`build` or `heldout`), `date` and
a text path. A `SPLIT.jsonl.sha256` file beside the split is checked when present.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import sys
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "setec-voiceprint" / "scripts"))

from setec.core.acquisition_primitives import (  # noqa: E402
    check_output_privacy, compute_content_hash,
)
from setec.core.argument_feature_schema import iter_anchored_signals  # noqa: E402
from setec.core.argument_judge import validate_labels  # noqa: E402
from setec.core.argument_register_baselines import YAML_NAME, load_register  # noqa: E402
from setec.core.textprims import split_paragraphs_blanklines  # noqa: E402
from setec.surfaces.argument_decision_audit import (  # noqa: E402
    MIN_PARAGRAPHS, compute_arc_signals, compute_pre_flag, per_signal_contributions,
)
from setec.surfaces.near_dup_dedup import shingles  # noqa: E402

SIGNALS = tuple(signal.key for signal in iter_anchored_signals())
SIDES = ("build", "heldout")
CUTOFF = "2022-11-30"
REJUDGE_SHARE = 0.10
NEAR_DUPLICATE = 0.8
BOOTSTRAP_DRAWS = 10_000
_EPS = 1e-9


class BuildError(RuntimeError):
    """The inputs cannot support a baseline at all."""


# ---- split and labels -------------------------------------------------


def load_split(path: Path, *, status_field: str | None = None, require: Iterable[str] = ()) -> list[dict[str, Any]]:
    """The admitted rows of a split file. Refuses a split that leaks a group."""
    raw = path.read_bytes()
    recorded = path.with_name(path.name + ".sha256")
    if recorded.is_file():
        expected = recorded.read_text(encoding="utf-8-sig").split()[0].lower()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise BuildError(f"{path.name} does not match its .sha256 file; the frozen split has changed")
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    for field in [status_field, *require]:
        if field and not any(field in row for row in rows):
            raise BuildError(f"no split row has a {field!r} field")
    if status_field:
        rows = [row for row in rows if row.get(status_field) == "admitted"]
    for field in require:
        rows = [row for row in rows if row.get(field) is True]
    seen: set[str] = set()
    sides: dict[tuple[str, str], str] = {}
    for row in rows:
        missing = [k for k in ("id", "genre", "group", "split") if not isinstance(row.get(k), str) or not row[k]]
        if missing:
            raise BuildError(f"a split row lacks {', '.join(missing)}")
        if row["split"] not in SIDES:
            raise BuildError(f"split must be build or heldout, not {row['split']!r}")
        if row["id"] in seen:
            raise BuildError("two admitted split rows share an id")
        seen.add(row["id"])
        if sides.setdefault((row["genre"], row["group"]), row["split"]) != row["split"]:
            raise BuildError("a group is on both sides of the split")
    genres = {row["genre"] for row in rows}
    if len({output_genre(genre) for genre in genres}) != len(genres):
        raise BuildError("two genres differ only by '_' and '-', so one result would replace the other")
    if not rows:
        raise BuildError("the split has no admitted documents")
    return rows


def output_genre(genre: str) -> str:
    """The spelling a genre has in the written table."""
    return genre.replace("_", "-")


def document_file(root: Path, row: dict[str, Any], suffix: str = ".json") -> Path:
    """Where one document's record goes: ``root/<genre>/<id>.json``."""
    for part in (row["genre"], row["id"]):
        if part in (".", "..") or any(c in part for c in '/\\:*?"<>|'):
            raise BuildError("a genre or id cannot be used as a file name")
    return root / row["genre"] / (row["id"] + suffix)


def read_text(text_root: Path, row: dict[str, Any], path_field: str) -> str:
    value = row.get(path_field)
    if not isinstance(value, str) or not value:
        raise BuildError(f"a split row has no {path_field!r}")
    root = text_root.resolve()
    path = (root / value).resolve()
    if not path.is_relative_to(root):
        raise BuildError(f"a split row's {path_field!r} leads outside the text root")
    return path.read_text(encoding="utf-8")


def read_labels(path: Path, text: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Validated labels and judge identity from one manifest."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest["document"]["text_sha256"] != compute_content_hash(text):
        raise BuildError("a document's text has changed since it was judged; judge it again")
    labels, _warnings = validate_labels(
        manifest["values"], n_paragraphs=len(split_paragraphs_blanklines(text)))
    return labels, manifest["judge_identity"]


# ---- statistics -------------------------------------------------------


def percentile(values: list[float], share: float) -> float:
    """Linear interpolation between order statistics."""
    ordered = sorted(values)
    at = share * (len(ordered) - 1)
    low = math.floor(at)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (at - low) * (ordered[high] - ordered[low])


def bootstrap_half_width(values: list[float], *, seed: int, draws: int) -> float:
    """Half the width of the percentile 95% interval of the mean."""
    rng = random.Random(seed)
    n = len(values)
    means = [sum(rng.choices(values, k=n)) / n for _ in range(draws)]
    return (percentile(means, 0.975) - percentile(means, 0.025)) / 2


def cohen_kappa(pairs: list[tuple[Any, Any]]) -> float | None:
    """Agreement beyond chance; None when chance agreement is already total."""
    n = len(pairs)
    if not n:
        return None
    observed = sum(a == b for a, b in pairs) / n
    values = {v for pair in pairs for v in pair}
    chance = sum(
        (sum(a == v for a, _ in pairs) / n) * (sum(b == v for _, b in pairs) / n) for v in values)
    return None if chance >= 1 - _EPS else (observed - chance) / (1 - chance)


def near_duplicates(texts: dict[str, str]) -> list[tuple[str, str]]:
    """Every pair of ids whose word-shingle Jaccard reaches 0.8 (exact, all pairs)."""
    sets = sorted(((shingles(text), key) for key, text in texts.items()), key=lambda item: len(item[0]))
    pairs = []
    for i, (small, a) in enumerate(sets):
        for large, b in sets[i + 1:]:
            if len(small) < NEAR_DUPLICATE * len(large):
                break  # sorted by size: every later set is larger still
            shared = len(small & large)
            union = len(small) + len(large) - shared
            if union and shared / union >= NEAR_DUPLICATE - _EPS:
                pairs.append((a, b))
    return pairs


# ---- one genre --------------------------------------------------------


def _check(name: str, passed: bool, measured: str) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "measured": measured}


def _per_signal(values: dict[str, float | None], digits: int = 3) -> str:
    return ", ".join(
        f"{key} {'n/a' if value is None else format(value, f'.{digits}f')}" for key, value in values.items())


def document_signals(labels: list[dict[str, Any]] | None) -> dict[str, float | None]:
    """One reading's three signals; all None when it has too few paragraphs."""
    if labels is None or len(labels) < MIN_PARAGRAPHS:
        return dict.fromkeys(SIGNALS)
    observed = compute_arc_signals(labels)
    return {key: observed[key] for key in SIGNALS}


def evaluate_genre(
    rows: list[dict[str, Any]], texts: dict[str, str],
    first: dict[str, list[dict[str, Any]]], second: dict[str, list[dict[str, Any]]],
    *, cutoff: dt.date, seed: int, draws: int = BOOTSTRAP_DRAWS,
) -> dict[str, Any]:
    """Baseline rows and check results for one genre.

    ``first`` and ``second`` map a document id to its labels from the main pass and
    from the re-judged sample. A document without labels counts against coverage.
    """
    signals = {row["id"]: document_signals(first.get(row["id"])) for row in rows}
    side_of = {row["id"]: row["split"] for row in rows}

    def values(side: str, key: str, only: set[str] | None = None) -> list[float]:
        return [s[key] for doc, s in signals.items() if side_of[doc] == side
                and s[key] is not None and (only is None or doc in only)]

    build = {key: values("build", key) for key in SIGNALS}
    held = {key: values("heldout", key) for key in SIGNALS}
    if any(len(build[key]) < 2 for key in SIGNALS):
        raise BuildError("a genre needs at least two judged build documents with every signal")
    stats = {}
    for key in SIGNALS:
        sd = statistics.stdev(build[key])
        stats[key] = {
            "mean": statistics.fmean(build[key]), "sd": sd,
            "band": (percentile(build[key], 0.10), percentile(build[key], 0.90)),
            "n": len(build[key]), "se": sd / math.sqrt(len(build[key])),
        }
    checks = []

    complete = {doc for doc, s in signals.items() if all(v is not None for v in s.values())}
    checks.append(_check("1 coverage", len(complete) >= 0.9 * len(rows) - _EPS,
                         f"{len(complete)} of {len(rows)} ({len(complete) / len(rows):.1%})"))

    widths = {key: bootstrap_half_width(build[key], seed=seed, draws=draws) for key in SIGNALS}
    checks.append(_check("2 mean precision", all(w <= 0.03 + _EPS for w in widths.values()),
                         "half-width " + _per_signal(widths, 4)))

    held_means = {key: statistics.fmean(held[key]) if held[key] else None for key in SIGNALS}
    gaps = {key: None if held_means[key] is None else held_means[key] - stats[key]["mean"] for key in SIGNALS}
    checks.append(_check(
        "3 held-out agreement",
        all(gap is not None and abs(gap) <= max(2 * stats[key]["se"], 0.03) + _EPS for key, gap in gaps.items()),
        "held-out minus build " + _per_signal(gaps, 4)))

    inside: dict[str, float | None] = {}
    for key in SIGNALS:
        low, high = stats[key]["band"]
        hits = sum(low - _EPS <= v <= high + _EPS for v in held[key])
        inside[key] = hits / len(held[key]) if held[key] else None
    checks.append(_check(
        "4 band coverage",
        all(share is not None and 0.7 - _EPS <= share <= 0.9 + _EPS for share in inside.values()),
        "share of held-out inside " + _per_signal(inside)))

    twice = [doc for doc in second if doc in first and doc in side_of]
    needed = math.ceil(REJUDGE_SHARE * len(rows) - _EPS)
    kappa = cohen_kappa([(a["role"], b["role"]) for doc in twice for a, b in zip(first[doc], second[doc])])
    changes: dict[str, float | None] = {}
    lost_signal = False
    again = {doc: document_signals(second[doc]) for doc in twice}
    for key in SIGNALS:
        moved = [abs(signals[doc][key] - again[doc][key]) for doc in twice
                 if signals[doc][key] is not None and again[doc][key] is not None]
        lost_signal |= any((signals[doc][key] is None) != (again[doc][key] is None) for doc in twice)
        changes[key] = statistics.median(moved) if moved else None
    reliable = (len(twice) >= needed and kappa is not None and kappa >= 0.6 - _EPS
                and not lost_signal
                and all(change is not None and change <= 0.05 + _EPS for change in changes.values()))
    checks.append(_check(
        "5 judge reliability", reliable,
        f"{len(twice)} judged twice ({needed} needed), kappa {'n/a' if kappa is None else format(kappa, '.3f')}, "
        f"median change {_per_signal(changes)}"
        + ("; a signal was present in only one of the two readings" if lost_signal else "")))

    pairs = near_duplicates({row["id"]: texts[row["id"]] for row in rows})
    across = sum(side_of[a] != side_of[b] for a, b in pairs)
    repeated = {doc for a, b in pairs if side_of[a] == side_of[b] == "build" for doc in (a, b)}
    n_build = sum(side == "build" for side in side_of.values())
    checks.append(_check("6 hygiene", across == 0 and len(repeated) < 0.05 * n_build,
                         f"{len(repeated)} of {n_build} build documents have a near-duplicate; {across} pairs across"))

    dates = []
    for row in rows:
        try:
            dates.append(dt.date.fromisoformat(str(row.get("date"))))
        except ValueError:
            pass
    dated = sum(date <= cutoff for date in dates)
    checks.append(_check("7 human basis", dated == len(rows),
                         f"{dated} of {len(rows)} dated on or before {cutoff}"))

    readable = [doc for doc in complete if side_of[doc] == "heldout"]
    misread = sum(
        compute_pre_flag(per_signal_contributions(signals[doc]))["dialectical_clarity_informative"]
        for doc in readable)
    by_source = {}
    for source in sorted({str(row.get("source") or "unnamed") for row in rows}):
        ids = {row["id"] for row in rows if str(row.get("source") or "unnamed") == source}
        found = {key: values("build", key, ids) for key in SIGNALS}
        by_source[source] = {"n": min(map(len, found.values())),
                             "means": {k: statistics.fmean(v) if v else None for k, v in found.items()}}
    return {
        "stats": stats, "held_means": held_means, "checks": checks,
        "passed": all(check["passed"] for check in checks),
        "documents": {side: sum(s == side for s in side_of.values()) for side in SIDES},
        "unjudged": sum(row["id"] not in first for row in rows),
        "unlabeled": (sum(label["role"] is None or label["mode"] is None
                          for labels in first.values() for label in labels),
                      sum(map(len, first.values()))),
        "misread": (misread, len(readable)), "by_source": by_source,
        "dates": f"{min(dates)} to {max(dates)}" if dates else "undated",
        "human_basis": (f"human by source date on or before {cutoff}" if dated == len(rows) else
                        f"human origin unverified: {dated} of {len(rows)} dated on or before {cutoff}"),
    }


# ---- output -----------------------------------------------------------


def yaml_document(results: dict[str, dict[str, Any]], judge: dict[str, Any], *, slug: str) -> str:
    import yaml

    table: dict[str, Any] = {}
    for genre, result in results.items():
        sources = ", ".join(result["by_source"])
        provenance = f"{slug} ({sources}) · {result['dates']} · {result['human_basis']}"
        table[genre] = {
            key: {
                "human": {"mean": round(s["mean"], 4), "sd": round(s["sd"], 4),
                          "band": [round(edge, 4) for edge in s["band"]], "n": s["n"]},
                "status": "empirically_oriented" if result["passed"] else "heuristic",
                "provenance": provenance,
                "provisional": not result["passed"],
                "judge": dict(judge),
            }
            for key, s in result["stats"].items()
        }
    return (
        "# Operator-local. Written by tools/build_register_baseline.py; do not edit.\n"
        "# Each row's provenance says whether source dates support a human origin. Rows\n"
        "# support a typicality reading, never a claim about who\n"
        "# or what wrote a text. The band is uncalibrated.\n"
        + yaml.safe_dump({"argument_register_baselines": table}, sort_keys=False, allow_unicode=True, width=100)
    )


def result_page(results: dict[str, dict[str, Any]], judge: dict[str, Any], *, split_sha256: str) -> str:
    anchors = {signal.key: signal for signal in iter_anchored_signals()}
    lines = [
        "# Argument register baseline: result", "",
        f"Judge: {judge['model']}, {judge['first_judged']} to {judge['last_judged']}, effort {judge['effort']}.  ",
        f"Prompt fingerprint: {judge['prompt_fingerprint_sha256']}.  ",
        f"Split sha256: {split_sha256}.", "",
        "Totals only. The band is uncalibrated, and nothing here says who or what wrote a text.",
    ]
    for genre, result in results.items():
        verdict = "all seven checks passed" if result["passed"] else "PROVISIONAL: " + ", ".join(
            check["name"] for check in result["checks"] if not check["passed"]) + " failed"
        lines += ["", f"## {genre}: {verdict}", "",
                  f"{result['documents']['build']} build and {result['documents']['heldout']} held-out documents; "
                  f"{result['unjudged']} without labels. {result['unlabeled'][0]} of {result['unlabeled'][1]} "
                  "judged paragraphs lack a role or mode from the allowed lists.", "",
                  "| Signal | Build mean | SD | 10th-90th percentile | n | Held-out mean | Op-ed mean |",
                  "|---|---|---|---|---|---|---|"]
        for key, s in result["stats"].items():
            held = result["held_means"][key]
            lines.append(f"| {key} | {s['mean']:.3f} | {s['sd']:.3f} | {s['band'][0]:.3f} to {s['band'][1]:.3f} "
                         f"| {s['n']} | {'n/a' if held is None else format(held, '.3f')} | {anchors[key].human_mean:.3f} |")
        lines += ["", "| Check | Result | Measured |", "|---|---|---|"]
        lines += [f"| {c['name']} | {'pass' if c['passed'] else 'FAIL'} | {c['measured']} |" for c in result["checks"]]
        misread, of = result["misread"]
        share = f" ({misread / of:.0%})" if of else ""
        lines += ["", f"The op-ed means call {misread} of {of} held-out documents{share} LLM-leaning "
                      "on at least two of the three signals. Not a check."]
        if len(result["by_source"]) > 1:
            lines += ["", "Build means by source: " + "; ".join(
                f"{source} (n {part['n']}) {_per_signal(part['means'])}"
                for source, part in result["by_source"].items()) + "."]
    lines += ["", "The interval in check 2 treats documents as independent. Documents from one docket or "
                  "collection are not fully independent, so the real uncertainty is somewhat larger."]
    return "\n".join(lines) + "\n"


def judge_summary(identities: list[dict[str, Any]]) -> dict[str, Any]:
    """The one judge behind every label. Refuses a mix."""
    settings = {(i.get("model"), i.get("effort"), i.get("prompt_fingerprint_sha256")) for i in identities}
    if len(settings) != 1:
        raise BuildError("the labels come from more than one judge model, effort or prompt")
    model, effort, fingerprint = settings.pop()
    if not all((model, effort, fingerprint)):
        raise BuildError("the labels do not name their judge")
    days = sorted(str(i["judged_at"])[:10] for i in identities)
    return {"model": model, "effort": effort, "first_judged": days[0], "last_judged": days[-1],
            "prompt_fingerprint_sha256": fingerprint}


def add_split_arguments(parser: argparse.ArgumentParser) -> None:
    """The arguments the runner and the builder share."""
    parser.add_argument("--split", type=Path, required=True, help="Frozen split, one JSON row per document.")
    parser.add_argument("--text-root", type=Path, required=True, help="Folder the split's text paths start from.")
    parser.add_argument("--path-field", default="path", help="Split field with the text path (default path).")
    parser.add_argument("--status-field", default=None,
                        help="Split field that must read `admitted`; without it every row is used.")
    parser.add_argument("--allow-public-output", action="store_true",
                        help="Allow output outside an ai-prose-baselines-private folder.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    add_split_arguments(parser)
    parser.add_argument("--labels", type=Path, required=True, help="Output folder of judge_register_documents.py.")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--replace", action="store_true", help="Overwrite an earlier result in --out-dir.")
    parser.add_argument("--require", action="append", default=[], metavar="FIELD",
                        help="Use only rows where this split field is true, for a sensitivity run. Repeatable.")
    parser.add_argument("--cutoff", type=dt.date.fromisoformat, default=dt.date.fromisoformat(CUTOFF),
                        help=f"Latest source date that counts as human (default {CUTOFF}).")
    parser.add_argument("--corpus-slug", default="argument-register-pilot", help="Corpus name for the provenance.")
    parser.add_argument("--seed", type=int, default=20261222, help="Bootstrap seed.")
    args = parser.parse_args(argv)
    yaml_path, page_path = args.out_dir / YAML_NAME, args.out_dir / "RESULT.md"
    check_output_privacy([yaml_path], allow_public=args.allow_public_output, tool="build_register_baseline")
    if not args.replace and (yaml_path.exists() or page_path.exists()):
        parser.error("--out-dir already holds a result; pass --replace to overwrite it")
    try:
        rows = load_split(args.split, status_field=args.status_field, require=args.require)
        identities, results = [], {}
        for genre in sorted({row["genre"] for row in rows}):
            mine = [row for row in rows if row["genre"] == genre]
            texts = {row["id"]: read_text(args.text_root, row, args.path_field) for row in mine}
            passes: list[dict[str, list[dict[str, Any]]]] = []
            for folder in ("labels", "rejudge"):
                found = {}
                for row in mine:
                    path = document_file(args.labels / folder, row)
                    if path.is_file():
                        found[row["id"]], identity = read_labels(path, texts[row["id"]])
                        identities.append(identity)
                passes.append(found)
            try:
                results[output_genre(genre)] = evaluate_genre(
                    mine, texts, *passes, cutoff=args.cutoff, seed=args.seed)
            except BuildError as exc:
                raise BuildError(f"{genre}: {exc}") from None
        judge = judge_summary(identities)
    except (BuildError, OSError, ValueError, KeyError) as exc:
        print(f"error: {exc if isinstance(exc, (BuildError, OSError)) else repr(exc)}", file=sys.stderr)
        return 1
    args.out_dir.mkdir(parents=True, exist_ok=True)
    yaml_path.write_text(
        yaml_document(results, judge, slug=args.corpus_slug), encoding="utf-8", newline="\n")
    page_path.write_text(
        result_page(results, judge, split_sha256=hashlib.sha256(args.split.read_bytes()).hexdigest()),
        encoding="utf-8", newline="\n")
    for genre, result in results.items():
        load_register(genre, yaml_path=yaml_path)  # the audit must be able to read what was written
        failed = [check["name"] for check in result["checks"] if not check["passed"]]
        print(f"{genre}: " + ("all seven checks passed" if not failed else "provisional; failed " + ", ".join(failed)))
    print(f"Wrote {yaml_path.name} and {page_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
