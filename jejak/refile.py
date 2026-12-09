"""Stage 1c — A name decided in /kurasi/kandidat takes its history with it.

Attribution happens at ingest, under the roster of that day. When the curator
makes a name one of a figure's aliases, or makes it a figure of its own, new
coverage is filed under that figure from then on, and the quotes and Terkait
lists are matched again every run. The articles already grouped into records
and peristiwa were not: "Dasco Minta Dedi Mulyadi Kaji…" stayed one of Dedi
Mulyadi's records after "Dasco" became Sufmi Dasco Ahmad's, so his page was
missing it.

So once per decision, the articles already clustered whose headline the
attribution rule now gives to that figure are filed under it and unclustered;
the cluster stage groups them into the figure's records, moving their quotes
along. A record or peristiwa they leave is summarized again, and one left with
no articles is dissolved (settle, run by the cluster stage after it).

What it leaves where it is, logged as skipped in refile_log:

  * an article of a record or peristiwa the curator has ruled on, edited,
    retitled or asked to rework, or whose grouping they judged: their work on
    it is not taken apart behind their back;
  * an article that does not name the figure by their own name — every word
    of it, or two of its words side by side. The decided spelling alone is
    not enough: "Prasetyo" also heads "Profil Dedi Prasetyo", and a phrase
    like "Harian Partai" heads coverage of whoever else chairs a party.

refile_log is what /kurasi/kandidat shows the curator to check the moves.

    python -m jejak.cli refile [--dry-run]
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone

from . import ingest
from .config import Figure, load_figures
from .mentions import slugify

# The curator's hand on an event: verdicts, edits, rework, retitling.
_PROTECTED = """
    SELECT id FROM events WHERE curated IS NOT NULL OR title_by = 'curator'
    UNION SELECT event_id FROM curation_labels
    UNION SELECT event_id FROM rework_requests
    UNION SELECT event_id FROM curation_lessons
    UNION SELECT event_id FROM cluster_labels
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _word(term: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.I) is not None


def named_in_full(body: str | None, name: str) -> bool:
    """Whether the article names someone by their own name, not just by an
    alias: every word of it, or two of its words side by side ("Dasco Ahmad").
    No body to read is not enough."""
    if not body:
        return False
    words = name.split()
    long = [w for w in words if len(w) >= 3] or words
    return (all(_word(w, body) for w in long)
            or any(_word(f"{a} {b}", body) for a, b in zip(words, words[1:])))


def _figure_of(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """The figure a decision made the name: the one aliased to, or the one
    promoted (kurasi_ops: the page address chosen, else from the name)."""
    if row["curated_slug"]:
        return row["curated_slug"]
    fid = slugify(row["full_name"] or row["name"])
    return fid if conn.execute("SELECT 1 FROM figures WHERE id = ?", (fid,)).fetchone() else None


def pending(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """The name decisions applied to the roster whose history is not handed over yet."""
    return conn.execute(
        """SELECT slug, name, full_name, curated_slug, verdict FROM candidate_review
            WHERE verdict IN ('alias', 'promote') AND applied_at IS NOT NULL
              AND (refiled_at IS NULL OR refiled_at < applied_at)
            ORDER BY applied_at""").fetchall()


def refile(conn: sqlite3.Connection, dry_run: bool = False) -> dict[str, int]:
    """Hand every pending decision its history. Safe to repeat: an article is
    considered once per figure (refile_log)."""
    stats = {"decisions": 0, "moved": 0, "curated": 0, "not_named_in_full": 0}
    decisions = pending(conn)
    if not decisions:
        return stats
    figures = load_figures(conn)
    by_id = {f.id: f for f in figures}
    protected = {r[0] for r in conn.execute(_PROTECTED)}
    vacated: set[int] = set()
    now = _now()

    for d in decisions:
        stats["decisions"] += 1
        target = by_id.get(_figure_of(conn, d) or "")
        if target is not None:
            _refile_one(conn, d["slug"], target, figures, protected, vacated, stats, now, dry_run)
        if not dry_run:
            conn.execute("UPDATE candidate_review SET refiled_at = ? WHERE slug = ?", (now, d["slug"]))

    if dry_run:
        conn.rollback()
        return stats
    for eid in vacated:
        _reopen_left(conn, eid)
    conn.commit()
    return stats


def _refile_one(conn, slug: str, target: Figure, figures: list[Figure], protected: set[int],
                vacated: set[int], stats: dict, now: str, dry_run: bool) -> None:
    seen = {r[0] for r in conn.execute(
        "SELECT article_id FROM refile_log WHERE figure_id = ?", (target.id,))}
    for a in conn.execute(
        """SELECT id, figure_id, event_id, title, body FROM articles
            WHERE derived_from IS NULL AND event_id IS NOT NULL
              AND (figure_id IS NULL OR figure_id <> ?)""", (target.id,)
    ).fetchall():
        title = a["title"] or ""
        # The cheap test first: most headlines do not name them at all.
        if a["id"] in seen or target.first_named_at(title) is None:
            continue
        subject = ingest._attribute(title, figures)
        if subject is None or subject.id != target.id:
            continue
        if a["event_id"] in protected:
            status, reason = "skipped", "curated"
            stats["curated"] += 1
        elif not named_in_full(a["body"], target.name):
            status, reason = "skipped", "not named in full"
            stats["not_named_in_full"] += 1
        else:
            status, reason = "moved", None
            stats["moved"] += 1
        if dry_run:
            continue
        conn.execute(
            """INSERT OR IGNORE INTO refile_log
               (article_id, figure_id, slug, from_figure, from_event, status, reason, title, at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (a["id"], target.id, slug, a["figure_id"], a["event_id"], status, reason, title, now))
        if status == "moved":
            conn.execute("UPDATE articles SET figure_id = ?, event_id = NULL WHERE id = ?",
                         (target.id, a["id"]))
            vacated.add(a["event_id"])


def _reopen_left(conn: sqlite3.Connection, event_id: int) -> None:
    """An event that lost articles: summarized again from the ones it kept, and
    a peristiwa below the outlet bar goes back to candidate (as
    cluster_labels.apply_out). One left with none waits for settle."""
    from .cluster import PERISTIWA_MIN_OUTLETS, _reopen_if_summarized

    ev = conn.execute("SELECT kind FROM events WHERE id = ?", (event_id,)).fetchone()
    outlets = conn.execute(
        "SELECT count(DISTINCT source) FROM articles WHERE event_id = ?", (event_id,)).fetchone()[0]
    if ev is None or outlets == 0:
        return
    _reopen_if_summarized(conn, event_id)
    if ev["kind"] == "peristiwa" and outlets < PERISTIWA_MIN_OUTLETS:
        conn.execute(
            "UPDATE events SET status = 'candidate', impact = NULL "
            "WHERE id = ? AND status IN ('new', 'summarized', 'approved')", (event_id,))
    # Who else is involved, and unruled links, came from the old mix.
    conn.execute("DELETE FROM event_figures WHERE event_id = ?", (event_id,))
    conn.execute("DELETE FROM record_links WHERE peristiwa_id = ? AND verdict IS NULL", (event_id,))


def settle(conn: sqlite3.Connection) -> int:
    """Dissolve the events refile emptied, once the cluster stage has moved
    their articles' quotes to where the articles went. Dissolved, not deleted,
    as cluster.recluster_peristiwa does: links and verdicts may point at them,
    and the push to the site carries the status, where a deleted row would
    stay published. Returns how many."""
    gone = [r[0] for r in conn.execute(
        """SELECT DISTINCT l.from_event FROM refile_log l JOIN events e ON e.id = l.from_event
            WHERE l.status = 'moved' AND e.status <> 'dissolved'
              AND NOT EXISTS (SELECT 1 FROM articles a WHERE a.event_id = e.id)""")]
    for eid in gone:
        conn.execute("UPDATE events SET status = 'dissolved' WHERE id = ?", (eid,))
        conn.execute("DELETE FROM event_summaries WHERE event_id = ?", (eid,))
        conn.execute("DELETE FROM event_figures WHERE event_id = ?", (eid,))
        conn.execute("DELETE FROM record_figures WHERE event_id = ? AND assigned_by = 'auto'", (eid,))
        conn.execute("DELETE FROM record_links WHERE peristiwa_id = ? AND verdict IS NULL", (eid,))
    conn.commit()
    return len(gone)
