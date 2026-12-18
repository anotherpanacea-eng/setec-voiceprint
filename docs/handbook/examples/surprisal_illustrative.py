#!/usr/bin/env python3
"""Run the real surprisal_audit summary code on an ILLUSTRATIVE series.

SUPERSEDED for the handbook's worked example by the real TinyLlama run
(surprisal_tinyllama_austen_opening.json); kept so the entry's record of
the illustrative-to-real change can be reproduced.

This loads no language model. The per-word surprisal values below were
written by hand to show one possible pattern (a famous sentence that a
model may have met in training reads as predictable after its first few
words). They are not output from any model, and a real run scores model
tokens, not words, so its count and values would differ.

The script passes the hand-written values to ``audit_surprisal`` through
its documented ``score_fn`` hook, wraps the result in the standard
envelope, and writes it next to this file. The handbook entry
``entries/surprisal_audit.md`` and the VP-VID-1 explainer quote this output.

Usage (from the repo root)::

    python3 docs/handbook/examples/surprisal_illustrative.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "plugins" / "setec-voiceprint" / "scripts"))

import surprisal_audit as sa  # noqa: E402

# Jane Austen, Pride and Prejudice (1813), opening sentence.
# Project Gutenberg eBook #1342 (public domain), punctuation as in that text.
TEXT = (
    "It is a truth universally acknowledged, that a single man in "
    "possession of a good fortune must be in want of a wife."
)

# One hand-written value (bits) per word after the first. ILLUSTRATIVE ONLY.
# SUPERSEDED: this guessed that the first word goes unscored. The real
# TinyLlama run (surprisal_tinyllama_austen_opening.json) prepends a start
# token, scores "It" at 17.1 bits, and scores 27 tokens, not 23 words.
ILLUSTRATIVE_BITS = [
    ("is", 2.3), ("a", 2.0), ("truth", 7.4),
    ("universally", 5.2), ("acknowledged,", 0.9), ("that", 1.1),
    ("a", 0.8), ("single", 1.4), ("man", 0.6), ("in", 0.5),
    ("possession", 0.7), ("of", 0.2), ("a", 0.3), ("good", 0.4),
    ("fortune", 0.2), ("must", 0.6), ("be", 0.2), ("in", 0.3),
    ("want", 0.3), ("of", 0.1), ("a", 0.1), ("wife.", 0.2),
]
assert [w for w, _ in ILLUSTRATIVE_BITS] == TEXT.split()[1:]


def illustrative_score_fn(text: str, return_top_k: int = 0):
    """Stand-in scorer: returns the hand-written series, not a model's."""
    series = [bits for _, bits in ILLUSTRATIVE_BITS]
    if return_top_k <= 0:
        return series
    ranked = sorted(
        enumerate(ILLUSTRATIVE_BITS), key=lambda item: item[1][1], reverse=True,
    )[:return_top_k]
    # Same record shape as the real backend (1-indexed positions);
    # token_id is None because no tokenizer ran.
    top = [
        {"position": i + 1, "token_id": None, "token_text": word,
         "surprisal_bits": bits}
        for i, (word, bits) in ranked
    ]
    return series, top


def main() -> int:
    audit = sa.audit_surprisal(TEXT, score_fn=illustrative_score_fn, top_k=3)
    envelope = sa.build_audit_payload(audit, target_path="austen_opening.txt")
    envelope["_illustrative_note"] = (
        "ILLUSTRATIVE: the series is 22 hand-written values, one per word "
        "after the first; "
        "no language model was run. Summary statistics, band and license "
        "come from the real surprisal_audit code applied to those values."
    )
    out = HERE / "surprisal_illustrative_austen.json"
    out.write_text(
        json.dumps(envelope, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    summary = audit["summary"]
    print(f"wrote {out.name}")
    print(f"mean {summary['mean_surprisal_bits']:.3f} bits, "
          f"sd {summary['sd_surprisal_bits']:.3f} bits, "
          f"band {audit['band']['band']}, "
          f"too short for ACF: {summary['series_too_short_for_acf']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
