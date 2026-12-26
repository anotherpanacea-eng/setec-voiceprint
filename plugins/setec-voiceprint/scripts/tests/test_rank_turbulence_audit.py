#!/usr/bin/env python3
"""Tests for rank_turbulence_audit.py (spec 23, M1) — interpretable per-word stylometric divergence.

Stdlib, deterministic. Covers the spec-23 contract: function-words-only default, RTD ∈ [0,1] with
the reconstruction invariant, self-exclusion, bad_input, competition tie-rule, a concrete
α-monotonicity swap, and claim-license refuses-verdict."""

from __future__ import annotations

import io
import json
import sys
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import rank_turbulence_audit as rt  # type: ignore  # noqa: E402
from output_schema import VALID_TASK_SURFACES  # type: ignore  # noqa: E402

# Function-word-rich texts (so the default function-words mode has signal).
_STYLE_A = "the cat and the dog and the bird were in the house and then the sun and the moon " * 6
_STYLE_B = "of the work by which of these with whom of those by that of it with this of such " * 6


def _envelope(argv):
    out = io.StringIO()
    with redirect_stdout(out):
        rc = rt.main(argv)
    return rc, json.loads(out.getvalue())


def _dir(tmp_path, name, docs):
    d = tmp_path / name; d.mkdir()
    for fn, text in docs.items():
        (d / fn).write_text(text)
    return d


# --- method ----------------------------------------------------------------

def test_competition_ranking_1224():
    ranks = rt._competition_ranks(Counter({"a": 5, "b": 3, "c": 3, "d": 1}))
    assert ranks == {"a": 1.0, "b": 2.0, "c": 2.0, "d": 4.0}   # 1,2,2,4


def test_identical_rtd_zero():
    r = rt.audit_rank_turbulence(_STYLE_A, _STYLE_A)
    assert r["rtd"] == pytest.approx(0.0) and r["top_target"] == [] and r["top_baseline"] == []


def test_disjoint_rtd_one():
    r = rt.audit_rank_turbulence("of by with whom", "the and to a", function_words_only=True)
    assert r["rtd"] == pytest.approx(1.0)


def test_partial_overlap_in_unit_interval_and_reconstructs():
    r = rt.audit_rank_turbulence(_STYLE_A, _STYLE_B)
    assert 0.0 < r["rtd"] < 1.0
    assert r["rtd"] == pytest.approx(r["numerator"] / r["n_denom"], abs=1e-5)   # reconstruction (6dp rounding)
    assert r["rtd"] >= 0.0


def test_deterministic():
    a = rt.audit_rank_turbulence(_STYLE_A, _STYLE_B)
    b = rt.audit_rank_turbulence(_STYLE_A, _STYLE_B)
    assert a == b


def test_top_direction():
    # _STYLE_A is "the"-heavy; vs _STYLE_B "the" is over-ranked in the target -> top_target
    r = rt.audit_rank_turbulence(_STYLE_A, _STYLE_B)
    assert any(c["word"] == "the" for c in r["top_target"])


def test_empty_distributions_raise():
    with pytest.raises(ValueError):
        rt.audit_rank_turbulence("zzz qqq xyz", _STYLE_B)        # no function words in target
    with pytest.raises(ValueError):
        rt.audit_rank_turbulence(_STYLE_A, "zzz qqq xyz")


def test_alpha_dials_rare_vs_common():
    # alpha controls rare-vs-common emphasis. A rare word (big rank ratio, high ranks) gains
    # weight RELATIVE to a common word (small ratio, low ranks) as alpha shrinks. Pin it directly
    # on the bare-summand: rare/common contribution ratio is larger at small alpha than at large.
    common_hi, rare_hi = rt._bare(1, 2, 1.0), rt._bare(10, 100, 1.0)
    common_lo, rare_lo = rt._bare(1, 2, 0.05), rt._bare(10, 100, 0.05)
    assert (rare_lo / common_lo) > (rare_hi / common_hi)         # rare word emphasized at small alpha


# --- envelope / CLI --------------------------------------------------------

def test_surface_is_voice_coherence():
    assert rt.TASK_SURFACE == "voice_coherence" and "voice_coherence" in VALID_TASK_SURFACES


def test_default_is_function_words(tmp_path):
    bdir = _dir(tmp_path, "b", {"b.txt": _STYLE_B})
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    _, env = _envelope(["--target", str(tgt), "--baseline-dir", str(bdir), "--json"])
    assert env["results"]["mode"] == "function_words"
    _, env2 = _envelope(["--target", str(tgt), "--baseline-dir", str(bdir), "--all-words", "--json"])
    assert env2["results"]["mode"] == "all_words"
    assert any("TOPICAL" in w for w in (env2.get("warnings") or []))


def test_target_words_is_the_length_of_the_text_in_both_modes(tmp_path):
    bdir = tmp_path / "base"
    bdir.mkdir()
    (bdir / "b.txt").write_text("the vote was held and the house was full " * 5, encoding="utf-8")
    tgt = tmp_path / "t.txt"
    tgt.write_text("the bill passed and the senate adjourned", encoding="utf-8")
    for mode in ([], ["--all-words"]):
        _, env = _envelope(["--target", str(tgt), "--baseline-dir", str(bdir), "--json", *mode])
        assert env["target"]["words"] == 7


def test_envelope_shape_and_claim_license(tmp_path):
    bdir = _dir(tmp_path, "b", {"b.txt": _STYLE_B})
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    rc, env = _envelope(["--target", str(tgt), "--baseline-dir", str(bdir), "--json"])
    assert rc == 0 and env["available"] is True and env["task_surface"] == "voice_coherence"
    assert {"rtd", "alpha", "mode", "top_target", "top_baseline", "numerator", "n_denom"} <= set(env["results"])
    cl = env["claim_license"]
    dnl = cl["does_not_license"].lower()
    assert "authorship" in dnl and "not 'ai'" in dnl and "verdict" in dnl
    assert not any(k in env["results"] for k in ("verdict", "is_ai", "label", "decision"))


def test_self_exclusion_not_collapsed(tmp_path):
    # baseline dir holds {a copy of the target (style A), and a different-style doc (B)}.
    bdir = _dir(tmp_path, "b", {"copyA.txt": _STYLE_A, "other.txt": _STYLE_B})
    tgt = bdir / "copyA.txt"                                      # target IS a baseline file
    rc, env = _envelope(["--target", str(tgt), "--baseline-dir", str(bdir), "--json"])
    assert rc == 0
    assert env["results"]["assumptions"]["dropped_self"] == 1
    # after dropping the self-copy, baseline = style B -> rtd > 0 (NOT collapsed to ~0 by self-inclusion)
    assert env["results"]["rtd"] > 0.0
    assert any("self-exclusion" in w for w in (env.get("warnings") or []))


def test_self_exclusion_inline_text_copy_dropped(tmp_path):
    # Content-fingerprint self-exclusion (sibling of the Codex P1 fixed in
    # cross_doc_novelty_profile.py / originality_audit.py / corpus_novelty_audit.py): a manifest
    # row carrying an INLINE copy of the target text (no path) must be dropped, so the target does
    # not reconstruct itself into its own baseline.
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    man = tmp_path / "m.jsonl"
    man.write_text(json.dumps({"id": "selfcopy", "text": _STYLE_A}) + "\n"
                   + json.dumps({"id": "other", "text": _STYLE_B}) + "\n")
    rc, env = _envelope(["--target", str(tgt), "--manifest", str(man), "--json"])
    assert rc == 0
    assert env["results"]["assumptions"]["dropped_self"] == 1     # the inline self-copy is dropped
    assert env["results"]["n_baseline_docs"] == 1                 # only style B remains in the baseline
    assert env["results"]["rtd"] > 0.0                            # NOT collapsed by self-inclusion
    assert any("self-exclusion" in w for w in (env.get("warnings") or []))


def test_self_exclusion_inline_whitespace_case_variant_dropped(tmp_path):
    # A tokenization-equal inline copy (case + whitespace variant) is still caught, because the
    # fingerprint is taken over the RTD tokenizer's stream (_TOKEN.findall(text.lower()) = [a-z]+
    # over lowercased text), which subsumes case and whitespace — not a raw-byte equality.
    variant = ("  " + _STYLE_A.upper().replace(" ", "   ")).rstrip() + "  "
    assert variant != _STYLE_A                                    # genuinely a different raw string
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    man = tmp_path / "m.jsonl"
    man.write_text(json.dumps({"id": "variant", "text": variant}) + "\n"
                   + json.dumps({"id": "other", "text": _STYLE_B}) + "\n")
    rc, env = _envelope(["--target", str(tgt), "--manifest", str(man), "--json"])
    assert rc == 0
    assert env["results"]["assumptions"]["dropped_self"] == 1     # normalized-equal variant dropped
    assert env["results"]["n_baseline_docs"] == 1


def test_self_exclusion_file_copy_at_different_path_dropped(tmp_path):
    # A file row whose CONTENT equals the target but at a DIFFERENT path (so the path-only guard
    # never fires) must be dropped via content match.
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    copy = tmp_path / "elsewhere_copy.txt"; copy.write_text(_STYLE_A)
    other = tmp_path / "other.txt"; other.write_text(_STYLE_B)
    man = tmp_path / "m.jsonl"
    man.write_text(json.dumps({"id": "copy", "text_path": "elsewhere_copy.txt"}) + "\n"
                   + json.dumps({"id": "other", "text_path": "other.txt"}) + "\n")
    rc, env = _envelope(["--target", str(tgt), "--manifest", str(man), "--json"])
    assert rc == 0
    assert env["results"]["assumptions"]["dropped_self"] == 1     # different-path content copy dropped
    assert env["results"]["n_baseline_docs"] == 1
    assert env["results"]["rtd"] > 0.0


def test_self_exclusion_punctuation_only_variant_dropped(tmp_path):
    # Codex P1 round-2: the fingerprint must be taken under the RTD tokenizer's OWN normalization
    # (_TOKEN = [a-z]+ over text.lower()), not normalize_for_char_ngrams (which preserves
    # punctuation). A baseline copy that differs from the target ONLY by punctuation tokenizes to
    # an IDENTICAL [a-z]+ stream -> identical counts -> RTD 0.0; it MUST be self-excluded, or a
    # punctuation-only copy reconstructs the target into its own baseline.
    punct = _STYLE_A.replace(" cat ", " cat, ").replace(" dog ", " dog; ").replace(" sun ", " sun. ")
    assert punct != _STYLE_A                                       # genuinely a different raw string
    assert rt._content_fingerprint(punct) == rt._content_fingerprint(_STYLE_A)  # same [a-z]+ stream
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    man = tmp_path / "m.jsonl"
    man.write_text(json.dumps({"id": "punct", "text": punct}) + "\n"
                   + json.dumps({"id": "other", "text": _STYLE_B}) + "\n")
    rc, env = _envelope(["--target", str(tgt), "--manifest", str(man), "--json"])
    assert rc == 0
    assert env["results"]["assumptions"]["dropped_self"] == 1     # punctuation-only copy dropped
    assert env["results"]["n_baseline_docs"] == 1                 # only style B remains
    assert env["results"]["rtd"] > 0.0                            # NOT collapsed by self-inclusion
    # --all-words mode: the fingerprint is the FULL token stream (mode-independent), so the same
    # punctuation-only copy is dropped here too.
    rc2, env2 = _envelope(["--target", str(tgt), "--manifest", str(man), "--all-words", "--json"])
    assert rc2 == 0
    assert env2["results"]["assumptions"]["dropped_self"] == 1
    assert env2["results"]["n_baseline_docs"] == 1
    assert env2["results"]["rtd"] > 0.0


def test_self_exclusion_hyphen_vs_space_variant_dropped(tmp_path):
    # Codex P1 round-2 (hyphen variant): _TOKEN = [a-z]+ splits hyphenated words, so a copy that
    # differs only by hyphen-vs-space tokenizes to an IDENTICAL stream -> identical RTD counts. It
    # must be self-excluded for BOTH modes. (normalize_for_char_ngrams kept hyphens, so the old
    # fingerprint missed this.)
    hyph = _STYLE_A.replace(" cat and ", " cat-and ").replace(" sun and ", " sun-and ")
    assert hyph != _STYLE_A
    assert rt._content_fingerprint(hyph) == rt._content_fingerprint(_STYLE_A)  # same [a-z]+ stream
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    man = tmp_path / "m.jsonl"
    man.write_text(json.dumps({"id": "hyph", "text": hyph}) + "\n"
                   + json.dumps({"id": "other", "text": _STYLE_B}) + "\n")
    rc, env = _envelope(["--target", str(tgt), "--manifest", str(man), "--json"])
    assert rc == 0
    assert env["results"]["assumptions"]["dropped_self"] == 1     # hyphen variant dropped (default)
    assert env["results"]["n_baseline_docs"] == 1
    rc2, env2 = _envelope(["--target", str(tgt), "--manifest", str(man), "--all-words", "--json"])
    assert rc2 == 0
    assert env2["results"]["assumptions"]["dropped_self"] == 1     # hyphen variant dropped (all-words)
    assert env2["results"]["n_baseline_docs"] == 1


def test_content_fingerprint_separator_safe(tmp_path):
    # The fingerprint hashes the token STREAM with a separator that cannot appear inside a [a-z]+
    # token, so a re-segmentation does not collide: "ab c" and "a bc" share the concatenation "abc"
    # but are different token streams and must NOT be treated as content-equal.
    assert rt._content_fingerprint("ab c") != rt._content_fingerprint("a bc")
    # Distinct content with different word order is also distinct (stream, not bag).
    assert rt._content_fingerprint("the cat sat") != rt._content_fingerprint("sat cat the")


def test_empty_baseline_bad_input(tmp_path):
    empty = tmp_path / "empty"; empty.mkdir()
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    rc, env = _envelope(["--target", str(tgt), "--baseline-dir", str(empty), "--json"])
    assert env["available"] is False and env["reason_category"] == "bad_input" and rc == 3


def test_missing_baseline_is_bad_input(tmp_path):
    """#226 P2: a missing --baseline-dir / --manifest must return bad_input, not traceback."""
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    rc, env = _envelope(["--target", str(tgt),
                         "--baseline-dir", str(tmp_path / "does_not_exist"), "--json"])
    assert env["available"] is False and env["reason_category"] == "bad_input" and rc == 3
    rc2, env2 = _envelope(["--target", str(tgt),
                           "--manifest", str(tmp_path / "nope.jsonl"), "--json"])
    assert env2["available"] is False and env2["reason_category"] == "bad_input"


# --- #226 P2 round-2: invalid UTF-8 + non-object JSONL rows -----------------

def test_invalid_utf8_target_is_bad_input(tmp_path):
    tgt = tmp_path / "bad.txt"; tgt.write_bytes(b"\xff\xfe not utf-8 \x80")
    bdir = tmp_path / "b"; bdir.mkdir(); (bdir / "x.txt").write_text(_STYLE_B)
    rc, env = _envelope(["--target", str(tgt), "--baseline-dir", str(bdir), "--json"])
    assert env["available"] is False and env["reason_category"] == "bad_input"


def test_invalid_utf8_manifest_is_bad_input(tmp_path):
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    man = tmp_path / "bad.jsonl"; man.write_bytes(b"\xff\xfe\x00 garbage")
    rc, env = _envelope(["--target", str(tgt), "--manifest", str(man), "--json"])
    assert env["available"] is False and env["reason_category"] == "bad_input"


def test_non_object_jsonl_rows_skipped_not_traceback(tmp_path):
    tgt = tmp_path / "t.txt"; tgt.write_text(_STYLE_A)
    man = tmp_path / "m.jsonl"
    man.write_text('[1,2,3]\n42\n"bare string"\n' + json.dumps({"id": "b", "text": _STYLE_B}) + "\n")
    rc, env = _envelope(["--target", str(tgt), "--manifest", str(man), "--json"])
    assert env["available"] is True                       # non-object rows skipped, not fatal
    assert env["results"]["n_baseline_docs"] == 1         # only the valid object row used
