"""jejak/point_review.py apply_sonnet: Sonnet's answers applied where switched on and proven."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import curation_points, db, point_review  # noqa: E402
from test_point_review import _point, conn  # noqa: E402,F401


def _review(c, pid, answer, confidence="tinggi", figure_id=None):
    proposal = c.execute("SELECT proposal FROM curation_points WHERE id = ?", (pid,)).fetchone()[0]
    c.execute("INSERT INTO point_reviews (point_id, proposal, answer, figure_id, confidence, reason, model, "
              "reviewed_at) VALUES (?, ?, ?, ?, ?, 'alasan', 'claude/test', '2026-12-01')",
              (pid, proposal, answer, figure_id, confidence))
    c.commit()


def _switch_on(c, kind, at="2026-12-01T00:00:00"):
    curation_points._set_state(c, point_review.SONNET_AUTO_KEY, {kind: at})
    c.commit()


@pytest.fixture
def proven(monkeypatch):
    monkeypatch.setattr(point_review, "proven_bands", lambda stats: {"tinggi"})
    monkeypatch.setattr(curation_points, "_is_spot_check", lambda key: False)


TERKAIT = {"figure_id": "oso", "name": "Oesman Sapta Odang"}


def test_the_gate_is_per_confidence_level():
    ok = {"bands": {"tinggi": {"agreed": 40, "answered": 40}, "sedang": {"agreed": 20, "answered": 24}}}
    assert point_review.proven_bands(ok) == {"tinggi"}
    assert point_review.proven_bands({"bands": {"tinggi": {"agreed": 10, "answered": 10}}}) == set()


def test_tinggi_is_applied_without_proof_and_sedang_waits(conn, monkeypatch):
    # The curator trusts tinggi up front (TRUSTED_BANDS); nothing is proven here.
    monkeypatch.setattr(curation_points, "_is_spot_check", lambda key: False)
    conn.execute("INSERT INTO record_figures (event_id, figure_id, role, source, quotes, assigned_by) "
                 "VALUES (1, 'oso', 'related', 'about', 0, 'auto')")
    _point(conn, 1, "terkait", 1, TERKAIT)
    _point(conn, 2, "terkait", 1, {**TERKAIT, "n": 2})
    _review(conn, 1, "bukan")
    _review(conn, 2, "bukan", confidence="sedang")
    _switch_on(conn, "terkait")
    assert point_review.apply_sonnet(conn) == {"sonnet_bukan_terkait": 1}
    status = dict(conn.execute("SELECT id, status FROM curation_points"))
    assert status == {1: "auto", 2: "open"}


def test_nothing_is_applied_to_a_kind_not_switched_on(conn, proven):
    _point(conn, 1, "terkait", 1, TERKAIT)
    _review(conn, 1, "bukan")
    assert point_review.apply_sonnet(conn) == {}
    assert conn.execute("SELECT status FROM curation_points WHERE id = 1").fetchone()[0] == "open"


def test_a_proven_bukan_takes_the_figure_off_and_keeps_the_undo(conn, proven):
    conn.execute("INSERT INTO record_figures (event_id, figure_id, role, source, quotes, assigned_by) "
                 "VALUES (1, 'oso', 'related', 'about', 0, 'auto')")
    _point(conn, 1, "terkait", 1, TERKAIT)
    _review(conn, 1, "bukan")
    _switch_on(conn, "terkait")
    assert point_review.apply_sonnet(conn) == {"sonnet_bukan_terkait": 1}
    row = conn.execute("SELECT role, assigned_by FROM record_figures WHERE event_id = 1 AND figure_id = 'oso'").fetchone()
    assert tuple(row) == ("removed", "point")
    p = conn.execute("SELECT status, answered_by, answer FROM curation_points WHERE id = 1").fetchone()
    answer = json.loads(p["answer"])
    assert (p["status"], p["answered_by"], answer["by"], answer["sonnet"]) == ("auto", "auto", "sonnet", "bukan")
    assert answer["undo"]["rows"][0]["prev"]["role"] == "related"


def test_unproven_levels_unsure_answers_and_stale_reviews_wait(conn, proven):
    for pid in (1, 2, 3):
        _point(conn, pid, "terkait", 1, {**TERKAIT, "n": pid})
    _review(conn, 1, "ya", confidence="sedang")
    _review(conn, 2, "tidak_jelas")
    _review(conn, 3, "ya")
    conn.execute("UPDATE curation_points SET proposal = '{\"figure_id\": \"prabowo\"}' WHERE id = 3")
    _switch_on(conn, "terkait")
    assert point_review.apply_sonnet(conn) == {}


def test_a_speaker_is_given_to_the_figure_sonnet_named(conn, proven):
    _point(conn, 1, "pembicara", 1, {"speaker": "OSO", "quote_ids": [10], "figure_id": None})
    _review(conn, 1, "ya", figure_id="oso")
    _switch_on(conn, "pembicara")
    assert point_review.apply_sonnet(conn) == {"sonnet_koreksi_pembicara": 1}
    q = conn.execute("SELECT figure_id, assigned_by FROM event_quotes WHERE id = 10").fetchone()
    assert tuple(q) == ("oso", "point")
    assert json.loads(conn.execute("SELECT answer FROM curation_points WHERE id = 1").fetchone()[0])["label"] \
        == "Oesman Sapta Odang"


def test_one_in_twenty_is_left_as_sonnets_spot_check(conn, proven, monkeypatch):
    monkeypatch.setattr(curation_points, "_is_spot_check", lambda key: True)
    _point(conn, 1, "terkait", 1, TERKAIT)
    _review(conn, 1, "ya")
    _switch_on(conn, "terkait")
    assert point_review.apply_sonnet(conn) == {"sonnet_spot_terkait": 1}
    p = conn.execute("SELECT status, spot_check FROM curation_points WHERE id = 1").fetchone()
    assert tuple(p) == ("open", point_review.SONNET_SPOT)


def test_a_salah_since_switching_on_switches_it_off(conn, proven):
    _point(conn, 1, "terkait", 1, TERKAIT)
    _review(conn, 1, "ya")
    conn.execute("UPDATE point_reviews SET wrong_at = '2026-12-05' WHERE point_id = 1")
    _switch_on(conn, "terkait")
    assert point_review.apply_sonnet(conn) == {"sonnet_off_terkait": 1}
    assert point_review.sonnet_auto_kinds(conn) == {}
    off, _ = curation_points._get_state(conn, point_review.SONNET_AUTO_OFF_KEY)
    assert (off["terkait"]["agreed"], off["terkait"]["checked"]) == (0, 1)


def test_agreement_is_kept_per_confidence_level(conn):
    conn.execute("INSERT INTO record_figures (event_id, figure_id, role, source, quotes, assigned_by) "
                 "VALUES (1, 'oso', 'removed', 'curator', 0, 'curator')")
    _point(conn, 1, "terkait", 1, TERKAIT, status="bukan", by="curator")
    _review(conn, 1, "bukan", confidence="sedang")
    bands = point_review.agreement(conn)["terkait"]["bands"]
    assert bands == {"tinggi": {"agreed": 0, "answered": 0}, "sedang": {"agreed": 1, "answered": 1}}


def test_wrong_at_is_added_to_an_older_database(tmp_path):
    path = tmp_path / "old.db"
    c = db.connect(path)
    c.execute("CREATE TABLE point_reviews (point_id INTEGER PRIMARY KEY, proposal TEXT NOT NULL, "
              "answer TEXT NOT NULL, figure_id TEXT, name TEXT, role TEXT, confidence TEXT NOT NULL, "
              "reason TEXT, model TEXT NOT NULL, reviewed_at TEXT NOT NULL)")
    c.commit()
    c.close()
    db.init_db(path)
    cols = {r["name"] for r in db.connect(path).execute("PRAGMA table_info(point_reviews)")}
    assert "wrong_at" in cols
