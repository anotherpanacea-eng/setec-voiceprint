#!/usr/bin/env python3
"""Behavior tests for book_scale_semantic_lens (Spec 84, M2 semantic lens).

No real model is downloaded or loaded: a deterministic bag-of-hashed-words
embedder stands in, so identical texts embed identically and different texts
differently. Fixtures are synthetic only."""

from __future__ import annotations

import json
import random
import signal
import sys
import zlib
from pathlib import Path

import pytest

import book_scale_semantic_lens as sem  # type: ignore
from setec.core import book_scale_common as common  # type: ignore

TOOLS = Path(__file__).resolve().parents[4] / "tools"

_FORBIDDEN_KEYS = frozenset({
    "is_ai", "is_human", "verdict", "label", "class", "classification", "decision",
    "score", "confidence", "rank", "prediction", "flag", "selection", "best", "top",
    "selected", "pass", "fail", "passed", "combined", "composite",
})


R1 = "1" * 40   # embedder revisions are pinned by full commit SHA
R2 = "2" * 40


class FakeEmbedder:
    """Bag of hashed words: deterministic, content-dependent, never zero."""

    def __init__(self, model_id="fake/bag-of-words", revision=R1, dtype="fp32", dim=64):
        self._identity = {"model_id": model_id, "revision": revision, "dtype": dtype}
        self.dim = dim
        self.calls = 0

    def identity(self):
        return dict(self._identity)

    def embed(self, texts):
        self.calls += 1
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


def test_novelty_quartiles_reach_their_own_reference_descriptors():
    # Window i's largest similarity to an earlier window is s[i], so novelty is 1 - s[i]:
    # 0.1 .. 0.5, whose linear-interpolation quartiles are 0.2, 0.3 and 0.4.
    s = [None, 0.9, 0.8, 0.7, 0.6, 0.5]
    q = [[1.0 if i == j else s[max(i, j)] for j in range(6)] for i in range(6)]
    block = {"status": "ok", **sem.scale_descriptors(q)}
    flat = sem.flatten_scale("2048", block)
    assert flat["semantic.2048.novelty.q1"] == pytest.approx(0.2)
    assert flat["semantic.2048.novelty.median"] == pytest.approx(0.3)
    assert flat["semantic.2048.novelty.q3"] == pytest.approx(0.4)
    assert flat["semantic.2048.novelty.mean"] == pytest.approx(0.3)
    assert flat["semantic.2048.novelty.final"] == pytest.approx(0.5)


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


def test_sub_windows_weigh_equally_whatever_the_embedder_norms():
    class Mapped(FakeEmbedder):
        def __init__(self, b_norm):
            super().__init__()
            self.b_norm = b_norm

        def embed(self, texts):
            return [[1.0, 0.0] if t[0] == "A" else [0.0, self.b_norm] for t in texts]

    window = ["A" * 750 + "B" * 750]   # two 750-char sub-windows
    for b_norm in (1.0, 3.0, 0.01):
        vec = sem.window_vectors(window, Mapped(b_norm))
        assert vec.tolist()[0] == pytest.approx([2 ** -0.5, 2 ** -0.5])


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


def test_the_splitter_sees_raw_text_and_nfkc_comes_after():
    # One 700-word paragraph with no sentence end until the last word, and an ellipsis
    # character in the middle. On the raw text the splitter finds one sentence; NFKC would
    # turn the ellipsis into "..." and so into a sentence boundary.
    words = [f"x{i}" for i in range(700)]
    raw = " ".join(words[:350]) + "… " + " ".join(words[350:]) + "."
    windows = sem.paragraph_windows(sem.paragraph_form(raw))
    assert len(windows) == 1
    assert "x349... x350" in windows[0]          # normalized inside the window


def test_truncated_paragraphs_normalize_to_the_text_prefix():
    rng = random.Random(3)
    for _ in range(200):
        paras = [" ".join(f"t{rng.randint(0, 99)}" + rng.choice([" ", "  ", "\n", "\t "])
                          for _ in range(rng.randint(1, 30))) for _ in range(rng.randint(1, 12))]
        raw = "\n\n".join(paras)
        text = common.normalize(raw)
        length = rng.randint(1, len(text))
        kept = sem.truncate_paragraphs(sem.paragraph_form(raw), length)
        assert common.normalize("\n\n".join(kept)) == text[:length].rstrip()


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


def test_the_word_floor_binds_the_paragraph_lens_too(tmp_path):
    # Eight 40-word paragraphs (Spec 84 test 10's fixture before the floor ruling) make eight
    # paragraph windows, but at 320 words the text is under the 750-word floor, which binds
    # every scale.
    rng = random.Random(10)
    paras = [" ".join(f"q{rng.randint(0, 900)}" for _ in range(40)) + "." for _ in range(8)]
    raw = "\n\n".join(paras)
    assert len(sem.paragraph_windows(sem.paragraph_form(raw))) == 8
    env = _env(_write(tmp_path / "eight.txt", raw), scales=["paragraph"])
    assert env["available"] is False and env["reason_category"] == "text_too_short"
    # Ten 80-word paragraphs (800 words) pass the floor and the paragraph lens runs alone.
    paras = [" ".join(f"q{rng.randint(0, 900)}" for _ in range(80)) + "." for _ in range(10)]
    env = _env(_write(tmp_path / "ten.txt", "\n\n".join(paras)), scales=["paragraph"])
    assert env["available"] is True
    assert env["results"]["semantic"]["scales"]["paragraph"]["n_windows"] == 10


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
    # Each row can be found again in the normalized text.
    assert block["n_source_paragraphs"] == 20
    text = common.normalize("\n\n".join(paras))
    assert all(text[r["start_char"]:r["end_char"]] == common.normalize(paras[r["index"]]) for r in rows)
    assert rows[-1]["end_char"] == env["results"]["semantic"]["char_count"]


def test_paragraph_rows_locate_windows_the_splitter_joined_or_cut(tmp_path):
    # Single-newline paragraphs: no blank lines, so the splitter cuts ~600-word chunks.
    rng = random.Random(12)
    lines = [" ".join(f"s{rng.randint(0, 3000)}" for _ in range(rng.randint(20, 60))) + "."
             for _ in range(200)]
    raw = "\n".join(lines)
    env = _env(_write(tmp_path / "flat.txt", raw), scales=["paragraph"])
    block = env["results"]["semantic"]["scales"]["paragraph"]
    assert block["status"] == "ok" and block["n_source_paragraphs"] == 1
    assert any("not one per paragraph" in w for w in env["warnings"])
    text = common.normalize(raw)
    windows = sem.paragraph_windows(sem.paragraph_form(raw))
    assert [text[r["start_char"]:r["end_char"]] for r in block["rows"]] == windows


# Envelope posture -----------------------------------------------------------------

def test_envelope_posture(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(5, 3_200))
    env = _env(target, scales=["2048", "paragraph"])
    assert env["available"] is True and env["task_surface"] == "smoothing_diagnosis"
    assert env["tool"] == "book_scale_coherence_audit"
    res = env["results"]
    assert res["normalization"] == "nfkc+ws-collapse" and res["scale_band"] == "short"
    assert res["semantic"]["embedder"] == {"model_id": "fake/bag-of-words", "revision": R1,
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
                                                        "revision": R1},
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
    # Twenty copies of one text are one reference (Spec 84 needs distinct texts).
    copies = _ref_dir(tmp_path / "a", 20, same_text=True)
    r = _env(target, scales=["2048"], reference_dir=copies)["results"]["reference"]
    assert r["status"] == "reference_too_small" and r["n_skipped_duplicate"] == 19
    # Twenty distinct texts that share their first target-length characters measure alike.
    shared = _prose(100, 4_000)
    tails = _ref_dir(tmp_path / "c", 0)
    for i in range(20):
        _write(tails / f"r{i:02d}.txt", shared + "\n\n" + _prose(300 + i, 300))
    r = _env(target, scales=["2048"], reference_dir=tails)["results"]["reference"]
    assert r["status"] == "ok"
    assert {d["status"] for d in r["descriptors"].values()} == {"zero_iqr"}
    assert all(d["position"] is None for d in r["descriptors"].values())

    small = _ref_dir(tmp_path / "b", 19)
    _write(small / "short1.txt", _prose(98, 300))
    _write(small / "short2.txt", _prose(97, 300))
    fake = FakeEmbedder()
    env = _env(target, fake, scales=["2048"], reference_dir=small)
    r = env["results"]["reference"]
    assert r["status"] == "reference_too_small" and r["n_used"] == 19 and r["n_skipped_short"] == 2
    assert r["descriptors"] == {}
    # Positions are impossible with 19, so none of them is embedded: only the target is.
    assert env["run"]["units_total"] == 1 and fake.calls == 1


def test_references_are_measured_at_the_target_length(tmp_path):
    # Metamorphic: text appended to every reference lies past the truncation point, so the
    # reference block cannot change (at a character scale and at the paragraph scale).
    target = _write(tmp_path / "t.txt", _prose(6, 3_200))
    ref = _ref_dir(tmp_path, 20)
    kw = dict(scales=["2048", "paragraph"], reference_dir=ref)
    before = _env(target, **kw)
    assert before["results"]["reference"]["status"] == "ok"
    for i, p in enumerate(sorted(ref.glob("*.txt"))):
        p.write_text(p.read_text(encoding="utf-8") + "\n\n" + _prose(500 + i, 2_000), encoding="utf-8")
    after = _env(target, **kw)
    assert after["results"]["reference"] == before["results"]["reference"]


@pytest.mark.parametrize("declared", ["other/model", {"model_id": "fake/bag-of-words", "revision": "r9"},
                                      {"model_id": "fake/bag-of-words", "dtype": "bf16"},
                                      {}, {"model": "fake/bag-of-words"},
                                      {"model_id": "fake/bag-of-words", "pooling": "mean"}])
def test_reference_built_with_another_embedder_is_refused(tmp_path, declared):
    target = _write(tmp_path / "t.txt", _prose(6, 3_200))
    ref = _ref_dir(tmp_path, 2, manifest={"embedder": declared})
    env = _env(target, scales=["2048"], reference_dir=ref)
    assert env["available"] is False and env["reason_category"] == "bad_input"
    assert "embedder" in env["reason"]


# Cache, resume, progress, signals --------------------------------------------------

def _cached_run(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    ref = _ref_dir(tmp_path, 20)
    return target, ref, tmp_path / "cache"


def test_resume_reuses_every_unit_and_recomputes_only_missing_ones(tmp_path):
    target, ref, cache = _cached_run(tmp_path)
    kw = dict(scales=["2048", "paragraph"], reference_dir=ref, cache_dir=cache)
    lines: list[str] = []
    first = _env(target, progress=lines.append, **kw)
    assert first["run"] == {"units_total": 42, "units_computed": 42, "units_reused": 0}
    assert first["results"]["reference"]["status"] == "ok"
    assert lines[0].startswith("[start] 42 unit(s)")          # visible before the first unit ends
    units = lines[1:]
    assert len(units) == 42 and all("computed" in ln and "semantic" in ln for ln in units)
    assert units[0].startswith("[unit 1/42]")
    entries = sorted(cache.glob("*.json"))
    assert len(entries) == 42 and not list(cache.glob(".tmp-*"))

    fake = FakeEmbedder()
    lines.clear()
    second = _env(target, fake, resume=True, progress=lines.append, **kw)
    assert second["run"] == {"units_total": 42, "units_computed": 0, "units_reused": 42}
    assert fake.calls == 0 and all("reused" in ln for ln in lines[1:])
    assert json.dumps(second["results"], sort_keys=True) == json.dumps(first["results"], sort_keys=True)

    entries[0].unlink()
    entries[5].unlink()
    third = _env(target, resume=True, **kw)
    assert third["run"] == {"units_total": 42, "units_computed": 2, "units_reused": 40}
    assert json.dumps(third["results"], sort_keys=True) == json.dumps(first["results"], sort_keys=True)


def test_the_paragraph_unit_is_bound_to_the_paragraphing(tmp_path):
    # Same words, different paragraph breaks: the normalized text is identical, so the
    # character-scale unit is reused, but the paragraph unit must be measured afresh.
    rng = random.Random(21)
    sents = [" ".join(f"m{rng.randint(0, 2000)}" for _ in range(rng.randint(10, 30))) + "."
             for _ in range(220)]
    a = "\n\n".join(" ".join(sents[i:i + 5]) for i in range(0, len(sents), 5))
    b = "\n\n".join(" ".join(sents[i:i + 7]) for i in range(0, len(sents), 7))
    assert common.normalize(a) == common.normalize(b)
    cache = tmp_path / "cache"
    kw = dict(scales=["2048", "paragraph"], cache_dir=cache)
    _env(_write(tmp_path / "a.txt", a), **kw)
    lines: list[str] = []
    env = _env(_write(tmp_path / "b.txt", b), resume=True, progress=lines.append, **kw)
    assert env["run"] == {"units_total": 2, "units_computed": 1, "units_reused": 1}
    assert any("scale=2048" in ln and "reused" in ln for ln in lines)
    assert any("scale=paragraph" in ln and "computed" in ln for ln in lines)


@pytest.mark.parametrize("revision", [None, "", "main", "abc123"])  # branch or short SHA can move
def test_cache_needs_a_pinned_revision(tmp_path, revision):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    env = _env(target, FakeEmbedder(revision=revision), scales=["2048"], cache_dir=tmp_path / "c")
    assert env["reason_category"] == "bad_input" and "--revision" in env["reason"]
    env = _env(target, FakeEmbedder(revision=revision), scales=["2048"])
    assert env["available"] is True and any("not pinned" in w for w in env["warnings"])


def test_resume_keeps_bindings_apart_and_refuses_an_unreadable_entry(tmp_path):
    # Entries are named by their binding, so another embedder, revision or
    # dtype on --resume writes its own entries and never reuses these.
    target, ref, cache = _cached_run(tmp_path)
    kw = dict(scales=["2048"], reference_dir=ref, cache_dir=cache)
    _env(target, **kw)
    ours = sorted(cache.glob("*.json"))
    before = len(ours)
    for other in (FakeEmbedder(revision=R2), FakeEmbedder(dtype="bf16"),
                  FakeEmbedder(model_id="fake/other")):
        assert _env(target, other, resume=True, **kw)["available"] is True
    assert len(list(cache.glob("*.json"))) == 4 * before

    ours[0].write_text("{not json", encoding="utf-8")
    env = _env(target, resume=True, **kw)
    assert env["reason_category"] == "bad_input" and "unreadable" in env["reason"]


@pytest.mark.parametrize("tamper", [
    lambda d: d.pop("novelty"),                     # a descriptor missing
    lambda d: d.update(local_flow=float("nan")),    # not finite
    lambda d: d.update(status="stale"),             # not a status a fresh block has
    lambda d: d["novelty"].pop("mean"),             # a field the renderer reads
    lambda d: d["novelty"].pop("series"),
    lambda d: d.pop("n_windows"),
])
def test_resume_refuses_a_malformed_entry(tmp_path, tamper):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    cache = tmp_path / "cache"
    kw = dict(scales=["2048"], cache_dir=cache)
    assert _env(target, **kw)["available"] is True
    entry = next(cache.glob("*.json"))
    data = json.loads(entry.read_text(encoding="utf-8"))
    tamper(data["descriptors"])
    entry.write_text(json.dumps(data), encoding="utf-8")
    env = _env(target, resume=True, **kw)
    assert env["reason_category"] == "bad_input" and "fails validation" in env["reason"]


def test_resume_without_cache_dir_is_bad_input(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    env = _env(target, resume=True)
    assert env["reason_category"] == "bad_input"


class _SignalEmbedder(FakeEmbedder):
    """Sends itself a real signal on the given embed call, as a user's Ctrl-C would arrive."""

    def __init__(self, signum, on_call):
        super().__init__()
        self.signum, self.on_call = signum, on_call

    def embed(self, texts):
        if self.calls + 1 == self.on_call:
            signal.raise_signal(self.signum)
        return super().embed(texts)


@pytest.mark.parametrize("signame", ["SIGINT", "SIGTERM"])
def test_main_turns_a_real_signal_into_exit_130_and_resume_finishes(tmp_path, monkeypatch, signame):
    signum = getattr(signal, signame)
    target, ref, cache = _cached_run(tmp_path)
    argv = [str(target), "--quiet", "--scale", "2048", "--reference-dir", str(ref),
            "--cache-dir", str(cache), "--revision", R1, "--out", str(tmp_path / "out.json")]
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    monkeypatch.setattr(sem, "BackendEmbedder", lambda *a: _SignalEmbedder(signum, on_call=4))
    assert sem.main(argv) == 130
    assert {s: signal.getsignal(s) for s in before} == before     # handlers restored
    assert len(list(cache.glob("*.json"))) == 3 and not list(cache.glob(".tmp-*"))
    assert not (tmp_path / "out.json").exists()

    monkeypatch.setattr(sem, "BackendEmbedder", lambda *a: FakeEmbedder())
    assert sem.main(argv + ["--resume"]) == 0
    env = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert env["run"] == {"units_total": 21, "units_computed": 18, "units_reused": 3}


def test_main_exit_codes_and_markdown(tmp_path, monkeypatch):
    monkeypatch.setattr(sem, "BackendEmbedder", lambda *a: FakeEmbedder())
    short = _write(tmp_path / "short.txt", _prose(2, 400))
    out, md = tmp_path / "o.json", tmp_path / "o.md"
    assert sem.main([str(short), "--quiet", "--out", str(out), "--markdown-out", str(md)]) == 3
    assert json.loads(out.read_text(encoding="utf-8"))["reason_category"] == "text_too_short"
    assert "Not available" in md.read_text(encoding="utf-8")

    rng = random.Random(4)
    paras = [" ".join(rng.choices([f"k{i}" for i in range(300)], k=60)) + "." for _ in range(40)]
    paras[30] = paras[2]
    target = _write(tmp_path / "t.txt", "\n\n".join(paras))
    assert sem.main([str(target), "--quiet", "--scale", "2048", "--scale", "paragraph",
                     "--out", str(out), "--markdown-out", str(md)]) == 0
    env = json.loads(out.read_text(encoding="utf-8"))
    assert env["available"] is True and env["results"]["semantic"]["lens_version"] == sem.LENS_VERSION
    text = md.read_text(encoding="utf-8")
    row = env["results"]["semantic"]["scales"]["paragraph"]["rows"][30]
    assert f"window 30 (chars {row['start_char']}-{row['end_char']}) ~ window 2" in text


# Missing dependency ------------------------------------------------------------------

def test_missing_sentence_transformers_gives_missing_dependency(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    env = sem._run(sem.build_parser().parse_args([str(target), "--quiet", "--scale", "2048"]))
    assert env["available"] is False and env["reason_category"] == "missing_dependency"


class _StubBackend:
    """Stands in for EmbeddingBackend: loading and encoding can fail separately."""

    def __init__(self, model_id, revision=None, dtype="auto", device=None, *,
                 load_error=None, encode_error=None):
        self.model_id, self.revision, self.dtype = model_id, revision, dtype
        self.load_error, self.encode_error = load_error, encode_error

    def _load(self):
        if self.load_error:
            raise sem.EmbeddingBackendError(self.load_error)

    def encode(self, texts, normalize=False):
        self._load()
        if self.encode_error:
            raise sem.EmbeddingBackendError(self.encode_error)
        return [[1.0, float(len(t))] for t in texts]


def test_a_load_failure_and_an_encode_failure_are_told_apart(monkeypatch):
    def backend(**errors):
        monkeypatch.setattr(sem, "EmbeddingBackend", lambda **kw: _StubBackend(**kw, **errors))
        return sem.BackendEmbedder("mxbai")

    with pytest.raises(sem.EmbedderFailed):              # a device or runtime failure
        backend(load_error="CUDA error: invalid device ordinal").embed(["a"])
    # A model that loads and then runs out of memory on its first batch is an encode failure.
    with pytest.raises(sem.EmbedderFailed):
        backend(encode_error="CUDA out of memory").embed(["a"])
    assert len(backend().embed(["a", "bb"])) == 2


class _BadEmbedder(FakeEmbedder):
    def __init__(self, result=None, exc=None):
        super().__init__()
        self.result, self.exc = result, exc

    def embed(self, texts):
        if self.exc is not None:
            raise self.exc
        return [list(self.result) for _ in texts]


@pytest.mark.parametrize("embedder", [_BadEmbedder(result=[float("nan"), 1.0]),
                                      _BadEmbedder(result=[0.0, 0.0]),
                                      _BadEmbedder(exc=KeyError("pooling"))])
def test_embedder_failures_are_internal_error_envelopes(tmp_path, embedder):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    env = _env(target, embedder, scales=["2048"])
    assert env["available"] is False and env["reason_category"] == "internal_error"


def test_a_bug_in_the_lens_itself_is_raised_not_reported_as_an_embedder_failure(tmp_path,
                                                                                 monkeypatch):
    def broken(_q):
        raise KeyError("boom")

    monkeypatch.setattr(sem, "scale_descriptors", broken)
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    with pytest.raises(KeyError, match="boom"):
        _env(target, scales=["2048"])


# Load failures, truncation and privacy -------------------------------------------------

class _CausedBackend(_StubBackend):
    def __init__(self, model_id, revision=None, dtype="auto", device=None, *, cause):
        super().__init__(model_id, revision, dtype, device)
        self.cause = cause

    def _load(self):
        try:
            raise self.cause
        except BaseException as exc:
            raise sem.EmbeddingBackendError(f"Failed to load: {exc}") from exc


@pytest.mark.parametrize("cause, expected", [
    (ImportError("no sentence_transformers"), sem.MissingDependency),
    (OSError("fake/model is not a valid model identifier"), sem.AuditError),
    (RuntimeError("CUDA error: no kernel image"), sem.EmbedderFailed),
])
def test_load_failures_are_classified_by_cause(monkeypatch, cause, expected):
    monkeypatch.setattr(sem, "EmbeddingBackend", lambda **kw: _CausedBackend(**kw, cause=cause))
    with pytest.raises(expected):
        sem.BackendEmbedder("mxbai").embed(["a"])


class _Tokenizer:
    def __call__(self, texts, add_special_tokens=True, truncation=False):
        return {"input_ids": [[0] * (len(t.split()) + 2) for t in texts]}


class _Model:
    tokenizer = _Tokenizer()
    max_seq_length = 10


def test_a_sub_window_longer_than_the_model_reads_is_refused():
    sem.check_input_lengths(_Model(), ["one two three"])
    with pytest.raises(sem.AuditError, match="10-token limit"):
        sem.check_input_lengths(_Model(), [" ".join(["w"] * 20)])


SENTINEL = "SENTINELPRIVATE"


class _QuotingEmbedder(FakeEmbedder):
    def embed(self, texts):
        raise ValueError(f"cannot encode {SENTINEL}: {texts[0]}")


def test_error_envelopes_do_not_quote_text_or_name_reference_files(tmp_path, monkeypatch):
    target = _write(tmp_path / "t.txt", _prose(8, 3_200).replace("w1", SENTINEL, 1))
    envs = [_env(target, _QuotingEmbedder(), scales=["2048"])]

    ref = _ref_dir(tmp_path, 20)
    secret = _write(ref / f"{SENTINEL}.txt", _prose(9, 4_000))
    real = sem._read_text

    def read(path):
        if path == secret:
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(sem, "_read_text", read)
    envs.append(_env(target, scales=["2048"], reference_dir=ref))
    for env in envs:
        assert env["available"] is False
        assert SENTINEL not in json.dumps(env) and SENTINEL not in sem.render_markdown(env)


def test_reference_digest_tells_paragraphings_apart(tmp_path):
    target = _write(tmp_path / "t.txt", _prose(6, 3_200))
    paragraphed = _ref_dir(tmp_path / "a", 20)
    flat = tmp_path / "b" / "refs"
    for p in paragraphed.glob("*.txt"):
        _write(flat / p.name, " ".join(p.read_text(encoding="utf-8").split()))
    digests = []
    for ref in (paragraphed, flat):
        env = _env(target, scales=["2048", "paragraph"], reference_dir=ref)
        cs = env["claim_license"]["comparison_set"]
        digests.append(cs["reference_dir_sha256"])
        assert set(cs["n_usable_by_scale"]) == {"2048", "paragraph"}
    assert digests[0] != digests[1]


@pytest.mark.parametrize("tamper", [
    lambda d: d.update(rows=[]),                                        # top five points nowhere
    lambda d: d["most_similar_earlier_top5"][0].update(index=None),
    lambda d: d["most_similar_earlier_top5"][0].update(most_similar_earlier_index=999),
])
def test_resume_refuses_paragraph_rows_the_renderer_cannot_follow(tmp_path, tamper):
    rng = random.Random(4)
    paras = [" ".join(rng.choices([f"k{i}" for i in range(300)], k=60)) + "." for _ in range(40)]
    target = _write(tmp_path / "t.txt", "\n\n".join(paras))
    cache = tmp_path / "cache"
    kw = dict(scales=["paragraph"], cache_dir=cache)
    assert _env(target, **kw)["available"] is True
    entry = next(cache.glob("*.json"))
    data = json.loads(entry.read_text(encoding="utf-8"))
    tamper(data["descriptors"])
    entry.write_text(json.dumps(data), encoding="utf-8")
    env = _env(target, resume=True, **kw)
    assert env["reason_category"] == "bad_input"


def test_units_cached_by_an_earlier_lens_version_are_not_reused(tmp_path, monkeypatch):
    # 1.3 refuses over-long sub-windows; a 1.2 unit was never checked, so it must not count.
    target = _write(tmp_path / "t.txt", _prose(8, 3_200))
    kw = dict(scales=["2048"], cache_dir=tmp_path / "cache")
    monkeypatch.setattr(sem, "UNIT_VERSION", f"{common.SCRIPT_VERSION}/semantic-1.2")
    assert _env(target, **kw)["run"]["units_computed"] == 1
    monkeypatch.undo()
    assert sem.LENS_VERSION != "1.2"
    assert _env(target, resume=True, **kw)["run"] == {"units_total": 1, "units_computed": 1,
                                                      "units_reused": 0}
