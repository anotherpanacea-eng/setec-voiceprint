#!/usr/bin/env python3
"""Behavior tests for book_scale_coherence_audit (Spec 84, M1 token lens).

Numbered as in the spec's test contract. Fixtures are synthetic only."""

from __future__ import annotations

import json
import math
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]

import book_scale_coherence_audit as bsc  # type: ignore  # noqa: E402

_FORBIDDEN_KEYS = frozenset({
    "is_ai", "is_human", "verdict", "label", "class", "classification", "decision",
    "score", "confidence", "rank", "prediction", "flag", "selection", "best", "top",
    "selected", "pass", "fail", "passed", "combined", "composite",
})


def _walk_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_keys(v)


def _prose(seed: int, n_words: int, vocab: int = 1500) -> str:
    """Synthetic prose: Zipf-weighted invented words in sentences with commas,
    paragraphs every ~120 words. Different seeds give different texts."""
    rng = random.Random(seed)
    words = [f"w{seed % 7}{i}" for i in range(vocab)]
    weights = [1.0 / (r + 1) for r in range(vocab)]
    out, para = [], []
    count = 0
    while count < n_words:
        length = rng.randint(6, 30)
        sent = rng.choices(words, weights=weights, k=length)
        if length > 12:
            sent[length // 2] += ","
        para.append(" ".join(sent).capitalize() + ".")
        count += length
        if len(para) >= 6:
            out.append(" ".join(para))
            para = []
    if para:
        out.append(" ".join(para))
    return "\n\n".join(out)


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _run(argv: list[str]) -> dict:
    return bsc._run(bsc.build_parser().parse_args(argv))


def _envelope(argv: list[str]) -> dict:
    return _run(argv + ["--quiet"])


# 1. Envelope and posture ---------------------------------------------------

def test_envelope_and_posture_on_a_long_form_text(tmp_path):
    target = _write(tmp_path, "long.txt", _prose(1, 8_000))
    env = _envelope([str(target)])
    assert env["available"] is True
    assert env["task_surface"] == "smoothing_diagnosis"
    lic = env["claim_license"]
    assert "machine-written or human-written" in lic["does_not_license"]
    assert "downstream use is outside this license" in lic["licenses"]
    assert "optimize" not in lic["licenses"]
    res = env["results"]
    assert res["scale_band"] == "long_form"
    assert res["normalization"] == "nfkc+ws-collapse"
    assert res["tokens"]["tokenizer"] == "wordpunct-v1"
    assert set(res["tokens"]) >= {"distribution", "recurrence", "predictability", "token_count"}
    assert not (set(_walk_keys(res)) & _FORBIDDEN_KEYS)
    assert env["run"] == {"units_total": 1, "units_computed": 1, "units_reused": 0}


# 2. Floors -------------------------------------------------------------------

def test_passage_length_text_is_refused(tmp_path):
    target = _write(tmp_path, "passage.txt", _prose(2, 400))
    env = _envelope([str(target)])
    assert env["available"] is False
    assert env["reason_category"] == "text_too_short"
    assert env["results"] == {}


def test_scale_bands_follow_word_counts():
    assert bsc.scale_band(750) == "short"
    assert bsc.scale_band(7_499) == "short"
    assert bsc.scale_band(7_500) == "long_form"
    assert bsc.scale_band(75_000) == "book"


# 3. Determinism --------------------------------------------------------------

def test_two_runs_give_identical_results(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(3, 2_000))
    a = _envelope([str(target)])
    b = _envelope([str(target)])
    assert json.dumps(a["results"], sort_keys=True) == json.dumps(b["results"], sort_keys=True)


# 4. Exponent pins ------------------------------------------------------------

def test_all_distinct_tokens_give_heaps_one_and_no_recurrence():
    block = bsc.token_descriptors([f"t{i}" for i in range(5_000)])
    assert block["distribution"]["heaps_exponent"]["value"] == pytest.approx(1.0)
    rec = block["recurrence"]
    for key in ("mean_gap", "median_log2_gap", "gap_cv", "burstiness"):
        assert rec[key]["value"] is None and rec[key]["status"] == "undefined"


def test_one_repeated_token_gives_zeros_and_undefined_without_breaking_the_envelope(tmp_path):
    block = bsc.token_descriptors(["a"] * 2_000)
    assert block["distribution"]["heaps_exponent"]["value"] == 0.0
    assert block["distribution"]["zipf_exponent"]["status"] == "undefined"
    orders = block["predictability"]["orders"]
    assert [o["conditional_entropy_bits"]["value"] for o in orders] == [0.0] * 5
    assert all(o["redundancy"]["status"] == "undefined" for o in orders[1:])
    env = _envelope([str(_write(tmp_path, "one.txt", "a " * 2_000))])
    assert env["available"] is True
    assert env["results"]["tokens"]["predictability"]["orders"][1]["redundancy"]["value"] is None


def test_text_too_short_for_three_heaps_points_leaves_heaps_undefined():
    heaps = bsc.distribution([f"t{i % 300}" for i in range(800)])["heaps_exponent"]
    assert heaps["value"] is None and heaps["status"] == "undefined"


def test_harmonic_frequencies_give_zipf_near_one():
    tokens = [f"w{r}" for r in range(1, 400) for _ in range(round(1000 / r))]
    zipf = bsc.distribution(tokens)["zipf_exponent"]
    assert zipf["value"] == pytest.approx(1.0, abs=0.05)


# 5. Recurrence pins ----------------------------------------------------------

def test_periodic_sequence_is_regular():
    rec = bsc.recurrence(list("abcdefg") * 200)
    assert rec["mean_gap"]["value"] == 7
    assert rec["gap_cv"]["value"] == 0.0
    assert rec["burstiness"]["value"] == -1.0


def test_one_long_gap_among_short_ones_is_bursty():
    tokens = ["A"] * 100 + [f"f{i}" for i in range(9_999)] + ["A"]
    rec = bsc.recurrence(tokens)
    assert rec["gap_count"] == 100
    assert rec["burstiness"]["value"] > 0


def test_pinned_gap_statistics():
    # Gaps: a at 0,1,3,7 -> 1,2,4; x at 2,4,5,6 -> 2,1,1. log2: 0,1,2,1,0,0.
    rec = bsc.recurrence(list("aaxaxxxa"))
    assert rec["gap_count"] == 6
    assert rec["median_log2_gap"]["value"] == 0.5
    assert rec["mean_log2_gap"]["value"] == pytest.approx(4 / 6)
    assert rec["mean_gap"]["value"] == pytest.approx(11 / 6)


def test_pinned_inventory_shares():
    tokens = ["a"] * 5 + ["b"] * 3 + ["c"] * 2 + ["d", "e"]
    dist = bsc.distribution(tokens)
    assert dist["vocabulary_size"]["value"] == 5
    assert dist["type_token_ratio"]["value"] == pytest.approx(5 / 12)
    assert dist["hapax_type_share"]["value"] == pytest.approx(2 / 5)
    assert dist["hapax_token_share"]["value"] == pytest.approx(2 / 12)
    assert dist["top1_token_share"]["value"] == pytest.approx(5 / 12)
    assert dist["top10_token_share"]["value"] == 1.0
    assert dist["zipf_exponent"]["fit_points"] == 3


def test_zipf_needs_three_recurring_types():
    zipf = bsc.distribution(["a", "a", "b", "b", "c"])["zipf_exponent"]
    assert zipf["status"] == "undefined" and zipf["value"] is None


def test_equal_frequencies_give_null_zipf_r_squared():
    zipf = bsc.distribution([f"t{i}" for i in range(9)] * 89)["zipf_exponent"]
    assert zipf["value"] == 0.0 and zipf["r_squared"] is None


def test_order_zero_entropy_is_in_bits():
    pred = bsc.predictability(list("aab") * 400)
    h0 = -(2 / 3) * math.log2(2 / 3) - (1 / 3) * math.log2(1 / 3)
    assert pred["orders"][0]["conditional_entropy_bits"]["value"] == pytest.approx(h0)


def test_normalization_keeps_case_and_folds_compatibility_forms():
    assert bsc.normalize("Ｔｈｅ\u00a0 fi\ufb01") == "The fifi"
    assert bsc.tokenize("The the", "wordpunct-v1") == ["The", "the"]


def test_underscore_italics_do_not_make_new_word_types():
    toks = bsc.tokenize("_very_ very", "wordpunct-v1")
    assert toks == ["_", "very", "_", "very"]


def test_unspaced_scripts_are_warned():
    assert bsc.script_warnings("这是一个没有空格的句子" * 10)
    assert bsc.script_warnings("plain english words") == []


# 6. Predictability pins ------------------------------------------------------

def test_deterministic_cycle_has_zero_first_order_entropy():
    pred = bsc.predictability(list("abcd") * 300)
    assert pred["orders"][1]["conditional_entropy_bits"]["value"] == 0.0


def test_short_random_stream_is_undersampled_at_order_four():
    rng = random.Random(0)
    pred = bsc.predictability([rng.choice("abcdefghij") for _ in range(500)])
    assert pred["orders"][4]["conditional_entropy_bits"]["status"] == "plug_in_undersampled"
    assert pred["orders"][4]["contexts_per_occurrence"] < 2


# 8. Duplication fixture -----------------------------------------------------

def test_doubling_the_distinct_stream_keeps_vocabulary_and_lowers_heaps():
    dist = bsc.distribution([f"t{i}" for i in range(5_000)] * 2)
    assert dist["vocabulary_size"]["value"] == 5_000
    assert dist["heaps_exponent"]["value"] == pytest.approx(0.77, abs=0.01)


# 9. Reference positions ------------------------------------------------------

def _refs(tmp_path: Path, texts: list[str], manifest: dict | None = None) -> Path:
    ref = tmp_path / "refs"
    ref.mkdir()
    for i, text in enumerate(texts):
        _write(ref, f"r{i:02d}.txt", text)
    if manifest is not None:
        _write(ref, "reference.json", json.dumps(manifest))
    return ref


def test_twenty_distinct_references_give_positions(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(200 + i, 1_300) for i in range(20)] + [_prose(999, 300)])
    env = _envelope([str(target), "--reference-dir", str(ref)])
    block = env["results"]["reference"]
    assert block["status"] == "ok" and block["n_used"] == 20 and block["n_skipped_short"] == 1
    finite = [d for d in block["descriptors"].values() if d["status"] == "ok"]
    assert finite
    for d in finite:
        assert isinstance(d["position"], float) and math.isfinite(d["position"])
        assert 0 <= d["percentile"] <= 100
    assert env["claim_license"]["comparison_set"]["n_used"] == 20


def test_references_that_share_the_target_prefix_give_zero_iqr(tmp_path):
    # Each reference is the target plus a distinct tail, so truncation to the
    # target's token count makes every reference equal to the target.
    base = _prose(100, 900)
    target = _write(tmp_path, "t.txt", base)
    ref = _refs(tmp_path, [base + "\n\n" + _prose(300 + i, 400) for i in range(20)])
    block = _envelope([str(target), "--reference-dir", str(ref)])["results"]["reference"]
    assert block["status"] == "ok" and block["n_used"] == 20
    defined = [d for d in block["descriptors"].values() if d["status"] != "reference_too_small"]
    assert defined and all(d["status"] in ("zero_iqr", "undefined") for d in defined)
    assert any(d["status"] == "zero_iqr" for d in defined)
    assert all(d["position"] is None for d in defined)


def test_hand_computed_reference_position():
    # Reference values 1..20: median 10.5, Q25 5.75, Q75 15.25, IQR 9.5.
    refs = [{"d": float(v)} for v in range(1, 21)]
    d = bsc.reference_positions({"d": 15.0}, refs, 0)["descriptors"]["d"]
    assert d["median"] == 10.5 and d["iqr"] == 9.5
    assert d["position"] == pytest.approx(4.5 / 9.5)
    assert d["percentile"] == 75.0


def test_target_copies_and_duplicate_references_are_left_out(tmp_path):
    text = _prose(100, 900)
    target = _write(tmp_path, "t.txt", text)
    texts = [_prose(200 + i, 1_300) for i in range(19)] + [text, _prose(200, 1_300)]
    env = _envelope([str(target), "--reference-dir", str(_refs(tmp_path, texts))])
    block = env["results"]["reference"]
    assert block["n_used"] == 19 and block["status"] == "reference_too_small"
    assert block["n_skipped_target_copy"] == 1 and block["n_skipped_duplicate"] == 1
    assert any("target's own text" in w for w in env["warnings"])


def test_an_undecodable_reference_is_named(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(200 + i, 1_300) for i in range(20)])
    (ref / "latin1.txt").write_bytes(_prose(250, 1_300).encode("utf-8") + "caf\xe9".encode("latin-1"))
    env = _envelope([str(target), "--reference-dir", str(ref)])
    assert env["reason_category"] == "bad_input" and "latin1.txt" in env["reason"]


def test_reference_digest_ignores_file_names(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    texts = [_prose(200 + i, 1_300) for i in range(20)]
    a = _envelope([str(target), "--reference-dir", str(_refs(tmp_path, texts))])
    other = tmp_path / "other"
    other.mkdir()
    for i, t in enumerate(texts):
        _write(other, f"renamed-{19 - i}.txt", t)
    b = _envelope([str(target), "--reference-dir", str(other)])
    assert (a["claim_license"]["comparison_set"]["reference_dir_sha256"]
            == b["claim_license"]["comparison_set"]["reference_dir_sha256"])


def test_reference_provenance_null_is_refused(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(700 + i, 1_300) for i in range(20)], {"provenance": None})
    env = _envelope([str(target), "--reference-dir", str(ref)])
    assert env["available"] is False and env["reason_category"] == "bad_input"


def test_reference_provenance_must_be_a_short_string(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(500 + i, 1_300) for i in range(20)])
    for bad in ('{"provenance": {"a": 1}}', '{"provenance": NaN}', '{"provenance": "%s"}' % ("x" * 501)):
        (ref / "reference.json").write_text(bad, encoding="utf-8")
        env = _envelope([str(target), "--reference-dir", str(ref)])
        assert env["reason_category"] == "bad_input", bad


def test_nineteen_references_are_too_few(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(400 + i, 1_300) for i in range(19)])
    block = _envelope([str(target), "--reference-dir", str(ref)])["results"]["reference"]
    assert block["status"] == "reference_too_small"
    assert block["descriptors"] == {}


def test_reference_built_with_another_tokenizer_is_bad_input(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(500 + i, 1_300) for i in range(20)], {"tokenizer": "cl100k"})
    env = _envelope([str(target), "--reference-dir", str(ref)])
    assert env["available"] is False and env["reason_category"] == "bad_input"


# 11. Resume ------------------------------------------------------------------

def _reference_run(tmp_path: Path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(600 + i, 1_300) for i in range(20)])
    cache = tmp_path / "cache"
    return [str(target), "--reference-dir", str(ref), "--cache-dir", str(cache)], cache


def test_resume_reuses_every_unit_and_recomputes_only_missing_ones(tmp_path, capsys):
    argv, cache = _reference_run(tmp_path)
    first = _run(argv)
    assert first["run"] == {"units_total": 21, "units_computed": 21, "units_reused": 0}
    err = capsys.readouterr().err
    assert "[unit 21/21]" in err
    assert err.count(" computed") == 21 and " reused" not in err
    entries = sorted(cache.glob("*.json"))
    assert len(entries) == 21 and not list(cache.glob(".tmp-*"))

    second = _envelope(argv + ["--resume"])
    assert second["results"] == first["results"]
    assert second["run"] == {"units_total": 21, "units_computed": 0, "units_reused": 21}

    for path in entries[:5]:
        path.unlink()
    third = _envelope(argv + ["--resume"])
    assert third["results"] == first["results"]
    assert third["run"] == {"units_total": 21, "units_computed": 5, "units_reused": 16}


def test_resume_refuses_a_foreign_binding_or_an_edited_entry(tmp_path):
    argv, cache = _reference_run(tmp_path)
    _envelope(argv)
    entries = sorted(cache.glob("*.json"))

    entry = json.loads(entries[0].read_text())
    entry["binding"]["tokenizer"] = "cl100k"
    entries[0].write_text(json.dumps(entry))
    env = _envelope(argv + ["--resume"])
    assert env["available"] is False and env["reason_category"] == "bad_input"

    _envelope(argv)  # rewrite the cache cleanly (no --resume overwrites)
    entry = json.loads(entries[1].read_text())
    entry["descriptors"]["distribution"]["vocabulary_size"]["value"] += 1
    entries[1].write_text(json.dumps(entry))
    env = _envelope(argv + ["--resume"])
    assert env["available"] is False and env["reason_category"] == "bad_input"


def _rewrite_entry(path: Path, entry: dict) -> None:
    """Write an entry whose digest matches its (edited) contents, as a careless edit would."""
    entry["entry_sha256"] = bsc.UnitCache._digest(
        {"binding": entry["binding"], "descriptors": entry["descriptors"]})
    path.write_text(json.dumps(entry))


def test_resume_refuses_a_hollow_entry_even_with_a_matching_digest(tmp_path):
    argv, cache = _reference_run(tmp_path)
    _envelope(argv)
    path = sorted(cache.glob("*.json"))[0]
    entry = json.loads(path.read_text())
    entry["descriptors"]["distribution"] = {}
    entry["descriptors"]["recurrence"] = {}
    entry["descriptors"]["predictability"]["orders"] = []
    assert not bsc._valid_descriptor_block(entry["descriptors"])
    _rewrite_entry(path, entry)
    env = _envelope(argv + ["--resume"])
    assert env["available"] is False and env["reason_category"] == "bad_input"


def test_resume_refuses_descriptors_transplanted_from_another_entry(tmp_path):
    argv, cache = _reference_run(tmp_path)
    _envelope(argv)
    a, b = sorted(cache.glob("*.json"))[:2]
    donor = json.loads(b.read_text())
    entry = json.loads(a.read_text())
    entry["descriptors"], entry["entry_sha256"] = donor["descriptors"], donor["entry_sha256"]
    a.write_text(json.dumps(entry))
    env = _envelope(argv + ["--resume"])
    assert env["available"] is False and env["reason_category"] == "bad_input"


def test_a_binding_mismatch_names_fields_without_their_contents(tmp_path):
    argv, cache = _reference_run(tmp_path)
    _envelope(argv)
    path = sorted(cache.glob("*.json"))[0]
    entry = json.loads(path.read_text())
    entry["binding"]["note"] = "PRIVATE-VALUE-123"
    path.write_text(json.dumps(entry))
    env = _envelope(argv + ["--resume"])
    assert env["reason_category"] == "bad_input"
    assert "note" in env["reason"] and "PRIVATE-VALUE-123" not in json.dumps(env)


def test_resume_without_cache_dir_is_bad_input(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    env = _envelope([str(target), "--resume"])
    assert env["reason_category"] == "bad_input"


def test_an_interrupted_write_leaves_no_partial_entry(tmp_path, monkeypatch):
    cache = bsc.UnitCache(tmp_path / "cache", resume=False)
    binding = bsc._binding("0" * 64, "wordpunct-v1", "full")

    def boom(*_a, **_k):
        raise bsc.Interrupted(2)

    monkeypatch.setattr(bsc.json, "dump", boom)
    with pytest.raises(bsc.Interrupted):
        cache.store(binding, bsc.token_descriptors(list("abcabc")))
    assert list((tmp_path / "cache").iterdir()) == []


# 12. Missing dependency ------------------------------------------------------

def test_cl100k_without_tiktoken_is_missing_dependency(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "tiktoken", None)
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    env = _envelope([str(target), "--tokenizer", "cl100k"])
    assert env["available"] is False and env["reason_category"] == "missing_dependency"


def test_default_run_imports_no_optional_dependency(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    code = (
        "import sys, book_scale_coherence_audit as b;"
        f"rc = b.main([{str(target)!r}, '--quiet', '--out', {os.devnull!r}]);"
        "print(rc, sorted(m for m in ('tiktoken', 'sentence_transformers', 'numpy') if m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, capture_output=True, text=True,
                         check=True)
    assert out.stdout.strip() == "0 []"


def test_a_utf8_bom_does_not_change_the_measures(tmp_path):
    text = _prose(100, 900)
    plain = _write(tmp_path, "plain.txt", text)
    bom = tmp_path / "bom.txt"
    bom.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    a = _envelope([str(plain)])["results"]["tokens"]
    b = _envelope([str(bom)])["results"]["tokens"]
    assert a == b


def test_a_bom_does_not_let_a_short_reference_qualify(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    n = _envelope([str(target)])["results"]["tokens"]["token_count"]
    ref = _refs(tmp_path, [_prose(200 + i, 1_300) for i in range(20)])
    (ref / "short.txt").write_bytes(b"\xef\xbb\xbf" + " ".join(f"x{i}" for i in range(n - 1)).encode("utf-8"))
    block = _envelope([str(target), "--reference-dir", str(ref)])["results"]["reference"]
    assert block["n_used"] == 20 and block["n_skipped_short"] == 1


def test_a_bom_prefixed_reference_manifest_is_read(tmp_path):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    ref = _refs(tmp_path, [_prose(500 + i, 1_300) for i in range(20)])
    (ref / "reference.json").write_bytes(b"\xef\xbb\xbf" + json.dumps({"tokenizer": "cl100k"}).encode("utf-8"))
    env = _envelope([str(target), "--reference-dir", str(ref)])
    assert env["available"] is False and env["reason_category"] == "bad_input"
    assert "built with tokenizer" in json.dumps(env)


def test_cache_entries_are_named_per_tokenizer():
    cache = bsc.UnitCache(None, resume=False)
    cache.root = Path(".")
    a = cache._path(bsc._binding("0" * 64, "wordpunct-v1", 10))
    b = cache._path(bsc._binding("0" * 64, "cl100k", 10))
    assert a != b


def test_main_writes_markdown_and_fails_early_on_a_missing_out_folder(tmp_path, capsys):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    md = tmp_path / "out.md"
    assert bsc.main([str(target), "--quiet", "--out", str(tmp_path / "o.json"),
                     "--markdown-out", str(md)]) == 0
    assert "Descriptive only" in md.read_text(encoding="utf-8")
    rc = bsc.main([str(target), "--quiet", "--out", str(tmp_path / "missing" / "o.json")])
    assert rc == 2 and "does not exist" in capsys.readouterr().err


def test_short_band_warnings_follow_the_measured_statuses(tmp_path):
    # 5,200 words of "a!" give 10,400 tokens: Heaps spans a decade and no order is undersampled.
    regular = _envelope([str(_write(tmp_path, "a.txt", "a! " * 5_200))])
    assert regular["results"]["scale_band"] == "short"
    assert not [w for w in regular["warnings"] if "Heaps" in w or "undersampled" in w]
    varied = _envelope([str(_write(tmp_path, "v.txt", _prose(9, 2_000)))])
    assert [w for w in varied["warnings"] if "Heaps" in w]
    assert [w for w in varied["warnings"] if "undersampled" in w]


def test_main_refuses_outputs_that_alias_an_input_or_each_other(tmp_path, capsys):
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    before = target.read_bytes()
    assert bsc.main([str(target), "--quiet", "--out", str(target)]) == 2
    assert target.read_bytes() == before
    short = _write(tmp_path, "s.txt", "too short")
    assert bsc.main([str(short), "--quiet", "--markdown-out", str(short)]) == 2
    assert short.read_text() == "too short"
    same = tmp_path / "o.json"
    assert bsc.main([str(target), "--quiet", "--out", str(same), "--markdown-out", str(same)]) == 2
    assert not same.exists()
    ref = _refs(tmp_path, [_prose(800 + i, 1_300) for i in range(20)])
    assert bsc.main([str(target), "--quiet", "--reference-dir", str(ref),
                     "--out", str(ref / "r00.txt")]) == 2
    assert "would" in capsys.readouterr().err


def test_main_returns_130_when_interrupted(tmp_path, monkeypatch):
    target = _write(tmp_path, "t.txt", _prose(100, 900))

    def interrupted(_args):
        raise bsc.Interrupted(2)

    monkeypatch.setattr(bsc, "_run", interrupted)
    assert bsc.main([str(target), "--quiet"]) == 130


def test_main_runs_off_the_main_thread(tmp_path):
    import threading
    target = _write(tmp_path, "t.txt", _prose(100, 900))
    out: list[int] = []
    t = threading.Thread(target=lambda: out.append(
        bsc.main([str(target), "--quiet", "--out", str(tmp_path / "o.json")])))
    t.start()
    t.join()
    assert out == [0]
