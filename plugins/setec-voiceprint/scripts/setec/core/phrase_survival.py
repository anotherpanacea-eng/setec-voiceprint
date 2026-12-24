"""Which phrases from an idiolect preservation list survive in a text.

Shared by the tools that read ``idiolect_detector`` reports, so they agree
on which phrases a revision kept.
"""

from __future__ import annotations

import re
from typing import Any, Sequence


def preservation_phrases(items: Any) -> list[str]:
    """Read phrases from a preservation list. idiolect_detector writes one
    object per phrase; packets and older reports use plain strings."""
    phrases: list[str] = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict):
            item = item.get("phrase") or item.get("display")
        if isinstance(item, str) and item.strip():
            phrases.append(item)
    return phrases


def _words(text: str) -> str:
    """Lowercase words joined and padded by single spaces.

    idiolect_detector builds phrases from runs of letters and straight
    apostrophes, dropping everything between: "well-worn" becomes
    "well worn", "Article 42 applies" becomes "article applies", and a
    curly "don\\u2019t" becomes "don t". Keeping only letters on both sides
    reproduces that, and makes the two apostrophe styles and quotation
    marks compare equal.
    """
    return f" {' '.join(re.findall(r'[a-z]+', text.lower()))} "


def split_by_survival(
    phrases: Sequence[str], text: str,
) -> tuple[list[str], list[str]]:
    """Return ``(survived, missing)`` by case-insensitive whole-phrase match."""
    text_words = _words(text)
    text_lower = text.lower()
    survived: list[str] = []
    missing: list[str] = []
    for phrase in phrases:
        words = _words(phrase)
        # A phrase with no Latin letters has nothing to split on, so it is
        # compared as written.
        found = words in text_words if words.strip() else phrase.lower() in text_lower
        (survived if found else missing).append(phrase)
    return survived, missing
