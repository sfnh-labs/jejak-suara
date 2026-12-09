"""jejak/refile.py: a name decided in /kurasi/kandidat takes its history with it."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import cluster, db, participants, refile  # noqa: E402

NOW = "2026-12-07T10:00:00+00:00"
DASCO_BODY = "Wakil Ketua DPR Sufmi Dasco Ahmad meminta usulan itu dikaji. " * 3


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "test.db"
    db.init_db(path)
    c = db.connect(path)
    for fid, name, aliases in [("prabowo-subianto", "Prabowo Subianto", ["Prabowo"]),
                               ("sufmi-dasco-ahmad", "Sufmi Dasco Ahmad", ["Dasco"]),
                               ("prasetyo-hadi", "Prasetyo Hadi", ["Prasetyo"])]:
        c.execute("INSERT INTO figures (id, name, role, aliases) VALUES (?, ?, '', ?)",
                  (fid, name, json.dumps(aliases)))
    yield c
    c.close()


def _event(conn, owner, title, kind="record", status="approved", curated=None):
    eid = conn.execute(
        "INSERT INTO events (figure_id, kind, title, event_date, last_seen, status, created_at, curated) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (owner, kind, title, NOW, NOW, status, NOW, curated)).lastrowid
    conn.execute("INSERT INTO event_summaries (event_id, summary_text, citations_json, corroboration_count, "
                 "single_source_flag, model, generated_at) VALUES (?, 'ringkasan', '[]', 1, 1, 'm', ?)",
                 (eid, NOW))
    return eid


def _article(conn, aid, owner, eid, title, body, source="CNN Indonesia"):
    conn.execute(
        "INSERT INTO articles (id, figure_id, source, url, title, body, fetch_status, published_at, "
        "fetched_at, event_id) VALUES (?, ?, ?, ?, ?, ?, 'ok', ?, ?, ?)",
        (aid, owner, source, f"https://x/{aid}", title, body, NOW, NOW, eid))


def _decide(conn, slug, name, figure_id):
    conn.execute(
        "INSERT INTO candidate_review (slug, name, verdict, curated_slug, decided_at, applied_at) "
        "VALUES (?, ?, 'alias', ?, ?, ?)", (slug, name, figure_id, NOW, NOW))
    conn.commit()


def test_named_in_full_wants_their_own_name():
    assert refile.named_in_full("kata Sufmi Dasco Ahmad", "Sufmi Dasco Ahmad")
    assert refile.named_in_full("ujar Dasco Ahmad di Senayan", "Sufmi Dasco Ahmad")
    assert not refile.named_in_full("kata Dasco", "Sufmi Dasco Ahmad")
    # Someone else sharing a word of the name.
    assert not refile.named_in_full("Kepala Badan Dedi Prasetyo", "Prasetyo Hadi")
    assert not refile.named_in_full(None, "Prasetyo Hadi")


def test_a_decided_alias_takes_the_articles_already_clustered(conn):
    eid = _event(conn, "prabowo-subianto", "Dasco soal RUU")
    _article(conn, "a1", "prabowo-subianto", eid, "Dasco Minta RUU Dikaji", DASCO_BODY)
    _article(conn, "a2", "prabowo-subianto", eid, "Prabowo Teken RUU", "Presiden Prabowo Subianto.")
    _decide(conn, "dasco", "Dasco", "sufmi-dasco-ahmad")

    assert refile.refile(conn) == {"decisions": 1, "moved": 1, "curated": 0, "not_named_in_full": 0}
    a1 = conn.execute("SELECT figure_id, event_id FROM articles WHERE id = 'a1'").fetchone()
    assert (a1["figure_id"], a1["event_id"]) == ("sufmi-dasco-ahmad", None)
    # The record it left keeps its other article and is summarized again.
    ev = conn.execute("SELECT status FROM events WHERE id = ?", (eid,)).fetchone()
    assert ev["status"] == "new"
    assert not conn.execute("SELECT 1 FROM event_summaries WHERE event_id = ?", (eid,)).fetchone()
    log = conn.execute("SELECT * FROM refile_log").fetchone()
    assert (log["status"], log["from_figure"], log["from_event"]) == ("moved", "prabowo-subianto", eid)

    # Once per decision.
    assert refile.refile(conn)["decisions"] == 0


def test_curated_records_and_bare_spellings_stay(conn):
    kept = _event(conn, "prabowo-subianto", "a", curated="kept")
    _article(conn, "a1", "prabowo-subianto", kept, "Dasco Temui Prabowo", DASCO_BODY)
    other = _event(conn, None, "b", kind="peristiwa")
    _article(conn, "a2", None, other, "Prasetyo Bahas Kebun Kelapa", "Kepala Badan Dedi Prasetyo.")
    _decide(conn, "dasco", "Dasco", "sufmi-dasco-ahmad")
    _decide(conn, "prasetyo", "Prasetyo", "prasetyo-hadi")

    stats = refile.refile(conn)
    assert (stats["moved"], stats["curated"], stats["not_named_in_full"]) == (0, 1, 1)
    assert conn.execute("SELECT count(*) FROM articles WHERE event_id IS NULL").fetchone()[0] == 0
    reasons = {r[0]: r[1] for r in conn.execute("SELECT article_id, reason FROM refile_log")}
    assert reasons == {"a1": "curated", "a2": "not named in full"}


def test_dry_run_writes_nothing(conn):
    eid = _event(conn, "prabowo-subianto", "x")
    _article(conn, "a1", "prabowo-subianto", eid, "Dasco Minta RUU Dikaji", DASCO_BODY)
    _decide(conn, "dasco", "Dasco", "sufmi-dasco-ahmad")
    assert refile.refile(conn, dry_run=True)["moved"] == 1
    assert conn.execute("SELECT event_id FROM articles WHERE id = 'a1'").fetchone()[0] == eid
    assert refile.pending(conn)


def test_cluster_regroups_moves_quotes_and_dissolves_the_emptied_record(conn, monkeypatch):
    monkeypatch.setattr(cluster, "embed", lambda text: [1.0, 0.0])
    old = _event(conn, "prabowo-subianto", "Dasco soal RUU")
    _article(conn, "a1", "prabowo-subianto", old, "Dasco Minta RUU Dikaji", DASCO_BODY)
    conn.execute("INSERT INTO event_quotes (event_id, article_id, quote, speaker, figure_id, found_at) "
                 "VALUES (?, 'a1', 'Harus dikaji', 'Dasco', 'sufmi-dasco-ahmad', ?)", (old, NOW))
    _decide(conn, "dasco", "Dasco", "sufmi-dasco-ahmad")

    refile.refile(conn)
    stats = cluster.cluster(conn)
    assert stats["dissolved"] == 1

    new = conn.execute("SELECT event_id FROM articles WHERE id = 'a1'").fetchone()[0]
    assert new != old
    assert conn.execute("SELECT figure_id FROM events WHERE id = ?", (new,)).fetchone()[0] == "sufmi-dasco-ahmad"
    assert conn.execute("SELECT event_id FROM event_quotes").fetchone()[0] == new
    assert conn.execute("SELECT status FROM events WHERE id = ?", (old,)).fetchone()[0] == "dissolved"
    assert not conn.execute("SELECT 1 FROM event_summaries WHERE event_id = ?", (old,)).fetchone()

    # The dissolved record lists no one.
    participants.backfill(conn)
    assert not conn.execute("SELECT 1 FROM record_figures WHERE event_id = ?", (old,)).fetchone()
