#!/usr/bin/env python3
"""Answer one SETEC judge request with a headless Claude Code call.

    SETEC_HOST_JUDGE_CMD="python3 tools/claude_host_judge.py --model claude-sonnet-5-5"

The `agent_host` judge backend writes a request to stdin and reads the judgment
from stdout (specs/35-host-delegated-judge.md). This command passes the request to
`claude -p` with the named model, no tools, no MCP servers and no customizations,
and prints the reply only when it is one complete JSON object. Anything else exits
non-zero with nothing on stdout, so a bad reply can never be stored as labels. One
slip is repaired: a label word written without its quotes. The receipt counts these.

A reply that hits the output limit needs care. Claude Code then asks the model to
carry on, and its final `result` may hold only the last piece, with `is_error`
false. So this command reads the event stream and refuses any run that took more
than one model message.

Exit codes: 0 judged, 1 failed, 2 bad arguments, 75 stopped at a usage limit (try
again after the reset). The core stops the whole command after
SETEC_HOST_JUDGE_TIMEOUT seconds (120 by default); set that higher than --timeout.

Environment:
  SETEC_HOST_JUDGE_RECEIPT  file for a JSON receipt: outcome, model, time, settings,
                            tokens and usage-window readings. It never holds text.
  SETEC_CLAUDE_COMMAND      JSON array that starts Claude Code; default ["claude"].

Billing: API-key and cloud-provider variables are removed, so the call uses the
signed-in subscription. A run that reports an API key, or paid usage credits, is
refused. Two things the CLI does not allow: setting a temperature (the receipt says
the requested one was not applied), and dropping the short context block it adds to
every subscription call (account email, working folder, platform and date).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_LIMIT = 0, 1, 2, 75
EFFORTS = ("low", "medium", "high", "xhigh", "max")
RECEIPT_ENV = "SETEC_HOST_JUDGE_RECEIPT"
COMMAND_ENV = "SETEC_CLAUDE_COMMAND"
# A full id names one model. An alias ("sonnet") moves when a new model ships.
_FULL_MODEL_ID = re.compile(r"claude-[a-z0-9]+(?:-[a-z0-9]+)*-\d[a-z0-9-]*")
_LIMIT_TEXT = re.compile(r"(?i)\bhit your\b[^\n]{0,40}\blimit\b|\busage limit\b|\busage credits\b")
# A label from a closed list that the model wrote without quotes: `"role":support,`.
_BARE_LABEL = re.compile(
    r'("(?:role|mode|guard_strength|objection_strength)"\s*:\s*)(?!(?:null|true|false)\b)([a-z][a-z_-]*)(?=\s*[,}])')
_DROP_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_")
_DROP_NAMES = {"CLAUDECODE", "CLAUDE_EFFORT", "MAX_THINKING_TOKENS"}
_KEEP_NAMES = {"CLAUDE_CODE_OAUTH_TOKEN"}  # a subscription sign-in for headless machines


class JudgeStop(Exception):
    """The call produced no usable judgment. ``outcome`` is a short code."""

    def __init__(self, outcome: str, detail: str) -> None:
        super().__init__(detail)
        self.outcome = outcome
        self.detail = detail


def child_environment(max_tokens: int) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if k in _KEEP_NAMES
           or not (k.upper().startswith(_DROP_PREFIXES) or k.upper() in _DROP_NAMES)}
    env.update({
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(max_tokens),
        "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",  # an "@name" in a document is only text
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    })
    return env


def _stop_tree(proc: subprocess.Popen) -> None:
    """End the command and everything it started, so no pipe stays open."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       stdin=subprocess.DEVNULL, capture_output=True)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.kill()
    proc.communicate()


def run_claude(request: dict[str, Any], *, model: str, effort: str, timeout: float) -> str:
    """One `claude -p` call. Returns its event stream."""
    try:
        command = json.loads(os.environ.get(COMMAND_ENV) or '["claude"]')
    except ValueError:
        command = None
    if not (isinstance(command, list) and command and all(isinstance(c, str) for c in command)):
        raise JudgeStop("not_started", f"{COMMAND_ENV} must be a JSON array of strings")
    system = str(request["system"])
    if request.get("no_verdict"):
        system += "\n\n" + str(request["no_verdict"])
    # The working folder's name reaches the model, so it is the same for every call.
    workdir = Path(tempfile.gettempdir()) / "setec-claude-judge"
    workdir.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="setec-judge-") as scratch:
        system_file = Path(scratch) / "system.txt"
        system_file.write_text(system, encoding="utf-8")
        argv = [*command, "-p", "--model", model, "--effort", effort,
                "--safe-mode", "--tools", "", "--strict-mcp-config",
                "--disable-slash-commands", "--no-session-persistence",
                "--system-prompt-file", str(system_file),
                "--output-format", "stream-json", "--verbose"]
        try:
            proc = subprocess.Popen(
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                cwd=workdir, env=child_environment(int(request["max_tokens"])),
                start_new_session=os.name != "nt",
            )
        except OSError as exc:
            raise JudgeStop("not_started", f"cannot start Claude Code: {exc}") from exc
        try:
            out, err = proc.communicate(str(request["content"]).encode("utf-8"), timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_tree(proc)
            raise JudgeStop("timeout", f"no reply after {timeout:g} seconds") from None
    if not out.strip():
        tail = err.decode("utf-8", "replace").strip()[-300:]
        raise JudgeStop("not_started", f"no output (exit {proc.returncode}): {tail}")
    return out.decode("utf-8", "replace")


def _events(stream: str) -> list[dict[str, Any]]:
    events = []
    for line in stream.splitlines():
        if line.strip():
            try:
                event = json.loads(line)
            except ValueError:
                raise JudgeStop("bad_stream", "a line of the event stream is not JSON") from None
            if isinstance(event, dict):
                events.append(event)
    return events


def read_reply(stream: str, *, model: str, receipt: dict[str, Any]) -> dict[str, Any]:
    """The judgment in ``stream``, or :class:`JudgeStop`. Fills ``receipt``."""
    events = _events(stream)
    messages: dict[str, dict[str, Any]] = {}  # model messages by id, without CLI notices
    cut_off = False
    limited = paid = False
    init: dict[str, Any] = {}
    result: dict[str, Any] | None = None
    for event in events:
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            init = event
            receipt["cli_version"] = event.get("claude_code_version")
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            limited |= info.get("status") == "rejected"
            paid |= info.get("isUsingOverage") is True
            receipt["usage_windows"] = {
                name: {"used": window.get("utilization"), "resets_at": window.get("resetsAt")}
                for name, window in (info.get("unifiedWindows") or {}).items()
                if isinstance(window, dict)
            }
        elif kind == "assistant":
            message = event.get("message") or {}
            cut_off |= event.get("error") == "max_output_tokens"
            if message.get("model") == "<synthetic>":
                continue
            kept = messages.setdefault(str(message.get("id")), {"model": message.get("model"), "text": ""})
            kept["text"] += "".join(
                block.get("text", "") for block in message.get("content") or []
                if isinstance(block, dict) and block.get("type") == "text"
            )
        elif kind == "result":
            result = event

    if result is None:
        raise JudgeStop("bad_stream", "the event stream has no result")
    usage = result.get("usage") or {}
    receipt["tokens"] = {
        "input": sum(usage.get(k) or 0 for k in (
            "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
        "output": usage.get("output_tokens"),
        "thinking": (usage.get("output_tokens_details") or {}).get("thinking_tokens"),
    }
    notice = str(result.get("result") or "")
    failed = result.get("is_error") is not False
    if failed and (limited or result.get("api_error_status") == 429 or _LIMIT_TEXT.search(notice)):
        raise JudgeStop("usage_limit", "the subscription's usage limit was reached")
    if paid:
        raise JudgeStop("usage_limit", "the call ran on paid usage credits; stopping")
    if init.get("apiKeySource") not in (None, "none"):
        raise JudgeStop("billing", "Claude Code used an API key, not the subscription")
    if init.get("tools") or init.get("mcp_servers"):
        raise JudgeStop("not_isolated", "Claude Code started with tools or MCP servers")
    # Silence is not isolation. A failed call has no labels to keep, so its own error is reported below.
    if not failed and (init.get("apiKeySource"), init.get("tools"), init.get("mcp_servers")) != ("none", [], []):
        raise JudgeStop("not_isolated", "Claude Code did not report its sign-in, tools and MCP servers")
    if cut_off or len(messages) > 1 or result.get("stop_reason") == "max_tokens":
        raise JudgeStop("cut_off", "the reply hit the output limit")
    if failed:
        raise JudgeStop("api_error", f"Claude Code reported an error (HTTP {result.get('api_error_status')})")
    if len(messages) != 1:
        raise JudgeStop("bad_stream", "the event stream has no model message")
    (message,) = messages.values()
    if message["model"] != model:
        raise JudgeStop("wrong_model", f"asked for {model}, answered by {message['model']}")
    if result.get("stop_reason") != "end_turn":
        raise JudgeStop("unfinished", f"the model stopped with {result.get('stop_reason')!r}")
    judgment, receipt["labels_quoted"] = parse_object(message["text"])
    return judgment


def parse_object(text: str) -> tuple[dict[str, Any], int]:
    """``text`` as one JSON object, bare or in one code fence, and the labels repaired.

    One repair, tried only when the text does not parse: put quotes around a bare label
    word. The word itself is never changed. Anything else that is broken is refused.
    """
    body = text.strip()
    fence = re.fullmatch(r"```(?:json)?\s*\n(.*)\n\s*```", body, re.DOTALL)
    body = fence.group(1) if fence else body
    quoted = 0
    try:
        try:
            value = json.loads(body)
        except ValueError:
            repaired, quoted = _BARE_LABEL.subn(r'\1"\2"', body)
            value = json.loads(repaired)
    except ValueError as exc:
        where = getattr(exc, "pos", "?")
        raise JudgeStop("malformed_json", f"the reply is not valid JSON (at character {where})") from None
    if not isinstance(value, dict):
        raise JudgeStop("malformed_json", "the reply is JSON but not an object")
    return value, quoted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--model", required=True, help="Full model id, such as claude-sonnet-5-5.")
    parser.add_argument("--effort", choices=EFFORTS, default="low")
    parser.add_argument("--timeout", type=float, default=1800, help="Seconds for the call (default 1800).")
    args = parser.parse_args(argv)
    if not _FULL_MODEL_ID.fullmatch(args.model):
        parser.error(f"--model needs a full model id, not {args.model!r}")
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict):
            raise ValueError("not an object")
        for key in ("system", "content", "max_tokens"):
            request[key]
        if int(request["max_tokens"]) < 1:
            raise ValueError("max_tokens")
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(f"stdin is not a judge request: {exc!r}")

    receipt: dict[str, Any] = {
        "outcome": None, "detail": None, "model": args.model,
        "judged_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "effort": args.effort, "max_tokens": int(request["max_tokens"]),
        "temperature_requested": request.get("temperature"), "temperature_applied": False,
    }
    started = time.monotonic()
    judgment = None
    try:
        stream = run_claude(request, model=args.model, effort=args.effort, timeout=args.timeout)
        judgment = read_reply(stream, model=args.model, receipt=receipt)
        receipt["outcome"] = "judged"
    except JudgeStop as stop:
        receipt["outcome"], receipt["detail"] = stop.outcome, stop.detail
    receipt["seconds"] = round(time.monotonic() - started, 1)
    if os.environ.get(RECEIPT_ENV):
        Path(os.environ[RECEIPT_ENV]).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    if judgment is None:
        print(f"claude_host_judge: {receipt['outcome']}: {receipt['detail']}", file=sys.stderr)
        return EXIT_LIMIT if receipt["outcome"] == "usage_limit" else EXIT_FAILED
    sys.stdout.write(json.dumps(judgment) + "\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
