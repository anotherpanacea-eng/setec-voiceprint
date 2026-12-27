"""Inline Markdown links as both link audits read them."""

from __future__ import annotations

import time

import pytest

import document_layout_audit as layout
import reference_ecology_audit as ecology
from setec.core.markdown_links import split_links


@pytest.mark.parametrize("text, destination", (
    ("[one]((draft).md)", "(draft).md"),
    ("[one](https://example.org/foo(bar(baz)))", "https://example.org/foo(bar(baz))"),
    (r"[one](https://example.test/a\(b)", r"https://example.test/a\(b"),
    ('[one](page.html "a (short) title")', "page.html"),
    ("[one](<my page.html> 'title')", "my page.html"),
    ("[one](page.html see here)", "page.html"),
    ("[one](https://example.org/a(b)", "https://example.org/a(b"),
    ("[one](https://example.org/a(b) and (later)", "https://example.org/a(b"),
    (r"[a \] b](page.html)", "page.html"),
    ("[![alt](img.png)](page.html)", "page.html"),
    ("[ [one](page.html)", "page.html"),
    ("[todo](unfinished [one](page.html)", "page.html"),
    ("[todo](unfinished\n\n[one](page.html)", "page.html"),
    ("[todo](unfinished\r\n \r\n[one](page.html)", "page.html"),
    *((f"[one]({'a' * n})", "a" * n) for n in (2047, 2048, 9000)),
    (f"[one](<{'a' * 9000}> 'title')", "a" * 9000),
))
def test_one_link(text, destination):
    assert split_links(f"See {text} there")[0] == [destination]
    links = layout.audit_layout(text)["links"]
    assert (links["markdown"], links["bare_urls"]) == (1, 0)
    links = ecology.audit_references(text)["links"]
    assert (links["markdown"], links["bare_urls"]) == (1, 0)


@pytest.mark.parametrize("text, bare", (
    ("[one]()", 0),
    ("[one] (page.html)", 0),
    ("[one](https://example.org/unfinished", 1),
))
def test_not_a_link(text, bare):
    for links in (layout.audit_layout(text)["links"], ecology.audit_references(text)["links"]):
        assert (links["markdown"], links["bare_urls"]) == (0, bare)


@pytest.mark.parametrize("text", (
    "[x](a" + " " * 40_000 + "b",
    "[x](a " * 10_000,
    "[x](a(" * 5_000,
    "[x](a \"" * 10_000,
    "[" * 60_000,
    "[" * 5_000 + "](a" * 5_000,
    "[x](<a" * 10_000,
    "[x](a\n\n" * 10_000,
    "[x](" + "a" * 200_000,
), ids=("spaces", "titles", "parentheses", "quotes", "brackets", "nested", "angles",
        "paragraphs", "long"))
def test_unfinished_links_are_read_quickly(text):
    # Milliseconds to a second or two here; the old pattern needed minutes.
    start = time.perf_counter()
    split_links(text)
    assert time.perf_counter() - start < 20
