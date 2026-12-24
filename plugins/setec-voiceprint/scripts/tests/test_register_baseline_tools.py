#!/usr/bin/env python3
"""The register-baseline builder and runner, on invented documents only.

The end-to-end run is tools/register_baseline_demo.py; the rest here covers what
that run does not reach. No model is called.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import random
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools"))

import build_register_baseline as brb  # noqa: E402
import judge_register_documents as jrd  # noqa: E402
import register_baseline_demo as demo  # noqa: E402

MODEL = "claude-invented-1-0"
CUTOFF = dt.date(2022, 11, 30)


def test_forty_invented_documents_go_from_labels_to_a_baseline(tmp_path):
    assert demo.demo(tmp_path / "run") == []


# ---- the seven checks -------------------------------------------------


def labels_for(shape):
    roles = demo.roles_for(shape)
    argued = round(demo.SHAPES[shape][2] * len(roles))
    return [{"role": demo.ROLES[r], "mode": "argumentation" if i < argued else "exposition"}
            for i, r in enumerate(roles)]


@pytest.fixture
def genre():
    """Inputs of a genre that passes every check, for a test to spoil."""
    rng = random.Random(3)
    build, held = demo.GENRES["invented_letter"]
    rows, texts, first = [], {}, {}
    for side, shapes in (("build", build), ("heldout", held)):
        for i, shape in enumerate(shapes):
            doc = f"{side}-{i}"
            rows.append({"id": doc, "genre": "g", "group": doc, "split": side, "date": "2015-05-01"})
            texts[doc] = " ".join(rng.choices(demo.WORDS, k=80))
            first[doc] = labels_for(shape)
    second = {doc: copy.deepcopy(first[doc]) for doc in ("build-5", "heldout-1")}
    return {"rows": rows, "texts": texts, "first": first, "second": second}


def failed(genre):
    result = brb.evaluate_genre(**genre, cutoff=CUTOFF, seed=1, draws=500)
    names = [check["name"] for check in result["checks"] if not check["passed"]]
    assert result["passed"] is (not names)
    return names


def test_the_unspoiled_genre_passes(genre):
    assert failed(genre) == []


def test_coverage_counts_unjudged_and_unreadable_documents(genre):
    del genre["first"]["build-6"]
    genre["first"]["build-7"] = [{"role": None, "mode": None}] * 23
    assert failed(genre) == []  # 18 of 20 is exactly 90%
    del genre["first"]["build-8"]  # losing a third document moves other checks too
    assert "1 coverage" in failed(genre)


def test_a_scattered_build_side_fails_mean_precision(genre):
    for i in range(6):
        genre["first"][f"build-{i}"] = labels_for("far")
    genre["second"] = {doc: genre["first"][doc] for doc in ("build-5", "heldout-1")}
    assert "2 mean precision" in failed(genre)


def test_held_out_documents_that_argue_differently_fail_agreement(genre):
    for i in range(6):
        genre["first"][f"heldout-{i}"] = labels_for("far")
    genre["second"]["heldout-1"] = labels_for("far")
    assert failed(genre) == ["3 held-out agreement", "4 band coverage"]


def test_a_band_that_holds_every_held_out_document_fails_too(genre):
    genre["first"]["heldout-5"] = labels_for("mid")
    assert failed(genre) == ["4 band coverage"]


def test_reliability_needs_enough_documents_agreement_and_stable_signals(genre):
    whole = copy.deepcopy(genre["second"])
    genre["second"] = {"build-5": whole["build-5"]}
    assert failed(genre) == ["5 judge reliability"]  # one of the two needed
    genre["second"] = copy.deepcopy(whole)
    for labels in genre["second"].values():
        random.Random(0).shuffle(labels)
    assert failed(genre) == ["5 judge reliability"]
    # One reading of one document lost every mode, so its argumentation share is gone.
    genre["second"] = copy.deepcopy(whole)
    for label in genre["second"]["heldout-1"]:
        label["mode"] = None
    assert failed(genre) == ["5 judge reliability"]
    # Same roles, other modes: kappa is perfect, but the argumentation share moves.
    genre["second"] = copy.deepcopy(whole)
    for labels in genre["second"].values():
        for label in labels:
            label["mode"] = "exposition"
    assert failed(genre) == ["5 judge reliability"]


def test_a_near_duplicate_across_the_split_fails_hygiene(genre):
    genre["texts"]["heldout-0"] = genre["texts"]["build-0"] + " harbor"
    assert failed(genre) == ["6 hygiene"]


def test_near_duplicates_within_the_build_side_fail_at_five_percent(genre):
    genre["texts"]["build-1"] = genre["texts"]["build-0"]
    assert failed(genre) == ["6 hygiene"]


@pytest.mark.parametrize("date", ["2022-12-01", "", None, "2015"])
def test_a_late_or_missing_date_fails_the_human_basis(genre, date):
    genre["rows"][0]["date"] = date
    assert failed(genre) == ["7 human basis"]


@pytest.mark.parametrize("date", ["2022-12-01", None])
def test_the_table_claims_a_human_origin_only_when_every_date_supports_it(genre, date):
    def written():
        result = brb.evaluate_genre(**genre, cutoff=CUTOFF, seed=1, draws=50)
        table = yaml.safe_load(brb.yaml_document({"g": result}, {"model": MODEL}, slug="invented"))
        return table["argument_register_baselines"]["g"]["argumentation_share"]["provenance"]

    assert "human by source date" in written()
    genre["rows"][0]["date"] = date
    assert "human by source date" not in written()
    assert "human origin unverified: 19 of 20" in written()


def test_the_rows_come_from_the_build_side_only(genre):
    before = brb.evaluate_genre(**genre, cutoff=CUTOFF, seed=1, draws=50)["stats"]
    for i in range(6):
        genre["first"][f"heldout-{i}"] = labels_for("far")
    assert brb.evaluate_genre(**genre, cutoff=CUTOFF, seed=1, draws=50)["stats"] == before


def test_statistics_against_hand_worked_values():
    assert brb.percentile([4, 1, 3, 2, 5], 0.10) == pytest.approx(1.4)
    assert brb.percentile([4, 1, 3, 2, 5], 0.90) == pytest.approx(4.6)
    # 20 yes/yes, 5 yes/no, 10 no/yes, 15 no/no: observed 0.7, chance 0.5.
    pairs = [("y", "y")] * 20 + [("y", "n")] * 5 + [("n", "y")] * 10 + [("n", "n")] * 15
    assert brb.cohen_kappa(pairs) == pytest.approx(0.4)
    assert brb.cohen_kappa([("y", "y")] * 5) is None


# ---- split and label files --------------------------------------------


def write_split(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


def row(doc, **extra):
    return {"id": doc, "genre": "g", "group": doc, "split": "build", "date": "2015-05-01",
            "path": f"{doc}.txt", **extra}


@pytest.mark.parametrize("rows,said", [
    ([row("a", group="x"), row("b", group="x", split="heldout")], "both sides"),
    ([row("a"), row("a")], "share an id"),
    ([row("a", split="train")], "build or heldout"),
    ([row("a", genre="")], "lacks genre"),
    ([row("a", genre="new_york"), row("b", genre="new-york")], "differ only by"),
])
def test_a_split_that_cannot_be_trusted_is_refused(tmp_path, rows, said):
    with pytest.raises(brb.BuildError, match=said):
        brb.load_split(write_split(tmp_path / "s.jsonl", rows))


def test_a_changed_split_is_refused(tmp_path):
    split = write_split(tmp_path / "s.jsonl", [row("a")])
    (tmp_path / "s.jsonl.sha256").write_text(hashlib.sha256(split.read_bytes()).hexdigest() + "  s.jsonl\n")
    assert len(brb.load_split(split)) == 1
    write_split(split, [row("a"), row("b")])
    with pytest.raises(brb.BuildError, match="has changed"):
        brb.load_split(split)


def test_status_and_required_fields_select_rows(tmp_path):
    split = write_split(tmp_path / "s.jsonl", [
        row("a", status="admitted", prose=True), row("b", status="admitted", prose=False),
        row("c", status="excluded", prose=True)])
    assert [r["id"] for r in brb.load_split(split, status_field="status")] == ["a", "b"]
    assert [r["id"] for r in brb.load_split(split, status_field="status", require=["prose"])] == ["a"]
    with pytest.raises(brb.BuildError, match="no split row"):
        brb.load_split(split, status_field="statsu")


@pytest.mark.parametrize("doc", ["../a", "a/b", "C:a", ".."])
def test_an_id_cannot_leave_the_labels_folder(tmp_path, doc):
    with pytest.raises(brb.BuildError):
        brb.document_file(tmp_path, row(doc))


# ---- runner -----------------------------------------------------------


STAND_IN = """\
import json, pathlib, re, sys
here = pathlib.Path(__file__).parent
prompt = sys.stdin.buffer.read().decode("utf-8")
with open(here / "calls.txt", "a") as log:
    log.write(re.search(r"document (\\w+)", prompt).group(1) + "\\n")
mode = (here / "mode.txt").read_text()
numbers = [int(n) for n in re.findall(r"(?m)^\\[(\\d+)\\] ", prompt)]
if mode == "short":
    numbers = numbers[:-1]
if mode == "disordered":
    numbers = numbers[::-1]
if mode == "decimals":
    numbers = [float(n) for n in numbers]
reply = json.dumps({"paragraphs": [
    {"index": n, "role": "support" if n % 3 else "proposal", "mode": "argumentation"} for n in numbers]})
model = "claude-other-2-0" if mode == "other model" else "claude-invented-1-0"
for event in (
    {"type": "system", "subtype": "init", "tools": [], "mcp_servers": [], "apiKeySource": "none"},
    {"type": "assistant", "message": {"id": "m", "model": model, "content": [{"type": "text", "text": reply}]}},
    {"type": "result", "is_error": False, "stop_reason": "end_turn", "result": reply, "usage": {}},
):
    print(json.dumps(event))
"""


class Bench:
    """Ten invented documents of 6 to 15 paragraphs, two of them held out."""

    def __init__(self, tmp_path):
        self.root = tmp_path / "ai-prose-baselines-private"
        self.root.mkdir()
        self.stand_in = tmp_path / "stand_in.py"
        self.stand_in.write_text(STAND_IN, encoding="utf-8")
        self.mode()
        self.rows = [row(f"d{i}", split="heldout" if i >= 8 else "build") for i in range(10)]
        for i, r in enumerate(self.rows):
            (self.root / r["path"]).write_text(
                "\n\n".join(f"Invented document {r['id']} paragraph {n}." for n in range(6 + i)), encoding="utf-8")
        self.split = write_split(self.root / "s.jsonl", self.rows)
        self.labels = self.root / "judged"
        self.common = ["--split", str(self.split), "--text-root", str(self.root), "--labels", str(self.labels)]

    def mode(self, name="good"):
        (self.stand_in.parent / "mode.txt").write_text(name)

    def judge(self, *args, model=MODEL):
        return jrd.main([*self.common, "--model", model, "--timeout", "60", *args])

    def build(self, *args):
        return brb.main([*self.common, "--out-dir", str(self.root / "out"), *args])

    def calls(self):
        log = self.stand_in.parent / "calls.txt"
        return log.read_text().split() if log.exists() else []

    def saved(self, folder="labels"):
        return sorted(p.stem for p in (self.labels / folder / "g").glob("*.json"))


@pytest.fixture
def bench(tmp_path, monkeypatch):
    bench = Bench(tmp_path)
    monkeypatch.setenv("SETEC_CLAUDE_COMMAND", json.dumps([sys.executable, str(bench.stand_in)]))
    # The runner sets these for the core judge; registering them restores them afterwards.
    for name in ("SETEC_HOST_JUDGE", "SETEC_HOST_JUDGE_CMD", "SETEC_HOST_JUDGE_TIMEOUT", "SETEC_HOST",
                 "SETEC_HOST_MODEL", "SETEC_HOST_JUDGE_RECEIPT"):
        monkeypatch.setenv(name, "")
    return bench


def test_a_dry_run_calls_nothing_and_writes_nothing(bench, capsys):
    assert bench.judge("--dry-run") == 0
    assert "would judge 10 g, 6 to 15 paragraphs" in capsys.readouterr().out
    assert bench.calls() == [] and not bench.labels.exists()


def test_a_sample_is_kept_and_the_main_run_does_the_rest(bench):
    assert bench.judge("--sample", "2") == 0
    assert bench.saved() == ["d2", "d6"]  # build side only, short and long
    assert bench.judge() == 0
    assert sorted(bench.calls()) == [f"d{i}" for i in range(10)]  # each document once
    manifest = json.loads((bench.labels / "labels" / "g" / "d2.json").read_text(encoding="utf-8"))
    assert manifest["judge_identity"]["model"] == MODEL
    assert manifest["judge_identity"]["max_tokens"] == 64000
    assert manifest["judge_identity"]["judged_at"]
    assert "Invented document" not in json.dumps(manifest)


@pytest.mark.parametrize("mode", ["short", "disordered", "decimals"])
def test_an_incomplete_reply_is_never_saved_and_is_tried_again(bench, mode):
    bench.mode(mode)
    assert bench.judge("--sample", "1") == 1
    assert bench.saved() == []
    (failure,) = (bench.labels / "failures" / "g").glob("*.json")
    assert json.loads(failure.read_text())["outcome"] == "incomplete"
    bench.mode()
    assert bench.judge("--sample", "1") == 0
    assert bench.saved() == [failure.stem] and not failure.exists()


@pytest.mark.parametrize("path", ["../outside.txt", "absolute", "link.txt"])
def test_a_path_that_leaves_the_text_root_is_refused_before_any_call(bench, capsys, path):
    outside = bench.root.parent / "outside.txt"
    outside.write_text("Invented private words.", encoding="utf-8")
    if path == "link.txt":
        try:
            (bench.root / path).symlink_to(outside)
        except OSError:
            pytest.skip("this system does not allow symlinks")
    bench.rows[3]["path"] = str(outside) if path == "absolute" else path
    write_split(bench.split, bench.rows)
    assert bench.judge() == 1
    assert "outside the text root" in capsys.readouterr().err
    assert bench.calls() == []


@pytest.mark.parametrize("args", [[], ["--rejudge"]])
def test_labels_for_an_earlier_text_are_not_taken_as_done(bench, capsys, args):
    assert bench.judge() == 0
    text = bench.root / "d1.txt"
    text.write_text(text.read_text(encoding="utf-8") + " Changed.", encoding="utf-8")
    assert bench.judge(*args) == 1
    assert "move that file out" in capsys.readouterr().err
    (bench.labels / "labels" / "g" / "d1.json").unlink()
    assert bench.judge() == 0
    assert bench.calls().count("d1") == 2 and len(bench.calls()) == 11


def test_three_failures_in_a_row_stop_the_run(bench):
    bench.mode("short")
    assert bench.judge() == 1
    assert len(bench.calls()) == 3


def test_the_wrong_model_stops_the_run_at_once(bench):
    bench.mode("other model")
    assert bench.judge() == 1
    assert len(bench.calls()) == 1 and bench.saved() == []


def test_settings_are_fixed_by_the_first_label(bench, capsys):
    assert bench.judge("--sample", "1", "--effort", "medium") == 0
    assert bench.judge() == 1
    assert "another effort" in capsys.readouterr().err
    assert bench.judge(model="claude-invented-2-0") == 1
    assert len(bench.calls()) == 1


def test_a_second_runner_is_refused(bench, capsys):
    bench.labels.mkdir()
    with jrd.hold_folder(bench.labels):
        assert bench.judge() == 1
    assert "another run" in capsys.readouterr().err
    assert bench.calls() == []


def test_a_long_document_is_left_out_and_named_until_the_limit_is_raised(bench):
    limit = str(jrd.estimated_output(14))
    assert bench.judge("--leave-out-over", limit) == 0
    assert "d9" not in bench.saved()
    note = bench.labels / "left-out" / "g" / "d9.json"
    assert json.loads(note.read_text())["paragraphs"] == 15
    assert bench.judge() == 0
    assert "d9" in bench.saved() and not note.exists()


def test_rejudging_waits_for_the_first_reading_and_keeps_its_draw(bench, capsys):
    assert bench.judge("--sample", "2") == 0
    assert bench.judge("--rejudge") == 1
    assert "8 documents still need" in capsys.readouterr().err
    assert bench.judge() == 0 and bench.judge("--rejudge") == 0
    again = bench.saved("rejudge")
    assert len(again) == 1
    assert bench.judge("--rejudge", "--seed", "99") == 0
    assert bench.saved("rejudge") == again and len(bench.calls()) == 11


# ---- builder on label files -------------------------------------------


def edit_label(bench, doc, change):
    path = bench.labels / "labels" / "g" / f"{doc}.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    change(manifest)
    path.write_text(json.dumps(manifest), encoding="utf-8")


def test_labels_from_two_judges_or_for_changed_text_build_nothing(bench, capsys):
    assert bench.judge() == 0
    edit_label(bench, "d1", lambda m: m["judge_identity"].update(model="claude-other-2-0"))
    assert bench.build() == 1
    assert "more than one judge" in capsys.readouterr().err
    edit_label(bench, "d1", lambda m: m["judge_identity"].update(model=MODEL))
    text = bench.root / "d1.txt"
    text.write_text(text.read_text() + " Changed.")
    assert bench.build() == 1
    assert "judge it again" in capsys.readouterr().err
    assert not (bench.root / "out").exists()


def test_labels_outside_the_lists_are_counted_on_the_result_page(bench):
    assert bench.judge() == 0
    edit_label(bench, "d1", lambda m: [entry.update(role="claim") for entry in m["values"]["paragraphs"][:3]])
    assert bench.build() == 0
    assert "3 of 105 judged paragraphs lack a role or mode" in (
        bench.root / "out" / "RESULT.md").read_text(encoding="utf-8")


def test_a_genre_with_too_few_labels_builds_nothing_and_is_named(bench, capsys):
    assert bench.judge("--sample", "1") == 0
    assert bench.build() == 1
    assert "g: a genre needs at least two judged build documents" in capsys.readouterr().err


def test_a_result_is_not_overwritten_unasked_and_names_no_document(bench):
    assert bench.judge() == 0 and bench.build() == 0
    with pytest.raises(SystemExit):
        bench.build()
    assert bench.build("--replace") == 0
    for path in (bench.root / "out").iterdir():
        text = path.read_text(encoding="utf-8")
        assert "uncalibrated" in text
        assert not any(r["id"] in text.split() for r in bench.rows) and "Invented document" not in text
    table = yaml.safe_load((bench.root / "out" / "argument_register_baselines.yaml").read_text(encoding="utf-8"))
    body = table["argument_register_baselines"]["g"]["argumentation_share"]
    assert body["human"]["n"] == 8
    assert body["judge"]["model"] == MODEL and body["judge"]["first_judged"]


def test_both_tools_refuse_a_public_output_folder(bench, tmp_path):
    bench.common[-1] = str(tmp_path / "public")
    with pytest.raises(SystemExit):
        bench.judge()
    with pytest.raises(SystemExit):
        brb.main([*bench.common, "--out-dir", str(tmp_path / "public-out")])
    assert bench.calls() == []
