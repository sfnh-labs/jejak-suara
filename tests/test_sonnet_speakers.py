"""jejak/point_review.py: speakers Sonnet names outside its roster."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import candidate_queue, point_review  # noqa: E402
from test_point_review import _point, conn  # noqa: E402,F401

SPEAKER = {"speaker": "Wakil Ketua MPR", "quote_ids": [10], "figure_id": None}


def _named(c, pid, name, role="Wakil Ketua MPR"):
    _point(c, pid, "pembicara", 1, {**SPEAKER, "n": pid})
    proposal = c.execute("SELECT proposal FROM curation_points WHERE id = ?", (pid,)).fetchone()[0]
    c.execute("INSERT INTO point_reviews (point_id, proposal, answer, figure_id, name, role, confidence, "
              "reason, model, reviewed_at) VALUES (?, ?, 'bukan', NULL, ?, ?, 'tinggi', 'Ia berkata.', "
              "'claude/test', '2026-12-01')", (pid, proposal, name, role))
    c.commit()


def test_a_tracked_figure_left_off_its_list_becomes_a_yes(conn):
    _named(conn, 1, "Oesman  Sapta Odang")
    _named(conn, 2, "OSO")
    _named(conn, 3, "Bambang Wuryanto")
    assert point_review.resolve_names(conn) == 2
    rows = conn.execute("SELECT point_id, answer, figure_id FROM point_reviews ORDER BY point_id").fetchall()
    assert [tuple(r) for r in rows] == [(1, "ya", "oso"), (2, "ya", "oso"), (3, "bukan", None)]
    assert "cocok dengan tokoh" in conn.execute("SELECT reason FROM point_reviews WHERE point_id = 1").fetchone()[0]


def test_an_untracked_speaker_is_queued_first_even_from_one_outlet(conn):
    _named(conn, 1, "Bambang Wuryanto")
    _named(conn, 2, "Bambang Wuryanto")
    assert point_review.feed_candidates(conn) == {"candidates": 1, "mentions": 1}
    m = conn.execute("SELECT role, source FROM figure_mentions WHERE slug = 'bambang-wuryanto'").fetchone()
    assert tuple(m) == ("Wakil Ketua MPR", "Detik")
    assert candidate_queue.refresh(conn) == 1
    r = conn.execute("SELECT name, outlets, speaks FROM candidate_review").fetchone()
    assert tuple(r) == ("Bambang Wuryanto", 1, 1)


def test_a_rejected_name_is_not_offered_again(conn):
    conn.execute("INSERT INTO figure_candidates (slug, name, status) VALUES ('bambang-wuryanto', "
                 "'Bambang Wuryanto', 'rejected')")
    _named(conn, 1, "Bambang Wuryanto")
    assert point_review.feed_candidates(conn) == {"candidates": 0, "mentions": 0}
    assert candidate_queue.refresh(conn) == 0


def test_once_made_a_figure_the_waiting_answers_name_them(conn):
    _named(conn, 1, "Bambang Wuryanto")
    point_review.feed_candidates(conn)
    conn.execute("INSERT INTO figures (id, name, role, aliases, active) VALUES "
                 "('bambang-wuryanto', 'Bambang Wuryanto', 'Wakil Ketua MPR', '[]', 1)")
    assert point_review.resolve_names(conn) == 1
    assert point_review.speakers(conn) == {}
    assert candidate_queue.refresh(conn) == 0
