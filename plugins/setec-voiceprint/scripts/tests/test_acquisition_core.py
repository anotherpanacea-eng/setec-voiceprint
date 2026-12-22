#!/usr/bin/env python3
"""Tests for acquisition_core helpers (stdlib only — no acquisition network deps,
so these run in core CI where bs4/requests are absent)."""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

import pytest

import acquisition_core as ac  # type: ignore  # noqa: E402


def test_era_from_date_boundaries():
    assert ac.era_from_date(dt.date(2015, 6, 1)) == "pre_chatgpt"
    assert ac.era_from_date(dt.date(2022, 10, 31)) == "pre_chatgpt"
    assert ac.era_from_date(dt.date(2023, 1, 1)) == "pre_ai_widespread"
    assert ac.era_from_date(dt.date(2024, 6, 30)) == "pre_ai_widespread"
    assert ac.era_from_date(dt.date(2024, 7, 1)) == "post_ai_widespread"
    assert ac.era_from_date(None) == "undated"


def test_stable_redaction_map_reuses_lowest_gap_and_persists(tmp_path):
    path = tmp_path / "contact_map.json"
    path.write_text(
        json.dumps({"raw-a": "contact_03", "old": "contact_01"}),
        encoding="utf-8",
    )
    mapping = ac.StableRedactionMap(path, label_prefix="contact")
    mapping.ensure_all(["raw-z", "raw-b"])
    assert mapping.stable_id("raw-a") == "contact_03"
    assert mapping.stable_id("raw-b") == "contact_02"
    assert mapping.stable_id("raw-z") == "contact_04"
    mapping.save()
    reloaded = ac.StableRedactionMap(path, label_prefix="contact")
    assert reloaded.stable_id("raw-b") == "contact_02"
    assert json.loads(path.read_text(encoding="utf-8"))["raw-z"] == "contact_04"


def test_stable_redaction_map_normalizes_and_preserves_high_water(tmp_path):
    path = tmp_path / "recipient_map.json"
    path.write_text(
        json.dumps({"Alice@Example.test": "recipient_03"}),
        encoding="utf-8",
    )
    mapping = ac.StableRedactionMap(
        path,
        label_prefix="recipient",
        normalize_key=lambda value: value.strip().lower(),
        display_names={"alice@example.test": "trusted_alias"},
        reuse_gaps=False,
    )
    assert mapping.display("ALICE@EXAMPLE.TEST") == "trusted_alias"
    assert mapping.stable_id("bob@example.test") == "recipient_04"
    mapping.save()
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "alice@example.test": "recipient_03",
        "bob@example.test": "recipient_04",
    }


def test_stable_redaction_map_rejects_duplicate_normalized_keys(tmp_path):
    path = tmp_path / "recipient_map.json"
    path.write_text(
        json.dumps(
            {
                "Alice@Example.test": "recipient_01",
                "alice@example.test": "recipient_02",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate normalized keys"):
        ac.StableRedactionMap(
            path,
            label_prefix="recipient",
            normalize_key=lambda value: value.strip().lower(),
        )


def _piece(text: str, title: str = "A Long Shared Book Title",
           date: dt.date | None = dt.date(2020, 1, 1)) -> "ac.AcquiredPiece":
    return ac.AcquiredPiece(
        title=title, author="Author", persona="p", register="literary_fiction",
        date_written=date, source_url="u", cleaned_text=text,
        raw_byte_length=len(text.encode()), preprocessing_meta={},
        acquired_via="test", consent_status="fair_use_research", era="undated",
        register_match="high", topic_match="medium", impostor_for=[], notes="",
    )


def test_write_piece_disambiguates_stem_collision(tmp_path):
    # Two different-content pieces with the same title+date → same base stem.
    p1, p2 = _piece("alpha " * 200), _piece("beta " * 200)
    t1, _ = ac.write_piece(p1, output_dir=tmp_path, scraper_version="t")
    t2, _ = ac.write_piece(p2, output_dir=tmp_path, scraper_version="t")
    assert t1 != t2
    assert len(list(tmp_path.glob("*.txt"))) == 2
    assert t1.read_text().startswith("alpha")
    assert t2.read_text().startswith("beta")  # the first file is NOT clobbered


def test_write_piece_preserves_exact_hashed_utf8_bytes(tmp_path):
    text = "first line\nsecond line\n\ngenuine paragraph with caf\u00e9"
    piece = _piece(text)
    text_path, _ = ac.write_piece(
        piece, output_dir=tmp_path, scraper_version="t",
    )
    assert text_path.read_bytes() == text.encode("utf-8")
    assert ac.compute_content_hash(text_path.read_bytes().decode("utf-8")) == (
        piece.content_hash
    )


def test_write_bytes_atomic_short_path_preserves_replace_and_cleanup(tmp_path):
    target = tmp_path / "atomic.bin"
    target.write_bytes(b"old bytes")

    ac._write_bytes_atomic(target, b"new exact bytes\x00\xff")

    assert target.read_bytes() == b"new exact bytes\x00\xff"
    assert list(tmp_path.glob("atomic.bin.*.tmp")) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows MAX_PATH regression")
def test_windows_uuid_temp_at_max_path_writes_complete_piece(tmp_path):
    piece = _piece("first line\nsecond line with caf\u00e9")
    stem = piece.filename_stem()
    legacy_meta_tmp_name = f"{stem}.meta.json.{'a' * 32}.tmp"
    base = os.path.abspath(os.fspath(tmp_path))
    padding = 260 - len(base) - 2 - len(legacy_meta_tmp_name)
    if not 16 <= padding <= 240:
        pytest.skip("basetemp cannot produce the exact MAX_PATH fixture")
    output_dir = tmp_path / ("p" * padding)
    output_dir.mkdir()

    text_path = output_dir / f"{stem}.txt"
    meta_path = output_dir / f"{stem}.meta.json"
    legacy_text_tmp = text_path.with_name(
        f"{text_path.name}.{'a' * 32}.tmp"
    )
    legacy_meta_tmp = meta_path.with_name(legacy_meta_tmp_name)
    assert len(os.path.abspath(os.fspath(legacy_text_tmp))) == 254
    assert len(os.path.abspath(os.fspath(legacy_meta_tmp))) == 260
    assert len(os.path.abspath(os.fspath(text_path))) == 217
    assert len(os.path.abspath(os.fspath(meta_path))) == 223

    written_text, written_meta = ac.write_piece(
        piece, output_dir=output_dir, scraper_version="long-path-test",
    )

    assert written_text == text_path
    assert written_meta == meta_path
    assert written_text.read_bytes() == piece.cleaned_text.encode("utf-8")
    assert json.loads(written_meta.read_text(encoding="utf-8"))[
        "content_hash"
    ] == piece.content_hash
    assert list(output_dir.glob("*.tmp")) == []


def test_disambiguated_stem_is_filesystem_safe(tmp_path):
    p1, p2 = _piece("x " * 200), _piece("y " * 200)
    ac.write_piece(p1, output_dir=tmp_path, scraper_version="t")
    t2, _ = ac.write_piece(p2, output_dir=tmp_path, scraper_version="t")
    assert ":" not in t2.name  # Windows-safe; no 'sha256:' colon
    assert t2.stem.endswith(p2.content_hash.split(":")[-1][:8])


def test_compose_impostor_shape_is_the_default(tmp_path):
    # Backward-compat guard: a no-bucket call still emits corpus_role
    # impostor plus all five impostor-only fields, unchanged.
    p = _piece("alpha " * 200)
    tp = tmp_path / "x.txt"
    tp.write_text("alpha")
    e = ac.compose_manifest_entry(
        p, text_path=tp, manifest_relative_to=tmp_path,
    )
    assert e["corpus_role"] == "impostor"
    assert e["use"] == ["voice_impostor"]
    assert e["split"] == "baseline"
    for fld in ("impostor_for", "register_match", "topic_match",
                "consent_status", "era", "acquired_via"):
        assert fld in e


def test_compose_corpus_role_none_omits_role_and_impostor_fields(tmp_path):
    # The test/drift bucket: corpus_role=None drops the role field AND the
    # five impostor-only fields; use/split/ai_status come from kwargs.
    p = _piece("beta " * 200)
    tp = tmp_path / "y.txt"
    tp.write_text("beta")
    e = ac.compose_manifest_entry(
        p, text_path=tp, manifest_relative_to=tmp_path,
        corpus_role=None, use=["test_set"], split="test", ai_status="mixed",
        extra={"notes": {"composite_states": ["ai_assisted"]}},
    )
    assert "corpus_role" not in e
    assert e["use"] == ["test_set"]
    assert e["split"] == "test"
    assert e["ai_status"] == "mixed"
    assert e["notes"] == {"composite_states": ["ai_assisted"]}
    for fld in ("impostor_for", "register_match", "topic_match",
                "consent_status", "era", "acquired_via"):
        assert fld not in e


def test_no_collision_keeps_base_stem(tmp_path):
    p = _piece("z " * 200)
    t, _ = ac.write_piece(p, output_dir=tmp_path, scraper_version="t")
    assert t.stem == p.filename_stem()  # unchanged when there is no clash


def test_content_hash_dedup_recomputes_from_current_bytes(tmp_path):
    """Integrity regression: the dedup gate must re-hash the paired
    .txt's *actual* current bytes, not trust the sidecar's recorded
    ``content_hash``.

    Editing a .txt in place (without touching its .meta.json) leaves a
    stale recorded hash that nothing re-verifies. Re-running
    acquisition on the *original* source recomputes hash(original)=H1,
    which still matches the stale recorded H1 — so a recorded-hash-
    trusting gate would drop the original as "already present" even
    though the corpus no longer holds those bytes. Recompute-not-trust
    catches it.
    """
    original = "the original body text " * 50
    piece = _piece(original)
    txt_path, meta_path = ac.write_piece(
        piece, output_dir=tmp_path, scraper_version="t",
    )
    h1 = piece.content_hash
    # Legitimate case: unchanged bytes → correctly "already present".
    assert ac.content_hash_already_present(h1, tmp_path) == meta_path
    # Edit the .txt in place; leave the .meta.json (and its recorded
    # content_hash) untouched — the stale-sidecar failure mode.
    txt_path.write_text(
        "tampered replacement body " * 50, encoding="utf-8",
    )
    # Re-acquiring the ORIGINAL source recomputes H1. The corpus no
    # longer holds H1's bytes, so the gate must NOT drop it as present.
    assert ac.content_hash_already_present(h1, tmp_path) is None


def test_content_hash_dedup_still_matches_unchanged_bytes(tmp_path):
    """Happy path preserved: a piece whose paired .txt is on disk and
    unmodified is still correctly reported as already present (the
    recompute equals the recorded hash equals the incoming hash)."""
    # Include LF so this catches Windows universal-newline conversion:
    # dedupe must hash the exact stored UTF-8 bytes, just as write_piece does.
    piece = _piece(("stable corpus body\n" * 40) + "final line")
    _, meta_path = ac.write_piece(
        piece, output_dir=tmp_path, scraper_version="t",
    )
    assert (
        ac.content_hash_already_present(piece.content_hash, tmp_path)
        == meta_path
    )


def test_content_hash_dedup_recognizes_legacy_windows_crlf_bytes(tmp_path):
    """Old Windows writes translated hashed LF text to CRLF on disk."""
    logical_text = "legacy first line\nlegacy second line\n"
    piece = _piece(logical_text)
    stem = piece.filename_stem()
    text_path = tmp_path / f"{stem}.txt"
    meta_path = tmp_path / f"{stem}.meta.json"
    text_path.write_bytes(logical_text.replace("\n", "\r\n").encode("utf-8"))
    meta_path.write_text(
        json.dumps({"content_hash": piece.content_hash}), encoding="utf-8",
    )

    assert (
        ac.content_hash_already_present(piece.content_hash, tmp_path) == meta_path
    )


@pytest.mark.parametrize(
    "stored_bytes",
    (
        b"legacy first line\r\nlegacy second line\n",
        b"legacy first line\rlegacy second line",
        b"legacy first line\r\r\nlegacy second line\r\r\n",
    ),
    ids=("mixed-lf-crlf", "lone-cr", "crcrlf"),
)
def test_content_hash_dedup_rejects_noncanonical_legacy_newlines(
    tmp_path, stored_bytes,
):
    logical_text = "legacy first line\nlegacy second line\n"
    piece = _piece(logical_text)
    stem = piece.filename_stem()
    (tmp_path / f"{stem}.txt").write_bytes(stored_bytes)
    (tmp_path / f"{stem}.meta.json").write_text(
        json.dumps({"content_hash": piece.content_hash}), encoding="utf-8",
    )

    assert ac.content_hash_already_present(piece.content_hash, tmp_path) is None


def test_content_hash_dedup_preserves_exact_new_crlf_bytes(tmp_path):
    """New writer hashes and verifies intentional CRLF without normalization."""
    piece = _piece("intentional first line\r\nintentional second line\r\n")
    text_path, meta_path = ac.write_piece(
        piece, output_dir=tmp_path, scraper_version="t",
    )
    assert text_path.read_bytes() == piece.cleaned_text.encode("utf-8")
    assert (
        ac.content_hash_already_present(piece.content_hash, tmp_path) == meta_path
    )


def test_content_hash_dedup_missing_txt_is_not_a_duplicate(tmp_path):
    """If the paired .txt is gone (only the sidecar remains), the
    recorded content is not actually on disk — fail open (re-acquire)
    rather than silently drop the incoming piece as a duplicate."""
    piece = _piece("body that will lose its txt " * 30)
    txt_path, _ = ac.write_piece(
        piece, output_dir=tmp_path, scraper_version="t",
    )
    txt_path.unlink()
    assert (
        ac.content_hash_already_present(piece.content_hash, tmp_path)
        is None
    )


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_acquired_files_are_owner_only_under_a_permissive_umask(tmp_path):
    """Private corpus files never land group/world-readable, whatever the umask.

    Under umask 022 the writers used to leave 0644 files and 0755 directories,
    which the Gmail pipeline then refused as its own artifacts. A directory that
    already exists is left exactly as it was.
    """
    import stat

    def mode(path):
        return stat.S_IMODE(path.stat().st_mode)

    existing = tmp_path / "existing"
    existing.mkdir(mode=0o755)
    existing.chmod(0o755)
    old = os.umask(0o022)
    try:
        text, meta = ac.write_piece(_piece("alpha " * 50), output_dir=existing / "new" / "pieces",
                                    scraper_version="t")
        manifest = existing / "manifests" / "draft.jsonl"
        ac.append_manifest_entry(manifest, {"id": "x"})
        ac.append_manifest_entry(manifest, {"id": "y"}, fsync=True)
        names = ac.StableRedactionMap(existing / "maps" / "names.json", label_prefix="r")
        names.save()
        names.save(fsync=True)
    finally:
        os.umask(old)
    assert mode(existing) == 0o755
    for directory in (existing / "new", existing / "new" / "pieces", existing / "manifests",
                      existing / "maps"):
        assert mode(directory) == 0o700, directory
    for path in (text, meta, manifest, existing / "maps" / "names.json"):
        assert mode(path) == 0o600, path
    assert manifest.read_text(encoding="utf-8").count("\n") == 2


# ---- Hard-wrap reflow + paragraph QC ------------------------------------


def _wrap(paragraph: str, width: int = 72) -> list[str]:
    import textwrap
    return textwrap.wrap(paragraph, width)


def test_reflow_keeps_blank_line_breaks_after_footnote_markers():
    """Review finding 1: a paragraph ending in a glued footnote marker
    ("concedes.12") swallowed the next paragraph across the blank line."""
    paragraphs = [
        f"Paragraph {i} argues a point at some length so that it wraps over several "
        f"lines of the page, and it ends with a reference that the memorandum "
        f"concedes.{i + 10}"
        for i in range(6)
    ]
    text = "\n\n".join("\n".join(_wrap(p)) for p in paragraphs)
    assert ac.reflow_hard_wraps(text).split("\n\n") == paragraphs


def test_reflow_bridges_a_blank_line_only_when_the_sentence_runs_on():
    text = (
        "The agency proposed the rule in 2019 after a long review of the\n"
        "\n"
        "record, and commenters objected to the cost estimates it relied\n"
        "on.\n"
        "\n"
        "A second paragraph begins after the break and has no tie to the first\n"
        "one.\n"
    )
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        "The agency proposed the rule in 2019 after a long review of the record, "
        "and commenters objected to the cost estimates it relied on.",
        "A second paragraph begins after the break and has no tie to the first one.",
    ]


def test_reflow_does_not_glue_headings_lists_or_place_names():
    """Review finding 1: an uppercase "OR" or "A" read as a connector, a
    two-line heading and a paragraph after an unpunctuated list were glued."""
    text = (
        "Portland, OR\n\nExhibit A\n\n"
        "The exhibit lists the sites the agency inspected during the review.\n"
        "\n"
        "Artificial Intelligence and\nNational Security\n"
        "The Department has invested in machine learning research for years and\n"
        "plans to expand it across the services.\n"
        "\n"
        "• first site\n• second site\n"
        "\n"
        "Each site was visited twice during the review period by two inspectors.\n"
    )
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        "Portland, OR",
        "Exhibit A",
        "The exhibit lists the sites the agency inspected during the review.",
        "Artificial Intelligence and National Security",
        "The Department has invested in machine learning research for years and "
        "plans to expand it across the services.",
        "• first site",
        "• second site",
        "Each site was visited twice during the review period by two inspectors.",
    ]


def test_reflow_does_not_split_a_sentence_at_an_inline_marker():
    """Review finding 1: "(ii)" or a spaced dash opening a wrapped line split
    the sentence in two."""
    text = (
        "The statute requires the agency to consider (i) the cost of compliance and\n"
        "(ii) the benefits to public health before it sets any new standard for the\n"
        "- regulated sources, and to publish both estimates in the Federal Register.\n"
    )
    assert ac.reflow_hard_wraps(text) == " ".join(
        line.strip() for line in text.splitlines()
    )


def test_reflow_treats_unwrapped_lines_as_paragraphs():
    long_a = "This paragraph came from one HTML block element and is long enough " * 3
    long_b = "another block follows it without a blank line between the two blocks " * 3
    text = f"{long_a.strip()} and the\n{long_b.strip()}.\nA third block here."
    # A run-on into a lowercase line still joins; a capitalised block does not.
    assert ac.reflow_hard_wraps(text).split("\n\n") == [
        f"{long_a.strip()} and the {long_b.strip()}.", "A third block here.",
    ]


@pytest.mark.parametrize("where", ["after", "between"])
@pytest.mark.parametrize("short_lines", [
    [f"Program line {i} funding" for i in range(60)],
    [f"Item {i} covers the reporting requirement" for i in range(60)],
], ids=["table-cells", "list-items"])
def test_reflow_keeps_html_paragraphs_apart_beside_many_short_lines(where, short_lines):
    """Third review, finding 1: one HTML block per line plus a long table or
    list. The short lines pulled the wrap-width estimate down, so every
    paragraph read as a wrapped line and all ten were joined into one."""
    paragraphs = [
        " ".join(f"Block {i} sentence {k} weighs the statutory baseline against "
                 "the options before Congress." for k in range(10))
        for i in range(10)
    ]
    if where == "after":
        lines = paragraphs + short_lines
    else:
        lines = paragraphs[:5] + short_lines + paragraphs[5:]
    reflowed = ac.reflow_hard_wraps("\n".join(lines)).split("\n\n")
    assert [p for p in paragraphs if p in reflowed] == paragraphs


def test_paragraph_qc_separates_headings_and_list_items():
    text = (
        "Background\n\nThe program began in 1998.\n\n• first item\n\n"
        "A paragraph that stops mid\n\nOptions for Congress\n\nIt ended.12"
    )
    assert ac.paragraph_qc(text) == {
        "paragraphs": 6,
        "headings": 2,
        "list_items": 1,
        "non_prose": 0,
        "body_paragraphs": 3,
        "without_terminal_punctuation": 1,
        "longest_paragraph_words": 5,
    }
    assert ac.paragraph_qc("The rule was proposed in 2019 and then\n\nwithdrawn in")[
        "without_terminal_punctuation"
    ] == 2


# ---- Fetcher logging and source dedupe ------------------------------


def test_requests_fetcher_network_error_prints_no_query_string(monkeypatch, capsys):
    """A keyed URL's query string (and the requests exception message that
    quotes it) never reaches stderr; scheme, host and path still do."""
    import types

    key = "SECRET-KEY-123"
    url = f"https://api.example.test/v3/search/works?q=doi%3A%2210.1%2Fx%22&api_key={key}"

    def failing_get(requested, **_kwargs):
        path = requested.split("example.test", 1)[1]
        raise ConnectionError(
            f"HTTPSConnectionPool(host='api.example.test', port=443): Max retries "
            f"exceeded with url: {path} (Caused by NewConnectionError('refused'))"
        )

    monkeypatch.setitem(sys.modules, "requests", types.SimpleNamespace(get=failing_get))
    fetcher = ac.make_requests_fetcher(rate_limit_seconds=0)
    assert fetcher._do_fetch(url).status == 0
    assert fetcher._do_fetch_bytes(url) is None
    err = capsys.readouterr().err
    assert err.count(
        "network error: https://api.example.test/v3/search/works: ConnectionError"
    ) == 2
    assert key not in err and "api_key" not in err and "doi%3A" not in err
    assert "?[query removed]" in err


def test_over_cleaning_refuses_only_beyond_the_documented_share():
    """The guard's contract: more than MAX_CLEANING_LOSS (40%) of the
    extracted words removed, or none left, refuses; 40% exactly does not."""
    words = "word " * 100
    assert ac.over_cleaning(words, "word\n\n" * 60) is None
    assert ac.over_cleaning(words, "word " * 59)
    assert ac.over_cleaning(words, " \n ")
    assert ac.over_cleaning("", "") is None


def _paragraph(tag: str) -> str:
    return " ".join(f"{tag}{i}" for i in range(50)) + "."


def test_over_cleaning_refuses_when_the_report_body_disappears():
    """Confirmation review: a document can keep a long appendix while losing
    its whole main body, which a share of words cannot show. Given the body
    (the text before the back matter), the guard also refuses when no
    substantive paragraph of it survives, though under 40% was removed."""
    body = _paragraph("letter") + "\n\n" + _paragraph("finding")
    appendix = "\n\n".join(_paragraph(f"method{n}x") for n in range(4))
    extracted = body + "\n\n" + appendix
    assert ac.over_cleaning(extracted, appendix, body=body, removed={
        "back_matter": 100, "footnotes": 0,
    }) == (
        "cleaning removed 100 of 300 extracted words (back_matter 100) "
        "and left no substantive paragraph of the report body"
    )
    assert ac.over_cleaning(extracted, appendix) is None  # the share alone passes it
    kept = _paragraph("finding") + "\n\n" + appendix
    assert ac.over_cleaning(extracted, kept, body=body) is None
    # A body of headings and short lines has no substantive paragraph to lose.
    short = "Contents\n\nIntroduction\n\nSee the appendix."
    assert ac.over_cleaning(short + "\n\n" + appendix, appendix, body=short) is None


def test_the_scripts_shim_serves_the_shared_manifest_and_url_helpers(tmp_path):
    """Confirmation review: the GAO acquirer stacked on this branch calls
    end_manifest_on_newline and url_without_query; the scripts-level
    acquisition_core shim must serve them under those names."""
    assert ac.url_without_query("https://api.test/v1/works?api_key=K#top") == (
        "https://api.test/v1/works"
    )
    manifest = tmp_path / "m.jsonl"
    manifest.write_bytes(b'{"id": "a"}\n{"id": "b')
    ac.end_manifest_on_newline(manifest)
    assert manifest.read_bytes() == b'{"id": "a"}\n'
    manifest.write_bytes(b'{"id": "a"}')
    ac.end_manifest_on_newline(manifest)
    assert manifest.read_bytes() == b'{"id": "a"}\n'


def test_source_url_already_present_needs_the_paired_text(tmp_path):
    """#902 review, P1: an empty text file beside its sidecar counted as
    acquired. The text must still hash to the sidecar's own content_hash."""
    meta = tmp_path / "a.meta.json"
    meta.write_text(json.dumps({"source_url": "https://x.test/r1",
                                "content_hash": ac.compute_content_hash("text\n")}),
                    encoding="utf-8")
    assert ac.source_url_already_present("https://x.test/r1", tmp_path) is None
    (tmp_path / "a.txt").write_bytes(b"")
    assert ac.source_url_already_present("https://x.test/r1", tmp_path) is None
    (tmp_path / "a.txt").write_bytes(b"text\n")
    assert ac.source_url_already_present("https://x.test/r1", tmp_path) == meta
    assert ac.source_url_already_present("https://x.test/r2", tmp_path) is None
    assert ac.source_url_already_present("", tmp_path) is None
