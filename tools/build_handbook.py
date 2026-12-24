"""Build the offline handbook. Requires requirements-handbook.txt only at render time."""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from html import escape
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/setec-voiceprint"
SOURCE = ROOT / "docs/handbook-sources"
PILOT = ROOT / "docs/handbook"
sys.path.insert(0, str(PLUGIN / "scripts"))
from capabilities import load_manifest
from dependency_check import TIERS

# Documented dispositions in specs/vp-offline-handbook.md, not a tool inventory.
HIDDEN = {
    "acquire_corpus_template", "acquisition_core", "calibration_survey",
    "compose_evidence_pack", "length_bootstrap", "train_xgboost",
    "acquire_imessage_sent_atomic",
}
# Minimum alpha set per specs/vp-offline-app.md (disconnected acceptance still open).
ALPHA_MINIMUM = {"lapd_audit", "surprisal_audit", "voice_fingerprint"}
ALPHA_PROPOSED = {"cosine_explanation", "voice_distance", "punctuation_cadence_audit"}


def read(path):
    return path.read_text(encoding="utf-8")


def public_cards(manifest):
    return {row["id"]: row for row in manifest["entries"]
            if row.get("handoff") != "internal" and row["id"] not in HIDDEN}


def inventory(cards, folders):
    sources = {}
    errors = []
    for folder in folders:
        for path in sorted(folder.glob("*.md")):
            key = path.stem
            if key in sources:
                errors.append(f"duplicate entry {key}")
            sources[key] = path
            if not read(path).strip():
                errors.append(f"empty entry {key}")
    errors.extend(f"missing entry {k}" for k in sorted(cards.keys() - sources.keys()))
    errors.extend(f"unknown or excluded entry {k}" for k in sorted(sources.keys() - cards.keys()))
    return sources, errors


def run_record(key, path):
    def invalid(field):
        raise ValueError(f"{path.name}: missing or invalid {field} for {key}")

    def nonempty(value):
        return isinstance(value, str) and bool(value.strip())

    data = json.loads(read(path))
    # The drift monitor has a top-level report and rendered license, not a v1 envelope.
    legacy = key == "calibration_drift_monitor"
    if not isinstance(data, dict) or data.get("tool") != key or data.get("available", legacy) is not True:
        invalid("run")
    if not nonempty(data.get("version")):
        invalid("version")
    license_block = data.get("claim_license")
    license_fields = ("rendered",) if legacy else ("licenses", "does_not_license")
    for field in license_fields:
        if not isinstance(license_block, dict) or not nonempty(license_block.get(field)):
            invalid(f"claim_license.{field}")
    # Pilot commands live in the entry prose. Like the cosine replay, these are full envelopes.
    full = path.parent == PILOT / "examples" or key == "cosine_explanation"
    result_field = "results" if full else "results_excerpt"
    if not isinstance(data.get(result_field), dict) or not data[result_field]:
        invalid(result_field)
    if not full and not nonempty(data.get("arguments")):
        invalid("arguments")
    for field in ("demonstration", "inputs", "reading", "voiceprint_version"):
        if field in data and not nonempty(data[field]):
            invalid(field)
    warnings = data.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings):
        invalid("warnings")
    return data


def pilot_examples(key):
    prefix = "surprisal_tinyllama_" if key == "surprisal_audit" else "voice_fingerprint_"
    return sorted((PILOT / "examples").glob(prefix + "*.json"))


def coverage(manifest):
    cards = public_cards(manifest)
    sources, errors = inventory(cards, [PILOT / "entries", SOURCE / "entries", SOURCE / "operators"])
    runs = []
    for file in sorted((SOURCE / "evidence").glob("*.json")):
        key = file.stem
        if key not in cards or cards[key]["status"] == "todo":
            errors.append(f"unexpected run {key}")
            continue
        runs.append((key, file))
    for key, path in sources.items():
        if path.parent == PILOT / "entries":
            examples = pilot_examples(key)
            if not examples:
                errors.append(f"No examples for {key}")
            runs.extend((key, file) for file in examples)
    for key, file in runs:
        try:
            run_record(key, file)
        except ValueError as exc:
            errors.append(str(exc))
    return cards, sources, errors


def signal_owners(path, family):
    if path.startswith("authorship_embedding:"):
        return ["voice_fingerprint"]
    if ":" in path:
        return [path.split(":")[0]]
    if family.startswith("tier4-"):
        return ["variance_audit", "surprisal_audit"]
    if family.startswith("tier"):
        return ["variance_audit"]
    if family.startswith("aic-7"):
        return ["aic_pattern_audit"]
    if family.startswith("aic-8"):
        return ["aesthetic_authority_audit"] + (["prestige_metaphor"] if "prestige" in path else [])
    if family.startswith("aic-9"):
        return ["kicker_density", "aesthetic_authority_audit"]
    return {
        "narrative-decision": ["narrative_decision_audit", "narrative_decision_long_form"],
        "argument-decision": ["argument_decision_audit"],
        "argument-quality": ["argquality_dimension_profile"],
        "document-segmentation": ["within_doc_segmentation"],
    }[family]


class Signal(NamedTuple):
    title: str
    family: str
    polarity: str
    status: str
    note: str
    definition: str
    scope: str


def glossary(text):
    """Each glossary metadata row carries a path, family, polarity and status."""
    title = scope = ""
    signals = {}
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("## "):
            title, scope = line[3:], ""
        elif line.startswith("**Comparison scope.**"):
            scope = line
        elif line.startswith("### "):
            title = line[4:]
        if not line.startswith(("`", "- `")) or " · " not in line:
            continue
        names, family, polarity, status, *notes = line.split(" · ")
        primary, *aliases = re.findall(r"`([^`]+)`", names)
        paths = [primary] + [primary.split(":")[0] + a for a in aliases if a.startswith(":")]
        definition = ""
        if not line.startswith("- ") and index + 2 < len(lines):
            definition = lines[index + 2]
        for path in paths:
            if path in signals:
                raise ValueError(f"duplicate signal {path}")
            signals[path] = Signal(title, family, polarity, status.strip("*"), " · ".join(notes),
                                   definition, scope)
    return signals


def link(key, label=None):
    return f'<a href="{key}.html#{key}">{escape(label or key.replace("_", " "))}</a>'


def signal_link(path):
    return f'<a href="signals.html#{quote(path)}"><code>{escape(path)}</code></a>'


def block(value):
    return '<pre>' + escape(json.dumps(value, ensure_ascii=False, indent=2)) + '</pre>'


def details(label, body):
    return f'<details><summary>{escape(label)}</summary>{body}</details>'


def describe(value):
    if isinstance(value, dict):
        return '<dl>' + ''.join(f'<dt>{escape(k.replace("_", " "))}</dt><dd>{describe(v)}</dd>'
                               for k, v in value.items()) + '</dl>'
    if isinstance(value, list):
        if not value:
            return "None listed"
        if all(isinstance(v, dict) and "flag" in v for v in value):
            value = [f'{v["flag"]} ({v.get("type", "input")}, '
                     f'{"required" if v.get("required") else "optional"})' for v in value]
        return '<ul>' + ''.join(f'<li>{describe(v)}</li>' for v in value) + '</ul>'
    return escape(str(value))


def setup(card, run):
    key = card["id"]
    deps = card.get("dependencies") or {}
    packages = {str(item).replace("-", "_") for group in deps.values()
                if isinstance(group, list) for item in group}
    groups = [name for name, spec in TIERS.items()
              if any({dep.import_name, dep.pip_name.replace("-", "_")} & packages
                     for dep in spec["python_deps"])]
    tier = card["compute"]["tier"]
    if key in ALPHA_MINIMUM:
        scope = "Required for alpha · minimum candidate, readiness unconfirmed"
    elif key in ALPHA_PROPOSED:
        scope = "Proposed alpha companion · pending owner decision"
    else:
        scope = "Optional scope · app inclusion unconfirmed"
    mode = "Verify the input source and required resources before disconnecting."
    if tier == "api_llm" or key == "cross_doc_argument_consistency":
        mode = "Live API calls need a network connection."
        if key in {"narrative_decision_audit", "argument_decision_audit"}:
            mode += " Precomputed labels work offline with --judge manifest and --judge-manifest."
        elif run and "--judge manifest" in run.get("arguments", ""):
            mode += " The example reads precomputed annotations offline."
        elif run and "--judge mock" in run.get("arguments", ""):
            mode += " The local mock is only a format demonstration."
    elif tier in {"surprisal", "optional", "spacy"}:
        mode = "For local inference, stage the required models, code and tokenizers before disconnecting."
    if key == "external_mirror_workflow":
        mode = "Preparing local windows and sending them to a live generator are separate steps. Live generation needs a network."
    if key == "voice_fingerprint":
        mode += " Future app options pending checkpoint or licensing review include mUAR, STAR and Wegmann."
    if key in {"argument_certainty_calibration", "cross_doc_argument_consistency"}:
        mode = "The example uses an offline manifest. Live API judges require a connection."
    if key == "cosine_explanation":
        mode += " Provide --comparison for a real text run. A precomputed replay is a separate mode."
    cost = card["compute"].get("cost_note")
    return (f'<p><strong>{scope}</strong> · compute tier <code>{escape(tier)}</code></p>'
            f'<p>{mode}</p><p>Dependency check groups for listed packages, including options — '
            f'{", ".join(groups) or "no group match"}</p>' + describe(deps)
            + (f'<p>Card guidance — {escape(cost)}</p>' if cost else '')
            + '<p>See ' + link('examples', 'measured package sizes and hardware')
            + '. Full install size and peak memory are unverified.</p>')


def inputs(card):
    floor = card["compute"].get("length_floor_words")
    minimum = f"{floor:,} words" if isinstance(floor, int) else "No word floor specified"
    body = f'<p>{minimum} in the card.</p>'
    remaining = card["inputs"]
    groups = card.get("required_groups")
    if not groups:
        return body + describe(remaining)
    for group in groups:
        choices = [f'{item["flag"]} ({item.get("type", "input")})'
                   for item in remaining if item.get("group") == group]
        body += f'<p>Required group <strong>{escape(group)}</strong> · choose exactly one</p>' + describe(choices)
        remaining = [item for item in remaining if item.get("group") != group]
    return body + (describe(remaining) if remaining else "")


def evidence(key, run, script=""):
    script = script.partition("/scripts/")[2] or f"{key}.py"
    if not run:
        return '<p class="notice">No verified worked run yet. The reading notes describe the method only.</p>'
    if key == "cosine_explanation":
        return read(SOURCE / 'cosine.html') + block(run['results'])
    args = run["arguments"]
    intro = "Public-domain Federalist samples"
    if "--judge manifest" in args:
        intro = "Synthetic passage with author-supplied teaching labels, local manifest mode"
    elif key == "triage_agreement":
        intro = "Synthetic paired labels"
    elif key == "conformal_gate":
        intro = "Synthetic calibration scores"
    # Records made after 1.133.0 name their own release, inputs and a one-line reading.
    intro = escape(run.get("inputs", intro))
    release = escape(run.get("voiceprint_version", "1.133.0"))
    label = escape(run.get("demonstration", ""))
    warning = f'<p class="notice">{label}</p>' if label else ''
    reading = f'<p>Reading · {escape(run["reading"])}</p>' if run.get("reading") else ''
    return (warning + f'<p>{intro}. Voiceprint {release}, script {escape(run["version"])}. '
            + link('examples', 'Prepare the inputs') + '.</p>'
            + f'<pre>python3 "$scripts/{escape(script)}" {escape(args)}</pre>'
            + '<p>Selected results</p>' + block(run["results_excerpt"]) + reading
            + (details("Warnings from this run", describe(run["warnings"])) if run.get("warnings") else ''))


def render_signals(signals, cards, md):
    by_tool = defaultdict(list)
    sections = []
    for path, signal in signals.items():
        owners = signal_owners(path, signal.family)
        for key in owners:
            if key not in cards:
                raise ValueError(f"{path}: unknown tool {key}")
            by_tool[key].append(path)
        sections.append(f'<section id="{escape(path)}"><h2>{escape(signal.title)}</h2>'
                        + signal_link(path) + f'<p>{escape(signal.family)} · {escape(signal.polarity)} · '
                        + f'{escape(signal.status)}</p>' + md(signal.scope) + f'<p>{escape(signal.note)}</p>'
                        + md(signal.definition) + ' · '.join(link(k) for k in owners) + '</section>')
    return by_tool, ''.join(sections)


def sections(path):
    """Retain worked prose and context, replacing historical metadata with live fields."""
    text = read(path)
    if path.parent == PILOT / 'entries':
        body = text.split('## Open items')[0]
        parts = re.split(r'^## [1-9]\. .*\n', body, flags=re.M)
        if len(parts) != 10:
            raise ValueError(f"expected nine sections in {path}")
        # Keep the dated pilot provenance with the example, independent of the build version.
        parts[4] = parts[0].split("\n\n", 1)[1] + parts[4]
        # Keep the pilot's hardware table and mode notes but not superseded card estimates.
        parts[2] = re.sub(r"^(?:- \*\*(?:Tier|Card status|Compute tier):|  The card's ).*$",
                          "", parts[2], flags=re.M)
        parts[2] = re.sub(r"^  \|", "|", parts[2], flags=re.M)
        parts[7] = re.sub(r"^- \*\*Tool status .*", "", parts[7], flags=re.M)
        parts[5] = re.sub(r"^- \*\*Signals:\*\* the glossary has no .*", "", parts[5], flags=re.M)
        parts[9] = re.sub(r"^- \*\*CLI:\*\* .*", "", parts[9], flags=re.M)
        return parts[1].strip(), parts
    title, body = text.strip().split("\n", 1)
    if not title.startswith("# ") or not body.strip():
        raise ValueError(f"missing question or reading in {path}")
    reading, _, example = body.partition("## Worked example")
    return title[2:], ["", title[2:], "", "", example, reading, "", "", "", ""]


def paper(key, card, path, run, cards, sigs, signals, md, catalog):
    question, parts = sections(path)
    def add(number, title, body):
        return f'<h2>{number}. {title}</h2>' + body
    start = add(1, "Question", md(question))
    if card["status"] == "todo":
        return question, start + '<h2>Blocked · does not run yet</h2><p>' + escape(card["todo_reason"]) + '</p>' + md(parts[5])
    current = setup(card, run)
    limits = describe(card.get("do_not_use_when", []))
    if path.parent.name == "operators":
        return question, (start + add(2, "Inputs", inputs(card)) + add(3, "Setup", md(parts[5]) + current)
                          + add(4, "Limits", limits) + f'<p>Card status · {escape(card["status"])}</p>')
    licenses = []
    example = md(parts[4]) if parts[4] else evidence(key, run, card["script_path"])
    if path.parent == PILOT / "entries":
        for file in pilot_examples(key):
            record = run_record(key, file)
            licenses.append(details(f'{file.name} · script {record["version"]}', block(record["claim_license"])))
    elif run:
        licenses.append(block(run["claim_license"]))
    else:
        licenses.append("<p>No run license to quote. No inference is licensed by this guide.</p>")
    calibration = f'<p>Tool status · <strong>{escape(card["status"])}</strong> (capability card)</p>'
    if sigs:
        for scope in dict.fromkeys(signals[s].scope for s in sigs if signals[s].scope):
            calibration += md(scope)
        calibration += '<ul>' + ''.join(
            f'<li>{signal_link(s)} · {escape(signals[s].status)} {escape(signals[s].note)}</li>'
            for s in sigs) + '</ul>'
    related = [link(k) for k, c in cards.items() if k != key and c["status"] != "todo"
               and (c["family"] == card["family"] or c["surface"] == card["surface"])]
    if key in {"voice_fingerprint", "cosine_explanation"}:
        related.insert(0, link("voice_fingerprint" if key == "cosine_explanation" else "cosine_explanation"))
    links = ' · '.join(related[:4] + [link("signals", "Signal index"), link("no-verdicts", "No verdicts")])
    if key in catalog:
        links += ' · ' + details("Scripts catalog · " + key, '<pre>' + escape(catalog[key]) + '</pre>')
    else:
        links += f'<p>Source · <code>{escape(card["script_path"])}</code></p>'
    if key not in catalog and card.get("examples"):
        example_cmd = card["examples"][0].get("cmd")
        if example_cmd:
            links += details("Usage from the card (not a measured run)", '<pre>' + escape(example_cmd) + '</pre>')
    return question, (start + add(2, "Availability", current + md(parts[2]))
                      + add(3, "Inputs", inputs(card) + md(parts[3]))
                      + add(4, "Worked example", example)
                      + add(5, "Reading the output", md(parts[5]))
                      + add(6, "Failure modes", limits + md(parts[6]))
                      + add(7, "Calibration", calibration + md(parts[7]))
                      + add(8, "What it does not license", ''.join(licenses))
                      + add(9, "See also", links + md(parts[9])))


def render():
    import mistune

    cards, sources, errors = coverage(load_manifest(PLUGIN / "capabilities.d"))
    if errors:
        raise ValueError("\n".join(errors))
    markdown = mistune.create_markdown(escape=True, plugins=["table"])

    def md(text):
        return markdown(re.sub(r"\]\(\.\./(?:entries|concepts)/([\w-]+)\.md\)", r"](\1.html)", text))

    version = json.loads(read(PLUGIN / ".claude-plugin/plugin.json"))["version"]
    catalog = dict(re.findall(r'^## ([\w-]+)\.py *\n(.*?)(?=^## |\Z)',
                              read(PLUGIN / 'scripts/README.md'), flags=re.M | re.S))
    signals = glossary(read(PLUGIN / 'references/signals-glossary.md'))
    by_tool, signal_body = render_signals(signals, cards, md)
    files = {name: read(SOURCE / name) for name in ("book.css", "search.js")}
    search = []

    def page(key, title, body, question="", paths=()):
        scripts = '<script defer src="index.js"></script><script defer src="search.js"></script>' if key == "index" else ""
        if key != "index":
            search.append([key, title, question, paths])
        files[key + '.html'] = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self'; base-uri 'none'">
<title>{escape(title)} · Voiceprint handbook</title><link rel="stylesheet" href="book.css">{scripts}</head>
<body><header><nav>{link('index', 'Voiceprint handbook')} <span>{escape(version)} · draft</span>
{link('reading', 'Reading guide')} {link('signals', 'Signals')} {link('evidence', 'Evidence gaps')}</nav></header>
<main id="{key}"><h1>{escape(title)}</h1>{body}</main>
<footer>No Voiceprint result establishes AI use or authorship. {link('no-verdicts', 'No verdicts')} · {link('index', 'Browse and search')}</footer></body></html>
"""
    page("signals", "Signal index", f'<p>{len(signals)} glossary paths, including profiles and observations. '
         'Arrows give the direction in the glossary’s comparison. They do not identify a writer. '
         'Select a tool under a signal to read the corresponding guide.</p>' + signal_body, paths=list(signals))
    chapters = []
    for folder in (SOURCE / "chapters", PILOT / "concepts"):
        for file in sorted(folder.glob("*.md")):
            title, body = read(file).split("\n", 1)
            title = title.removeprefix('# ')
            historical = ('<p class="notice">Reviewed concept chapter from 029bc444. For current paths, '
                          'units and corrections use the ' + link("signals", "signal index") + '.</p>'
                          if folder.name == 'concepts' else '')
            page(file.stem, title, historical + md(body))
            chapters.append(link(file.stem, title))

    groups = defaultdict(list)
    gaps = defaultdict(list)
    for key, card in sorted(cards.items()):
        path = sources[key]
        runfile = SOURCE / "evidence" / (key + ".json")
        run = run_record(key, runfile) if runfile.exists() else None
        question, body = paper(key, card, path, run, cards, by_tool[key], signals, md, catalog)
        title = key.replace('_', ' ').capitalize()
        if key == 'voice_fingerprint':
            title = 'Style embeddings · LuAR'
        elif key == 'cosine_explanation':
            title = 'LuAR cosine explanation'
        page(key, title, f'<code>{key}</code>' + body, question, by_tool[key])
        if card["status"] == "todo":
            group = "Blocked"
        elif path.parent.name == 'operators':
            group = "Operators"
        elif key in ALPHA_MINIMUM:
            group = "Alpha minimum candidates"
        elif key in ALPHA_PROPOSED:
            group = "Proposed alpha companions"
        else:
            group = "Other analyses"
        groups[group].append(f'<li>{link(key, title)}<span>{escape(question)}</span></li>')
        if group not in ("Blocked", "Operators") and path.parent != PILOT / "entries":
            if not run and "## Worked example" in read(path):
                gaps["Observed output without a claim license"].append(link(key))
            elif not run:
                gaps["Missing worked run and license"].append(link(key))
            elif run.get('demonstration') or (
                    key == "cosine_explanation" and run["results"].get("inputs_source") == "injected"):
                gaps["Demonstrations only"].append(link(key))
    page("evidence", "Evidence gaps",
         '<p>Coverage includes blocked tools and short operator guides. Even a successful CLI example '
         'only covers the stated mode. Null results and warnings remain part of the example. '
         'Complete install sizes and target hardware checks remain open. See '
         + link('examples', 'measurement notes') + '.</p>'
         + ''.join(f'<h2>{label} ({len(items)})</h2><ul><li>' + '</li><li>'.join(items) + '</li></ul>'
                   for label, items in gaps.items()))
    files['index.js'] = "const handbook = " + json.dumps(search, ensure_ascii=False) + ";\n"
    browse = ''.join(f'<h2>{group} ({len(groups[group])})</h2><ul class="directory">'
                     + ''.join(groups[group]) + '</ul>'
                     for group in ("Alpha minimum candidates", "Proposed alpha companions",
                                   "Other analyses", "Operators", "Blocked"))
    page("index", "A reader’s guide to Voiceprint",
         f'<p>Start with a question or browse {len(cards)} tools. Reading and search work offline. '
         'Individual tools have their own setup requirements.</p>'
         '<div id="search" hidden><label for="query">Find a question, tool or signal path</label>'
         '<input type="search" id="query" autocomplete="off" placeholder="Try rhythm, LuAR or tier4.surprisal.mean">'
         '<p role="status"></p><ul id="matches"></ul></div><div id="browse">'
         '<h2>Reading and concepts</h2><ul><li>' + '</li><li>'.join(chapters) + '</li></ul>'
         '<p class="notice">No app release is certified here. LAPD is registered and measured. Packaging-time license re-checks, '
         'the runtime pin and disconnected acceptance remain open. Videos are not bundled.</p>'
         + browse + '</div>')
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/handbook")
    parser.add_argument("--check", action="store_true", help="compare an existing bundle without writing")
    args = parser.parse_args()
    files = render()
    folder = args.output
    if args.check:
        stale = [name for name, content in files.items()
                 if not (folder / name).is_file() or read(folder / name) != content]
        stale += [p.name for p in folder.glob('*.html') if p.name not in files]
        if stale:
            parser.error("missing or stale pages: " + ", ".join(stale))
    else:
        folder.mkdir(parents=True, exist_ok=True)
        if any(p.name not in files for p in folder.glob("*.html")):
            parser.error("unrecognized HTML in output directory, use a clean directory")
        for name, content in files.items():
            (folder / name).write_text(content, encoding="utf-8")
    print(f"{len(files)} files · {folder / 'index.html'}")


if __name__ == "__main__":
    main()
