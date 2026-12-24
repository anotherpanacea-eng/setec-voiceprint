#!/usr/bin/env python3
"""Report readers read the fields their producers write today.

Every report here is written by the producer's own command on public-domain
Federalist papers, so a renamed producer field fails a test instead of
silently dropping evidence.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import before_after_restoration as bar  # type: ignore
import confounder_audit as ca  # type: ignore
import evidentiary_conditions_gate as ecg  # type: ignore
import general_imposters as gi  # type: ignore

SCRIPTS = Path(__file__).resolve().parents[1]
PAPERS = SCRIPTS / "test_data" / "federalist_oracle"
TARGET = PAPERS / "10_madison_federalist_10.txt"


def _run(tool: str, *args: object) -> dict:
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / f"{tool}.py"), *map(str, args), "--json"],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def baseline(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("hamilton")
    for paper in PAPERS.glob("*_hamilton_*.txt"):
        (folder / paper.name).write_bytes(paper.read_bytes())
    return folder


@pytest.fixture(scope="module")
def reports(baseline) -> dict[str, dict]:
    return {
        "variance": _run("variance_audit", TARGET, "--no-tier3", "--baseline-dir", baseline),
        "voice_distance": _run("voice_distance", TARGET, "--baseline-dir", baseline),
        "paragraph": _run("paragraph_audit", TARGET),
        "discourse": _run("discourse_move_signature", TARGET),
        "agency": _run("agency_abstraction_audit", TARGET),
        "aic": _run("aic_pattern_audit", TARGET),
    }


@pytest.fixture(scope="module")
def idiolect(tmp_path_factory, baseline) -> dict:
    folder = tmp_path_factory.mktemp("target")
    (folder / TARGET.name).write_bytes(TARGET.read_bytes())
    return _run("idiolect_detector", "--target-dir", folder, "--reference-dir", baseline)


def _confounder_cli(tmp_path: Path, reports: dict[str, dict], *extra: str) -> dict:
    args: list[object] = []
    for name, report in reports.items():
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        args += [f"--{name.replace('_', '-')}-json", path]
    return _run("confounder_audit", *args, *extra)


def test_pre_ai_text_never_ranks_ai_smoothing(tmp_path, reports):
    undeclared = _confounder_cli(tmp_path, reports)["results"]
    declared = _confounder_cli(tmp_path, reports, "--ai-status", "pre_ai_human")

    assert "ai_smoothing" in [r["confounder"] for r in undeclared["ranked_confounders"]]
    assert undeclared["ruled_out_explanations"] == []

    results = declared["results"]
    assert [r["confounder"] for r in results["ranked_confounders"]] == [
        r["confounder"] for r in undeclared["ranked_confounders"]
        if r["confounder"] != "ai_smoothing"
    ]
    [ruled_out] = results["ruled_out_explanations"]
    assert ruled_out["confounder"] == "ai_smoothing"
    assert "pre_ai_human" in ruled_out["reason"]
    assert not any("ai_smoothing" in e for e in results["distinguishing_evidence"])
    assert "`ai_smoothing` was left out" in json.dumps(declared["claim_license"])


@pytest.mark.parametrize("status", ["ai_assisted", "unknown", "mixed"])
def test_other_states_keep_the_full_differential(reports, status):
    report = ca.analyze_confounders(ai_status=status, **reports)
    assert len(report["ranked_confounders"]) == len(ca.CONFOUNDERS)
    assert report["ruled_out_explanations"] == []


def test_supplied_reports_are_never_called_absent(reports):
    report = ca.analyze_confounders(**reports)
    missing = {line.split("`")[1]: line for line in report["missing_evidence"]}
    for signal, source in ca.SIGNAL_SOURCES.items():
        if source in reports and signal in missing:
            assert "report supplied, but" in missing[signal]
    # Each signal is reported exactly once: counted, neutral or missing.
    assert not set(report["neutral_readings"]) & (set(report["observations"]) | set(missing))
    # Hamilton and Madison sit in the middle of the character n-gram range.
    assert "char_ngram_delta" in report["neutral_readings"]
    # The baseline has no register tags, so there is no match to read.
    assert "register tags" in missing["register_match"]


def test_variance_report_without_a_baseline_says_what_to_add():
    report = ca.analyze_confounders(variance=_run("variance_audit", TARGET, "--no-tier3"))
    missing = "\n".join(report["missing_evidence"])
    assert "variance report supplied, but no baseline supplied" in missing
    assert "variance report supplied, but no sliding-window heatmap" in missing


def test_absent_reports_are_still_listed_as_absent(reports):
    report = ca.analyze_confounders(paragraph=reports["paragraph"])
    assert "`char_ngram_delta` — no voice-distance comparison provided" in report["missing_evidence"]


@pytest.mark.parametrize("repeats, counted", [(120, True), (60, False)])
def test_part_of_speech_divergence_follows_the_producers_word_floor(
    tmp_path, baseline, repeats, counted,
):
    target = tmp_path / "target.txt"
    target.write_text("The committee noted the report. " * repeats, encoding="utf-8")
    variance = _run("variance_audit", target, "--no-tier3", "--baseline-dir", baseline)
    reading = variance["results"]["compression"]["pos_bigram_kl"]
    assert reading["value"] > reading["threshold"]
    assert reading["in_band"] is counted

    report = ca.analyze_confounders(variance=variance)
    assert ("pos_bigram_kl" in report["observations"]) is counted
    if not counted:
        assert any("500-word floor" in line for line in report["missing_evidence"])


def test_aic_report_is_read(tmp_path):
    dense, plain = tmp_path / "dense.txt", tmp_path / "plain.txt"
    dense.write_text("We bought apples, pears, and plums. " * 40, encoding="utf-8")
    plain.write_text(
        "The ferry came into the harbour late because the fog had not lifted. "
        "Most passengers were still asleep in their chairs below the deck. "
        "My sister had stayed awake to watch for the lighthouse on the point. "
        "She told me about it while we carried our bags up to the hotel.",
        encoding="utf-8",
    )
    dense_report = ca.analyze_confounders(aic=_run("aic_pattern_audit", dense))
    plain_report = ca.analyze_confounders(aic=_run("aic_pattern_audit", plain))
    assert dense_report["observations"] == {"aic_pattern_density": "high"}
    assert plain_report["observations"] == {}
    assert "aic_pattern_density" in plain_report["neutral_readings"]


def _restoration(tmp_path: Path, reports: dict, idiolect: dict, revised: str | None) -> dict:
    variance, before = tmp_path / "variance.json", tmp_path / "idiolect.json"
    variance.write_text(json.dumps(reports["variance"]), encoding="utf-8")
    before.write_text(json.dumps(idiolect), encoding="utf-8")
    out = tmp_path / "out.json"
    argv = [
        "--before-variance-json", str(variance), "--after-variance-json", str(variance),
        "--before-idiolect-json", str(before),
        "--json-out", str(out), "--out", str(tmp_path / "out.md"),
    ]
    if revised is not None:
        text = tmp_path / "revised.txt"
        text.write_text(revised, encoding="utf-8")
        argv += ["--revised-text", str(text)]
    assert bar.main(argv) == 0
    return json.loads(out.read_text(encoding="utf-8"))["results"]["preservation_check"]


def test_phrase_survival_reads_the_idiolect_report(tmp_path, reports, idiolect):
    phrases = [row["phrase"] for row in idiolect["results"]["preservation_list"]]
    original = TARGET.read_text(encoding="utf-8")

    unchanged = _restoration(tmp_path, reports, idiolect, original)
    assert unchanged["n_total"] == len(phrases) > 0
    assert unchanged["survival_rate"] == 1.0

    gone = _restoration(tmp_path, reports, idiolect, "Nothing carried over.")
    assert gone["n_survived"] == 0


def test_unedited_text_keeps_phrases_that_cross_punctuation(tmp_path, reports, baseline):
    habit = "I don’t mind a well-worn path. She called it 'a well-worn habit'. " * 5
    folder = tmp_path / "target"
    folder.mkdir()
    text = TARGET.read_text(encoding="utf-8") + habit
    (folder / "t.txt").write_text(text, encoding="utf-8")
    report = _run("idiolect_detector", "--target-dir", folder, "--reference-dir", baseline)
    assert "well worn" in [row["phrase"] for row in report["results"]["preservation_list"]]
    for revised in (text, text.replace("’", "'")):
        assert _restoration(tmp_path, reports, report, revised)["missing_phrases"] == []


def test_phrase_inside_a_longer_word_does_not_survive():
    check = bar.check_preservation("Governments fail the\npublic good.", ["men", "public good", "the public"])
    assert check["missing_phrases"] == ["men"]


def test_phrase_survival_says_why_it_was_not_checked(tmp_path, reports, idiolect):
    no_text = _restoration(tmp_path, reports, idiolect, None)
    assert no_text["checked"] is False and "--revised-text" in no_text["reason"]

    idiolect = json.loads(json.dumps(idiolect))
    idiolect["results"]["preservation_list"] = []
    empty = _restoration(tmp_path, reports, idiolect, "Some revised text.")
    assert empty["checked"] is False and "phrases" in empty["reason"]
    assert "Not checked:" in (tmp_path / "out.md").read_text(encoding="utf-8")


def _entry(entry_id: str, persona: str, text: str, role: str) -> gi.CorpusEntry:
    return gi.CorpusEntry(
        id=entry_id, text=text, persona=persona, register="blog_essay",
        author=persona, corpus_role=role,
        impostor_for=["madison"] if role == "impostor" else [],
        word_count=len(text.split()),
    )


def _imposters_report(writers: int, documents: int = 15) -> dict:
    text = TARGET.read_text(encoding="utf-8")
    chunks = (PAPERS / "06_hamilton_federalist_06.txt").read_text(encoding="utf-8").split("\n\n")
    result = gi.run_gi(
        target_text=text, target_id="t",
        candidate_docs=[_entry("m", "madison", text, "identity_baseline")],
        impostor_docs=[
            _entry(f"i{i}", f"writer_{i % writers}", chunks[i % len(chunks)] + f" {i}", "impostor")
            for i in range(documents)
        ],
        iterations=5, seed=1,
    )
    return gi._build_envelope(result)


def _gate_on_strong_evidence(report: dict | None) -> dict:
    shape = {"compression": {}}
    return ecg.gate(
        gi=report, target_text="word " * 3000, has_known_author=True,
        variance={**shape, "baseline": {"n_files": 30}},
        voice_distance={"overall": {}, "register_match": {"match": {"strength": "strong"}}},
        paragraph=shape, discourse=shape, agency=shape,
        confounder={"ranked_confounders": [{}]},
    )


def test_fifteen_documents_by_two_writers_do_not_meet_the_writer_floor():
    report = _imposters_report(writers=2)
    assert report["available"] is False
    assert report["n_impostor_personas"] == 2
    assert "writer_0" not in json.dumps(report)
    gated = _gate_on_strong_evidence(report)
    assert gated["posture"] == "internal_triage"
    [finding] = [f for f in gated["findings"] if f["indicator"] == "impostor_pool_size"]
    assert "has 2 writers" in finding["reason"]


def test_five_writers_meet_the_floor():
    gated = _gate_on_strong_evidence(_imposters_report(writers=5))
    assert gated["indicators"]["impostor_pool_size"] == 5
    assert gated["posture"] == _gate_on_strong_evidence(None)["posture"]
    assert gated["posture"] == "forensic_adjacent_nondispositive"


@pytest.mark.parametrize("pool, wording", [
    ({"impostor_personas": []}, "has 0 writers"),
    # Without a writer list, three documents mean at most three writers and
    # many documents say nothing about the number of writers.
    ({"n_impostors": 3}, "has at most 3 writers"),
    ({"n_impostors": 20}, None),
])
def test_a_document_count_is_never_stated_as_a_writer_count(pool, wording):
    gated = _gate_on_strong_evidence({"decision": "gray_zone_refused", **pool})
    reasons = [f["reason"] for f in gated["findings"] if f["indicator"] == "impostor_pool_size"]
    if wording is None:
        assert reasons == []
        assert gated["indicators"]["impostor_pool_basis"] == "unknown"
    else:
        assert wording in reasons[0]
        assert gated["posture"] == "internal_triage"


@pytest.mark.parametrize("phrase, text, survives", [
    ("article applies", "Article 42 applies.", True),
    ("well worn", "A well-worn path.", True),
    ("don't", "They don\u2019t.", True),
    ("don t", "They don't.", True),
    # The detector lists these from curly contractions and possessives.
    ("they don", "They don\u2019t.", True),
    ("public men", "The public men\u2019s hall.", True),
    ("s hall", "The men\u2019s hall.", True),
    ("o'neil arrived", "O\u2019Neil arrived.", True),
    ("public men", "He called them 'public men'.", True),
    ("neil arrived", "O\u2019Neil arrived.", False),
    ("public good", "the public\ngood", True),
    ("men", "The government.", False),
])
def test_both_phrase_readers_agree(phrase, text, survives):
    report = {"preservation_list": [{"phrase": phrase, "display": phrase}]}
    # The apostrophe style of the text must not change the answer.
    for styled in (text.replace("'", "\u2019"), text.replace("\u2019", "'")):
        assert bar.check_preservation(styled, [phrase])["n_survived"] == int(survives)
        observed = ca.extract_observations(idiolect=report, target_text=styled)
        assert observed["idiolect_survival"] == ("high" if survives else "low")


def test_empty_revision_keeps_no_phrases(tmp_path, reports, idiolect):
    check = _restoration(tmp_path, reports, idiolect, "")
    assert check["checked"] is True and check["n_survived"] == 0


def test_measured_signals_are_not_called_unobserved(reports):
    discourse = json.loads(json.dumps(reports["discourse"]))
    discourse["results"]["marked_only_entropy_bits"] = 2.0
    report = ca.analyze_confounders(variance=reports["variance"], discourse=discourse)
    measured = {"marked_move_entropy", "lexical_diversity", "sentence_variance"}
    assert measured <= set(report["neutral_readings"]) | set(report["observations"])
    assert "marked_move_entropy" in report["neutral_readings"]
    for row in report["ranked_confounders"]:
        assert not measured & set(row["unobserved_signals"])
