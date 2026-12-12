"""The offline guide must track public dispositions and work through file URLs."""
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools"))
import build_handbook as book


def test_public_inventory_rejects_both_directions_of_drift(tmp_path):
    manifest = {"entries": [
        {"id": "new_measure", "handoff": "experimental", "status": "todo"},
        {"id": "private", "handoff": "internal"},
        {"id": "acquire_corpus_template", "handoff": "none"},
    ]}
    cards = book.public_cards(manifest)
    file = tmp_path / "retired.md"
    file.write_text("An obsolete entry")
    _, errors = book.inventory(cards, [tmp_path])
    assert any("new_measure" in error for error in errors)
    assert any("retired" in error for error in errors)
    file.rename(tmp_path / "new_measure.md")
    assert not book.inventory(cards, [tmp_path])[1]


class Page(HTMLParser):
    def __init__(self, file):
        super().__init__()
        self.ids = set()
        self.links = []
        self.feed(book.read(file))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        assert "style" not in attrs, "Inline styles are blocked when reading the offline bundle"
        if "id" in attrs:
            assert attrs["id"] not in self.ids
            self.ids.add(attrs["id"])
        for attr in ("href", "src"):
            if attr in attrs:
                self.links.append(attrs[attr])


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    pytest.importorskip("mistune")
    folder = tmp_path_factory.mktemp("offline") / "handbook"
    command = [sys.executable, str(ROOT / "tools/build_handbook.py"), "--output", str(folder)]
    subprocess.run(command, check=True)
    return folder, command


def test_local_links_and_claims(bundle):
    folder, _ = bundle
    pages = {p.name: Page(p) for p in folder.glob("*.html")}
    for name, page in pages.items():
        for url in page.links:
            filename, _, fragment = url.partition("#")
            assert (folder / filename).is_file(), (name, url)
            if fragment:
                assert unquote(fragment) in pages[filename].ids, (name, url)
    for path in (book.SOURCE / "evidence").glob("*.json"):
        data = json.loads(book.read(path))
        page = book.read(folder / (path.stem + ".html"))
        assert book.block(data["claim_license"]) in page
    for path in (book.PILOT / "examples").glob("*.json"):
        if "illustrative" not in path.name:
            data = json.loads(book.read(path))
            assert book.block(data["claim_license"]) in book.read(folder / (data["tool"] + ".html"))


def test_detects_stale_output(bundle, tmp_path):
    original, command = bundle
    copy = tmp_path / "book"
    shutil.copytree(original, copy)
    check = [*command[:-1], str(copy), "--check"]
    subprocess.run(check, check=True)
    (copy / "signals.html").write_text("stale")
    assert subprocess.run(check).returncode != 0


def test_file_browsing_and_search(bundle):
    browser_api = pytest.importorskip("playwright.sync_api")
    executable = os.environ.get("HANDBOOK_CHROMIUM") or shutil.which("chromium-headless-shell")
    if not executable:
        pytest.skip("local Chromium required")
    folder, _ = bundle
    with browser_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable)
        page = browser.new_page(offline=True)
        page.set_default_timeout(4000)
        requests = []
        page.on("request", lambda req: requests.append(req.url))
        page.goto((folder / "index.html").as_uri())
        page.get_by_role("link", name="How to read any result").click()
        page.get_by_role("link", name="punctuation measure").click()
        assert page.locator("#punctuation_cadence_audit").is_visible()
        page.goto((folder / "index.html").as_uri())
        query = page.get_by_role("searchbox")
        for term, key in [("LuAR", "voice_fingerprint"), ("rhythm of interruption", "punctuation_cadence_audit"),
                          ("variance_audit", "variance_audit"), ("tier4.surprisal.mean", "surprisal_audit")]:
            query.fill(term)
            assert page.locator(f'#matches a[href$="#{key}"]').is_visible()
        page.get_by_role("link", name="tier4.surprisal.mean", exact=True).click()
        assert page.locator(":target").get_attribute("id") == "tier4.surprisal.mean"
        assert all(url.startswith("file:") for url in requests)
        browser.close()
