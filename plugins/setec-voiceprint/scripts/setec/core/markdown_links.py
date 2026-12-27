"""Inline Markdown links, taken out whole so that none is also read as a bare URL."""

from __future__ import annotations

import re

# No destination or title is followed further than this, so a file full of
# unfinished links still takes time in proportion to its length.
_REACH = 2048

# Escaped characters and brackets; everything else in a label is passed over.
_LABEL_MARK = re.compile(r"\\.|[\[\]]", re.DOTALL)
_ANGLED = re.compile(r"\s*<((?:[^<>\n\\]|\\.)*)>")
_SPACE = re.compile(r"\s*")
_PLAIN_PART = re.compile(r"[^\s()\\]+|\\[^\s]|[()\\]")
_CLOSE = re.compile(
    r"(?:\s+(?:\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|\((?:[^()\\]|\\.)*\)))?\s*\)", re.DOTALL
)
# Loose text where a title should be, as in `(page.html see here)`.
_LOOSE = re.compile(r"\s[^()]*\)")


def _target(text: str, start: int) -> tuple[str, int] | None:
    """The destination that begins after a link's `(`, and where the link ends."""
    limit = min(len(text), start + _REACH)
    angled = _ANGLED.match(text, start, limit)
    if angled:
        destination, end = angled[1], angled.end()
    else:
        first = end = _SPACE.match(text, start, limit).end()
        depth = 0
        while part := _PLAIN_PART.match(text, end, limit):
            if part[0] == ")" and depth == 0:
                break
            depth += (part[0] == "(") - (part[0] == ")")
            end = part.end()
        destination = text[first:end]
        if depth or not (_CLOSE.match(text, end, limit) or _LOOSE.match(text, end, limit)):
            # An unmatched `(`: the first `)` ends the link.
            end = text.find(")", first, limit)
            destination = "".join(text[first:end].split()[:1]) if end >= 0 else ""
    close = _CLOSE.match(text, end, limit) or _LOOSE.match(text, end, limit)
    return (destination, close.end()) if destination and close else None


def split_links(text: str) -> tuple[list[str], str]:
    """The destination of each inline link in `text`, and `text` without the links.

    An image used as a link, `[![alt](img.png)](page)`, is one link, to `page`.
    """
    links: list[tuple[int, int, str]] = []
    opened: list[int] = []
    position = 0
    while mark := _LABEL_MARK.search(text, position):
        position = mark.end()
        if mark[0] == "[":
            opened.append(mark.start())
        elif mark[0] == "]" and opened:
            start = opened.pop()
            if position - start > 2 and text.startswith("(", position):
                found = _target(text, position + 1)
                if found:
                    while links and links[-1][0] > start:
                        links.pop()  # inside this link's label
                    links.append((start, found[1], found[0]))
                    position = found[1]
    rest, end = [], 0
    for start, stop, _ in links:
        rest.append(text[end:start])
        end = stop
    rest.append(text[end:])
    return [destination for _, _, destination in links], " ".join(rest)
