#!/usr/bin/env python3
"""Behavior tests for the book-scale public-domain benchmark builder (synthetic texts only)."""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "calibration"))

import build_book_scale_benchmark as bench  # type: ignore  # noqa: E402


def _book(seed: int, n_words: int) -> str:
    rng = random.Random(seed)
    words = [f"w{seed}{i}" for i in range(800)]
    body = " ".join(rng.choices(words, weights=[1 / (r + 1) for r in range(800)], k=n_words))
    return ("The Project Gutenberg eBook header\n*** START OF THE PROJECT GUTENBERG EBOOK X ***\n"
            + body + "\n*** END OF THE PROJECT GUTENBERG EBOOK X ***\nLicence text")


def test_gutenberg_header_and_footer_are_removed():
    assert bench.strip_gutenberg(_book(1, 5)).count("Gutenberg") == 0
    assert bench.strip_gutenberg("no markers here") == "no markers here"


def test_only_manifest_books_are_read_and_no_text_is_written(tmp_path):
    texts = tmp_path / "texts"
    texts.mkdir()
    for i in range(3):
        (texts / f"b{i}.txt").write_text(_book(i + 1, 3_000), encoding="utf-8")
    (texts / "private.txt").write_text("PRIVATE-SENTINEL " * 3_000, encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"prefix_chars": 5_000, "books": [
        {"file": f"b{i}.txt", "title": f"Book {i}", "gutenberg_id": i} for i in range(3)]}))
    out = tmp_path / "out"
    assert bench.main(["--manifest", str(manifest), "--texts-dir", str(texts), "--out-dir", str(out)]) == 0
    raw = (out / "benchmark.json").read_text(encoding="utf-8")
    assert "PRIVATE-SENTINEL" not in raw and "w10 " not in raw
    data = json.loads(raw)
    assert [b["title"] for b in data["books"]] == ["Book 0", "Book 1", "Book 2"]
    assert all("file" not in b for b in data["books"])
    assert all(b["prefix"]["chars"] == 5_000 for b in data["books"])
    vocab = data["summary"]["prefix"]["tokens"]["distribution.vocabulary_size"]
    assert vocab["n"] == 3 and vocab["min"] <= vocab["median"] <= vocab["max"]


def test_a_book_shorter_than_the_prefix_is_refused(tmp_path):
    texts = tmp_path / "texts"
    texts.mkdir()
    (texts / "b.txt").write_text(_book(1, 100), encoding="utf-8")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"prefix_chars": 50_000, "books": [{"file": "b.txt"}]}))
    try:
        bench.main(["--manifest", str(manifest), "--texts-dir", str(texts), "--out-dir", str(tmp_path / "o")])
    except SystemExit as exc:
        assert "under prefix_chars" in str(exc)
    else:
        raise AssertionError("expected a refusal")
