#!/usr/bin/env python3
"""argmove_profile.py — deterministic argument-move population baseline (ArgScope B3/B4 + AGD).

The cheap, judge-free half of ArgScope. Aggregates the *reuse* signals (B3 abstraction,
B4 stance) plus a net-new AGD marker module over a corpus into a population profile, and
**compares two corpora** (the separation test) — to answer *do the deterministic signals
even separate human from LLM argument?* BEFORE any spend on the B1/B2 LLM judge.

NOT the ArgScope surface: no B1/B2 paragraph-role / discourse-mode labeling (that is the
LLM judge, separate). No verdict, no provenance detection. A research/baseline builder,
analogous to voice_profile.py.

Reuses (one source of truth; a contract assertion fails loudly if a signal key vanishes):
  - stance_modality_audit.audit_stance_modality  (B4: hedge/booster/evidential/… per-1k)
  - agency_abstraction_audit.audit_agency_abstraction  (B3: nominalization/concrete/… per-1k)
  - concreteness.get_concreteness  (B3: mean Brysbaert concreteness)

Net-new = the AGD marker module only — scoped to what the stance audit does NOT capture:
  discounting (concession/counter texture -> B1), argument markers (link density -> B1
  proxy, flagged noisy per the substitution-test caveat), and abusive-assuring (a
  distinctive booster subset -> the "thinness localizer"). Guarding sub-types are
  deliberately omitted: they overlap the existing hedge/epistemic/first_person signals.

Usage:
  argmove_profile.py <corpus_dir> [--min-words N] [--json OUT] [--md]
  argmove_profile.py --compare <dirA> <dirB> [--min-words N] [--json OUT] [--md]
  argmove_profile.py --self-test
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any


from setec.core.script_console import enable_utf8_stdio  # noqa: E402
from stance_modality_audit import audit_stance_modality  # type: ignore  # noqa: E402
from agency_abstraction_audit import audit_agency_abstraction  # type: ignore  # noqa: E402
import concreteness  # type: ignore  # noqa: E402
import re  # noqa: E402
from claim_license import ClaimLicense  # type: ignore  # noqa: E402

SCRIPT_VERSION = "0.2.0"
TASK_SURFACE = "assertoric"
MIN_WORDS = 300  # substantiality floor (argument-bearing structure needs length)

_WORD_RE = re.compile(r"[A-Za-z][A-Za-z'\-]*")


def _n_words(text: str) -> int:
    return len(_WORD_RE.findall(text))


def _per_1k(count: int, n_words: int) -> float:
    return round(1000.0 * count / n_words, 4) if n_words else 0.0


# ---------------------------------------------------------------- AGD marker module (net-new)
# Discounting connectives — the concession/counter-argument texture (B1-adjacent). The
# unguarded conjunctions (but/yet/still/while) are heavily polysemous; counted but flagged
# a noisy proxy (the substitution test is functional/in-context, which a regex can't do).
_DISCOUNTING = re.compile(
    r"\b(?:although|though|even\s+though|however|nevertheless|nonetheless|"
    r"even\s+if|whereas|despite|in\s+spite\s+of|admittedly|granted|but|yet|still|while)\b",
    re.IGNORECASE,
)
# Argument markers — reason vs conclusion. A B1 link-density PROXY (these words are
# ambiguous out of context: "since"/temporal, "for"/preposition, "so"/intensifier).
_REASON_MARKER = re.compile(r"\b(?:because|since|for|as)\b", re.IGNORECASE)
_CONCLUSION_MARKER = re.compile(
    r"\b(?:therefore|hence|thus|so|accordingly|consequently|ergo)\b", re.IGNORECASE)
# Abusive assuring — a distinctive booster subset. Per Understanding Arguments Ch. 3,
# assuring marks the *weakest* parts of an argument, so this density localizes thinness.
_ABUSIVE_ASSURING = re.compile(
    r"\b(?:as\s+everyone\s+knows|of\s+course|obviously|undeniably|without\s+question|"
    r"no\s+one\s+would\s+deny|it\s+is\s+just\s+common\s+sense|nobody\s+but\s+a\s+fool|"
    r"everyone\s+with\s+any\s+sense|it\s+goes\s+without\s+saying|needless\s+to\s+say)\b",
    re.IGNORECASE,
)


def agd_markers(text: str, n_words: int | None = None) -> dict[str, float]:
    """Net-new deterministic AGD densities (per 1,000 words). Proxies, not judge-grade.

    ``n_words`` is the denominator; ``argmove_vector`` passes the same count it
    publishes as ``_n_words`` so every density in the vector shares one unit.
    """
    n = _n_words(text) if n_words is None else n_words
    reason = len(_REASON_MARKER.findall(text))
    concl = len(_CONCLUSION_MARKER.findall(text))
    return {
        "discounting_per_1k": _per_1k(len(_DISCOUNTING.findall(text)), n),
        "argument_marker_per_1k": _per_1k(reason + concl, n),
        "reason_to_conclusion_ratio": round(reason / concl, 3) if concl else float(reason),
        "abusive_assuring_per_1k": _per_1k(len(_ABUSIVE_ASSURING.findall(text)), n),
    }


def mean_concreteness(text: str, data_path: Path | str | None = None) -> float | None:
    """Mean Brysbaert concreteness over in-vocab words (B3); None if no word is in-vocab.

    ``data_path`` overrides the optional dataset's location — the same
    loader seam ``concreteness.get_concreteness`` exposes, so a caller with
    a locally acquired file (or a test with a small invented CSV) exercises
    the real scoring path. ``None`` (the default) uses the conventional
    install location, and ``None`` is returned whenever that data is
    unavailable — the composite vector then omits only this field.
    """
    if not concreteness.is_available(data_path):
        return None
    vals = [c for w in _WORD_RE.findall(text.lower())
            if (c := concreteness.get_concreteness(w, data_path)) is not None]
    return round(statistics.fmean(vals), 4) if vals else None


# ---------------------------------------------------------------- flat signal vector (reuse)
_STANCE_SUB = ("hedge", "booster", "evidential", "deontic_modality",
               "epistemic_modality", "first_person_stance", "refusal")
_AGENCY_SUB = ("nominalization_per_1k", "generic_institutional_per_1k",
               "concrete_detail_per_1k", "action_verb_per_1k",
               "agentless_passive_per_1k", "light_verb_per_1k", "proper_noun_per_1k")


class ContractError(RuntimeError):
    """A reused audit no longer exposes a signal this aggregator depends on."""


def argmove_vector(text: str) -> dict[str, Any]:
    """One flat signal vector for a document. Raises ContractError if a reused audit's
    output schema drifted (the drift-gate discipline, applied to an in-process dependency)."""
    s = audit_stance_modality(text)
    a = audit_agency_abstraction(text)
    sd = s.get("category_densities_per_1k") or {}
    ad = a.get("densities_per_1k") or {}
    missing = [f"stance.{k}" for k in _STANCE_SUB if k not in sd]
    missing += [f"agency.{k}" for k in _AGENCY_SUB if k not in ad]
    if missing:
        raise ContractError(
            "reused audit output schema drifted; missing signal keys: %r "
            "(update _STANCE_SUB/_AGENCY_SUB or the audit regressed)" % missing)
    vec: dict[str, Any] = {f"stance.{k}": sd[k] for k in _STANCE_SUB}
    vec["stance.hedge_booster_ratio"] = s.get("hedge_booster_ratio")
    vec["stance.entropy_bits"] = s.get("stance_entropy_bits")
    vec.update({f"agency.{k}": ad[k] for k in _AGENCY_SUB})
    vec["agency.entity_to_action_ratio"] = a.get("entity_to_action_ratio")
    mc = mean_concreteness(text)
    if mc is not None:
        vec["abstraction.mean_concreteness"] = mc
    n_words = s.get("n_words") or _n_words(text)
    vec.update({f"agd.{k}": v for k, v in agd_markers(text, n_words).items()})
    vec["_n_words"] = n_words
    return vec


# ---------------------------------------------------------------- claim license
_SHARED_LIMITS = (
    "Any verdict about who or what wrote a text, about AI use, or about whether an "
    "argument is sound. The markers are English word patterns counted out of context: "
    "`since`, `for`, `so` and `still` are counted whether or not they do argumentative "
    "work. No paragraph role or discourse mode is labelled."
)


def _profile_license(prof: dict[str, Any]) -> ClaimLicense:
    return ClaimLicense(
        task_surface=TASK_SURFACE,
        licenses=(
            "A description of how often stance, abstraction and argument-marker patterns "
            "occur in the documents counted here: mean, spread, median and p10-p90 band "
            "per signal."
        ),
        does_not_license=(
            _SHARED_LIMITS + " The bands describe this corpus. They are not norms for its "
            "register, and a text outside a band is not thereby anomalous."
        ),
        comparison_set={
            "n_docs": prof["n_docs"], "n_skipped": prof["n_skipped"],
            "min_words": prof["min_words"],
        },
        additional_caveats=[
            "Each document counts once, whatever its length.",
            "With few documents the spread and bands mostly reflect which ones were chosen.",
        ],
    )


def _compare_license(cmp: dict[str, Any]) -> ClaimLicense:
    return ClaimLicense(
        task_surface=TASK_SURFACE,
        licenses=(
            "A description of how far each signal's per-document values separate these two "
            "collections: Cliff's delta (rank-based, primary) and Cohen's d (secondary)."
        ),
        does_not_license=(
            _SHARED_LIMITS + " A separation does not say why the collections differ. Topic, "
            "register, period, length and authorship can each produce one, and the result "
            "does not classify a single document."
        ),
        comparison_set={
            "n_A": cmp["n_A"], "n_B": cmp["n_B"], "min_words": cmp["min_words"],
        },
        additional_caveats=[
            "Many signals are compared at once with no significance test or correction, so "
            "some large deltas are expected by chance, especially in small collections.",
            "A signal with fewer than two values in either collection is left out.",
            "Cohen's d is undefined when a signal does not vary inside either "
            "collection. The table then prints 0.0, which does not mean the collections "
            "match: read Cliff's delta and the two means instead.",
        ],
    )


# ---------------------------------------------------------------- corpus walk + aggregate
def iter_docs(root: Path, min_words: int = MIN_WORDS) -> tuple[list[tuple[Path, str]], int]:
    """Recursive walk of *.txt / *.md under root, above the substantiality floor."""
    docs: list[tuple[Path, str]] = []
    skipped = 0
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in (".txt", ".md"):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            skipped += 1
            continue
        if _n_words(text) < min_words:
            skipped += 1
            continue
        docs.append((p, text))
    return docs, skipped


def _column(vecs: list[dict[str, Any]], key: str) -> list[float]:
    return [v[key] for v in vecs if v.get(key) is not None]


def profile_corpus(root: Path, min_words: int = MIN_WORDS) -> dict[str, Any]:
    docs, skipped = iter_docs(root, min_words)
    vecs = [argmove_vector(t) for _, t in docs]
    keys = sorted({k for v in vecs for k in v if not k.startswith("_") and v[k] is not None})
    signals: dict[str, Any] = {}
    for k in keys:
        col = _column(vecs, k)
        if len(col) < 1:
            continue
        mean = statistics.fmean(col)
        sd = statistics.pstdev(col) if len(col) > 1 else 0.0
        # "inclusive" keeps the band inside the observed values; the default
        # "exclusive" method extrapolates past them on small corpora.
        qs = statistics.quantiles(col, n=10, method="inclusive") if len(col) >= 2 else None
        signals[k] = {
            "mean": round(mean, 4), "sd": round(sd, 4),
            "cv": round(sd / mean, 4) if mean else None,
            "median": round(statistics.median(col), 4),
            "band_p10_p90": [round(qs[0], 4), round(qs[-1], 4)] if qs else None,
            "n": len(col),
        }
    prof = {
        "tool": "argmove_profile", "version": SCRIPT_VERSION,
        "corpus": str(root), "n_docs": len(docs), "n_skipped": skipped,
        "min_words": min_words,
        "calibration_status": "empirically_oriented",  # operator corpus baseline (NOT calibrated)
        "signals": signals,
    }
    prof["claim_license"] = _profile_license(prof).to_dict()
    return prof


# ---------------------------------------------------------------- compare (the separation test)
def cliffs_delta(a: list[float], b: list[float]) -> float:
    """Cliff's delta in [-1, 1]: rank-based, robust to skew/non-normality (the primary
    separation stat). >0 means A tends to exceed B."""
    if not a or not b:
        return 0.0
    bs = sorted(b)
    nb = len(bs)
    a_gt_b = a_lt_b = 0
    for x in a:
        a_gt_b += bisect.bisect_left(bs, x)        # #(b < x)
        a_lt_b += nb - bisect.bisect_right(bs, x)  # #(b > x)
    return round((a_gt_b - a_lt_b) / (len(a) * nb), 3)


def cohens_d(a: list[float], b: list[float]) -> float:
    """Cohen's d (secondary; assumes roughly normal/equal-variance — reported alongside d)."""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    pooled = math.sqrt(((len(a) - 1) * statistics.variance(a)
                        + (len(b) - 1) * statistics.variance(b)) / (len(a) + len(b) - 2))
    return round((statistics.fmean(a) - statistics.fmean(b)) / pooled, 3) if pooled else 0.0


def compare_corpora(root_a: Path, root_b: Path, min_words: int = MIN_WORDS) -> dict[str, Any]:
    da, _ = iter_docs(root_a, min_words)
    db, _ = iter_docs(root_b, min_words)
    va = [argmove_vector(t) for _, t in da]
    vb = [argmove_vector(t) for _, t in db]
    keys = sorted({k for v in va + vb for k in v if not k.startswith("_")})
    rows = []
    for k in keys:
        ca, cb = _column(va, k), _column(vb, k)
        if len(ca) < 2 or len(cb) < 2:
            continue
        rows.append({
            "signal": k, "cliffs_delta": cliffs_delta(ca, cb), "cohens_d": cohens_d(ca, cb),
            "mean_A": round(statistics.fmean(ca), 4), "mean_B": round(statistics.fmean(cb), 4),
        })
    rows.sort(key=lambda r: -abs(r["cliffs_delta"]))
    result = {
        "tool": "argmove_profile", "version": SCRIPT_VERSION, "mode": "compare",
        "A": str(root_a), "B": str(root_b), "n_A": len(da), "n_B": len(db),
        "min_words": min_words,
        "note": ("Cliff's delta is the primary (rank-based) separation stat; |delta| >= ~0.33 "
                 "is a medium+ separation. A single-author pre/post-AI split confounds AI with "
                 "topic/time drift — read those deltas as suggestive, not definitive."),
        "signals": rows,
    }
    result["claim_license"] = _compare_license(result).to_dict()
    return result


# ---------------------------------------------------------------- render
def render_profile_md(prof: dict[str, Any]) -> str:
    out = [f"# argmove profile — {prof['corpus']}",
           f"docs: {prof['n_docs']} (skipped {prof['n_skipped']}, floor {prof['min_words']}w) · "
           f"status: {prof['calibration_status']}", "",
           "| signal | mean | sd | cv | median | p10–p90 | n |",
           "|---|---|---|---|---|---|---|"]
    for k, v in prof["signals"].items():
        band = f"{v['band_p10_p90'][0]}–{v['band_p10_p90'][1]}" if v["band_p10_p90"] else "—"
        out.append(f"| {k} | {v['mean']} | {v['sd']} | {v['cv']} | {v['median']} | {band} | {v['n']} |")
    out += ["", _profile_license(prof).render_block()]
    return "\n".join(out)


def render_compare_md(cmp: dict[str, Any]) -> str:
    out = [f"# argmove compare — A={cmp['A']} (n={cmp['n_A']}) vs B={cmp['B']} (n={cmp['n_B']})",
           f"_{cmp['note']}_", "",
           "| signal | Cliff's δ | Cohen's d | mean A | mean B |",
           "|---|---|---|---|---|"]
    for r in cmp["signals"]:
        out.append(f"| {r['signal']} | {r['cliffs_delta']} | {r['cohens_d']} | "
                   f"{r['mean_A']} | {r['mean_B']} |")
    out += ["", _compare_license(cmp).render_block()]
    return "\n".join(out)


# ---------------------------------------------------------------- self-test
# Probe table for the self-test's concreteness-ordering check. INVENTED
# words and ratings (spec: no upstream rating row is copied into the repo),
# fed through the documented `data_path` seam so the check is deterministic
# and never depends on -- or fails because of -- a user's acquired dataset.
_SELF_TEST_CONCRETENESS_CSV = (
    "word,is_bigram,conc_mean,conc_sd,unknown_count,total_raters,"
    "percent_known,subtlex_freq\n"
    "plimber,0,4.80,0.30,0,30,1.000000,2400\n"
    "gralnet,0,4.60,1.10,0,28,1.000000,250\n"
    "korvane,0,4.40,0.95,0,28,1.000000,310\n"
    "drennock,0,4.20,0.90,0,28,1.000000,120\n"
    "themblish,0,1.55,1.05,2,30,0.933333,420\n"
    "vurnish,0,1.70,1.25,0,29,1.000000,180\n"
    "sprellik,0,1.90,1.15,0,29,1.000000,160\n"
    "brastine,0,2.20,1.30,0,29,1.000000,130\n"
)


def run_self_test() -> int:
    import tempfile
    import shutil
    rc = {"v": 0}

    def chk(name: str, cond: bool) -> None:
        print(f"  {name}: {'OK' if cond else 'FAIL'}")
        if not cond:
            rc["v"] = 1

    # 1) AGD marker counts on crafted text
    m = agd_markers("Although it rains we go. Therefore we stay, because of the reasons. "
                    "Of course, as everyone knows, this is fine.")
    chk("agd_discounting_counts", m["discounting_per_1k"] > 0)          # "although"
    chk("agd_argmarker_counts", m["argument_marker_per_1k"] > 0)         # therefore + because
    chk("agd_abusive_assuring_counts", m["abusive_assuring_per_1k"] > 0)  # of course / everyone knows
    chk("agd_zero_clean", agd_markers("The cat sat on the warm stone wall in the bright sun.")
        ["abusive_assuring_per_1k"] == 0.0)

    # 2) Concreteness ordering. The self-test asserts this against its OWN
    # invented probe table through the documented `data_path` seam, never
    # against a user's acquired dataset: whether the user's copy happens to
    # contain the probe words, or which ratings it gives them, is not a
    # property of this code, and a self-check that a user's data can fail is
    # a false alarm generator. The user's file is reported, not asserted on.
    with tempfile.TemporaryDirectory() as probe_dir:
        probe = Path(probe_dir) / "concreteness_probe.csv"
        probe.write_text(_SELF_TEST_CONCRETENESS_CSV, encoding="utf-8")
        concrete = mean_concreteness(
            "plimber gralnet korvane drennock", data_path=probe,
        )
        abstract = mean_concreteness(
            "themblish vurnish sprellik brastine", data_path=probe,
        )
        chk("concreteness_order",
            concrete is not None and abstract is not None
            and concrete > abstract)
    print(
        "  concreteness_data: "
        + ("installed (optional; not asserted on)"
           if concreteness.is_available() else "not installed (optional)")
    )

    # 3) vector contract + shape
    vec = argmove_vector("This clearly works, but it might be somewhat wrong. Studies show "
                         "the implementation indicates progress, although most experts agree it "
                         "is, of course, obviously correct. Therefore we proceed, because reasons.")
    chk("vector_has_stance", "stance.hedge" in vec and "stance.booster" in vec)
    chk("vector_has_agency", "agency.nominalization_per_1k" in vec)
    chk("vector_has_agd", "agd.discounting_per_1k" in vec and "agd.abusive_assuring_per_1k" in vec)

    # 4) profile + compare on synthetic corpora (hedge-heavy A vs booster/assuring-heavy B)
    d = tempfile.mkdtemp()
    try:
        hedge = (Path(d) / "hedge"); hedge.mkdir()
        boost = (Path(d) / "boost"); boost.mkdir()
        hedge_doc = ("It seems somewhat possible that the result may, to some extent, hold. "
                     "Arguably, in some sense, the finding could perhaps be roughly right, more "
                     "or less, though one cannot be sure. It might, kind of, depend. " * 3)
        boost_doc = ("Obviously this is correct. Of course, as everyone knows, it is undeniably "
                     "true. Clearly, without question, the result is definitely right. Needless "
                     "to say, it goes without saying that this is certainly the case. " * 3)
        for i in range(4):
            (hedge / f"h{i}.txt").write_text(hedge_doc, encoding="utf-8")
            (boost / f"b{i}.txt").write_text(boost_doc, encoding="utf-8")
        prof = profile_corpus(hedge, min_words=30)
        chk("profile_runs", prof["n_docs"] == 4 and "stance.hedge" in prof["signals"])
        cmp = compare_corpora(hedge, boost, min_words=30)
        by = {r["signal"]: r for r in cmp["signals"]}
        chk("compare_hedge_separates", by.get("stance.hedge", {}).get("cliffs_delta", 0) > 0.5)
        chk("compare_assuring_separates",
            by.get("agd.abusive_assuring_per_1k", {}).get("cliffs_delta", 0) < -0.5)
    finally:
        shutil.rmtree(d, ignore_errors=True)

    print("Self-test: PASS" if rc["v"] == 0 else "Self-test: FAIL")
    return rc["v"]


# ---------------------------------------------------------------- CLI
def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    ap = argparse.ArgumentParser(description="ArgScope deterministic argument-move baseline (B3/B4 + AGD).")
    ap.add_argument("corpus", nargs="?", help="corpus dir to profile")
    ap.add_argument("--compare", nargs=2, metavar=("DIR_A", "DIR_B"), help="separation test between two corpora")
    ap.add_argument("--min-words", type=int, default=MIN_WORDS)
    ap.add_argument("--json", metavar="OUT", help="write JSON to OUT (default: stdout)")
    ap.add_argument("--md", action="store_true", help="also print a markdown table to stderr")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args(argv)

    if args.self_test:
        return run_self_test()
    if args.compare:
        result = compare_corpora(Path(args.compare[0]), Path(args.compare[1]), args.min_words)
        md = render_compare_md(result)
    elif args.corpus:
        result = profile_corpus(Path(args.corpus), args.min_words)
        md = render_profile_md(result)
    else:
        ap.print_help()
        return 2

    payload = json.dumps(result, indent=2, default=str)
    if args.json:
        Path(args.json).write_text(payload, encoding="utf-8")
        print(f"argmove_profile: wrote {args.json}")
    else:
        print(payload)
    if args.md:
        print(md, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
