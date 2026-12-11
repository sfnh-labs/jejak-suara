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
  - JEJAK_CLAUDE_WINDOW_USD  the most the pipeline spends on Claude in any
                         5 hours, the length of a Claude usage window,
                         counted at API prices (default 3; 0 = no cap)

Every call's cost, as `claude -p` reports it, goes to claude_usage.jsonl
beside jejak.db. Once the last 5 hours reach the cap, Claude is off for
the rest of the run: summaries fall back to Ollama, and the point review
stops and carries on in a later run. Only the pipeline's own calls count,
not interactive Claude Code sessions, which share the same plan.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

ENGINE = os.environ.get("JEJAK_LLM", "claude")
CLAUDE_MODEL = os.environ.get("JEJAK_CLAUDE_MODEL", "sonnet")
CLAUDE_EFFORT = os.environ.get("JEJAK_CLAUDE_EFFORT", "high")
CLAUDE_TIMEOUT = 300
# Consecutive failures after which Claude is left alone for the rest of the run.
MAX_FAILURES = 3
WINDOW_HOURS = 5
WINDOW_USD = float(os.environ.get("JEJAK_CLAUDE_WINDOW_USD", "3"))
LEDGER = Path(__file__).resolve().parent.parent.joinpath("jejak.db").resolve().parent / "claude_usage.jsonl"
KEEP_DAYS = 2
_ledger_lock = threading.Lock()


class ClaudeUnavailable(RuntimeError):
    """Claude could not answer this call."""


class OverBudget(ClaudeUnavailable):
    """The pipeline has spent its Claude allowance for this usage window."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _record(cost: float, model: str) -> None:
    line = json.dumps({"at": _now().isoformat(timespec="seconds"), "usd": round(cost, 6), "model": model})
    with _ledger_lock, open(LEDGER, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _entries() -> list[dict]:
    try:
        lines = LEDGER.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines:
        try:
            e = json.loads(line)
            out.append({"at": datetime.fromisoformat(e["at"]), "usd": float(e["usd"]),
                        "model": e.get("model", "")})
        except (ValueError, KeyError, TypeError):
            continue
    return out


def spent(hours: float = WINDOW_HOURS) -> float:
    """What the pipeline's Claude calls cost in the last `hours`, at API prices."""
    since = _now() - timedelta(hours=hours)
    return sum(e["usd"] for e in _entries() if e["at"] >= since)


def over_budget() -> bool:
    return WINDOW_USD > 0 and spent() >= WINDOW_USD


def prune() -> None:
    """Drop ledger lines older than KEEP_DAYS; the window needs only hours."""
    since = _now() - timedelta(days=KEEP_DAYS)
    with _ledger_lock:
        kept = [e for e in _entries() if e["at"] >= since]
        if LEDGER.exists():
            LEDGER.write_text("".join(json.dumps({"at": e["at"].isoformat(timespec="seconds"),
                                                  "usd": e["usd"], "model": e["model"]}) + "\n"
                                      for e in kept), encoding="utf-8")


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
    if over_budget():
        raise OverBudget(f"spent ${spent():.2f} of ${WINDOW_USD:.2f} in the last {WINDOW_HOURS} hours")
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
    used = list((r.get("modelUsage") or {}).keys())
    if r.get("total_cost_usd"):
        _record(float(r["total_cost_usd"]), used[0] if used else CLAUDE_MODEL)
    if r.get("is_error"):
        raise ClaudeUnavailable(f"{r.get('subtype')}: {str(r.get('result'))[:200]}")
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
            if missing or isinstance(e, OverBudget) or state.failures >= MAX_FAILURES:
                state.down = str(e)
                print(f"llm: Claude off for the rest of this run ({e}); using {fallback_model}")
            else:
                print(f"llm: Claude failed ({e}); {fallback_model} answers this one")
    out = fallback(messages)
    out.setdefault("model", fallback_model)
    return out
