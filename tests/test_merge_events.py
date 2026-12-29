"""jejak/merge_events.py: peristiwa the curator called one story become one."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import db, merge_events  # noqa: E402
from jejak.merge_events import Refused, merge_peristiwa  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "test.db"
    db.init_db(path)
    c = db.connect(path)
    c.execute("INSERT INTO figures (id, name) VALUES ('amran', 'Amran Sulaiman')")
    # 1 and 2 are one story, 3 and 4 others, 9 a record.
    for eid, day in ((1, 9), (2, 7), (3, 8), (4, 20)):
        c.execute("INSERT INTO events (id, kind, title, event_date, status, created_at) "
                  "VALUES (?, 'peristiwa', 't', ?, 'approved', 'now')", (eid, f"2026-12-{day:02}"))
        c.execute("INSERT INTO event_summaries (event_id, summary_text, citations_json, corroboration_count, "
                  "single_source_flag, model, generated_at) VALUES (?, '- x', '[]', 2, 0, 'm', 'now')", (eid,))
        c.execute("INSERT INTO event_figures (event_id, figure_id) VALUES (?, 'amran')", (eid,))
    for eid in (9, 10):
        c.execute("INSERT INTO events (id, figure_id, kind, title, event_date, status, created_at) "
                  "VALUES (?, 'amran', 'record', 'r', '2026-12-09', 'approved', 'now')", (eid,))
    for aid, eid, src, day in (("a1", 1, "Detik", 9), ("a2", 1, "Antara", 10),
                               ("b1", 2, "Kompas", 7), ("b2", 2, "Detik", 12), ("b3", 2, "Antara", 8)):
        c.execute("INSERT INTO articles (id, source, url, title, published_at, fetched_at, event_id) "
                  "VALUES (?, ?, ?, ?, ?, 'now', ?)", (aid, src, f"http://x/{aid}", aid, f"2026-12-{day:02}", eid))
    for qid, aid, eid, words, by in ((1, "a1", 1, "Siap", "auto"), (2, "b1", 2, "Siap", "curator"),
                                     (3, "b2", 2, "Terima kasih", "auto"), (4, "b3", 2, "Soal lain", "auto")):
        c.execute("INSERT INTO event_quotes (id, event_id, article_id, quote, speaker, figure_id, assigned_by, "
                  "found_at) VALUES (?, ?, ?, ?, 'Amran', ?, ?, 'now')",
                  (qid, eid, aid, words, "amran" if by == "curator" else None, by))
        c.execute("INSERT INTO quote_scans (article_id, event_id, scanned_at) VALUES (?, ?, 'now')", (aid, eid))
    c.commit()
    yield c
    c.close()


def _link(c, table, a, b, verdict, origin="pipeline"):
    cols = ("record_id", "peristiwa_id") if table == "record_links" else ("earlier_id", "later_id")
    c.execute(f"INSERT INTO {table} ({cols[0]}, {cols[1]}, origin, verdict, created_at) "
              "VALUES (?, ?, ?, ?, 'now')", (a, b, origin, verdict))


def _status(c, eid):
    return c.execute("SELECT status FROM events WHERE id = ?", (eid,)).fetchone()[0]


def test_articles_and_quotes_go_to_the_kept_event(conn):
    stats = merge_peristiwa(conn, 1, [2])
    assert (stats["articles_before"], stats["articles_after"], stats["outlets"]) == (2, 5, 3)
    assert conn.execute("SELECT count(*) FROM articles WHERE event_id = 2").fetchone()[0] == 0
    quotes = {r["quote"]: (r["figure_id"], r["assigned_by"]) for r in conn.execute(
        "SELECT * FROM event_quotes WHERE event_id = 1")}
    # The same words from two outlets are one quote, the curator's speaker kept.
    assert quotes["Siap"] == ("amran", "curator") and len(quotes) == 3
    assert conn.execute("SELECT count(*) FROM quote_scans WHERE event_id = 1").fetchone()[0] == 4
    assert _status(conn, 2) == "dissolved"


def test_the_kept_event_is_written_again_and_dated_from_the_first_article(conn):
    conn.execute("INSERT INTO stage_failures (stage, event_id, failures, last_error, updated_at) "
                 "VALUES ('summarize', 1, 3, 'x', 'now')")
    merge_peristiwa(conn, 1, [2])
    ev = conn.execute("SELECT status, event_date, last_seen FROM events WHERE id = 1").fetchone()
    assert tuple(ev) == ("new", "2026-12-07", "2026-12-12")
    assert conn.execute("SELECT count(*) FROM event_summaries WHERE event_id IN (1, 2)").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM stage_failures").fetchone()[0] == 0


def test_the_curators_record_links_come_along(conn):
    _link(conn, "record_links", 9, 2, "confirmed", "curator")
    _link(conn, "record_links", 9, 1, None)
    _link(conn, "record_links", 10, 1, "rejected")
    _link(conn, "record_links", 10, 2, "confirmed")
    merge_peristiwa(conn, 1, [2])
    rows = conn.execute("SELECT record_id, peristiwa_id, verdict, origin FROM record_links ORDER BY 1").fetchall()
    assert [tuple(r) for r in rows] == [(9, 1, "confirmed", "curator"), (10, 1, "rejected", "pipeline")]


def test_followups_follow_in_date_order_and_not_to_itself(conn):
    _link(conn, "followup_links", 2, 1, "confirmed")  # between the two: gone
    _link(conn, "followup_links", 3, 1, None)         # now later than event 1 begins
    _link(conn, "followup_links", 2, 3, "confirmed")
    _link(conn, "followup_links", 2, 4, "rejected")
    merge_peristiwa(conn, 1, [2])
    rows = conn.execute("SELECT earlier_id, later_id, verdict FROM followup_links ORDER BY 2").fetchall()
    assert [tuple(r) for r in rows] == [(1, 3, "confirmed"), (1, 4, "rejected")]


def test_a_stray_is_set_aside_with_its_quotes(conn):
    stats = merge_peristiwa(conn, 1, [2], ["b3"])
    assert (stats["articles_after"], stats["strays"]) == (4, 1)
    eid = conn.execute("SELECT event_id FROM articles WHERE id = 'b3'").fetchone()[0]
    assert eid not in (1, 2) and _status(conn, eid) == "expired"
    assert conn.execute("SELECT event_id FROM event_quotes WHERE id = 4").fetchone()[0] == eid


@pytest.mark.parametrize("kept, moved, want", [
    ((None, "auto"), ("amran", "auto"), ("amran", "auto")),
    ((None, "auto"), ("amran", "point"), ("amran", "point")),
    (("amran", "point"), (None, "auto"), ("amran", "point")),
    (("amran", "curator"), (None, "point"), ("amran", "curator")),
])
def test_of_two_quotes_with_the_same_words_the_known_speaker_stays(conn, kept, moved, want):
    conn.execute("UPDATE event_quotes SET figure_id = ?, assigned_by = ? WHERE id = 1", kept)
    conn.execute("UPDATE event_quotes SET figure_id = ?, assigned_by = ? WHERE id = 2", moved)
    merge_peristiwa(conn, 1, [2])
    assert tuple(conn.execute("SELECT figure_id, assigned_by FROM event_quotes WHERE id = 1").fetchone()) == want


@pytest.mark.parametrize("keep, dups, strays, setup", [
    (1, [], [], None),
    (1, [1], [], None),
    (1, [99], [], None),
    (1, [9], [], None),  # a record
    (1, [2], ["nope"], None),
    (1, [2], ["b1"], None),  # leaves two outlets
    (1, [2], [], "UPDATE events SET status = 'dissolved' WHERE id = 2"),
    (1, [2], [], "UPDATE events SET curated = 'rejected' WHERE id = 2"),
    (1, [2], [], "UPDATE events SET title_by = 'curator' WHERE id = 2"),
    (1, [2], [], "INSERT INTO cluster_labels (article_id, event_id, verdict, anchor_id, decided_at) "
                 "VALUES ('b1', 1, 'out', 'a1', 'now')"),
])
def test_what_it_refuses_changes_nothing(conn, keep, dups, strays, setup):
    if setup:
        conn.execute(setup)
        conn.commit()
    before = list(conn.iterdump())
    with pytest.raises(Refused):
        merge_events.merge_peristiwa(conn, keep, dups, strays)
    assert list(conn.iterdump()) == before
