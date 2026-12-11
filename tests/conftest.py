import pytest

from jejak import llm


@pytest.fixture(autouse=True)
def _claude_ledger(tmp_path, monkeypatch):
    """No test reads or writes the real claude_usage.jsonl."""
    monkeypatch.setattr(llm, "LEDGER", tmp_path / "claude_usage.jsonl")
