"""The offline guide must track public dispositions and work through file URLs."""
from html import escape, unescape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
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


@pytest.fixture(scope="module")
def cards():
    return book.public_cards(book.load_manifest(book.PLUGIN / "capabilities.d"))


@pytest.mark.parametrize("key,field", [
    ("voice_distance", "arguments"),
    ("voice_distance", "claim_license.licenses"),
    ("voice_distance", "claim_license.does_not_license"),
    ("voice_distance", "results_excerpt"),
    ("voice_distance", "version"),
    ("cosine_explanation", "results"),
    ("calibration_drift_monitor", "claim_license.rendered"),
])
def test_missing_run_is_a_gap_but_incomplete_run_fails_freshness(tmp_path, monkeypatch, key, field):
    data = json.loads(book.read(book.SOURCE / "evidence" / f"{key}.json"))
    monkeypatch.setattr(book, "SOURCE", tmp_path)
    monkeypatch.setattr(book, "PILOT", tmp_path / "pilot")
    (tmp_path / "entries").mkdir()
    (tmp_path / "entries" / f"{key}.md").write_text("# Question\nReading")
    manifest = {"entries": [{"id": key, "status": "heuristic"}]}
    assert not book.coverage(manifest)[2]
    path = tmp_path / "evidence" / f"{key}.json"
    path.parent.mkdir()
    path.write_text(json.dumps(data))
    assert not book.coverage(manifest)[2]

    if field.startswith("claim_license."):
        del data["claim_license"][field.split(".")[1]]
    elif field in ("results", "results_excerpt"):
        other = "results" if field == "results_excerpt" else "results_excerpt"
        data[other] = data.pop(field)
    elif field == "version":
        data[field] = "  "
    else:
        del data[field]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=re.escape(field)):
        book.run_record(key, path)
    assert any(path.name in error and field in error for error in book.coverage(manifest)[2])


def test_later_records_name_their_release_inputs_and_reading(tmp_path):
    data = json.loads(book.read(book.SOURCE / "evidence" / "voice_distance.json"))
    text = book.evidence("voice_distance", data)
    assert "Voiceprint 1.133.0" in text and "Public-domain Federalist samples" in text
    data.update(voiceprint_version="9.9.9", inputs="Synthetic pair", reading="A one-line reading.")
    text = book.evidence("voice_distance", data)
    assert "Voiceprint 9.9.9" in text and "Synthetic pair" in text and "A one-line reading." in text
    path = tmp_path / "voice_distance.json"
    for field in ("reading", "inputs", "voiceprint_version", "demonstration"):
        path.write_text(json.dumps({**data, field: " "}))
        with pytest.raises(ValueError, match=field):
            book.run_record("voice_distance", path)


def test_required_input_alternatives_are_grouped(cards):
    text = re.sub(r"<[^>]+>", " ", book.inputs(cards["idiolect_detector"]))
    assert re.search(r"target\s+· choose exactly one.*--target-dir.*--manifest", text)
    assert re.search(r"reference\s+· choose exactly one.*--reference-dir.*--reference-manifest.*--reference-corpus", text)
    assert "--manifest (path, optional)" not in text
    assert "--json (bool, optional)" in text


def test_alpha_minimum_and_proposed_companions(cards):
    for key in ("voice_fingerprint", "surprisal_audit"):
        assert "Required for alpha" in book.setup(cards[key], None)
    for key in ("cosine_explanation", "voice_distance", "punctuation_cadence_audit"):
        html = book.setup(cards[key], None)
        assert "Proposed alpha" in html and "Required for alpha" not in html


def test_glossary_paths_and_comparison_limits(cards):
    source = book.read(book.PLUGIN / "references/signals-glossary.md")
    signals = book.glossary(source)
    owners, html = book.render_signals(signals, cards, escape)
    assert "more ai-like" not in (source + html).lower()
    assert Page(html).ids == set(signals) == set().union(*owners.values())
    assert "dependency_distance_audit:long_range_share" in owners["dependency_distance_audit"]
    for field in ("burrows_delta", "cosine_distance_to_centroid", "cosine_distance_to_baseline_mean"):
        path = f"voice_distance:families.<family>.{field}"
        assert path in owners["voice_distance"]
        assert book.signal_owners(path, signals[path].family) == ["voice_distance"]
    for key, limit in [("argument_decision_audit", "op-ed"), ("narrative_decision_audit", "long-form fiction"),
                       ("surprisal_audit", "MAGE")]:
        assert owners[key]
        for path in owners[key]:
            section = html.split(f'<section id="{escape(path)}">', 1)[1].split("</section>", 1)[0]
            assert limit in section, path
        folder = book.PILOT if key == "surprisal_audit" else book.SOURCE
        _, body = book.paper(key, cards[key], folder / "entries" / f"{key}.md", None,
                             cards, owners[key], signals, escape, {})
        assert limit in body
        if key == "surprisal_audit":
            assert "029bc444" in body and "1.133.0" in body
            assert "500 tokens" not in body and "more ai-like" not in body.lower()


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.ids = set()
        self.links = []
        self.json_blocks = []
        self.pre = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "pre":
            self.pre = []
        assert "style" not in attrs, "Inline styles are blocked when reading the offline bundle"
        if "id" in attrs:
            assert attrs["id"] not in self.ids
            self.ids.add(attrs["id"])
        for attr in ("href", "src"):
            if attr in attrs:
                self.links.append(attrs[attr])

    def handle_data(self, data):
        if self.pre is not None:
            self.pre.append(data)

    def handle_endtag(self, tag):
        if tag == "pre":
            try:
                self.json_blocks.append(json.loads("".join(self.pre)))
            except json.JSONDecodeError:
                pass  # Commands and catalog excerpts are plain text.
            self.pre = None


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    pytest.importorskip("mistune")
    folder = tmp_path_factory.mktemp("offline") / "handbook"
    command = [sys.executable, str(ROOT / "tools/build_handbook.py"), "--output", str(folder)]
    subprocess.run(command, check=True)
    return folder, command


def test_rendered_commands_name_a_script_that_exists(bundle):
    folder, _ = bundle
    commands = {p.stem: set(re.findall(r'"\$scripts/([^"\s]+\.py)"', unescape(book.read(p))))
                for p in folder.glob("*.html")}
    # These two live in a subfolder or under another name, so the page needs the card's path.
    for key in ("lapd_audit", "external_mirror_workflow"):
        assert commands[key], key
    for name, scripts in commands.items():
        for script in scripts:
            assert (book.PLUGIN / "scripts" / script).is_file(), (name, script)


def test_a_blocked_tool_keeps_its_reason_and_its_reading_notes(bundle, cards):
    folder, _ = bundle
    blocked = [key for key, card in cards.items() if card["status"] == "todo"]
    assert blocked
    for key in blocked:
        html = book.read(folder / f"{key}.html")
        assert "Blocked" in html and escape(cards[key]["todo_reason"]) in html, key
        note = book.read(book.SOURCE / "entries" / f"{key}.md").strip().split("\n\n")[1]
        assert unescape(html).find(note.split(".")[0].replace("`", "")) > 0, key
        assert "examples.html" in Page(html).links, key


def test_local_links_and_claims(bundle):
    folder, _ = bundle
    pages = {p.name: Page(book.read(p)) for p in folder.glob("*.html")}
    for name, page in pages.items():
        for url in page.links:
            filename, _, fragment = url.partition("#")
            assert (folder / filename).is_file(), (name, url)
            if fragment:
                assert unquote(fragment) in pages[filename].ids, (name, url)
    for directory in (book.SOURCE / "evidence", book.PILOT / "examples"):
        for path in directory.glob("*.json"):
            if "illustrative" in path.name:
                continue
            data = json.loads(book.read(path))
            blocks = pages[data["tool"] + ".html"].json_blocks
            assert data["claim_license"] in blocks, path.name
            blocks.remove(data["claim_license"])  # Each pilot run needs its own quotation.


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
