#!/usr/bin/env python3
"""tools/claude_host_judge.py against a scripted stand-in for Claude Code.

No model is called. The event streams copy the shape of real `claude -p
--output-format stream-json` output, with invented content.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
WRAPPER = ROOT / "tools" / "claude_host_judge.py"
MODEL = "claude-invented-1-0"
REPLY = '{"paragraphs": [{"index": 0, "role": "thesis"}]}'
REQUEST = {"system": "Label it.", "no_verdict": "No verdict.", "content": "[0] An invented café.",
           "max_tokens": 9000, "temperature": 0.0}

STAND_IN = """\
import json, os, pathlib, sys, time
here = pathlib.Path(__file__).parent
argv = sys.argv[1:]
# Only what the tests ask about: the real environment may hold real credentials.
env = {name: os.environ.get(name) for name in (
    "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_MAX_OUTPUT_TOKENS")}
(here / "seen.json").write_text(json.dumps({
    "argv": argv,
    "env": {name: value if value in (None, "sign-in", "9000") else "other" for name, value in env.items()},
    "billing_names": [name for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK")
                      if name in os.environ],
    "stdin": sys.stdin.buffer.read().decode("utf-8"),
    "system": open(argv[argv.index("--system-prompt-file") + 1], encoding="utf-8").read()}))
script = json.loads((here / "script.json").read_text())
time.sleep(script["sleep"])
sys.stdout.write(script["stdout"])
sys.stderr.write(script["stderr"])
sys.exit(script["exit"])
"""


def init(**extra):
    return {"type": "system", "subtype": "init", "claude_code_version": "0.0.0",
            "tools": [], "mcp_servers": [], "apiKeySource": "none", **extra}


def message(text, *, id="m1", model=MODEL, **extra):
    return {"type": "assistant", "message": {"id": id, "model": model, "content": [
        {"type": "text", "text": text}]}, **extra}


def limits(**extra):
    return {"type": "rate_limit_event", "rate_limit_info": {
        "status": "allowed", "isUsingOverage": False,
        "unifiedWindows": {"five_hour": {"utilization": 0.25, "resetsAt": 100}}, **extra}}


def result(text=REPLY, **extra):
    return {"type": "result", "is_error": False, "stop_reason": "end_turn", "api_error_status": None,
            "result": text, "usage": {"input_tokens": 5, "cache_read_input_tokens": 7, "output_tokens": 11},
            **extra}


@pytest.fixture
def ask(tmp_path):
    """Run the command once against a script; returns (process, receipt, what the stand-in saw)."""
    (tmp_path / "stand_in.py").write_text(STAND_IN, encoding="utf-8")

    def go(events=(), *, stdout=None, stderr="", exit=0, sleep=0, args=(), env=None, model=MODEL,
           request=json.dumps(REQUEST)):
        text = "\n".join(map(json.dumps, events)) if stdout is None else stdout
        (tmp_path / "script.json").write_text(
            json.dumps({"stdout": text, "stderr": stderr, "exit": exit, "sleep": sleep}))
        done = subprocess.run(
            [sys.executable, str(WRAPPER), "--model", model, *args], input=request,
            capture_output=True, text=True, encoding="utf-8", timeout=60,
            env={**os.environ, "SETEC_HOST_JUDGE_RECEIPT": str(tmp_path / "receipt.json"),
                 "SETEC_CLAUDE_COMMAND": json.dumps([sys.executable, str(tmp_path / "stand_in.py")]),
                 **(env or {})})
        read = lambda name: json.loads((tmp_path / name).read_text()) if (tmp_path / name).exists() else None
        return done, read("receipt.json"), read("seen.json")

    return go


def test_a_complete_reply_is_printed_and_the_receipt_names_the_judge(ask):
    done, receipt, _ = ask([init(), limits(), message(REPLY), result()], args=["--effort", "medium"])
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == json.loads(REPLY)
    assert (receipt["outcome"], receipt["model"], receipt["effort"]) == ("judged", MODEL, "medium")
    assert receipt["judged_at"][:2] == "20"
    assert receipt["tokens"] == {"input": 12, "output": 11, "thinking": None}
    assert receipt["usage_windows"] == {"five_hour": {"used": 0.25, "resets_at": 100}}
    assert receipt["temperature_applied"] is False
    assert "invented caf" not in json.dumps(receipt) and "thesis" not in json.dumps(receipt)


def test_the_call_has_no_tools_no_api_key_and_the_requested_limit(ask):
    _, _, seen = ask([init(), message(REPLY), result()], env={
        "ANTHROPIC_API_KEY": "invented", "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
        "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_OAUTH_TOKEN": "sign-in"})
    argv = seen["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--model") + 1] == MODEL
    assert {"--safe-mode", "--strict-mcp-config", "--no-session-persistence"} <= set(argv)
    assert seen["billing_names"] == []
    assert seen["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "sign-in"
    assert seen["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "9000"
    assert seen["stdin"] == REQUEST["content"]
    assert seen["system"] == "Label it.\n\nNo verdict."


HALF = len(REPLY) // 2
REFUSED = {
    # The CLI carries on after the limit and reports the last piece as a success.
    "continued after a cut": ("cut_off", [
        init(), message(REPLY[:HALF]), message(REPLY[HALF:], id="m2"), result(REPLY[HALF:])]),
    # The last piece can even be a whole object by itself.
    "cut, last piece parses": ("cut_off", [
        init(), message(REPLY[:HALF]), message(REPLY, id="m2"), result()]),
    "limit reported": ("cut_off", [
        init(), message(REPLY), message("limit", id="n", model="<synthetic>", error="max_output_tokens"), result()]),
    "stop at max tokens": ("cut_off", [init(), message(REPLY), result(stop_reason="max_tokens")]),
    "broken JSON": ("malformed_json", [init(), message(REPLY[:HALF]), result(REPLY[:HALF])]),
    "prose around JSON": ("malformed_json", [init(), message("Here it is: " + REPLY), result()]),
    "JSON list": ("malformed_json", [init(), message("[1]"), result("[1]")]),
    "another model": ("wrong_model", [init(), message(REPLY, model="claude-other-2-0"), result()]),
    "refusal": ("unfinished", [init(), message(REPLY), result(stop_reason="refusal")]),
    "server error": ("api_error", [init(), result("Overloaded", is_error=True, api_error_status=529)]),
    "API key": ("billing", [init(apiKeySource="ANTHROPIC_API_KEY"), message(REPLY), result()]),
    "tools on": ("not_isolated", [init(tools=["Bash"]), message(REPLY), result()]),
    "no start event": ("not_isolated", [message(REPLY), result()]),
    **{f"start event without {field}": ("not_isolated", [
        {k: v for k, v in init().items() if k != field}, message(REPLY), result()])
       for field in ("apiKeySource", "tools", "mcp_servers")},
    "no result": ("bad_stream", [init(), message(REPLY)]),
}


@pytest.mark.parametrize("case", REFUSED)
def test_a_reply_that_is_not_whole_fails_loudly_and_prints_no_labels(ask, case):
    outcome, events = REFUSED[case]
    done, receipt, _ = ask(events)
    assert done.returncode == 1
    assert done.stdout == ""
    assert receipt["outcome"] == outcome
    assert outcome in done.stderr


@pytest.mark.parametrize("events", [
    [init(), limits(status="rejected"), result("Stopped", is_error=True)],
    [init(), result("You've hit your session limit", is_error=True)],
    [init(), result("Too many", is_error=True, api_error_status=429)],
    # A good reply that was paid for with usage credits still stops the work.
    [init(), limits(isUsingOverage=True), message(REPLY), result()],
], ids=["window rejected", "notice", "http 429", "paid credits"])
def test_a_usage_limit_has_its_own_exit_code(ask, events):
    done, receipt, _ = ask(events)
    assert (done.returncode, done.stdout, receipt["outcome"]) == (75, "", "usage_limit")


def test_one_code_fence_is_accepted(ask):
    done, _, _ = ask([init(), message(f"```json\n{REPLY}\n```"), result()])
    assert json.loads(done.stdout) == json.loads(REPLY)


def test_a_label_without_quotes_is_quoted_and_counted(ask):
    good = json.dumps({"paragraphs": [
        {"index": 0, "role": "support", "mode": "argumentation", "guard_strength": "weak",
         "claim_ref": "c1", "objection_strength": None}]})
    slipped = good.replace('"weak"', "weak").replace('"support"', "support")
    done, receipt, _ = ask([init(), message(slipped), result()])
    assert json.loads(done.stdout) == json.loads(good)
    assert (receipt["outcome"], receipt["labels_quoted"]) == ("judged", 2)
    done, receipt, _ = ask([init(), message(good), result()])
    assert (json.loads(done.stdout), receipt["labels_quoted"]) == (json.loads(good), 0)


@pytest.mark.parametrize("broken", [
    '{"paragraphs": [{"index": 0, "role": support, "claim_ref": c1}]}',
    '{"paragraphs": [{"index": 0, "role": support',
    '{"paragraphs": [{"index": 0, "role": support or proposal}]}',
])
def test_any_other_slip_is_still_refused(ask, broken):
    done, receipt, _ = ask([init(), message(broken), result()])
    assert (done.returncode, done.stdout, receipt["outcome"]) == (1, "", "malformed_json")


def test_a_call_that_hangs_is_stopped(ask):
    done, receipt, _ = ask([init(), message(REPLY), result()], sleep=30, args=["--timeout", "3"])
    assert (done.returncode, done.stdout, receipt["outcome"]) == (1, "", "timeout")
    assert receipt["seconds"] < 20


def test_a_command_that_prints_nothing_reports_its_error(ask):
    done, receipt, _ = ask(stdout="", stderr="not signed in", exit=1)
    assert (done.returncode, receipt["outcome"]) == (1, "not_started")
    assert "not signed in" in receipt["detail"]


@pytest.mark.parametrize("kwargs", [
    {"model": "sonnet"}, {"model": "claude-sonnet"},
    {"request": "not json"}, {"request": '{"system": "s", "content": "c"}'},
])
def test_an_alias_or_a_broken_request_is_refused_before_any_call(ask, kwargs):
    done, _, seen = ask([init(), message(REPLY), result()], **kwargs)
    assert (done.returncode, done.stdout, seen) == (2, "", None)
