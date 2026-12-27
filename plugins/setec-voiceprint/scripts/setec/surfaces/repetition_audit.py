#!/usr/bin/env python3
"""
repetition_audit.py
Vocabulary repetition diagnostic.

Surfaces words a writer is using more than expected against their own
baseline, plus within-text clustering. Designed to support the
vocabulary-restoration revision pass when Layer A flags lexical
compression (MATTR / MTLD against personal baseline).

Usage:
    python3 repetition_audit.py TARGET.md --baseline-dir BASELINE_DIR
    python3 repetition_audit.py TARGET.md --baseline-dir BASELINE_DIR --top 50
    python3 repetition_audit.py TARGET.md --baseline-dir BASELINE_DIR \\
        --anchors anchors.txt --json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from setec.paths import scripts_dir

SCRIPT_DIR = scripts_dir()

from setec.contract.claim_license import ClaimLicense  # type: ignore
from setec.contract.output_schema import build_baseline_metadata, build_output  # type: ignore
from setec.core.script_console import enable_utf8_stdio

# Common English function words (excluded by default; not vocabulary-restoration targets)
DEFAULT_FUNCTION_WORDS = {
    "a", "about", "above", "after", "again", "against", "all", "am", "an",
    "and", "any", "are", "as", "at", "back", "be", "because", "been",
    "before", "being", "below", "between", "both", "but", "by", "came",
    "can", "come", "could", "did", "do", "does", "doing", "done", "down",
    "during", "each", "even", "every", "few", "for", "from", "further",
    "get", "go", "got", "had", "has", "have", "having", "he", "her",
    "here", "hers", "herself", "him", "himself", "his", "how", "i", "if",
    "in", "into", "is", "it", "its", "itself", "just", "know", "like",
    "made", "make", "many", "me", "might", "mine", "more", "most", "must",
    "my", "myself", "no", "nor", "not", "now", "of", "off", "on", "once",
    "one", "only", "or", "other", "ought", "our", "ours", "ourselves",
    "out", "over", "own", "right", "said", "same", "say", "says", "see",
    "she", "should", "so", "some", "such", "than", "that", "the", "their",
    "theirs", "them", "themselves", "then", "there", "these", "they",
    "this", "those", "through", "to", "too", "under", "until", "up",
    "upon", "us", "very", "was", "we", "well", "were", "what", "when",
    "where", "which", "while", "who", "whom", "whose", "why", "will",
    "with", "would", "yet", "you", "your", "yours", "yourself",
    "yourselves", "also", "ever", "still", "never", "always", "often",
    "much", "two", "three", "first", "second", "third", "last", "new",
    "old", "good", "fine", "okay", "yeah", "oh", "ah", "hm", "mm", "uh",
    "um", "yes", "nothing", "something", "someone", "anyone", "everyone",
    "everything", "anything", "way", "time", "day", "night", "year",
    "years", "thing", "things", "going", "gonna", "want", "wanted",
    "wanting", "wants", "need", "needed", "needs", "needing", "take",
    "took", "taken", "taking", "takes", "seem", "seemed", "seems",
    "seeming", "look", "looked", "looking", "looks", "feel", "felt",
    "feels", "feeling", "makes", "making", "sit", "sat", "sitting",
    "stood", "stand", "standing", "stands", "walked", "walks", "walking",
    "walk", "getting", "gets", "gave", "give", "giving", "gives", "kept",
    "keep", "keeping", "keeps", "let", "letting", "lets", "put",
    "putting", "puts", "told", "tell", "telling", "tells", "saying",
    "asked", "asks", "asking", "ask", "comes", "coming", "went", "goes",
    "turned", "turning", "turns", "turn", "moved", "moves", "moving",
    "move", "watched", "watching", "watches", "watch", "heard", "hears",
    "hearing", "hear", "saw", "seen", "sees", "seeing", "big", "small",
    "little", "long", "short", "high", "low", "real", "maybe",
}

# Precomposed letters (Latin, Greek, Cyrillic, ...) plus straight or curly
# apostrophes, read after NFC so decomposed accents stay in their word.
# Scripts with combining vowel signs still split, and unspaced scripts are
# not segmented. Tokens fold U+2019 to "'" (so "don’t" and "don't" are one
# word) and drop apostrophes at their ends (closing quotes). Anchors get the
# same folding.


# See variance_audit.TASK_SURFACE for the contract. Vocabulary
# repetition is a lexical-compression diagnostic; its findings can inform
# revision but the audit itself is diagnosis, not advice.
TASK_SURFACE = "smoothing_diagnosis"
TOOL_NAME = "repetition_audit"
SCRIPT_VERSION = "1.0"


def tokenize(text: str) -> list[str]:
    text = unicodedata.normalize("NFC", text)
    # Unicode \w also includes nondecimal numbers (such as superscripts and
    # fractions); use letters explicitly so they cannot join adjacent words.
    text = "".join(c if c.isalpha() or c in "'\u2019" else " " for c in text)
    words = (w.lower().replace("\u2019", "'").strip("'") for w in text.split())
    return [w for w in words if w]


def load_anchors(path: str | None) -> set[str]:
    if not path:
        return set()
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    text = unicodedata.normalize("NFC", text)
    return {w.strip().lower().replace("\u2019", "'") for w in re.split(r"[,\s]+", text) if w.strip()}


def cluster_max(tokens: list[str], target: str, window: int = 300) -> int:
    """Maximum occurrences of target in any sliding window of `window` tokens."""
    if not tokens:
        return 0
    indicators = [1 if w == target else 0 for w in tokens]
    if len(indicators) < window:
        return sum(indicators)
    cur = sum(indicators[:window])
    best = cur
    for i in range(window, len(indicators)):
        cur += indicators[i] - indicators[i - window]
        if cur > best:
            best = cur
    return best


class BaselineError(Exception):
    """Raised when the baseline corpus is unusable (missing, empty, contaminated).

    Lives in this module so both the single-document and manuscript-aggregate
    audits raise the same exception type and CLIs can handle it uniformly.
    """


def list_baseline_paths(baseline_dir: str | Path) -> list[Path]:
    """Return baseline corpus files (.txt + .md), excluding READMEs and dotfiles."""
    base = Path(baseline_dir)
    paths = sorted(base.glob("*.txt")) + sorted(base.glob("*.md"))
    return [
        p for p in paths
        if not p.name.lower().startswith("readme")
        and not p.name.startswith(".")
    ]


def load_baseline_counts(
    baseline_paths: list[Path],
) -> tuple[Counter, int, list[Path], list[Path]]:
    """Tokenize baseline files once.

    Returns ``(counts, n_tokens, loaded, skipped)``. ``loaded`` lists the
    paths that contributed tokens; ``skipped`` lists paths that could not
    be read. Silent shrinkage is dangerous for a calibration tool: a
    skipped file means words it would have contributed to the baseline
    are absent, inflating their target ratios. Callers are expected to
    surface ``skipped`` (typically via stderr) and may treat empty
    ``loaded`` as a hard error.
    """
    base_tokens: list[str] = []
    loaded: list[Path] = []
    skipped: list[Path] = []
    for p in baseline_paths:
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            skipped.append(p)
            continue
        base_tokens.extend(tokenize(text))
        loaded.append(p)
    return Counter(base_tokens), len(base_tokens), loaded, skipped


def score_against_baseline_counts(
    target_text: str,
    base_counts: Counter,
    base_n: int,
    *,
    function_words: set[str],
    anchor_words: set[str],
    min_count: int = 3,
    min_word_len: int = 4,
    cluster_window: int = 300,
    smoothing: float = 0.05,
    per: float = 1000.0,
    min_ratio: float = 1.0,
) -> tuple[list[dict], int]:
    """Score one target text against precomputed baseline counts.

    Returns ``(candidates, n_target_tokens)``. Only words with
    ``ratio >= min_ratio`` are returned: this is the over-representation
    filter that the docstring of the parent audit always promised.
    Without it, words that are *less* common in the target than in the
    baseline still leak into the candidate list and downstream
    aggregators may treat them as habit-vocabulary candidates.
    """
    target_tokens = tokenize(target_text)
    target_n = len(target_tokens)
    if target_n == 0:
        return [], 0
    target_counts = Counter(target_tokens)

    skip = function_words | anchor_words
    candidates: list[dict] = []
    for word, c in target_counts.items():
        # An anchor or function word also covers its possessive ("mark's").
        if word in skip or word.removesuffix("'s") in skip:
            continue
        if len(word) < min_word_len:
            continue
        if c < min_count:
            continue
        target_freq = (c / target_n) * per
        base_freq = (base_counts.get(word, 0) / max(base_n, 1)) * per
        smoothed_base = max(base_freq, smoothing)
        ratio = target_freq / smoothed_base
        if ratio < min_ratio:
            continue
        cmax = cluster_max(target_tokens, word, cluster_window)
        candidates.append({
            "word": word,
            "count": c,
            "per_1000": round(target_freq, 3),
            "baseline_per_1000": round(base_freq, 3),
            "ratio": round(ratio, 1),
            "cluster_max": cmax,
            "cluster_window": cluster_window,
        })
    candidates.sort(key=lambda x: (x["ratio"], x["count"]), reverse=True)
    return candidates, target_n


def find_repetitions(
    target_text: str,
    baseline_paths: list[Path],
    *,
    function_words: set[str],
    anchor_words: set[str],
    min_count: int = 3,
    min_word_len: int = 4,
    cluster_window: int = 300,
    smoothing: float = 0.05,
    per: float = 1000.0,
    min_ratio: float = 1.0,
) -> list[dict]:
    """Find words over-represented in target vs. baseline corpus.

    Thin wrapper around ``load_baseline_counts`` and
    ``score_against_baseline_counts`` so the manuscript-aggregate audit
    can share the scoring path. Default ``min_ratio`` of 1.0 enforces
    the over-representation contract; pass ``min_ratio=0.0`` for the
    legacy "all candidates" behavior.

    Raises ``BaselineError`` if the baseline yields zero tokens.
    Library callers that need per-file load metadata (the list of
    skipped or loaded paths) should call ``load_baseline_counts``
    directly and pass the result to ``score_against_baseline_counts``.
    """
    base_counts, base_n, _loaded, _skipped = load_baseline_counts(
        baseline_paths
    )
    if base_n == 0:
        raise BaselineError(
            "Baseline yielded zero tokens. Verify the contents of the "
            "supplied baseline paths."
        )
    candidates, _ = score_against_baseline_counts(
        target_text, base_counts, base_n,
        function_words=function_words,
        anchor_words=anchor_words,
        min_count=min_count,
        min_word_len=min_word_len,
        cluster_window=cluster_window,
        smoothing=smoothing,
        per=per,
        min_ratio=min_ratio,
    )
    return candidates


def render_report(
    candidates: list[dict],
    target_label: str,
    target_words: int,
    top_n: int,
) -> str:
    lines = []
    lines.append(f"# Vocabulary Repetition Audit: {target_label}")
    lines.append("")
    lines.append(f"**Task surface:** `{TASK_SURFACE}`")
    lines.append(f"**Target word count:** {target_words}")
    lines.append(f"**Candidates surfaced:** {len(candidates)} (showing top {top_n})")
    lines.append("")
    lines.append("## Words over-represented vs. baseline")
    lines.append("")
    lines.append(
        "Higher `ratio` = more over-represented relative to baseline. "
        "Higher `cluster_max` = more occurrences in a single sliding window. "
        "Words appearing in both lists are the strongest candidates for varying."
    )
    lines.append("")
    lines.append("| word | count | per_1k | base_per_1k | ratio | cluster_max |")
    lines.append("|---|---|---|---|---|---|")
    for c in candidates[:top_n]:
        lines.append(
            f"| {c['word']} | {c['count']} | {c['per_1000']} | "
            f"{c['baseline_per_1000']} | {c['ratio']:.1f} | {c['cluster_max']} |"
        )
    lines.append("")

    # Cluster-sorted view
    cluster_sorted = sorted(candidates, key=lambda x: x["cluster_max"], reverse=True)
    cluster_window = candidates[0]["cluster_window"] if candidates else 300
    clustered = [c for c in cluster_sorted if c["cluster_max"] >= 3][:15]
    if clustered:
        lines.append(f"## Words clustering within a {cluster_window}-token window")
        lines.append("")
        lines.append("Words that recur within a single passage rather than spread evenly. "
                     "Strongest candidates for varying within local context.")
        lines.append("")
        lines.append("| word | cluster_max | total_count | ratio |")
        lines.append("|---|---|---|---|")
        for c in clustered:
            lines.append(
                f"| {c['word']} | {c['cluster_max']} | {c['count']} | {c['ratio']:.1f} |"
            )
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    enable_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Surface vocabulary over-representation and clustering vs. a baseline."
    )
    parser.add_argument("target", help="Target text file (.md or .txt).")
    parser.add_argument(
        "--baseline-dir",
        required=True,
        help="Baseline corpus directory (.txt or .md files)."
    )
    parser.add_argument("--top", type=int, default=30,
                        help="How many candidates to display (default 30).")
    parser.add_argument("--min-count", type=int, default=3,
                        help="Minimum occurrences in target for a word to be considered.")
    parser.add_argument("--min-word-len", type=int, default=4,
                        help="Minimum word length to consider (default 4; skips short words).")
    parser.add_argument("--cluster-window", type=int, default=300,
                        help="Token window for clustering check (default 300).")
    parser.add_argument("--min-ratio", type=float, default=1.0,
                        help="Minimum target/baseline ratio for a word to "
                             "count as over-represented (default 1.0). "
                             "Pass 0 for legacy all-candidates behavior.")
    parser.add_argument(
        "--anchors",
        help="Path to a file listing project-anchor words to exclude (one per line "
             "or whitespace/comma-separated). Use this for character names, "
             "scene-anchored objects, etc."
    )
    parser.add_argument("--json", action="store_true", help="Output JSON.")
    parser.add_argument("--out", help="Write output to file instead of stdout.")
    parser.add_argument(
        "--include-function-words", action="store_true",
        help="Don't filter common function words (rarely useful)."
    )
    args = parser.parse_args()

    target_path = Path(args.target)
    target_text = target_path.read_text(encoding="utf-8", errors="ignore")
    target_words = len(tokenize(target_text))

    baseline_paths = list_baseline_paths(args.baseline_dir)
    if not baseline_paths:
        print(f"No .txt or .md files in {args.baseline_dir}", file=sys.stderr)
        return 1

    function_words = set() if args.include_function_words else DEFAULT_FUNCTION_WORDS
    anchor_words = load_anchors(args.anchors)

    base_counts, base_n, loaded, skipped = load_baseline_counts(baseline_paths)
    if skipped:
        # Loud notice: a skipped file means words it would have
        # contributed to the baseline are absent, which inflates the
        # target's ratios. Calibration silence is dangerous here.
        print(
            "Warning: could not read baseline files: "
            + ", ".join(p.name for p in skipped)
            + ". Their tokens are absent from the baseline; ratios may "
              "be inflated.",
            file=sys.stderr,
        )
    if base_n == 0:
        print(
            "Baseline yielded zero tokens after reading. Check the "
            "contents of --baseline-dir.",
            file=sys.stderr,
        )
        return 1

    candidates, _ = score_against_baseline_counts(
        target_text, base_counts, base_n,
        function_words=function_words,
        anchor_words=anchor_words,
        min_count=args.min_count,
        min_word_len=args.min_word_len,
        cluster_window=args.cluster_window,
        min_ratio=args.min_ratio,
    )

    if args.json:
        envelope = build_audit_payload(
            target_path=target_path,
            target_words=target_words,
            candidates=candidates,
            baseline_files_loaded=loaded,
            baseline_files_skipped=skipped,
            baseline_tokens=base_n,
        )
        output = json.dumps(envelope, indent=2)
    else:
        output = render_report(candidates, target_path.name, target_words, args.top)

    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
        print(f"Written to {args.out}", file=sys.stderr)
    else:
        print(output)
    return 0


def _claim_license(
    *,
    target_words: int,
    baseline_tokens: int,
    n_candidates: int,
) -> ClaimLicense:
    return ClaimLicense(
        task_surface=TASK_SURFACE,
        licenses=(
            "Vocabulary over-representation report against an "
            "external baseline corpus. Names words whose density in "
            "the target exceeds the baseline by the configured ratio, "
            "filtered for minimum count and cluster-window evidence."
        ),
        does_not_license=(
            "An authorship verdict. Habit-vocabulary and over-"
            "representation can come from topic, register, genre "
            "convention, character names, setting props, or "
            "deliberate craft choice. The audit makes habit-words "
            "visible; the writer decides whether each is earned."
        ),
        comparison_set={
            "target_words": target_words,
            "baseline_tokens": baseline_tokens,
            "n_candidates": n_candidates,
        },
        additional_caveats=[
            "Baseline coverage matters. A small or topic-mismatched "
            "baseline inflates the target's ratios; a "
            "register-matched baseline is the right comparison set.",
            "Skipped baseline files mean their tokens are absent — "
            "inflates ratios. The script logs skipped files to "
            "stderr; the warnings field carries the count.",
        ],
    )


def build_audit_payload(
    *,
    target_path: Path | str,
    target_words: int,
    candidates: list,
    baseline_files_loaded: list,
    baseline_files_skipped: list,
    baseline_tokens: int,
) -> dict[str, Any]:
    """Wrap the repetition-audit output in the schema_version 1.0
    envelope per ``internal/SPEC_output_schema_unification.md``.
    """
    baseline_meta = build_baseline_metadata(
        n_files=len(baseline_files_loaded),
        words=int(baseline_tokens),
        files_loaded=[str(p) for p in baseline_files_loaded],
        files_skipped=[str(p) for p in baseline_files_skipped],
    )
    warnings: list[str] = []
    if baseline_files_skipped:
        warnings.append(
            f"{len(baseline_files_skipped)} baseline file(s) skipped; "
            "their tokens are absent from the baseline (ratios may be "
            "inflated)."
        )
    return build_output(
        task_surface=TASK_SURFACE,
        tool=TOOL_NAME,
        version=SCRIPT_VERSION,
        target_path=target_path,
        target_words=int(target_words),
        baseline=baseline_meta,
        results={"candidates": candidates},
        claim_license=_claim_license(
            target_words=target_words,
            baseline_tokens=baseline_tokens,
            n_candidates=len(candidates),
        ),
        warnings=warnings,
    )


if __name__ == "__main__":
    sys.exit(main())
