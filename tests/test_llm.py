"""jejak/llm.py: Claude through `claude -p`, Ollama when it can't answer."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import llm  # noqa: E402

MSGS = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(llm, "state", llm._State())
    monkeypatch.setattr(llm, "ENGINE", "claude")
    monkeypatch.setattr(llm, "claude_bin", lambda: "/bin/claude")


def _cli(monkeypatch, reply: dict | str, seen: list | None = None):
    def run(cmd, **kw):
        if seen is not None:
            seen.append((cmd, kw))
        out = reply if isinstance(reply, str) else json.dumps(reply)
        return subprocess.CompletedProcess(cmd, 0, out, "")
    monkeypatch.setattr(llm.subprocess, "run", run)


def _ollama(messages):
    return {"message": {"content": "dari qwen"}}


def test_claude_answers_and_says_which_model(monkeypatch):
    seen: list = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    _cli(monkeypatch, {"is_error": False, "result": " - poin [Sumber 1] ",
                       "modelUsage": {"claude-sonnet-5-5": {}}}, seen)
    out = llm.chat(MSGS, _ollama, "ollama/qwen")
    assert out == {"message": {"content": "- poin [Sumber 1]"}, "model": "claude/claude-sonnet-5-5"}
    cmd, kw = seen[0]
    assert cmd[cmd.index("--system-prompt") + 1] == "sys" and kw["input"] == "hi"
    assert cmd[cmd.index("--tools") + 1] == ""
    # The subscription, never an API key set for something else.
    assert "ANTHROPIC_API_KEY" not in kw["env"]


def test_one_failure_falls_back_for_that_call_only(monkeypatch):
    _cli(monkeypatch, {"is_error": True, "subtype": "error_during_execution", "result": "boom"})
    out = llm.chat(MSGS, _ollama, "ollama/qwen")
    assert out["model"] == "ollama/qwen" and out["message"]["content"] == "dari qwen"
    assert llm.state.down is None


def test_repeated_failures_leave_claude_alone_for_the_run(monkeypatch):
    _cli(monkeypatch, "not json")
    for _ in range(llm.MAX_FAILURES):
        llm.chat(MSGS, _ollama, "ollama/qwen")
    assert llm.state.down
    calls: list = []
    _cli(monkeypatch, {"is_error": False, "result": "ok", "modelUsage": {"m": {}}}, calls)
    assert llm.chat(MSGS, _ollama, "ollama/qwen")["model"] == "ollama/qwen"
    assert not calls


def test_no_cli_goes_straight_to_ollama(monkeypatch):
    monkeypatch.setattr(llm, "claude_bin", lambda: None)
    assert llm.chat(MSGS, _ollama, "ollama/qwen")["model"] == "ollama/qwen"
    assert llm.state.down


def test_a_timeout_is_a_failure_not_a_crash(monkeypatch):
    def run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    monkeypatch.setattr(llm.subprocess, "run", run)
    assert llm.chat(MSGS, _ollama, "ollama/qwen")["model"] == "ollama/qwen"


def test_engine_ollama_never_calls_claude(monkeypatch):
    monkeypatch.setattr(llm, "ENGINE", "ollama")
    calls: list = []
    _cli(monkeypatch, {"is_error": False, "result": "x"}, calls)
    assert llm.chat(MSGS, _ollama, "ollama/qwen")["model"] == "ollama/qwen"
    assert not calls


def test_structured_output(monkeypatch):
    seen: list = []
    _cli(monkeypatch, {"is_error": False, "result": "", "structured_output": {"answer": "ya"},
                       "modelUsage": {"claude-sonnet-5-5": {}}}, seen)
    out = llm.claude_chat(MSGS, schema={"type": "object"})
    assert out["structured"] == {"answer": "ya"}
    assert json.loads(seen[0][0][seen[0][0].index("--json-schema") + 1]) == {"type": "object"}


def test_each_call_is_metered_and_the_window_cap_turns_claude_off(monkeypatch):
    monkeypatch.setattr(llm, "WINDOW_USD", 0.05)
    _cli(monkeypatch, {"is_error": False, "result": "ok", "total_cost_usd": 0.03,
                       "modelUsage": {"claude-sonnet-5-5": {}}})
    assert llm.chat(MSGS, _ollama, "ollama/qwen")["model"] == "claude/claude-sonnet-5-5"
    assert llm.spent() == pytest.approx(0.03) and not llm.over_budget()
    llm.chat(MSGS, _ollama, "ollama/qwen")
    assert llm.over_budget()
    # Over the cap: no call is made, Ollama answers, and Claude stays off.
    calls: list = []
    _cli(monkeypatch, {"is_error": False, "result": "ok", "modelUsage": {"m": {}}}, calls)
    assert llm.chat(MSGS, _ollama, "ollama/qwen")["model"] == "ollama/qwen"
    assert not calls and "spent" in llm.state.down


def test_only_the_last_five_hours_count_and_old_lines_are_pruned():
    from datetime import timedelta
    old = (llm._now() - timedelta(hours=6)).isoformat(timespec="seconds")
    ancient = (llm._now() - timedelta(days=3)).isoformat(timespec="seconds")
    recent = llm._now().isoformat(timespec="seconds")
    llm.LEDGER.write_text("".join(json.dumps({"at": a, "usd": u, "model": "m"}) + "\n"
                                  for a, u in [(ancient, 9), (old, 5), (recent, 1)]) + "garbage\n")
    assert llm.spent() == pytest.approx(1)
    assert llm.spent(hours=24) == pytest.approx(6)
    llm.prune()
    assert len(llm.LEDGER.read_text().splitlines()) == 2


def test_no_cap_when_set_to_zero(monkeypatch):
    monkeypatch.setattr(llm, "WINDOW_USD", 0)
    llm._record(100, "m")
    assert not llm.over_budget()
