"""Which model writes: Claude through the local Claude Code subscription
(`claude -p`), with the local Ollama model as the fallback.

Compared on 30 records (Dec 2026), Sonnet wrote 4.6 cited bullets in 11s where
qwen2.5:7b wrote 2.5 in 20s, left a third of its summaries at one bullet, and
once put a statement in the wrong person's mouth. Opus was no better than
Sonnet. So Sonnet writes, and Ollama takes over when Claude can't answer: the
CLI missing, not signed in, out of usage, or failing repeatedly.

No API key is involved: ANTHROPIC_API_KEY is removed from the CLI's
environment so a key set for something else can never bill these calls.

Settings:
  - JEJAK_LLM            claude (default) | ollama
  - JEJAK_CLAUDE_MODEL   default: sonnet
  - JEJAK_CLAUDE_EFFORT  default: high
  - JEJAK_CLAUDE_BIN     the claude executable, when not on PATH or in
                         ~/.local/bin (launchd starts jobs with a bare PATH)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable

ENGINE = os.environ.get("JEJAK_LLM", "claude")
CLAUDE_MODEL = os.environ.get("JEJAK_CLAUDE_MODEL", "sonnet")
CLAUDE_EFFORT = os.environ.get("JEJAK_CLAUDE_EFFORT", "high")
CLAUDE_TIMEOUT = 300
# Consecutive failures after which Claude is left alone for the rest of the run.
MAX_FAILURES = 3


class ClaudeUnavailable(RuntimeError):
    """Claude could not answer this call."""


class _State:
    down: str | None = None  # why Claude is off for the rest of this process
    failures = 0


state = _State()


def claude_bin() -> str | None:
    found = os.environ.get("JEJAK_CLAUDE_BIN") or shutil.which("claude")
    if found:
        return found
    home = Path.home() / ".local" / "bin" / "claude"
    return str(home) if home.exists() else None


def claude_chat(messages: list[dict], schema: dict | None = None, effort: str | None = None) -> dict:
    """One answer from `claude -p`, shaped like an Ollama chat response:
    {"message": {"content": text}, "model": "claude/<id>"}, plus
    "structured" (the parsed object) when `schema` is given."""
    exe = claude_bin()
    if not exe:
        raise ClaudeUnavailable("the claude CLI is not installed or not on PATH")
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    user = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
    cmd = [exe, "-p", "--output-format", "json", "--model", CLAUDE_MODEL,
           "--effort", effort or CLAUDE_EFFORT, "--tools", "", "--no-session-persistence"]
    if system:
        cmd += ["--system-prompt", system]
    if schema:
        cmd += ["--json-schema", json.dumps(schema)]
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    try:
        p = subprocess.run(cmd, input=user, capture_output=True, text=True, cwd="/",
                           timeout=CLAUDE_TIMEOUT, env=env)
    except subprocess.TimeoutExpired as e:
        raise ClaudeUnavailable(f"no answer in {CLAUDE_TIMEOUT}s") from e
    try:
        r = json.loads(p.stdout)
    except ValueError as e:
        raise ClaudeUnavailable(f"exit {p.returncode}: {(p.stderr or p.stdout).strip()[:200]}") from e
    if r.get("is_error"):
        raise ClaudeUnavailable(f"{r.get('subtype')}: {str(r.get('result'))[:200]}")
    used = list((r.get("modelUsage") or {}).keys())
    out = {"message": {"content": (r.get("result") or "").strip()},
           "model": f"claude/{used[0] if used else CLAUDE_MODEL}"}
    if schema:
        if not isinstance(r.get("structured_output"), dict):
            raise ClaudeUnavailable("no structured output")
        out["structured"] = r["structured_output"]
    return out


def chat(messages: list[dict], fallback: Callable[[list[dict]], dict], fallback_model: str) -> dict:
    """Claude's answer, or `fallback`'s (the Ollama call) when Claude can't
    give one. The result's "model" says which answered."""
    if ENGINE == "claude" and state.down is None:
        try:
            out = claude_chat(messages)
            state.failures = 0
            return out
        except ClaudeUnavailable as e:
            state.failures += 1
            missing = claude_bin() is None
            if missing or state.failures >= MAX_FAILURES:
                state.down = str(e)
                print(f"llm: Claude off for the rest of this run ({e}); using {fallback_model}")
            else:
                print(f"llm: Claude failed ({e}); {fallback_model} answers this one")
    out = fallback(messages)
    out.setdefault("model", fallback_model)
    return out
