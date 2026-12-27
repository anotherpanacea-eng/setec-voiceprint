#!/usr/bin/env python3
"""zero_shot_provenance_read.py — one frontier reader's zero-shot provenance account (no verdict).

Runs the prompts from *Frontier models need only one text to unmask its human or AI author*
(Desai, Bölöni-Turgut et al., arXiv:2611.26216), vendored verbatim under
``references/unmasking-authors-prompts/`` (MIT). Two tasks are wired:

* ``ideas-prose`` (``RQ1/joint.txt``): the reader judges separately who originated the IDEAS and
  who wrote the PROSE, citing quoted evidence, and states an AI share (0-1) for each.
* ``which-model`` (``RQ2/holistic.txt``): the reader names the developer, family and version it
  thinks wrote the text, with a stated confidence.

The paper reports that frontier readers given the ideas/prose prompt match a trained detector
(Pangram 4.1) on its benchmarks and that three readers name the right lab for 98%+ of texts from
the three largest labs. Those figures belong to the paper's corpora; this surface does not inherit
them.

How a read is produced (operator's choice, ``--reader``):

1. ``response`` (default for zero-spend work): render the prompt with ``--emit-prompt``, run it on
   any model outside SETEC, save the plain-text answer, and pass it with ``--response``.
2. ``anthropic``: the shared ``judge_backends`` plumbing sends the prompt (one call per run).
   The OpenAI, Gemini and agent-host backends are not offered: they force a JSON reply, and the
   paper's answer format is plain text, so using them would change the prompt being measured.

Posture (no verdict): the envelope reports the reader's own stated shares and labels, the
evidence it cited, and a mechanical check of whether each cited quote occurs in the target. The
paper's 0.5 cut is NOT applied. A reader from the same lab as a model that wrote or edited the
target is refused when the operator declares ``--generator-lab`` (self-assessment). Naming a human
author (the paper's RQ3) is deliberately not wired.

Reading the cited evidence: field names (QUOTE:, WHY: and the rest), the line that starts each
observation, and the REASONING and PART 2 lines are the answer's structure. If the target itself
contains any of them, a quote could hold one, so the quote check is skipped for that read, with a
warning; the reader's stated answer still stands. Otherwise every field name in the answer is
structure, and an observation is read only when it is complete and its fields follow the prompt's
order (LEANS or POINTS TO, STRENGTH, one or more QUOTEs, WHY), each but QUOTE once. A field name
invented inside a quote therefore cannot change LEANS, STRENGTH or WHY, and a heading invented
inside one leaves an observation without its WHY; any such observation is refused whole, with a
warning. A quote counts as found when its words occur in the target as an unbroken run, in order
(fragments split at an ellipsis must also come in order). Quotation marks, apostrophes,
backslashes, underscores and punctuation are not compared; a combining mark stays part of its word.
Known limits, in plain words:

* A reader that invents "QUOTE:" inside a quotation splits it in two, and each piece is checked on
  its own, so two real pieces of an unreal citation both count as found.
* "its" and "it's", or "No, I won't" and "No I won't", count as the same.
* A one-word quote of a common word is found easily.
* A quote cut in the middle of a word is not found.
* A quote left with no words (an ellipsis alone) is not checked and not counted.
* A reader that leaves out its own WHY: and invents one inside the last quotation is read as if
  the quotation ended there, so its invented words become the WHY. This never happened in 60
  real answers (1,190 observations).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

from setec.contract.claim_license import from_legacy
from setec.contract.output_schema import build_error_output, build_output
from setec.core import judge_backends
from setec.core.script_console import enable_utf8_stdio
from setec.core.textprims import count_words_alpha as count_words
from setec.paths import references_dir

TASK_SURFACE = "zero_shot_provenance_read"
TOOL_NAME = "zero_shot_provenance_read"
SCRIPT_VERSION = "1.0"

PROMPTS_SUBDIR = "unmasking-authors-prompts"
PAPER = "arXiv:2611.26216 (Desai, Bölöni-Turgut et al. 2026)"
TASKS: dict[str, str] = {
    "ideas-prose": "RQ1/joint.txt",
    "which-model": "RQ2/holistic.txt",
}
READERS = ("response", "anthropic")
PROVIDER_LAB = {"anthropic": "anthropic"}

MIN_WORDS = 25
SHORT_WARN_WORDS = 300
LABELS = ("human", "human-leaning", "mixed", "ai-leaning", "ai")

# Model-name tokens -> lab. Token match (split on non-alphanumerics), so "sol" never matches
# inside another word. Unknown names map to None; the caller decides what that means.
_LAB_TOKENS: dict[str, str] = {
    **{t: "anthropic" for t in ("anthropic", "claude", "opus", "sonnet", "haiku", "fable")},
    **{t: "openai" for t in ("openai", "gpt", "chatgpt", "codex", "sol", "astra", "luna")},
    **{t: "google" for t in ("google", "gemini", "gemma", "deepmind", "argon", "carbon",
                             "neon")},
    "deepseek": "deepseek", "kimi": "moonshot", "moonshot": "moonshot", "qwen": "alibaba",
    "alibaba": "alibaba", "glm": "zhipu", "zhipu": "zhipu", "grok": "xai", "xai": "xai",
    "minimax": "minimax", "llama": "meta", "meta": "meta", "mistral": "mistral",
}


class ReadError(RuntimeError):
    """A reader answer could not be produced or parsed."""


# ----------------------------------------------------------------- prompts --------------------

def prompts_root() -> Path:
    return references_dir() / PROMPTS_SUBDIR


def load_template(task: str) -> tuple[str, str, str]:
    """Return ``(relative_name, template_text, sha256)`` for ``task``."""
    rel = TASKS[task]
    raw = (prompts_root() / rel).read_bytes()
    return rel, raw.decode("utf-8"), hashlib.sha256(raw).hexdigest()


def render_prompt(task: str, document: str) -> dict[str, str]:
    """Split the vendored template into system/user messages and insert ``document``.

    Templates with a ``===== USER =====`` block carry the document inside it (``{doc}``); a
    template with system instructions alone (RQ2) takes the document as the whole user message,
    as the upstream README describes.
    """
    rel, text, sha = load_template(task)
    sys_marker, user_marker = "===== SYSTEM =====", "===== USER ====="
    if user_marker in text:
        head, _, user = text.partition(user_marker)
        system = head.replace(sys_marker, "", 1).strip("\n")
        # One pass, so a target that itself contains "{doc}" or "{document}" reaches the
        # reader unchanged.
        user = re.sub(r"\{doc(?:ument)?\}", lambda _m: document, user.strip("\n"))
    else:
        system, user = text.strip("\n"), document
    return {"template": rel, "sha256": sha, "rendered_sha256": rendered_sha256(system, user),
            "system": system, "user": user}


def rendered_sha256(system: str, user: str) -> str:
    """Hash of the exact rendered prompt (template plus target). An operator who saved an answer
    can attest with ``--prompt-sha256`` that it came from this prompt; the hash cannot prove it."""
    blob = json.dumps({"system": system, "user": user}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------- parsing --------------------

def lab_of(model_name: str | None) -> str | None:
    if not model_name:
        return None
    for tok in re.split(r"[^a-z0-9]+", model_name.lower()):
        if tok in _LAB_TOKENS:
            return _LAB_TOKENS[tok]
    return None


_NO_WORD = re.compile(r"""["'“”‘’\\`_]""")


def _norm(s: str) -> str:
    """The text's words in order, joined by single spaces and padded with one at each end.

    Quotation marks, apostrophes and backslashes are dropped before splitting into words, so a
    reader's choice of mark style, its escapes, and 'tis versus ’tis do not matter, and only
    whole words can match ('tis cannot match inside "artist"). Punctuation is not compared, and
    "its" and "it's" count as the same word."""
    s = _NO_WORD.sub("", unicodedata.normalize("NFKC", s).lower())
    # A combining mark belongs to its word (Hindi vowel signs, the dot of a lowercased "İ").
    s = "".join(c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in s)
    words = s.split()
    return " " + " ".join(words) + " " if words else ""


def quote_in_text(quote: str, norm_text: str) -> bool:
    """True when the fragments of ``quote`` (split at ellipses) occur in the target in order,
    each as a run of whole words. Each fragment must start after the end of the one before, so
    reversed or repeated fragments do not pass."""
    parts = [n for n in (_norm(p) for p in re.split(r"\.\.\.|…", quote)) if n]
    if not parts:
        return False
    pos = 0
    for part in parts:
        found = norm_text.find(part, pos)
        if found < 0:
            return False
        pos = found + len(part) - 1
    return True


def _as_shown(value: str) -> str:
    """A QUOTE value without its outer marks, for display; the quote check ignores marks."""
    value = value.strip().strip('"“”').strip()
    if len(value) > 1 and value[0] + value[-1] in ("‘’", "''"):
        value = value[1:-1].strip()
    return value


_FIELD_RE = re.compile(r"(LEANS|POINTS TO|STRENGTH|QUOTE|WHY):\s*")
# Everything else the parser reads as structure. check_quotes looks for the same patterns in the
# target, so the two cannot drift apart.
# Only spaces and tabs may come before a heading: "\s*" with a line anchor rescans every blank
# line that follows, which is quadratic on a target with many of them.
_REASONING_RE = re.compile(r"(?m)^[ \t]*REASONING\b")
_PART2_RE = re.compile(r"(?mi)^[ \t]*PART 2\b")
_ITEM_HEADS = ("IDEA", "OBSERVATION")


def _item_head_re(head: str) -> re.Pattern[str]:
    return re.compile(rf"(?m)^[ \t]*(?:\d+[.)][ \t]*)?{head}:")


def _structure_in(text: str) -> str | None:
    """The first piece of answer structure that also occurs in ``text``, if any."""
    patterns = [_FIELD_RE, _REASONING_RE, _PART2_RE, *map(_item_head_re, _ITEM_HEADS)]
    hits = [m for m in (p.search(text) for p in patterns) if m]
    return min(hits, key=lambda m: m.start()).group().strip() if hits else None
# The order the prompt asks for; QUOTE may repeat, the others appear at most once.
_RANK = {"LEANS": 1, "POINTS TO": 1, "STRENGTH": 2, "QUOTE": 3, "WHY": 4}


def _split_fields(chunk: str) -> tuple[dict[str, list[str]] | None, str | None]:
    """Split one observation into its fields, or refuse it; return ``(fields, reason)``.

    Every field name is structure here (check_quotes skips targets that contain one), so an
    observation is accepted only when its fields come in the prompt's order (LEANS or POINTS TO,
    STRENGTH, one or more QUOTEs, WHY), each but QUOTE at most once, and none is missing. A field
    name invented inside a quote then shows up as a repeated or out-of-order field, and a heading
    invented inside one leaves an observation without its WHY; either way the whole observation,
    metadata included, is refused.
    """
    found = list(_FIELD_RE.finditer(chunk))
    fields: dict[str, list[str]] = {"CLAIM": [chunk[:found[0].start() if found else None].strip()]}
    last = 0
    for j, m in enumerate(found):
        key, rank = m.group(1), _RANK[m.group(1)]
        if rank < last or (rank == last and key != "QUOTE"):
            return None, f"{key}: is repeated or out of order"
        last = rank
        value = chunk[m.end():found[j + 1].start() if j + 1 < len(found) else None]
        fields.setdefault(key, []).append(value.strip())
    # A cut-off observation (a heading or REASONING line invented inside a quote ends it early)
    # lacks a field; all 1,190 observations in 60 real answers had every one.
    missing = [k for k in ("LEANS", "STRENGTH", "QUOTE", "WHY")
               if k not in fields and not (k == "LEANS" and "POINTS TO" in fields)]
    if missing:
        names = "LEANS or POINTS TO" if missing[0] == "LEANS" else missing[0]
        return None, f"it has no {names}: field, so it may be cut off"
    return fields, None


def _parse_items(block: str, head: str) -> list[dict[str, Any]]:
    # Items end where the reasoning section begins, so the last item's WHY stays its own.
    end = _REASONING_RE.search(block)
    block = block[: end.start()] if end else block
    starts = list(_item_head_re(head).finditer(block))
    items = []
    for i, m in enumerate(starts):
        chunk = block[m.end(): starts[i + 1].start() if i + 1 < len(starts) else len(block)]
        fields, reason = _split_fields(chunk)
        if fields is None:
            note = f"observation refused and left out of the quote check ({reason})"
            items.append({"claim": None, "strength": None, "quotes": [], "why": None,
                          "refused": reason, "quote_notes": [note]})
            continue
        item: dict[str, Any] = {
            "claim": " ".join(fields["CLAIM"]).strip(),
            "strength": (fields.get("STRENGTH", [""])[0].split() or [None])[0],
            "quotes": [q for q in map(_as_shown, fields.get("QUOTE", [])) if q],
            "why": " ".join(fields.get("WHY", [])).strip() or None,
        }
        if "LEANS" in fields:
            item["leans"] = (fields["LEANS"][0].split() or [None])[0]
        if "POINTS TO" in fields:
            item["points_to"] = fields["POINTS TO"][0].strip() or None
        for k in ("strength", "leans"):
            if isinstance(item.get(k), str):
                item[k] = item[k].lower().strip(".,;")
        items.append(item)
    return items


def _section(block: str, header: str, stop: str) -> str | None:
    m = re.search(rf"(?ms)^\s*{header}\s*:?\s*$(.*?)(?=^\s*{stop})", block)
    return m.group(1).strip() if m else None


def _answer_line(block: str, key: str) -> str | None:
    found = re.findall(rf"(?mi)^\s*{key}\s*:\s*(.+?)\s*$", block)
    return found[-1] if found else None


def _share(block: str, key: str) -> float:
    raw = _answer_line(block, key)
    if raw is None:
        raise ReadError(f"reader answer has no '{key}:' line (refusal or format drift)")
    # The whole value must be a plain decimal: "1e-3" or "1/2" is refused, never read as 1.
    m = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*", raw)
    if not m or not 0.0 <= float(m.group(1)) <= 1.0:
        raise ReadError(f"'{key}: {raw}' is not a number from 0 to 1")
    return float(m.group(1))


def _label(block: str, key: str) -> str:
    raw = _answer_line(block, key)
    label = (raw or "").strip().strip(".").lower()
    if label not in LABELS:
        raise ReadError(f"'{key}: {raw}' is not one of {', '.join(LABELS)}")
    return label


def parse_ideas_prose(answer: str) -> dict[str, Any]:
    split = _PART2_RE.search(answer)
    if not split:
        raise ReadError("reader answer has no 'PART 2' section (refusal or format drift)")
    ideas_block, prose_block = answer[: split.start()], answer[split.start():]
    out = {}
    for name, block, head, tag in (("ideas", ideas_block, "IDEA", "IDEAS"),
                                   ("prose", prose_block, "OBSERVATION", "PROSE")):
        out[name] = {
            "ai_share": _share(block, f"{name}_ai_share"),
            "reader_label": _label(block, f"{name}_prediction"),
            "evidence": _parse_items(block, head),
            "reasoning": _section(block, rf"REASONING \({tag}\)", r"DECISIVE FACTOR"),
            "decisive_factors": _section(block, rf"DECISIVE FACTOR\(S\) \({tag}\)",
                                         rf"{name}_ai_share"),
        }
    return out


def parse_which_model(answer: str) -> dict[str, Any]:
    model = _answer_line(answer, "model")
    if not model:
        raise ReadError("reader answer has no 'model:' line (refusal or format drift)")
    return {
        "model_named": model,
        "lab_named": lab_of(model),
        "confidence": _share(answer, "confidence"),
        "evidence": _parse_items(answer, "OBSERVATION"),
        "reasoning": _section(answer, "REASONING", r"DECISIVE FACTOR"),
        "decisive_factors": _section(answer, r"DECISIVE FACTOR\(S\)", r"confidence"),
    }


def check_quotes(parsed: dict[str, Any], text: str) -> tuple[dict[str, Any], list[str]]:
    """Check each cited quote against the target; return the summary and the parse notes."""
    norm_text = _norm(text)
    blocks = [(k, parsed[k]) for k in ("ideas", "prose") if k in parsed] or [(None, parsed)]
    n = found = 0
    notes = []
    label = _structure_in(text)
    if label:
        # A quote of this target could hold a field name, so the answer's field names cannot
        # all be taken as structure; no quote is checked.
        notes.append(f"quote check skipped: the target itself contains {label!r}, which the "
                     "answer format uses as structure, so quotes from it cannot be told apart "
                     "from the answer's fields; the reader's overall answer still stands")
        for name, b in blocks:
            for i, item in enumerate(b.get("evidence", []), 1):
                item["quotes_found"] = None
                where = f"{name} item {i}" if name else f"item {i}"
                notes += [f"{where}: {note}" for note in item.pop("quote_notes", [])]
        return {"n_quotes": 0, "n_found": 0, "found_rate": None}, notes
    for name, b in blocks:
        for i, item in enumerate(b.get("evidence", []), 1):
            where = f"{name} item {i}" if name else f"item {i}"
            # A quote with no words left (an ellipsis alone) is not checked, never found.
            item["quotes_found"] = [quote_in_text(q, norm_text) if _norm(q) else None
                                    for q in item["quotes"]]
            checked = [f for f in item["quotes_found"] if f is not None]
            if len(checked) < len(item["quotes"]):
                notes.append(f"{where}: {len(item['quotes']) - len(checked)} quote(s) with no "
                             "words were not checked")
            n += len(checked)
            found += sum(checked)
            notes += [f"{where}: {note}" for note in item.pop("quote_notes", [])]
    return {"n_quotes": n, "n_found": found, "found_rate": (found / n) if n else None}, notes


# ----------------------------------------------------------------- running --------------------

def run_reader(reader: str, prompt: dict[str, str], *, model: str | None,
               max_tokens: int) -> tuple[str, dict[str, Any]]:
    """Send the prompt through a ``judge_backends`` provider; return ``(answer, identity)``.

    ``extract_json`` is replaced by a pass-through: the paper's answer is plain text, parsed
    afterwards by :func:`parse_ideas_prose` / :func:`parse_which_model`.
    """
    def build_user_content(_unused: str, judge_input: Any) -> str:
        return judge_input

    def build_result(payload: dict, raw: str, identity: dict, _input: Any) -> Any:
        return raw, identity

    call = judge_backends.make_api_judge(
        reader, model=model, system_preamble=prompt["system"],
        user_prompt="", temperature=1.0, max_tokens=max_tokens,
        build_user_content=build_user_content, build_result=build_result,
        judge_error=ReadError, extract_json=lambda text: {"text": text},
    )
    return call(prompt["user"])


def _claim_license() -> dict[str, str]:
    return {
        "licenses": (
            "One named reader's zero-shot account of the target under the vendored prompt of "
            f"{PAPER}: its stated AI share and label for the ideas and for the prose (or the "
            "model and lab it names, with its stated confidence), the evidence it cites, and a "
            "mechanical check of whether each cited quote occurs in the target."
        ),
        "does_not_license": (
            "Any determination that a person used AI, misrepresented authorship or committed "
            "misconduct. Any accuracy claim for this reader on this register: the paper's "
            "figures (parity with Pangram 4.1, 98% lab naming) come from its own mostly English "
            "2024-26 benchmarks, and on fresh news articles that Pangram 4.1 labelled human, "
            "frontier readers still flagged 0.5-5% as AI (Pangram's labels are the comparator, "
            "not ground truth). Text a model polished counts as AI prose under this prompt however light the "
            "edit. The paper's 0.5 cut is not applied; the labels are the reader's own words. A "
            "reader from a lab that wrote or edited the target is grading its own family unless "
            "--generator-lab excluded it. Naming a human author is not wired."
        ),
    }


def _error(reason: str, category: str, target: Path | None, words: int = 0) -> dict[str, Any]:
    return build_error_output(task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
                              target_path=target, target_words=words, reason=reason,
                              reason_category=category)


def _reader_lab(args: argparse.Namespace) -> tuple[str | None, str | None]:
    """Return ``(lab, error)``. A live backend's own lab wins; ``--reader-lab`` only names the lab
    of an imported or otherwise unresolved reader, and contradicting a known backend is an error."""
    declared = (lab_of(args.reader_lab) or args.reader_lab.lower()) if args.reader_lab else None
    known = PROVIDER_LAB.get(args.reader)
    if known:
        if declared and declared != known:
            return None, (f"--reader-lab {args.reader_lab} contradicts the {args.reader} backend "
                          f"({known}); drop it, the backend's lab is used")
        return known, None
    return declared or lab_of(args.reader_model), None


def build_envelope(args: argparse.Namespace) -> dict[str, Any]:
    target: Path = args.target
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return _error(f"cannot read target: {exc}", "bad_input", target)
    words = count_words(text)
    if words < MIN_WORDS:
        return _error(f"target too short ({words} words, need >= {MIN_WORDS})",
                      "text_too_short", target, words)

    reader_lab, lab_error = _reader_lab(args)
    if lab_error:
        return _error(lab_error, "bad_input", target, words)
    unknown = [g for g in (args.generator_lab or []) if lab_of(g) is None]
    if unknown:
        return _error(f"--generator-lab {', '.join(unknown)} is not a known lab or model family; "
                      "name the lab (anthropic, openai, google, ...) or its models (claude, gpt, "
                      "gemini, ...)", "bad_input", target, words)
    # Lab or model-family names ("Anthropic", "claude", "gpt", "gemini") map to the lab.
    generator_labs = sorted({str(lab_of(g)) for g in (args.generator_lab or [])})
    if generator_labs and (reader_lab is None or reader_lab in generator_labs):
        why = ("the reader's lab is unknown, so it cannot be shown to differ"
               if reader_lab is None else f"the reader is from that lab ({reader_lab})")
        return _error(f"refused: target was written or edited by {', '.join(generator_labs)} "
                      f"and {why}. Use a reader from another lab, or name it with --reader-lab.",
                      "policy_refused", target, words)

    prompt = render_prompt(args.task, text)
    if args.reader == "response":
        if args.response is None:
            return _error("--reader response needs --response FILE (a saved plain-text answer)",
                          "bad_input", target, words)
        try:
            answer = args.response.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return _error(f"cannot read --response: {exc}", "bad_input", target, words)
        identity: dict[str, Any] = {"kind": "response", "model": args.reader_model}
        if args.prompt_sha256 is None:
            provenance = "unverified"
        elif args.prompt_sha256.strip().lower() == prompt["rendered_sha256"]:
            provenance = "operator_attested"
        else:
            return _error("--prompt-sha256 does not match the prompt rendered for this target and "
                          "task", "bad_input", target, words)
    elif not args.reader_model:
        return _error(f"--reader {args.reader} needs --reader-model", "bad_input", target, words)
    else:
        try:
            answer, identity = run_reader(args.reader, prompt, model=args.reader_model,
                                          max_tokens=args.max_tokens)
            provenance = "sent"
        except ReadError as exc:
            category = "missing_dependency" if "SDK" in str(exc) else "internal_error"
            return _error(f"reader call failed: {exc}", category, target, words)

    try:
        parsed = (parse_ideas_prose(answer) if args.task == "ideas-prose"
                  else parse_which_model(answer))
    except ReadError as exc:
        return _error(str(exc), "bad_input", target, words)
    quote_check, quote_notes = check_quotes(parsed, text)

    warnings = []
    if provenance == "unverified":
        warnings.append("saved answer is not attested to this prompt and target (no --prompt-sha256): "
                        "the template hash is a format reference, not proof of what the reader saw")
    elif provenance == "operator_attested":
        warnings.append("the operator attests that the saved answer came from this prompt "
                        "(--prompt-sha256 matches); the answer's origin itself is unverified")
    if words < SHORT_WARN_WORDS:
        warnings.append(f"target has {words} words; below {SHORT_WARN_WORDS} is an unvalidated "
                        "heuristic for 'short', so read the result with extra caution")
    if quote_check["n_quotes"] and quote_check["n_found"] < quote_check["n_quotes"]:
        warnings.append(f"{quote_check['n_quotes'] - quote_check['n_found']} of "
                        f"{quote_check['n_quotes']} cited quotes checked do not occur in the target"
                        " (quotes in refused observations are not counted)")
    warnings += quote_notes
    if not generator_labs:
        warnings.append("no --generator-lab declared: if the reader's own lab wrote or edited "
                        "this text, the read is self-assessment")

    results = {
        "task": args.task,
        "prompt": {"template": prompt["template"], "sha256": prompt["sha256"],
                   "rendered_sha256": prompt["rendered_sha256"], "provenance": provenance,
                   "source": PAPER},
        "reader": {"kind": identity.get("kind"), "model": identity.get("model"),
                   "lab": reader_lab},
        "generator_labs_excluded": generator_labs,
        **parsed,
        "quote_check": quote_check,
    }
    return build_output(
        task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
        target_path=str(target), target_words=words, baseline=None, results=results,
        claim_license=from_legacy(_claim_license(), task_surface=TASK_SURFACE),
        warnings=warnings or None,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("target", type=Path, help="UTF-8 text to read")
    p.add_argument("--task", choices=sorted(TASKS), default="ideas-prose")
    p.add_argument("--emit-prompt", action="store_true",
                   help="print the rendered {system, user} prompt as JSON and exit")
    p.add_argument("--reader", choices=READERS, default="response",
                   help="where the answer comes from (default: a saved --response file)")
    p.add_argument("--response", type=Path, default=None,
                   help="plain-text answer saved from running the --emit-prompt output")
    p.add_argument("--prompt-sha256", default=None,
                   help="with --response: the rendered_sha256 that --emit-prompt printed for the "
                        "prompt the answer came from; records the operator's attestation for this "
                        "target and task (a mismatch is refused; without it the prompt provenance "
                        "is recorded as unverified)")
    p.add_argument("--reader-model", default=None,
                   help="the reader's model id (sent to an API reader; recorded otherwise)")
    p.add_argument("--reader-lab", default=None,
                   help="the lab of an imported (--response) reader whose model name does not "
                        "identify it; a live backend's own lab is always used, and a "
                        "contradicting value is an error")
    p.add_argument("--generator-lab", action="append", default=None,
                   help="a lab or model family that wrote or edited the target, e.g. anthropic, "
                        "claude, gpt, gemini (repeatable); a reader from that lab, or of "
                        "unknown lab, is refused, and an unknown name is an error")
    p.add_argument("--max-tokens", type=int, default=8192)
    p.add_argument("--json", action="store_true", help="print the envelope to stdout")
    p.add_argument("--out", type=Path, default=None, help="write the envelope to this path")
    return p


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    args = build_arg_parser().parse_args(argv)
    if args.emit_prompt:
        try:
            text = args.target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            sys.stderr.write(f"[{TOOL_NAME}] cannot read target: {exc}\n")
            return 2
        print(json.dumps(render_prompt(args.task, text), indent=2, ensure_ascii=False))
        return 0
    envelope = build_envelope(args)
    out = json.dumps(envelope, indent=2, sort_keys=True, ensure_ascii=False)
    if args.out:
        args.out.write_text(out + "\n", encoding="utf-8")
    if args.json or not args.out:
        print(out)
    return 0 if envelope.get("available", True) else 3


if __name__ == "__main__":
    raise SystemExit(main())
