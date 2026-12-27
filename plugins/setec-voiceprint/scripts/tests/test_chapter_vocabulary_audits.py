"""CLI behaviour of manuscript_repetition_audit and chapter_distinctiveness_audit."""

from __future__ import annotations

import json
import sys

import pytest

import chapter_distinctiveness_audit as cda  # type: ignore  # noqa: E402
import manuscript_repetition_audit as mra  # type: ignore  # noqa: E402

_PLAIN = "the committee read the bill and the members took a vote on it before noon "


def _run(module, monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", ["tool", *map(str, argv)])
    assert module.main() == 0
    return capsys.readouterr().out


def _repetition_inputs(tmp_path, body):
    base = tmp_path / "base"
    base.mkdir()
    (base / "one.txt").write_text(_PLAIN * 60, encoding="utf-8")
    draft = tmp_path / "draft.md"
    draft.write_text(body, encoding="utf-8")
    return draft, "--baseline-dir", base


def test_word_below_the_dispersed_threshold_is_still_listed(tmp_path, monkeypatch, capsys):
    """Twelve chapters set the threshold at four; a word in three was in no table."""
    body = "\n\n".join(
        f"# Chapter {n}\n\n{_PLAIN * 5}" + ("tariff schedule " * 4 if n <= 3 else "")
        for n in range(1, 13)
    )
    report = _run(mra, monkeypatch, capsys, *_repetition_inputs(tmp_path, body))
    tables = report.split("## Per-chapter")[0]
    assert "| tariff | 3/12 |" in tables


def test_text_before_the_first_chapter_is_reported_as_unscored(tmp_path, monkeypatch, capsys):
    chapters = f"# Chapter 1\n\n{_PLAIN * 5}\n\n# Chapter 2\n\n{_PLAIN * 5}"
    inputs = _repetition_inputs(tmp_path, f"# One two three four.\n\n{chapters}")
    warnings = json.loads(_run(mra, monkeypatch, capsys, *inputs, "--json"))["warnings"]
    assert any(w.startswith("4 words before the first") for w in warnings)
    assert "4 words before the first" in _run(mra, monkeypatch, capsys, *inputs)
    inputs[0].write_text(chapters, encoding="utf-8")
    assert "before the first heading" not in _run(mra, monkeypatch, capsys, *inputs)


def test_top_per_chapter_limits_json_only_when_given(tmp_path, monkeypatch, capsys):
    words = [f"topic{a}{b}" for a in "abcdef" for b in "abcd"]
    draft = tmp_path / "draft.md"
    draft.write_text(
        f"# Chapter 1\n\n{' '.join(words * 4)}\n\n# Chapter 2\n\n{_PLAIN * 20}",
        encoding="utf-8",
    )

    def listed(*extra):
        out = json.loads(_run(cda, monkeypatch, capsys, draft, "--json", *extra))
        return out["results"]["chapters"][0]

    assert len(listed()["candidates"]) == len(words)
    top = listed("--top-per-chapter", "2")
    assert len(top["candidates"]) == 2 and top["n_candidates"] == len(words)
    assert listed("--top-per-chapter", "0")["candidates"] == []


@pytest.mark.parametrize("output", [[], ["--json"]])
def test_negative_top_per_chapter_is_refused(tmp_path, monkeypatch, capsys, output):
    draft = tmp_path / "draft.md"
    draft.write_text(f"# Chapter 1\n\n{_PLAIN * 20}", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        _run(cda, monkeypatch, capsys, draft, "--top-per-chapter", "-1", *output)
    assert stopped.value.code == 2
