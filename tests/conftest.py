import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jejak import llm  # noqa: E402


@pytest.fixture(autouse=True)
def _claude_ledger(tmp_path, monkeypatch):
    """No test reads or writes the real claude_usage.jsonl."""
    monkeypatch.setattr(llm, "LEDGER", tmp_path / "claude_usage.jsonl")
