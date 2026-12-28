"""jejak/point_review.py: Sonnet answers curation points, measured against the curator."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import db, llm, point_review  # noqa: E402


@pytest.fixture
def conn(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    db.init_db(path)
    c = db.connect(path)
    monkeypatch.setattr(llm, "ENGINE", "claude")
    monkeypatch.setattr(llm, "claude_bin", lambda: "/bin/claude")
    c.execute("INSERT INTO figures (id, name, role, aliases, active) VALUES "
              "('oso', 'Oesman Sapta Odang', 'Ketua Umum Hanura', '[\"OSO\"]', 1), "
              "('prabowo', 'Prabowo Subianto', 'Presiden', '[]', 1)")
    c.execute("INSERT INTO events (id, kind, figure_id, title, event_date, status, created_at) VALUES "
              "(1, 'record', 'prabowo', 'Rapat', date('now'), 'approved', '2026-12-01'), "
              "(2, 'record', 'prabowo', 'Rapat lama', '2025-01-01', 'approved', '2025-01-01')")
    c.execute("INSERT INTO articles (id, figure_id, source, url, title, body, published_at, fetched_at, event_id) "
              "VALUES ('a1', 'prabowo', 'Detik', 'http://x/1', 'OSO bicara', "
              "'Ketua Umum Hanura Oesman Sapta Odang atau OSO berkata: \"Kami siap.\"', date('now'), "
              "'2026-12-01', 1)")
    c.execute("INSERT INTO event_quotes (id, event_id, article_id, quote, speaker, found_at) "
              "VALUES (10, 1, 'a1', 'Kami siap.', 'OSO', '2026-12-01')")
    c.commit()
    return c


def _point(c, pid, kind, event_id, proposal, status="open", by=None):
    c.execute(
        "INSERT INTO curation_points (id, kind, key, event_id, proposal, article_id, paragraph, status, "
        "answered_by, created_at, refreshed_at) VALUES (?, ?, ?, ?, ?, 'a1', 'OSO berkata: \"Kami siap.\"', ?, ?, "
        "'2026-12-01', '2026-12-01')",
        (pid, kind, f"{kind}:{pid}", event_id, json.dumps(proposal), status, by))
    c.commit()


def _sonnet(monkeypatch, answer: dict, seen: list | None = None):
    def fake(messages, schema=None, effort=None):
        if seen is not None:
            seen.append(messages[1]["content"])
        return {"message": {"content": ""}, "model": "claude/claude-sonnet-5-5", "structured": answer}
    monkeypatch.setattr(llm, "claude_chat", fake)


SAID_OSO = {"answer": "ya", "figure_id": "oso", "name": None, "role": None,
            "confidence": "tinggi", "reason": "OSO adalah Oesman Sapta Odang."}


def test_a_speaker_is_asked_with_the_whole_article_and_the_figures_it_names(conn, monkeypatch):
    _point(conn, 1, "pembicara", 1, {"speaker": "OSO", "quote_ids": [10], "figure_id": None})
    seen: list = []
    _sonnet(monkeypatch, SAID_OSO, seen)
    out = point_review.review_points(conn, 10)
    assert out["reviewed"] == 1 and out["left"] == 0
    assert "ARTIKEL LENGKAP" in seen[0] and "- oso: Oesman Sapta Odang" in seen[0]
    r = conn.execute("SELECT answer, figure_id, model FROM point_reviews WHERE point_id = 1").fetchone()
    assert tuple(r) == ("ya", "oso", "claude/claude-sonnet-5-5")


def test_a_point_is_asked_again_only_when_its_proposal_changes(conn, monkeypatch):
    _point(conn, 1, "pembicara", 1, {"speaker": "OSO", "quote_ids": [10], "figure_id": None})
    _sonnet(monkeypatch, SAID_OSO)
    point_review.review_points(conn, 10)
    assert point_review.review_points(conn, 10)["reviewed"] == 0
    conn.execute("UPDATE curation_points SET proposal = ? WHERE id = 1",
                 (json.dumps({"speaker": "OSO", "quote_ids": [10], "figure_id": "prabowo"}),))
    conn.commit()
    assert point_review.review_points(conn, 10)["reviewed"] == 1


def test_curator_answers_first_then_recent_then_the_backlog(conn):
    prop = {"quote_id": 10, "figure_id": "prabowo", "name": "Prabowo", "quote": "Kami siap."}
    _point(conn, 1, "tentang", 2, prop)                       # old
    _point(conn, 2, "tentang", 1, prop)                       # recent
    _point(conn, 3, "tentang", 2, prop, "ya", "curator")     # answered
    _point(conn, 4, "tentang", 1, prop, "auto", "auto")      # not asked
    assert [p["id"] for p in point_review._due(conn, 10)] == [3, 2, 1]


def test_a_skipped_kind_is_not_asked_about(conn, monkeypatch):
    _point(conn, 1, "tentang", 1, {"quote_id": 10, "figure_id": "prabowo", "name": "Prabowo", "quote": "Kami siap."})
    _point(conn, 2, "lini", 1, {"earlier_id": 2, "later_id": 1})
    _sonnet(monkeypatch, {**SAID_OSO, "figure_id": None})
    out = point_review.review_points(conn, 10, ["lini"])
    assert out["reviewed"] == 1 and out["left"] == 0
    assert [r[0] for r in conn.execute("SELECT point_id FROM point_reviews")] == [1]
    assert [p["id"] for p in point_review._due(conn, 10)] == [2]


def test_agreement_is_measured_on_what_the_curator_ruled(conn, monkeypatch):
    _point(conn, 1, "pembicara", 1, {"speaker": "OSO", "quote_ids": [10], "figure_id": None}, "koreksi", "curator")
    conn.execute("UPDATE event_quotes SET figure_id = 'oso', assigned_by = 'curator' WHERE id = 10")
    conn.commit()
    _sonnet(monkeypatch, SAID_OSO)
    out = point_review.review_points(conn, 10)
    assert out["agreement"]["pembicara"] == "1/1"
    stored = json.loads(conn.execute(
        "SELECT value FROM pipeline_state WHERE key = 'sonnet_agreement'").fetchone()[0])
    assert stored["pembicara"]["agreed"] == 1 and stored["pembicara"]["bands"]["tinggi"] == {"agreed": 1, "answered": 1}


def test_unsure_is_not_counted_against_it(conn, monkeypatch):
    _point(conn, 1, "pembicara", 1, {"speaker": "OSO", "quote_ids": [10], "figure_id": None}, "koreksi", "curator")
    conn.execute("UPDATE event_quotes SET figure_id = 'oso' WHERE id = 10")
    conn.commit()
    _sonnet(monkeypatch, {**SAID_OSO, "answer": "tidak_jelas", "figure_id": None, "confidence": "rendah"})
    point_review.review_points(conn, 10)
    s = point_review.agreement(conn)["pembicara"]
    assert (s["agreed"], s["answered"], s["unsure"]) == (0, 0, 1)


def test_claude_failing_ends_the_run_and_the_rest_waits(conn, monkeypatch):
    prop = {"quote_id": 10, "figure_id": "prabowo", "name": "Prabowo", "quote": "Kami siap."}
    for i in range(1, 9):
        _point(conn, i, "tentang", 1, prop)

    def down(*a, **k):
        raise llm.ClaudeUnavailable("out of usage")
    monkeypatch.setattr(llm, "claude_chat", down)
    out = point_review.review_points(conn, 10)
    assert out["reviewed"] == 0 and out["left"] == 8
    assert out["failed"] == point_review.PARALLEL  # one chunk, then it stops


def test_nothing_is_asked_when_claude_is_not_the_engine(conn, monkeypatch):
    _point(conn, 1, "pembicara", 1, {"speaker": "OSO", "quote_ids": [10], "figure_id": None})
    monkeypatch.setattr(llm, "ENGINE", "ollama")
    assert point_review.review_points(conn, 10)["reviewed"] == 0


def test_the_review_stops_when_the_window_allowance_is_spent(conn, monkeypatch):
    prop = {"quote_id": 10, "figure_id": "prabowo", "name": "Prabowo", "quote": "Kami siap."}
    for i in range(1, 9):
        _point(conn, i, "tentang", 1, prop)
    monkeypatch.setattr(llm, "WINDOW_USD", 1.0)
    llm._record(1.5, "claude-sonnet-5-5")
    asked: list = []
    monkeypatch.setattr(point_review, "_ask", lambda *a: asked.append(a))
    out = point_review.review_points(conn, 10)
    assert not asked and out["reviewed"] == 0 and out["left"] == 8 and "spent" in out["stopped"]


def test_a_speaker_in_a_deleted_article_is_not_fed_to_kandidat(conn):
    _point(conn, 1, "pembicara", 1, {"quote_ids": [10]})
    conn.execute("UPDATE curation_points SET article_id = 'gone' WHERE id = 1")
    conn.execute("INSERT INTO point_reviews (point_id, proposal, answer, name, role, confidence, model, "
                 "reviewed_at) SELECT id, proposal, 'bukan', 'Budi Santoso', 'Juru bicara', 'tinggi', "
                 "'claude', '2026-12-01' FROM curation_points WHERE id = 1")
    conn.commit()
    assert point_review.feed_candidates(conn) == {"candidates": 0, "mentions": 0}
