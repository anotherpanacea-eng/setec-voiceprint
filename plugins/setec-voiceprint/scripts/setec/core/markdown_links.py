"""Inline Markdown links, matched whole so that none is also read as a bare URL."""

from __future__ import annotations

import re

# The label may hold one bracketed part, which covers an image used as a link:
# [![alt](img.png)](page). The destination may be in angle brackets, hold one
# pair of parentheses, or be followed by a title.
MD_LINK_RE = re.compile(
    r"\[(?:[^\[\]]|\[[^\[\]]*\])+\]"
    r"\(\s*(?:<(?P<angled>[^<>\n]*)>|(?P<plain>[^()<>\s]+(?:\([^()\s]*\)[^()\s]*)*))"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)|[^()]*))?\s*\)"
)


def link_destination(match: re.Match[str]) -> str:
    """The URL or path a matched link points at."""
    return match["angled"] if match["angled"] is not None else match["plain"]
