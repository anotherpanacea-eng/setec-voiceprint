"""Which phrases from an idiolect preservation list survive in a text.

Shared by the tools that read ``idiolect_detector`` reports, so they agree
on which phrases a revision kept.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

from setec.core.textprims import word_tokens_alpha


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


# A curly apostrophe before a contraction or possessive ending.
_CURLY_CONTRACTION = re.compile(
    r"(?<=[a-z])\u2019(?=(?:t|s|d|m|ll|re|ve)(?![a-z]))", re.IGNORECASE,
)


def _words(text: str) -> str:
    """The detector's own word tokens, joined and padded by single spaces.

    Curly apostrophes are read as straight ones, and quotation marks at the
    edge of a word are dropped, so "O\u2019Neil", "O'Neil" and "'O'Neil'"
    are the same word.
    """
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    tokens = (token.strip("'") for token in word_tokens_alpha(text))
    return f" {' '.join(token for token in tokens if token)} "


def _pattern(phrase_words: str) -> re.Pattern[str]:
    """Match a phrase on whole words only.

    The detector splits a word at a curly apostrophe, so it can list
    "don\u2019t" as "don t"; a space in a phrase may therefore stand for an
    apostrophe. A phrase may also stop at the split inside a curly
    contraction ("i don"), marked by a doubled apostrophe. It may not start
    or stop inside any other word: "neil" is not in "O'Neil".
    """
    body = "".join(
        r"(?: |'{1,2})" if ch == " " else r"'{1,2}" if ch == "'" else ch
        for ch in phrase_words.strip()
    )
    return re.compile(rf"(?:(?<= )|(?<=''))(?:{body})(?= |'')")


def split_by_survival(
    phrases: Sequence[str], text: str,
) -> tuple[list[str], list[str]]:
    """Return ``(survived, missing)`` by case-insensitive whole-phrase match."""
    text_words = _words(_CURLY_CONTRACTION.sub("''", text))
    text_lower = text.lower()
    survived: list[str] = []
    missing: list[str] = []
    for phrase in phrases:
        words = _words(phrase)
        if words.strip():
            found = _pattern(words).search(text_words) is not None
        else:
            # A phrase with no Latin letters has no words to compare.
            found = phrase.lower() in text_lower
        (survived if found else missing).append(phrase)
    return survived, missing
