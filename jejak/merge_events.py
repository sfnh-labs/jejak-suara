"""Merge peristiwa that are one story told on several cards.

The clustering splits a story when its coverage runs past the matching window
or a later angle shares too few words with the first. Which events are the
same story is the curator's call; this carries it out:

    python -m jejak.cli merge-peristiwa KEEP DUPLICATE... [--stray ARTICLE]... [--apply]

The kept event takes the articles, their quotes and the links. The others are
'dissolved', as recluster_peristiwa leaves an emptied event: the row stays for
whatever still points at it, and the push takes it off the site. The kept
event goes back through summarize, so its entry is written from all of it.

A stray, an article that is on one of these events but not about the story,
is set aside in an expired event of its own rather than carried over.

A later recluster-peristiwa over the same dates goes by the clustering rules
again, and can split what was merged here.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

LIVE = ("new", "summarized", "approved")


class Refused(ValueError):
    """The merge would override the curator, or is not one of peristiwa."""


def _check(conn: sqlite3.Connection, keep: int, dups: list[int], strays: list[str]) -> None:
    ids = [keep, *dups]
    if not dups or len(set(ids)) != len(ids):
        raise Refused("give one event to keep and at least one other to merge into it")
    marks = ",".join("?" * len(ids))
    rows = {r["id"]: r for r in conn.execute(
        f"SELECT id, kind, status, curated, title_by FROM events WHERE id IN ({marks})", ids)}
    for i in ids:
        r = rows.get(i)
        if r is None or r["kind"] != "peristiwa" or r["status"] not in LIVE:
            raise Refused(f"event {i} is not a published peristiwa")
        if r["curated"] == "rejected":
            raise Refused(f"event {i} was taken down by the curator")
        if i != keep and r["title_by"]:
            raise Refused(f"event {i} has a title the curator wrote: keep that one, or clear it first")
    held = {r[0] for r in conn.execute(f"SELECT id FROM articles WHERE event_id IN ({marks})", ids)}
    if missing := [a for a in strays if a not in held]:
        raise Refused(f"not an article of these events: {', '.join(missing)}")
    from .cluster_labels import load
    labels = load(conn)
    staying = held - set(strays)
    from .cluster import PERISTIWA_MIN_OUTLETS
    outlets = conn.execute(f"SELECT count(DISTINCT source) FROM articles WHERE event_id IN ({marks}) "
                           f"AND id NOT IN ({','.join('?' * len(strays))})", [*ids, *strays]).fetchone()[0]
    if outlets < PERISTIWA_MIN_OUTLETS:
        raise Refused(f"only {outlets} outlet(s) would be left; a peristiwa needs {PERISTIWA_MIN_OUTLETS}")
    for a in staying:
        if labels.apart.get(a, set()) & staying:
            raise Refused(f"the curator marked article {a} as not the same story")


def _set_aside(conn: sqlite3.Connection, article_id: str, now: str) -> None:
    from .cluster import _move_quotes
    a = conn.execute("SELECT title, published_at FROM articles WHERE id = ?", (article_id,)).fetchone()
    when = a["published_at"] or now
    eid = conn.execute(
        "INSERT INTO events (figure_id, kind, title, event_date, last_seen, event_type, status, created_at) "
        "VALUES (NULL, 'peristiwa', ?, ?, ?, 'other', 'expired', ?)", (a["title"], when, when, now)).lastrowid
    conn.execute("UPDATE articles SET event_id = ? WHERE id = ?", (eid, article_id))
    _move_quotes(conn, article_id, eid)


def _move_record_links(conn: sqlite3.Connection, keep: int, dup: int) -> None:
    """The curator's rulings come along; what they had not ruled on is
    proposed again for the merged event (link)."""
    for r in conn.execute("SELECT * FROM record_links WHERE peristiwa_id = ? AND verdict IS NOT NULL",
                          (dup,)).fetchall():
        conn.execute(
            """INSERT INTO record_links (record_id, peristiwa_id, score, evidence, origin, verdict, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (record_id, peristiwa_id) DO UPDATE
                  SET verdict = excluded.verdict, origin = excluded.origin
                WHERE record_links.verdict IS NULL""",
            (r["record_id"], keep, r["score"], r["evidence"], r["origin"], r["verdict"], r["created_at"]))
    conn.execute("DELETE FROM record_links WHERE peristiwa_id = ?", (dup,))


def _move_followups(conn: sqlite3.Connection, keep: int, ids: list[int]) -> None:
    """Links to other events follow, earlier event first; one between the
    merged events is gone. Two links that become one keep a ruling over none,
    and the kept event's over another's."""
    marks = ",".join("?" * len(ids))
    rows = conn.execute(f"SELECT * FROM followup_links WHERE earlier_id IN ({marks}) OR later_id IN ({marks})",
                        [*ids, *ids]).fetchall()
    best: dict[int, sqlite3.Row] = {}
    for r in sorted(rows, key=lambda r: (r["verdict"] is None, keep not in (r["earlier_id"], r["later_id"]))):
        others = {r["earlier_id"], r["later_id"]} - set(ids)
        for other in others:
            best.setdefault(other, r)
    conn.execute(f"DELETE FROM followup_links WHERE earlier_id IN ({marks}) OR later_id IN ({marks})",
                 [*ids, *ids])
    dates = {i: conn.execute("SELECT event_date FROM events WHERE id = ?", (i,)).fetchone()[0] or ""
             for i in (keep, *best)}
    for other, r in best.items():
        earlier, later = sorted((keep, other), key=lambda i: (dates[i], i))
        conn.execute(
            "INSERT INTO followup_links (earlier_id, later_id, score, evidence, origin, verdict, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (earlier, later, r["score"], r["evidence"], r["origin"], r["verdict"], r["created_at"]))


def merge_peristiwa(conn: sqlite3.Connection, keep: int, dups: list[int],
                    strays: list[str] | None = None) -> dict[str, int]:
    """Merge `dups` into `keep`. Raises Refused before writing anything if it
    should not be done. Does not commit. The next cluster and summarize runs
    find the kept event's related figures and write its entry."""
    from .cluster import _move_quotes, _reopen_if_summarized
    strays = list(dict.fromkeys(strays or []))
    _check(conn, keep, dups, strays)
    now = datetime.now(timezone.utc).isoformat()
    ids = [keep, *dups]
    stats = {"keep": keep, "dissolved": len(dups), "strays": len(strays), "articles_before": conn.execute(
        "SELECT count(*) FROM articles WHERE event_id = ?", (keep,)).fetchone()[0]}

    for a in strays:
        _set_aside(conn, a, now)
    for dup in dups:
        for (a,) in conn.execute("SELECT id FROM articles WHERE event_id = ?", (dup,)).fetchall():
            conn.execute("UPDATE articles SET event_id = ? WHERE id = ?", (keep, a))
            _move_quotes(conn, a, keep)
            # Read once already: the quotes stage need not read it again.
            conn.execute("UPDATE OR IGNORE quote_scans SET event_id = ? WHERE event_id = ? AND article_id = ?",
                         (keep, dup, a))
        for table in ("event_figure_additions", "event_figure_rejections", "cluster_labels"):
            conn.execute(f"UPDATE OR IGNORE {table} SET event_id = ? WHERE event_id = ?", (keep, dup))
        conn.execute("UPDATE corrections SET event_id = ? WHERE event_id = ?", (keep, dup))
        conn.execute("UPDATE curation_points SET event_id = ? WHERE event_id = ? "
                     "AND kind IN ('pembicara', 'tentang')", (keep, dup))
        _move_record_links(conn, keep, dup)
    first, last = conn.execute(
        "SELECT min(published_at), max(published_at) FROM articles WHERE event_id = ?", (keep,)).fetchone()
    conn.execute("UPDATE events SET event_date = coalesce(?, event_date), last_seen = coalesce(?, last_seen) "
                 "WHERE id = ?", (first, last, keep))
    _move_followups(conn, keep, ids)

    for dup in dups:
        conn.execute("UPDATE events SET status = 'dissolved' WHERE id = ?", (dup,))
        conn.execute("DELETE FROM event_summaries WHERE event_id = ?", (dup,))
        conn.execute("DELETE FROM event_figures WHERE event_id = ?", (dup,))
    # Found again from the merged coverage by the cluster and link stages.
    conn.execute("DELETE FROM event_figures WHERE event_id = ?", (keep,))
    conn.execute("DELETE FROM record_links WHERE peristiwa_id = ? AND verdict IS NULL", (keep,))
    conn.execute("DELETE FROM stage_failures WHERE stage = 'summarize' AND event_id = ?", (keep,))
    _reopen_if_summarized(conn, keep)
    stats["articles_after"], stats["outlets"] = conn.execute(
        "SELECT count(*), count(DISTINCT source) FROM articles WHERE event_id = ?", (keep,)).fetchone()
    stats["quotes_after"] = conn.execute(
        "SELECT count(*) FROM event_quotes WHERE event_id = ?", (keep,)).fetchone()[0]
    return stats
