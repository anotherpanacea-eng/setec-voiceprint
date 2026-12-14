#!/usr/bin/env python3
"""Behavior tests for book_scale_semantic_lens (Spec 84, M2 semantic lens).

No real model is downloaded or loaded: a deterministic bag-of-hashed-words
embedder stands in, so identical texts embed identically and different texts
differently. Fixtures are synthetic only."""

from __future__ import annotations

import json
import random
import sys
import zlib
from pathlib import Path

import pytest

import book_scale_coherence_audit as bsc  # type: ignore
import book_scale_semantic_lens as sem  # type: ignore

_FORBIDDEN_KEYS = frozenset({
    "is_ai", "is_human", "verdict", "label", "class", "classification", "decision",
    "score", "confidence", "rank", "prediction", "flag", "selection", "best", "top",
    "selected", "pass", "fail", "passed", "combined", "composite",
})


class FakeEmbedder:
    """Bag of hashed words: deterministic, content-dependent, never zero."""

    def __init__(self, model_id="fake/bag-of-words", revision="r1", dtype="fp32",
                 dim=64, interrupt_on_call=None):
        self._identity = {"model_id": model_id, "revision": revision, "dtype": dtype}
        self.dim = dim
        self.calls = 0
        self.interrupt_on_call = interrupt_on_call

    def identity(self):
        return dict(self._identity)

    def embed(self, texts):
        self.calls += 1
        if self.calls == self.interrupt_on_call:
            raise bsc.Interrupted(15)
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for w in t.split():
                v[zlib.crc32(w.encode("utf-8")) % self.dim] += 1.0
            out.append(v)
        return out


def _walk_keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_keys(v)


def _prose(seed: int, n_words: int, vocab: int = 1200) -> str:
    """Zipf-weighted invented words in sentences, a paragraph every six sentences."""
    rng = random.Random(seed)
    words = [f"w{seed % 7}{i}" for i in range(vocab)]
    weights = [1.0 / (r + 1) for r in range(vocab)]
    paras, para, count = [], [], 0
    while count < n_words:
        length = rng.randint(6, 30)
        para.append(" ".join(rng.choices(words, weights=weights, k=length)).capitalize() + ".")
        count += length
        if len(para) >= 6:
            paras.append(" ".join(para))
            para = []
    if para:
        paras.append(" ".join(para))
    return "\n\n".join(paras)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _env(target, embedder=None, **kw):
    return sem.semantic_envelope(target, embedder=embedder or FakeEmbedder(), **kw)


def _ref_dir(tmp_path: Path, n: int, *, seed0: int = 100, words: int = 4_000,
             same_text: bool = False, manifest: dict | None = None) -> Path:
    ref = tmp_path / "refs"
    for i in range(n):
        _write(ref / f"r{i:02d}.txt", _prose(seed0 if same_text else seed0 + i, words))
    if manifest is not None:
        _write(ref / "reference.json", json.dumps(manifest))
    return ref


# Descriptors on a hand-computed cosine matrix ---------------------------------

def test_descriptors_match_hand_computed_values():
    q = [[1.0, 0.5, 0.1],
         [0.5, 1.0, 0.7],
         [0.1, 0.7, 1.0]]
    d = sem.scale_descriptors(q)
    assert d["global_similarity"] == pytest.approx(2.6 / 6)          # mean over i != j
    assert d["novelty"]["series"] == pytest.approx([0.5, 0.3])       # 1 - max over j < i
    assert d["novelty"]["mean"] == pytest.approx(0.4)
    assert d["novelty"]["final"] == pytest.approx(0.3)
    assert d["novelty"]["quartiles"] == pytest.approx({"q1": 0.35, "median": 0.4, "q3": 0.45})
    assert d["similarity_to_past"] == pytest.approx({"mean": 0.45, "final": 0.4})
    assert d["local_flow"] == pytest.approx(0.6)                     # mean of Q[i][i-1]


def test_identical_orthogonal_and_permuted_windows():
    same = sem.scale_descriptors(sem.cosine_matrix([[1.0, 2.0, 0.0]] * 8))
    assert same["global_similarity"] == pytest.approx(1.0)
    assert same["novelty"]["series"] == pytest.approx([0.0] * 7)
    eye = [[1.0 if i == j else 0.0 for j in range(8)] for i in range(8)]
    ortho = sem.scale_descriptors(sem.cosine_matrix(eye))
    assert ortho["global_similarity"] == pytest.approx(0.0)
    assert ortho["novelty"]["series"] == pytest.approx([1.0] * 7)
    vecs = [[1, 0, 0], [0.9, 0.1, 0], [0, 1, 0], [0, 0.9, 0.1], [0, 0, 1], [0.5, 0.5, 0.5]]
    perm = [vecs[i] for i in (4, 0, 5, 2, 1, 3)]
    a = sem.scale_descriptors(sem.cosine_matrix(vecs))
    b = sem.scale_descriptors(sem.cosine_matrix(perm))
    assert a["global_similarity"] == pytest.approx(b["global_similarity"])
    assert a["novelty"]["series"] != pytest.approx(b["novelty"]["series"])


# Windows and sub-windows ------------------------------------------------------

def test_char_windows_drop_a_tail_under_half_the_scale():
    windows, dropped = sem.char_windows("a" * (2048 * 3 + 1000), 2048)
    assert [len(w) for w in windows] == [2048] * 3 and dropped == 1000
    windows, dropped = sem.char_windows("a" * (2048 * 3 + 1024), 2048)
    assert [len(w) for w in windows] == [2048, 2048, 2048, 1024] and dropped == 0
    text = "".join(chr(65 + i % 26) for i in range(8000 * 2))
    windows, dropped = sem.char_windows(text, 8000)
    assert "".join(windows) == text and dropped == 0   # exact offsets, nothing lost


def test_sub_windows_are_equal_and_at_most_1024_chars():
    assert [len(s) for s in sem.sub_windows("x" * 2048)] == [1024, 1024]
    assert [len(s) for s in sem.sub_windows("x" * 8000)] == [1000] * 8
    assert [len(s) for s in sem.sub_windows("x" * 40000)] == [1000] * 40
    assert [len(s) for s in sem.sub_windows("x" * 1025)] == [512, 513]
    assert sem.sub_windows("x" * 1024) == ["x" * 1024]
    text = "".join(chr(97 + i % 26) for i in range(5000))
    assert "".join(sem.sub_windows(text)) == text


def test_window_vector_is_the_normalized_mean_of_its_sub_window_vectors():
    class Mapped(FakeEmbedder):
        def embed(self, texts):
            return [[1.0, 0.0] if t[0] == "A" else [0.0, 3.0] for t in texts]

    vec = sem.window_vectors(["A" * 750 + "B" * 750], Mapped())   # two 750-char sub-windows
    norm = (0.5 ** 2 + 1.5 ** 2) ** 0.5
    assert vec.tolist()[0] == pytest.approx([0.5 / norm, 1.5 / norm])


def test_paragraph_boundaries_survive_normalization():
    rng = random.Random(7)
    paras = []
    for _ in range(8):
        words = [f"p{rng.randint(0, 500)}" for _ in range(40)]
        paras.append(" ".join(words[:20]) + "\n   " + "  ".join(words[20:]))
    raw = "\n\n".join(paras[:4]) + "\n  \n" + "\n\n\n".join(paras[4:])
    windows = sem.paragraph_windows(sem.paragraph_form(raw))
    assert len(windows) == 8
    assert all("\n" not in w and "  " not in w for w in windows)


# Floors -------------------------------------------------------------------------

def test_passage_length_text_is_refused_through_the_cli(tmp_path):
    target = _write(tmp_path / "passage.txt", _prose(2, 400))
    env = sem._run(sem.build_parser().parse_args([str(target), "--quiet"]))
    assert env["available"] is False and env["reason_category"] == "text_too_short"
    env = _env(target, scales=["paragraph"])
    assert env["reason_category"] == "text_too_short"


def test_floor_statuses_and_text_too_short(tmp_path):
    # Synthetic words are short (about 5 characters with the space), so 3,600 of them
    # make the spec's "3,000-word text": enough for eight 2,048-character windows.
    target = _write(tmp_path / "t.txt", _prose(3, 3_600))
    env = _env(target)
    assert env["available"] is True
    scales = env["results"]["semantic"]["scales"]
    assert scales["2048"]["status"] == "ok" and scales["2048"]["n_windows"] >= 8
    for s in ("8000", "40000"):
        assert scales[s]["status"] == "below_window_floor"
        assert scales[s]["global_similarity"] is None and scales[s]["novelty"] is None
    chars = env["results"]["semantic"]["char_count"]
    assert scales["40000"]["n_windows"] == 0 and scales["40000"]["dropped_tail_chars"] == chars
    assert env["run"]["units_total"] == 1   # below-floor scales are not embedded

    short = _write(tmp_path / "s.txt", _prose(4, 900))
    env = _env(short)
    assert env["available"] is False and env["reason_category"] == "text_too_short"


# Paragraph lens -----------------------------------------------------------------

def test_paragraph_lens_names_the_planted_repeat_first(tmp_path):
    rng = random.Random(11)
    vocab = [f"v{i}" for i in range(400)]
    paras = [" ".join(rng.choices(vocab, k=45)) + "." for _ in range(20)]
    paras[15] = paras[4]
    target = _write(tmp_path / "essay.txt", "\n\n".join(paras))
    env = _env(target, scales=["paragraph"])
    block = env["results"]["semantic"]["scales"]["paragraph"]
    assert block["status"] == "ok" and block["n_windows"] == 20
    rows = block["rows"]
    assert len(rows) == 20 and rows[0]["most_similar_earlier_index"] is None
    assert rows[15]["most_similar_earlier_index"] == 4
    assert rows[15]["most_similar_earlier_similarity"] == pytest.approx(1.0)
    top = block["most_similar_earlier_top5"]
    assert len(top) == 5 and top[0]["index"] == 15
    sims = [t["similarity"] for t in top]
    assert sims == sorted(sims, reverse=True)
    assert block["novelty"]["series"][14] == pytest.approx(0.0)   # paragraph 15's novelty
    assert any("exploratory" in w for w in env["warnings"])


# Envelope posture -----------------------------------------------------------------

def test_envelope_posture(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(5, 3_200))
    env = _env(target, scales=["2048", "paragraph"])
    assert env["available"] is True and env["task_surface"] == "smoothing_diagnosis"
    assert env["tool"] == "book_scale_coherence_audit"
    res = env["results"]
    assert res["normalization"] == "nfkc+ws-collapse" and res["scale_band"] == "short"
    assert res["semantic"]["embedder"] == {"model_id": "fake/bag-of-words", "revision": "r1",
                                           "dtype": "fp32"}
    assert "machine-written or human-written" in env["claim_license"]["does_not_license"]
    assert "downstream use is outside this license" in env["claim_license"]["licenses"]
    assert not (set(_walk_keys(res)) & _FORBIDDEN_KEYS)
    a = _env(target, scales=["2048", "paragraph"])
    assert json.dumps(a["results"], sort_keys=True) == json.dumps(res, sort_keys=True)


# Reference positions -----------------------------------------------------------------

def test_reference_positions_with_twenty_distinct_references(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(6, 3_200))
    ref = _ref_dir(tmp_path, 20, manifest={"embedder": {"model_id": "fake/bag-of-words",
                                                        "revision": "r1"},
                                           "provenance": "synthetic test set"})
    _write(ref / "tiny.txt", _prose(99, 500))   # shorter than the target: skipped and counted
    env = _env(target, scales=["2048"], reference_dir=ref)
    r = env["results"]["reference"]
    assert r["status"] == "ok" and r["n_used"] == 20 and r["n_skipped_short"] == 1
    assert set(r["descriptors"]) >= {"semantic.2048.global_similarity", "semantic.2048.novelty.mean",
                                     "semantic.2048.local_flow"}
    oks = [d for d in r["descriptors"].values() if d["status"] == "ok"]
    assert oks
    for d in oks:
        assert isinstance(d["position"], float) and 0.0 <= d["percentile"] <= 100.0
    cs = env["claim_license"]["comparison_set"]
    assert cs["provenance"] == "synthetic test set" and cs["truncation_chars"] == \
        env["results"]["semantic"]["char_count"]


def test_reference_statuses_zero_iqr_and_too_small(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(6, 3_200))
    copies = _ref_dir(tmp_path / "a", 20, same_text=True)
    r = _env(target, scales=["2048"], reference_dir=copies)["results"]["reference"]
    assert r["status"] == "ok"
    assert {d["status"] for d in r["descriptors"].values()} == {"zero_iqr"}
    assert all(d["position"] is None for d in r["descriptors"].values())

    small = _ref_dir(tmp_path / "b", 19)
    _write(small / "short1.txt", _prose(98, 300))
    _write(small / "short2.txt", _prose(97, 300))
    env = _env(target, scales=["2048"], reference_dir=small)
    r = env["results"]["reference"]
    assert r["status"] == "reference_too_small" and r["n_used"] == 19 and r["n_skipped_short"] == 2
    assert r["descriptors"] == {}


@pytest.mark.parametrize("declared", ["other/model", {"model_id": "fake/bag-of-words", "revision": "r9"},
                                      {"dtype": "bf16"}])
def test_reference_built_with_another_embedder_is_refused(tmp_path, declared):
    target = _write(tmp_path / "t.txt", _prose(6, 3_200))
    ref = _ref_dir(tmp_path, 2, manifest={"embedder": declared})
    env = _env(target, scales=["2048"], reference_dir=ref)
    assert env["available"] is False and env["reason_category"] == "bad_input"
    assert "embedder" in env["reason"]


# Cache, resume, progress, signals --------------------------------------------------

def _cached_run(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    ref = _ref_dir(tmp_path, 3)
    return target, ref, tmp_path / "cache"


def test_resume_reuses_every_unit_and_recomputes_only_missing_ones(tmp_path):
    target, ref, cache = _cached_run(tmp_path)
    kw = dict(scales=["2048", "paragraph"], reference_dir=ref, cache_dir=cache)
    lines: list[str] = []
    first = _env(target, progress=lines.append, **kw)
    assert first["run"] == {"units_total": 8, "units_computed": 8, "units_reused": 0}
    assert len(lines) == 8 and all("computed" in ln and "semantic" in ln for ln in lines)
    assert lines[0].startswith("[unit 1/8]")
    entries = sorted(cache.glob("*.json"))
    assert len(entries) == 8 and not list(cache.glob(".tmp-*"))

    fake = FakeEmbedder()
    lines.clear()
    second = _env(target, fake, resume=True, progress=lines.append, **kw)
    assert second["run"] == {"units_total": 8, "units_computed": 0, "units_reused": 8}
    assert fake.calls == 0 and all("reused" in ln for ln in lines)
    assert json.dumps(second["results"], sort_keys=True) == json.dumps(first["results"], sort_keys=True)

    entries[0].unlink()
    entries[5].unlink()
    third = _env(target, resume=True, **kw)
    assert third["run"] == {"units_total": 8, "units_computed": 2, "units_reused": 6}
    assert json.dumps(third["results"], sort_keys=True) == json.dumps(first["results"], sort_keys=True)


def test_resume_refuses_a_foreign_binding_or_an_edited_entry(tmp_path):
    target, ref, cache = _cached_run(tmp_path)
    kw = dict(scales=["2048"], reference_dir=ref, cache_dir=cache)
    _env(target, **kw)
    for other in (FakeEmbedder(revision="r2"), FakeEmbedder(dtype="bf16"),
                  FakeEmbedder(model_id="fake/other")):
        env = _env(target, other, resume=True, **kw)
        assert env["reason_category"] == "bad_input" and "different binding" in env["reason"]
    # Without --resume a foreign binding is ignored and overwritten.
    assert _env(target, FakeEmbedder(revision="r2"), **kw)["available"] is True
    _env(target, **kw)

    entry = sorted(cache.glob("*.json"))[0]
    data = json.loads(entry.read_text(encoding="utf-8"))
    data["descriptors"]["global_similarity"] = 0.123
    entry.write_text(json.dumps(data), encoding="utf-8")
    env = _env(target, resume=True, **kw)
    assert env["reason_category"] == "bad_input" and "fails validation" in env["reason"]


def test_resume_without_cache_dir_is_bad_input(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    env = _env(target, resume=True)
    assert env["reason_category"] == "bad_input"


def test_a_signal_mid_run_leaves_only_finished_units_and_resume_continues(tmp_path):
    target, ref, cache = _cached_run(tmp_path)
    kw = dict(scales=["2048"], reference_dir=ref, cache_dir=cache)
    with pytest.raises(bsc.Interrupted):
        sem.run_semantic_lens(target, embedder=FakeEmbedder(interrupt_on_call=3), **kw)
    assert len(list(cache.glob("*.json"))) == 2 and not list(cache.glob(".tmp-*"))
    env = _env(target, resume=True, **kw)
    assert env["run"] == {"units_total": 4, "units_computed": 2, "units_reused": 2}


# Missing dependency ------------------------------------------------------------------

def test_missing_sentence_transformers_gives_missing_dependency(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    env = sem._run(sem.build_parser().parse_args([str(target), "--quiet", "--scale", "2048"]))
    assert env["available"] is False and env["reason_category"] == "missing_dependency"
