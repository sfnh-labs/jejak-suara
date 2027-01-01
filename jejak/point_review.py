"""Sonnet's answer to each curation point, beside the pipeline's own guess.

The pipeline leaves ~18,000 questions (curation_points.py) and the curator
answers a few dozen; auto_answer can only say Ya to the pipeline's guess, in
bands the curator has proven, which at that pace no band ever is. Here Claude
Sonnet (jejak/llm.py) reads the same evidence the curator would, the whole
article for a speaker, and answers each point. Its answer:

  - is shown on the point's card as the first button, so most points take
    one tap; every tap is also a check on Sonnet;
  - is measured against every point the curator answered (agreement(), kept
    in pipeline_state 'sonnet_agreement'), per kind, with the same gate as
    auto-answering: AUTO_MIN_ANSWERS at AUTO_MIN_AGREEMENT;
  - is applied by apply_sonnet() once a kind is switched on: its tinggi
    answers straight away (TRUSTED_BANDS, the curator's call, Dec 2026),
    sedang ones once that band clears the gate;
  - for a speaker no tracked figure fits, names them: resolve_names() turns
    the answer into that figure's once one is tracked under the name;
    create_speakers() makes each other full name a figure of its own, hidden
    until list_speakers() finds them in LIST_MIN_RECORDS records; and
    feed_candidates() puts what is left (single names) in /kandidat, ahead of
    names only mentioned (candidate_review.speaks).

Tested against the curator's answers before this was built (Dec 2026):
pembicara 11/11 (with the full article; 7/11 from the paragraph alone),
tentang 7/8, peristiwa 8/8, terkait 4/7 (all three misses duplicate figures),
lini 1/4 (the curator links whole series, the question asks for a direct
follow-up).

Each run reviews up to REVIEW_BUDGET points: those the curator answered
first (they calibrate it), then the last RECENT_DAYS, newest first, then the
backlog. A point is asked again only when its proposal changes.

    python -m jejak.cli review-points [--budget N] [--skip KIND]
"""
from __future__ import annotations

import html
import json
import os
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Collection

from . import llm

KINDS = ("pembicara", "tentang", "terkait", "peristiwa", "lini")
REVIEW_BUDGET = int(os.environ.get("JEJAK_REVIEW_BUDGET", "1000"))
RECENT_DAYS = 30
PARALLEL = 4
EFFORT = "medium"
MAX_BODY = 15000
AGREEMENT_KEY = "sonnet_agreement"
# Sonnet's confidence levels that can earn auto-applying, each on its own record.
BANDS = ("tinggi", "sedang")

SYSTEM = """Kamu membantu kurator arsip berita politik Indonesia, Jejak Suara. Arsip itu menyimpan \
"catatan": jejak tindakan dan ucapan tokoh publik, masing-masing dari satu atau beberapa artikel berita. \
Pipeline otomatis meninggalkan pertanyaan untuk kurator. Jawab satu pertanyaan hanya dari bukti yang \
diberikan. Jangan memakai pengetahuan di luar bukti untuk fakta tentang peristiwanya; pengetahuan umum \
hanya boleh untuk mengenali siapa seseorang (mis. "Presiden" pada 2025-2026 adalah Prabowo Subianto, \
"Menkeu" adalah menteri keuangan yang menjabat). Kalau bukti tidak cukup, jawab "tidak_jelas" dan beri \
keyakinan rendah. Alasan: satu kalimat pendek dalam bahasa Indonesia."""

SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["answer", "figure_id", "name", "role", "confidence", "reason"],
    "properties": {
        "answer": {"type": "string", "enum": ["ya", "bukan", "tidak_jelas"]},
        "figure_id": {"type": ["string", "null"],
                      "description": "Hanya untuk pembicara: id tokoh dari daftar, atau null bila bukan tokoh yang dilacak."},
        "name": {"type": ["string", "null"],
                 "description": "Hanya untuk pembicara yang bukan tokoh di daftar: nama lengkap orang itu seperti di artikel, untuk diusulkan sebagai tokoh baru; selain itu null."},
        "role": {"type": ["string", "null"],
                 "description": "Hanya bersama name: jabatan atau perannya menurut artikel; selain itu null."},
        "confidence": {"type": "string", "enum": ["tinggi", "sedang", "rendah"]},
        "reason": {"type": "string"},
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _strip(t: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t or ""))).strip()


def _record_text(conn: sqlite3.Connection, eid: int, articles: bool = True) -> str:
    e = conn.execute(
        """SELECT e.id, e.kind, e.title, e.event_date, f.name AS figure, s.summary_text
             FROM events e LEFT JOIN figures f ON f.id = e.figure_id
             LEFT JOIN event_summaries s ON s.event_id = e.id WHERE e.id = ?""", (eid,)).fetchone()
    if e is None:
        return f"(catatan #{eid} tidak ada)"
    head = (f"{'Catatan ' + e['figure'] if e['kind'] == 'record' and e['figure'] else 'Peristiwa'} #{e['id']}"
            f" — {e['title']} ({(e['event_date'] or '')[:10]})")
    out = [head, f"Ringkasan:\n{_strip(e['summary_text']) or '-'}"]
    if articles:
        titles = [f"- {a['source']}: {_strip(a['title'])}" for a in conn.execute(
            "SELECT source, title FROM articles WHERE event_id = ? ORDER BY published_at LIMIT 8", (eid,))]
        out.append("Judul artikel:\n" + "\n".join(titles))
    return "\n".join(out)


class _Roster:
    """Tracked figures with a pattern for their name and aliases."""

    def __init__(self, conn: sqlite3.Connection):
        self.figs = []
        for r in conn.execute("SELECT id, name, role, aliases FROM figures WHERE active = 1"):
            try:
                al = [a for a in json.loads(r["aliases"] or "[]") if isinstance(a, str)]
            except ValueError:
                al = []
            # Three letters, not four: "OSO" is an alias.
            terms = [t for t in [r["name"], *al] if t and len(t) >= 3]
            pat = (re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, terms)) + r")(?!\w)", re.I)
                   if terms else None)
            self.figs.append(({"id": r["id"], "name": r["name"], "role": r["role"]}, pat))

    def for_speaker(self, conn: sqlite3.Connection, eid: int, speaker: str | None, body: str) -> list[dict]:
        """Figures a speaker may be: the catatan's Terkait and owner, every
        tracked figure the article names, and those a word of the written
        speaker matches."""
        ids = {r[0] for r in conn.execute("SELECT figure_id FROM record_figures WHERE event_id = ?", (eid,))}
        ids |= {r[0] for r in conn.execute(
            "SELECT figure_id FROM events WHERE id = ? AND figure_id IS NOT NULL", (eid,))}
        words = [w for w in re.findall(r"\w{4,}", speaker or "")]
        for f, pat in self.figs:
            if pat and (pat.search(body) or pat.search(speaker or "")):
                ids.add(f["id"])
            elif any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", f["name"], re.I) for w in words):
                ids.add(f["id"])
        return [f for f, _ in self.figs if f["id"] in ids]


def build(conn: sqlite3.Connection, p: sqlite3.Row, roster: _Roster) -> tuple[str, str]:
    """(evidence, question) for one point, as the curator would see it."""
    prop = json.loads(p["proposal"] or "{}")
    para = _strip(p["paragraph"])
    k = p["kind"]
    if k == "pembicara":
        art = conn.execute("SELECT source, title, body FROM articles WHERE id = ?", (p["article_id"],)).fetchone()
        body = _strip(art["body"]) if art else ""
        figs = roster.for_speaker(conn, p["event_id"], prop.get("speaker"), body)
        q = (f"Kutipan di paragraf yang ditanyakan ditulis diucapkan oleh \"{prop.get('speaker')}\". Siapa orangnya? "
             f"Jawab \"ya\" dengan figure_id bila ia salah satu tokoh di daftar; \"bukan\" dengan figure_id null bila "
             f"ia orang lain yang tidak ada di daftar, lalu isi name dan role dengan nama lengkap dan jabatannya "
             f"menurut artikel supaya ia bisa diusulkan sebagai tokoh baru; \"tidak_jelas\" bila tak bisa "
             f"ditentukan.\n\nDaftar tokoh:\n"
             + "\n".join(f"- {f['id']}: {f['name']} ({f['role'] or '-'})" for f in figs))
        full = (f"ARTIKEL LENGKAP ({art['source']}): {_strip(art['title'])}\n{body[:MAX_BODY]}" if art and body
                else "(Isi artikel tidak tersedia.)")
        return (f"{_record_text(conn, p['event_id'], articles=False)}\n\n{full}\n\n"
                f"PARAGRAF YANG DITANYAKAN:\n{para}"), q
    if k == "tentang":
        q = (f"Apakah kutipan ini membicarakan {prop.get('name')} (menyebut, menilai, atau menanggapi dia)? "
             f"Jawab ya atau bukan.")
        return f"Paragraf:\n{para}\n\nKutipan:\n{prop.get('quote')}", q
    if k == "terkait":
        q = (f"Apakah catatan ini terkait {prop.get('name')}: ia bertindak, berbicara, atau menjadi pokok "
             f"pemberitaannya? Disebut sambil lalu saja (mis. hanya sebagai keluarga atau latar) berarti bukan.")
        ev = _record_text(conn, p["event_id"]) + (f"\n\nParagraf yang menyebutnya:\n{para}" if para else
                                                   "\n\n(Namanya tidak ditemukan di liputan.)")
        return ev, q
    if k == "peristiwa":
        q = "Apakah catatan pertama bagian dari peristiwa kedua: kejadian yang sama, bukan sekadar topik yang mirip?"
        return (f"CATATAN:\n{_record_text(conn, p['event_id'])}\n\n"
                f"PERISTIWA:\n{_record_text(conn, prop['peristiwa_id'])}"), q
    if k == "lini":
        # The curator links a whole series (each wave of Polri rotations by
        # the same Kapolri), not only the next step of one affair.
        q = ("Apakah catatan kedua masuk lini cerita yang sama dengan catatan pertama: kelanjutan dari urusan "
             "yang sama, atau putaran berikutnya dari rangkaian yang sama oleh pelaku yang sama (mis. gelombang "
             "mutasi berikutnya oleh Kapolri, sidang berikutnya dari perkara yang sama), bukan sekadar topik "
             "yang mirip atau pelaku yang sama dalam urusan lain?")
        return (f"CATATAN PERTAMA:\n{_record_text(conn, prop['earlier_id'])}\n\n"
                f"CATATAN KEDUA:\n{_record_text(conn, prop['later_id'])}"), q
    raise ValueError(f"no review for kind {k}")


def _ask(evidence: str, question: str) -> dict:
    out = llm.claude_chat(
        [{"role": "system", "content": SYSTEM},
         {"role": "user", "content": f"{evidence}\n\nPERTANYAAN:\n{question}"}],
        schema=SCHEMA, effort=EFFORT)
    return {**out["structured"], "model": out["model"]}


def _due(conn: sqlite3.Connection, limit: int, skip: Collection[str] = ()) -> list[sqlite3.Row]:
    """Points with no review of their current proposal, of the kinds not in
    `skip`: those the curator answered first, then the recent ones newest
    first, then the rest."""
    kinds = [k for k in KINDS if k not in skip]
    marks = ",".join("?" * len(kinds))
    return conn.execute(
        f"""SELECT p.* FROM curation_points p
              JOIN events e ON e.id = p.event_id
              LEFT JOIN point_reviews r ON r.point_id = p.id
             WHERE p.kind IN ({marks})
               AND (r.point_id IS NULL OR r.proposal <> p.proposal)
               AND e.curated IS NOT 'rejected'
               AND (p.status IN ('open', 'lewati')
                    OR (p.answered_by = 'curator' AND p.status IN ('ya', 'bukan', 'koreksi', 'auto_wrong')))
             ORDER BY p.answered_by = 'curator' DESC,
                      e.event_date >= date('now', ?) DESC,
                      e.event_date DESC, p.id
             LIMIT ?""", (*kinds, f"-{RECENT_DAYS} days", limit)).fetchall()


def review_points(conn: sqlite3.Connection, budget: int | None = None,
                  skip: Collection[str] = ()) -> dict:
    """Ask Sonnet up to `budget` due points; stops early when Claude is off
    (out of usage, not signed in) or the pipeline has spent its Claude
    allowance for this usage window (llm.WINDOW_USD): the next run carries
    on, newest points first. Kinds in `skip` are left out, of "left" too."""
    budget = REVIEW_BUDGET if budget is None else budget
    stats = {"reviewed": 0, "failed": 0, "left": 0}
    if llm.ENGINE != "claude" or llm.claude_bin() is None:
        stats["skipped"] = "Claude is not the engine or the CLI is missing"
        return stats
    llm.prune()
    if llm.over_budget():
        stats["stopped"] = f"Claude allowance spent (${llm.spent():.2f} in {llm.WINDOW_HOURS} h)"
        stats["left"] = len(_due(conn, 1_000_000, skip))
        return stats
    due = _due(conn, budget, skip)
    roster = _Roster(conn)
    jobs = []
    for p in due:
        try:
            jobs.append((p, *build(conn, p, roster)))
        except (KeyError, ValueError, TypeError) as e:
            print(f"review: point {p['id']}: {e}")
    streak = 0
    with ThreadPoolExecutor(PARALLEL) as pool:
        for i in range(0, len(jobs), PARALLEL):
            if llm.over_budget():
                stats["stopped"] = f"Claude allowance spent (${llm.spent():.2f} in {llm.WINDOW_HOURS} h)"
                print(f"review: {stats['stopped']}; the rest waits for a later run")
                break
            chunk = jobs[i:i + PARALLEL]
            futs = [pool.submit(_ask, ev, q) for _, ev, q in chunk]
            for (p, _, _), f in zip(chunk, futs):
                try:
                    r = f.result()
                except llm.ClaudeUnavailable as e:
                    stats["failed"] += 1
                    streak += 1
                    print(f"review: point {p['id']}: {e}")
                    continue
                streak = 0
                conn.execute(
                    """INSERT INTO point_reviews (point_id, proposal, answer, figure_id, name, role,
                                                  confidence, reason, model, reviewed_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (point_id) DO UPDATE SET proposal = excluded.proposal,
                           answer = excluded.answer, figure_id = excluded.figure_id, name = excluded.name,
                           role = excluded.role, confidence = excluded.confidence, reason = excluded.reason,
                           model = excluded.model, reviewed_at = excluded.reviewed_at""",
                    (p["id"], p["proposal"], r["answer"], r.get("figure_id"), r.get("name"), r.get("role"),
                     r["confidence"], r.get("reason"), r["model"], _now()))
                stats["reviewed"] += 1
            conn.commit()
            if streak >= llm.MAX_FAILURES:
                print("review: Claude keeps failing; the rest waits for the next run")
                break
    stats["left"] = len(_due(conn, 1_000_000, skip))
    stats["claude_usd_5h"] = round(llm.spent(), 2)
    stats["agreement"] = store_agreement(conn)
    return stats


# ---------------------------------------------------------------------------
# How often Sonnet agrees with the curator

def truth(conn: sqlite3.Connection, p: sqlite3.Row) -> dict | None:
    """What the curator ruled, read from the row their answer changed:
    {"answer": ya|bukan, "figure_id": ...}; None when it can't be told."""
    prop = json.loads(p["proposal"] or "{}")
    k = p["kind"]
    verdict = {"confirmed": "ya", "rejected": "bukan"}
    if k in ("peristiwa", "lini"):
        table, a, b = (("record_links", "record_id", "peristiwa_id") if k == "peristiwa"
                       else ("followup_links", "earlier_id", "later_id"))
        x, y = ((p["event_id"], prop.get("peristiwa_id")) if k == "peristiwa"
                else (prop.get("earlier_id"), prop.get("later_id")))
        r = conn.execute(f"SELECT verdict FROM {table} WHERE {a} = ? AND {b} = ?", (x, y)).fetchone()
        v = verdict.get(r[0]) if r else None
        if v is None and p["status"] in ("koreksi", "bukan"):
            v = "bukan"  # linked elsewhere instead
        return {"answer": v} if v else None
    if k == "tentang":
        r = conn.execute("SELECT status FROM quote_subjects WHERE quote_id = ? AND figure_id = ?",
                         (prop.get("quote_id"), prop.get("figure_id"))).fetchone()
        v = verdict.get(r[0]) if r else "bukan"
        return {"answer": v} if v else None
    if k == "terkait":
        r = conn.execute("SELECT role, assigned_by FROM record_figures WHERE event_id = ? AND figure_id = ?",
                         (p["event_id"], prop.get("figure_id"))).fetchone()
        if r is None or r["role"] == "removed":
            return {"answer": "bukan"}
        return {"answer": "ya"} if r["assigned_by"] in ("curator", "point") else None
    if k == "pembicara":
        ids = prop.get("quote_ids") or []
        r = conn.execute("SELECT figure_id FROM event_quotes WHERE id = ?", (ids[0],)).fetchone() if ids else None
        if r is None:
            return None
        return {"answer": "ya" if r["figure_id"] else "bukan", "figure_id": r["figure_id"]}
    return None


def agrees(kind: str, review: sqlite3.Row | dict, ruled: dict) -> bool:
    if kind == "pembicara":
        mine = review["figure_id"] if review["answer"] == "ya" else None
        return mine == ruled.get("figure_id")
    return review["answer"] == ruled["answer"]


def agreement(conn: sqlite3.Connection) -> dict[str, dict]:
    """{kind: {"agreed", "answered", "unsure"}} over the points the curator
    answered that Sonnet reviewed. "unsure": Sonnet said tidak_jelas, which
    is never applied and so is not counted against it. "bands": the same
    per confidence level, which is what auto-applying is gated on."""
    out: dict[str, dict] = {k: {"agreed": 0, "answered": 0, "unsure": 0,
                                "bands": {b: {"agreed": 0, "answered": 0} for b in BANDS}}
                            for k in KINDS}
    for row in conn.execute(
        """SELECT p.*, r.answer AS r_answer, r.figure_id AS r_figure, r.confidence AS r_confidence
             FROM curation_points p JOIN point_reviews r ON r.point_id = p.id
            WHERE p.answered_by = 'curator' AND p.status IN ('ya', 'bukan', 'koreksi', 'auto_wrong')"""):
        ruled = truth(conn, row)
        if ruled is None or row["kind"] not in out:
            continue
        s = out[row["kind"]]
        if row["r_answer"] == "tidak_jelas":
            s["unsure"] += 1
            continue
        hit = agrees(row["kind"], {"answer": row["r_answer"], "figure_id": row["r_figure"]}, ruled)
        s["answered"] += 1
        s["agreed"] += hit
        band = s["bands"].get(row["r_confidence"])
        if band is not None:
            band["answered"] += 1
            band["agreed"] += hit
    return out


def store_agreement(conn: sqlite3.Connection) -> dict[str, str]:
    """Keep agreement() where the bot and /kurasi read it; returns it as 'a/n'."""
    a = agreement(conn)
    conn.execute(
        "INSERT INTO pipeline_state (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (AGREEMENT_KEY, json.dumps(a), _now()))
    conn.commit()
    return {k: f"{v['agreed']}/{v['answered']}" for k, v in a.items()}


# ---------------------------------------------------------------------------
# Auto-applying Sonnet's answers
#
# A kind the curator switched on in /otomatis (pipeline_state 'sonnet_auto',
# {kind: when it was switched on}) has Sonnet's answers applied to its open
# points: those it gave with confidence in TRUSTED_BANDS without waiting for
# proof, the rest in the bands whose agreement with the curator has cleared
# the same gate as the pipeline's own auto answers (AUTO_MIN_ANSWERS at
# AUTO_MIN_AGREEMENT, re-checked every run). The curator chose to trust tinggi
# up front (Dec 2026): at a few dozen taps a week no band would be proven for
# months, and the spot checks below still switch a kind off that slips. It applies whatever Sonnet
# said: Ya, Bukan, or for a speaker the figure it named or "no one tracked".
#
# One point in SPOT_CHECK_EVERY is left open instead, marked spot_check =
# SONNET_SPOT (the pipeline's own spot checks are 1), for the curator.
# "Salah" on an applied answer puts it back and opens the point again as a
# spot check, so the curator gives the right answer; point_reviews.wrong_at
# keeps that it was wrong. Spot checks answered, and Salahs, since the kind
# was switched on are what keep it on: below the gate it switches itself off,
# and 'sonnet_auto_off' says when and on what.
#
# The writes mirror /kurasi's answerPoint (web/src/lib/curationPoints.ts), as
# the pipeline's auto answers do, keeping the same record for undoing.

SONNET_AUTO_KEY = "sonnet_auto"
SONNET_AUTO_OFF_KEY = "sonnet_auto_off"
SONNET_SPOT = 2
# Applied without proof; every other band waits for the gate.
TRUSTED_BANDS = frozenset({"tinggi"})


def proven_bands(stats: dict) -> set[str]:
    """The confidence bands of one kind's agreement() that cleared the gate."""
    from .curation_points import auto_eligible
    return {b for b, s in (stats.get("bands") or {}).items()
            if auto_eligible(s["agreed"], s["answered"])}


def applied_bands(stats: dict) -> set[str]:
    """The bands apply_sonnet() applies for one kind: trusted plus proven."""
    return set(TRUSTED_BANDS) | proven_bands(stats)


def sonnet_auto_kinds(conn: sqlite3.Connection) -> dict[str, str]:
    """{kind: switched on at} for the kinds Sonnet's answers are applied to."""
    from .curation_points import _get_state
    value, updated_at = _get_state(conn, SONNET_AUTO_KEY)
    return {k: v if isinstance(v, str) else (updated_at or "")
            for k, v in value.items() if v and k in KINDS}


def sonnet_checks(conn: sqlite3.Connection, kind: str, since: str) -> tuple[int, int]:
    """(agreed, checked) since `since`: the curator's answers to Sonnet's spot
    checks, plus its applied answers called Salah and not yet answered again
    (once answered they are spot checks like the rest)."""
    agreed = checked = 0
    for row in conn.execute(
        """SELECT p.*, r.answer AS r_answer, r.figure_id AS r_figure
             FROM curation_points p JOIN point_reviews r ON r.point_id = p.id AND r.proposal = p.proposal
            WHERE p.kind = ? AND p.spot_check = ? AND p.answered_by = 'curator' AND p.answered_at >= ?
              AND p.status IN ('ya', 'bukan', 'koreksi') AND r.answer != 'tidak_jelas'""",
        (kind, SONNET_SPOT, since),
    ):
        ruled = truth(conn, row)
        if ruled is None:
            continue
        checked += 1
        agreed += agrees(kind, {"answer": row["r_answer"], "figure_id": row["r_figure"]}, ruled)
    (waiting,) = conn.execute(
        """SELECT COUNT(*) FROM point_reviews r JOIN curation_points p ON p.id = r.point_id
            WHERE p.kind = ? AND r.wrong_at >= ? AND p.status IN ('open', 'lewati')""",
        (kind, since)).fetchone()
    return agreed, checked + waiting


def _sonnet_switch_off(conn: sqlite3.Connection, kind: str, agreed: int, checked: int) -> None:
    from .curation_points import _get_state, _set_state
    on, _ = _get_state(conn, SONNET_AUTO_KEY)
    on.pop(kind, None)
    _set_state(conn, SONNET_AUTO_KEY, on)
    off, _ = _get_state(conn, SONNET_AUTO_OFF_KEY)
    off[kind] = {"at": _now(), "agreed": agreed, "checked": checked}
    _set_state(conn, SONNET_AUTO_OFF_KEY, off)


def _pair(conn, table: str, a_col: str, b_col: str, a: int, b: int, verdict: str) -> dict:
    prev = conn.execute(f"SELECT verdict FROM {table} WHERE {a_col} = ? AND {b_col} = ?",
                        (a, b)).fetchone()
    conn.execute(
        f"""INSERT INTO {table} ({a_col}, {b_col}, origin, verdict, created_at)
            VALUES (?, ?, 'curator', ?, ?)
            ON CONFLICT ({a_col}, {b_col}) DO UPDATE SET verdict = excluded.verdict""",
        (a, b, verdict, _now()))
    return {"kind": "pair", "table": table,
            "pairs": [{"a": a, "b": b, "prev": prev[0] if prev else None}]}


def _bukan(conn, kind: str, event_id: int, prop: dict) -> dict:
    """What answerPoint writes for "Bukan" (pembicara goes through _speaker)."""
    if kind == "peristiwa":
        return _pair(conn, "record_links", "record_id", "peristiwa_id",
                     event_id, prop["peristiwa_id"], "rejected")
    if kind == "lini":
        return _pair(conn, "followup_links", "earlier_id", "later_id",
                     prop["earlier_id"], prop["later_id"], "rejected")
    fig = prop["figure_id"]
    if kind == "terkait":
        prev = conn.execute("SELECT role, source, quotes, assigned_by FROM record_figures "
                            "WHERE event_id = ? AND figure_id = ?", (event_id, fig)).fetchone()
        conn.execute(
            """INSERT INTO record_figures (event_id, figure_id, role, source, quotes, assigned_by)
               VALUES (?, ?, 'removed', 'point', 0, 'point')
               ON CONFLICT (event_id, figure_id) DO UPDATE SET role = 'removed', assigned_by = 'point'""",
            (event_id, fig))
        return {"kind": "terkait", "rows": [{"figure": fig, "prev": dict(prev) if prev else None}]}
    if kind == "tentang":
        q = prop["quote_id"]
        prev = conn.execute("SELECT status, band, assigned_by, created_at FROM quote_subjects "
                            "WHERE quote_id = ? AND figure_id = ?", (q, fig)).fetchone()
        conn.execute(
            """INSERT INTO quote_subjects (quote_id, figure_id, status, assigned_by, created_at)
               VALUES (?, ?, 'rejected', 'point', ?)
               ON CONFLICT (quote_id, figure_id) DO UPDATE SET status = 'rejected', assigned_by = 'point'""",
            (q, fig, _now()))
        return {"kind": "tentang", "quote_id": q,
                "rows": [{"figure": fig, "prev": dict(prev) if prev else None}]}
    raise ValueError(f"no Bukan for kind {kind}")


def _speaker(conn, prop: dict, target: str | None, point_id: int) -> dict:
    """The point's quotes given to `target` (None: no one tracked), as
    answerPoint's Koreksi does: on a check, the quotes the pipeline gave the
    proposed figure; otherwise those still without a speaker."""
    from .curation_points import replace_shown_quotes, teach_speaker
    ids = json.dumps(prop.get("quote_ids") or [])
    if prop.get("check"):
        waiting = conn.execute(
            """SELECT id, figure_id, assigned_by FROM event_quotes
                WHERE id IN (SELECT value FROM json_each(?)) AND COALESCE(assigned_by, 'auto') = 'auto'
                  AND figure_id = ?""", (ids, prop.get("figure_id"))).fetchall()
    else:
        waiting = conn.execute(
            """SELECT id, figure_id, assigned_by FROM event_quotes
                WHERE id IN (SELECT value FROM json_each(?)) AND COALESCE(assigned_by, 'auto') = 'auto'
                  AND figure_id IS NULL""", (ids,)).fetchall()
    moved = [q["id"] for q in waiting]
    conn.execute("UPDATE event_quotes SET figure_id = ?, assigned_by = 'point' "
                 "WHERE id IN (SELECT value FROM json_each(?))", (target, json.dumps(moved)))
    return {"kind": "quotes", "ids": moved,
            "prev": [{"figure_id": q["figure_id"], "assigned_by": q["assigned_by"]} for q in waiting],
            "shown": replace_shown_quotes(conn, moved, target),
            "lesson": teach_speaker(conn, prop, target, point_id, "sonnet")}


def sonnet_ruling(kind: str, prop: dict, review) -> tuple[str, str | None] | None:
    """(answer, correction) that Sonnet's review gives the point, as the bot's
    🤖 button does; None when it has none to stand by. For pembicara the
    correction is the speaker's figure id, or None for no one tracked."""
    if review["answer"] not in ("ya", "bukan"):
        return None
    if kind != "pembicara":
        return review["answer"], None
    mine = review["figure_id"] if review["answer"] == "ya" else None
    if mine == prop.get("figure_id"):
        return "ya", None
    return "koreksi", mine


def apply_sonnet(conn: sqlite3.Connection) -> dict[str, int]:
    """Apply Sonnet's answers to the open points of the kinds switched on, in
    their trusted and proven bands, leaving every SPOT_CHECK_EVERY-th open as a spot
    check. Kinds whose checks fell below the gate are switched off first."""
    from collections import Counter

    from .curation_points import _YES, _is_spot_check, _keeps_up
    on = sonnet_auto_kinds(conn)
    stats: Counter = Counter()
    for kind, since in list(on.items()):
        agreed, checked = sonnet_checks(conn, kind, since)
        if not _keeps_up(agreed, checked):
            _sonnet_switch_off(conn, kind, agreed, checked)
            del on[kind]
            stats[f"sonnet_off_{kind}"] = 1
    measured = agreement(conn) if on else {}
    now = _now()
    for kind in on:
        proven = applied_bands(measured.get(kind, {}))
        for p in conn.execute(
            """SELECT p.id, p.key, p.event_id, p.proposal, r.answer, r.figure_id, r.confidence
                 FROM curation_points p JOIN point_reviews r ON r.point_id = p.id AND r.proposal = p.proposal
                WHERE p.kind = ? AND p.status = 'open' AND p.spot_check = 0 AND r.wrong_at IS NULL""",
            (kind,),
        ).fetchall():
            if p["confidence"] not in proven:
                continue
            prop = json.loads(p["proposal"])
            ruling = sonnet_ruling(kind, prop, p)
            if ruling is None:
                continue
            answer, correction = ruling
            if correction is not None and not conn.execute(
                    "SELECT 1 FROM figures WHERE id = ? AND active = 1", (correction,)).fetchone():
                continue  # a figure merged or retired since the review
            if _is_spot_check(p["key"]):
                conn.execute("UPDATE curation_points SET spot_check = ? WHERE id = ?", (SONNET_SPOT, p["id"]))
                stats[f"sonnet_spot_{kind}"] += 1
                continue
            label = None
            if answer == "ya":
                undo = _YES[kind](conn, p["event_id"], prop, p["id"])
            elif kind == "pembicara":
                undo = _speaker(conn, prop, correction, p["id"])
                label = (conn.execute("SELECT name FROM figures WHERE id = ?", (correction,)).fetchone()[0]
                         if correction else "bukan tokoh yang dilacak")
            else:
                undo = _bukan(conn, kind, p["event_id"], prop)
            conn.execute(
                "UPDATE curation_points SET status = 'auto', answer = ?, answered_by = 'auto', "
                "answered_at = ? WHERE id = ?",
                (json.dumps({"label": label, "undo": undo, "by": "sonnet", "sonnet": answer},
                            ensure_ascii=False), now, p["id"]))
            stats[f"sonnet_{answer}_{kind}"] += 1
    conn.commit()
    return dict(stats)


# ---------------------------------------------------------------------------
# Speakers Sonnet names who are not in the roster it was shown
#
# For a speaker, Sonnet sees only the tracked figures the quote's own wording
# points to (_Roster). Asked about "Wakil Ketua MPR", it may name Bambang
# Wuryanto, tracked, and still answer "bukan" because he was not on its list.
# And a speaker who really is untracked is exactly the person worth tracking:
# someone the coverage quotes, not only mentions.

_SPEAKERS_SQL = """
    SELECT r.point_id, r.name, r.role, r.reason, p.event_id, p.article_id,
           a.id AS article_found, a.source, a.published_at
      FROM point_reviews r
      JOIN curation_points p ON p.id = r.point_id AND p.proposal = r.proposal
      LEFT JOIN articles a ON a.id = p.article_id
     WHERE p.kind = 'pembicara' AND r.answer = 'bukan'
       AND r.name IS NOT NULL AND trim(r.name) != ''
"""


def _tracked(conn: sqlite3.Connection):
    """A function: a name -> the active figure it is, by name, alias or address."""
    from .mentions import _same_as_tracked, _tracked_terms, slugify
    terms = _tracked_terms(conn)
    ids = {r[0] for r in conn.execute("SELECT id FROM figures WHERE active = 1")}

    def find(name: str) -> str | None:
        n = " ".join(name.split())
        slug = slugify(n)
        return terms.get(n.lower()) or (slug if slug in ids else None) or _same_as_tracked(n, terms)
    return find


def resolve_names(conn: sqlite3.Connection) -> int:
    """Speakers Sonnet named who are tracked after all (left off its list, or
    made a figure since) become its answer "ya, this figure". Returns how many."""
    find = _tracked(conn)
    n = 0
    for r in conn.execute(_SPEAKERS_SQL).fetchall():
        fig = find(r["name"])
        if fig is None:
            continue
        conn.execute(
            "UPDATE point_reviews SET answer = 'ya', figure_id = ?, reason = ? WHERE point_id = ?",
            (fig, f"{r['reason'] or ''} (Nama {r['name']} cocok dengan tokoh yang dilacak.)".strip(),
             r["point_id"]))
        n += 1
    conn.commit()
    return n


def speakers(conn: sqlite3.Connection) -> dict[str, dict]:
    """{slug: {"name", "records"}}: untracked people Sonnet heard speak, and in
    how many records."""
    from .mentions import slugify
    out: dict[str, dict] = {}
    for r in conn.execute(_SPEAKERS_SQL):
        slug = slugify(r["name"])
        if not slug:
            continue
        s = out.setdefault(slug, {"name": " ".join(r["name"].split()), "records": set()})
        s["records"].add(r["event_id"])
    return {k: {"name": v["name"], "records": len(v["records"])} for k, v in out.items()}


# Ranks, titles and honorifics an article puts before a name ("Kapolres AKBP
# Budi", "Prof. Dr. Ir. Siti"): not part of who the person is.
_NAME_TITLES = {
    "akbp", "akp", "kompol", "kombes", "kombespol", "pol", "irjen", "brigjen", "komjen",
    "jenderal", "jend", "letjen", "mayjen", "marsekal", "marsda", "marsma", "laksamana",
    "laksda", "laksma", "kolonel", "letkol", "mayor", "kapten", "lettu", "letda", "iptu",
    "ipda", "aiptu", "aipda", "bripka", "brigpol", "brigadir", "bripda", "briptu", "serka",
    "prof", "dr", "drs", "dra", "ir", "h", "hj", "kh", "habib", "tgh", "bapak", "ibu", "pak", "bu",
    "rer", "nat", "med", "hc",
}
# Degrees after a name ("Siti Aminah S.H., M.H.").
_DEGREE = re.compile(r"^(?:[A-Za-z]{1,4}\.){1,3}[A-Za-z]{0,4}\.?$|^(?:sh|mh|msi|mm|mba|se|st|phd)$", re.I)

# A person Sonnet named as a speaker is listed on the site once they speak in
# this many records (figures.listed); until then they are tracked but hidden.
LIST_MIN_RECORDS = 3
SONNET_LISTED_KEY = "sonnet_listed"


def clean_name(name: str) -> str:
    """A speaker's name without the rank, title or degree written around it."""
    words = name.replace(",", " ").split()
    while words and words[0].lower().rstrip(".") in _NAME_TITLES:
        words.pop(0)
    while words and _DEGREE.match(words[-1]):
        words.pop()
    return " ".join(words)


def _same_person(a: str, b: str, like=None) -> bool:
    """"Benny K Harman" and "Benny Kabur Harman", "Deddy Sitorus" and "Deddy
    Yevri Sitorus", "M Iftitah Sulaiman Suryanagara" and "Iftitah
    Suryanagara": the same first and last name (a leading Muhammad or Al
    aside, one letter of spelling allowed), and every word in between the
    same, its initial, or left out of the shorter one. `like` compares two
    words; _word_like unless given."""
    like = like or _word_like
    x, y = _name_words(a), _name_words(b)
    if min(len(x), len(y)) < 2 or not like(x[0], y[0]) or not like(x[-1], y[-1]):
        return False
    if len(x) != len(y):
        short, long_ = sorted((x[1:-1], y[1:-1]), key=len)
        rest = iter(long_)
        return all(any(like(w, v) for v in rest) for w in short)  # in order
    return all(like(p, q) or (len(p) == 1 and q.startswith(p)) or (len(q) == 1 and p.startswith(q))
               for p, q in zip(x, y))


_LEADING = {"m", "muh", "moh", "muhammad", "muhamad", "mohammad", "mohamad", "mochamad",
            "mochammad", "al"}


def _name_words(name: str) -> list[str]:
    words = [w.lower().rstrip(".") for w in name.split()]
    while len(words) > 2 and words[0] in _LEADING:
        words.pop(0)
    return words


def _word_like(p: str, q: str) -> bool:
    """The same word, or at five letters or more one letter apart (Yevri,
    Yevry)."""
    if p == q:
        return True
    if min(len(p), len(q)) < 5 or abs(len(p) - len(q)) > 1:
        return False
    if len(p) == len(q):
        return sum(c != d for c, d in zip(p, q)) == 1
    short, long_ = sorted((p, q), key=len)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


# Spellings Indonesian names swap freely: Rizky/Riski, Bachtiar/Baktiar,
# Syaiful/Saiful, Joesoef/Jusuf, Djoko/Joko.
_SPELLINGS = (("oe", "u"), ("dj", "j"), ("sy", "s"), ("kh", "k"), ("ch", "k"), ("x", "ks"),
              ("z", "s"), ("v", "f"), ("y", "i"))


def _spelling(word: str) -> str:
    """A word of a name with its spelling evened out: "Donny", "Dony" and
    "Doni" are all "doni"."""
    w = re.sub(r"[^a-z]", "", word.lower())
    for a, b in _SPELLINGS:
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


def _word_near(p: str, q: str) -> bool:
    """Looser than _word_like, for use only beside _same_role: the same word
    spelled another way, or one letter apart from four letters up (Hari,
    Heri) when the first letter agrees (not Rudi, Budi)."""
    if _word_like(p, q):
        return True
    a, b = _spelling(p), _spelling(q)
    if a == b:
        return bool(a)
    if a[:1] != b[:1] or min(len(a), len(b)) < 4:
        return False
    return _word_like(a + "_", b + "_")  # _word_like asks for five letters


def _near_name(a: str, b: str) -> bool:
    """"Donny Oskaria" and "Dony Oskaria", "Al Muzzammil Yusuf" and
    "Almuzzammil Yusuf". Different people can be this alike (Heri Purwanto,
    Hari Purwanto), so it says nothing without _same_role."""
    return _same_person(a, b, _word_near) or (
        min(len(a.split()), len(b.split())) >= 2 and _spelling(a) == _spelling(b) != "")


# Words of a role that say what kind of post it is, but not which one.
_ROLE_GENERIC = {
    "kepala", "ketua", "wakilketua", "wakilkepala", "anggota", "wakil", "direktur", "utama", "umum",
    "eksekutif", "sekretaris", "jenderal", "menteri", "wakilmenteri", "presiden", "wakilpresiden",
    "gubernur", "wakilgubernur", "bupati", "wakilbupati", "wali", "wakilwali", "kota", "kabupaten",
    "provinsi", "daerah", "desa", "camat", "lurah", "kapolri", "kapolda", "kapolres", "kapolsek",
    "juru", "bicara", "humas", "kabid", "kasi", "kasie", "kasat", "kanit", "bidang", "bagian", "seksi",
    "dinas", "badan", "kementerian", "lembaga", "kantor", "partai", "dpp", "dpd", "dpw", "dpc", "dpr",
    "dprd", "mpr", "ri", "republik", "indonesia", "negara", "komisi", "fraksi", "tni", "polri", "polda",
    "polres", "polsek", "hakim", "jaksa", "pengacara", "keluarga", "chief", "officer", "operating",
    "executive", "ceo", "coo", "manager", "manajer", "rektor", "guru", "besar", "universitas",
}
# Roles many people hold at once: sharing one says little about who it is.
_ROLE_SHARED = {
    "warga", "korban", "saksi", "keluarga", "siswa", "mahasiswa", "pengamat", "analis", "peneliti",
    "dosen", "guru", "kader", "politikus", "politisi", "aktivis", "pakar", "ahli", "pengusaha",
    "pedagang", "relawan", "atlet", "artis", "aktor", "penyanyi", "tersangka", "terdakwa", "staf",
}


# Posts the press shortens, written out so the two forms compare.
_ROLE_SHORT = {
    "kasie": "kasi", "seskab": "sekretaris kabinet", "sekjen": "sekretaris jenderal",
    "dirut": "direktur utama", "jubir": "juru bicara", "menhan": "menteri pertahanan",
    "menlu": "menteri luar negeri", "mendagri": "menteri dalam negeri", "menkeu": "menteri keuangan",
    "mentan": "menteri pertanian", "menkes": "menteri kesehatan", "menag": "menteri agama",
}


def _role_posts(role: str) -> list[list[str]]:
    """The posts a role names, each as its words: "Kepala BP BUMN sekaligus
    COO Danantara" is two. Ranks are left out, and a deputy's post is not
    the post ("wakilketua")."""
    r = re.sub(r"\b(?:kuasa hukum|penasihat hukum|advokat)\b", "pengacara", role.lower())
    r = re.sub(r"\w+", lambda m: _ROLE_SHORT.get(m[0], m[0]), r)
    r = re.sub(r"\bwakil\s+(?=\w)", "wakil", r)
    posts = []
    for part in re.split(r"\b(?:sekaligus|merangkap|dan|serta)\b|[,;/]", r):
        words = [w for w in re.findall(r"\w+", part) if w not in _NAME_TITLES]
        if words and words[0] in ("mantan", "eks"):
            continue  # another may hold it now
        if len(words) >= 2:
            posts.append(words)
    return posts


def _same_role(a: str | None, b: str | None) -> bool:
    """One of a's posts is one of b's, written shorter or longer: "Presiden
    PKS", "Presiden Partai Keadilan Sejahtera (PKS)". It has to name which
    post it is ("Ketua" or "Anggota DPR RI" fits too many people)."""
    for x in _role_posts(a or ""):
        for y in _role_posts(b or ""):
            short, long_ = sorted((x, y), key=lambda ws: len(set(ws)))
            if (set(short) <= set(long_) and short[0] not in _ROLE_SHARED
                    and not set(short) <= _ROLE_GENERIC):
                return True
    return False


def _speaker_is(conn, point_id: int, figure_id: str, note: str) -> None:
    conn.execute(
        "UPDATE point_reviews SET answer = 'ya', figure_id = ?, "
        "reason = trim(coalesce(reason, '') || ' ' || ?) WHERE point_id = ?",
        (figure_id, note, point_id))


def create_speakers(conn: sqlite3.Connection) -> dict[str, int]:
    """Each untracked speaker Sonnet named becomes a figure of their own,
    hidden (figures.listed = 0, origin 'sonnet') until list_speakers() finds
    them in LIST_MIN_RECORDS records, and Sonnet's answer becomes "ya, this
    figure", so applying it moves the quotes to them.

    The name is taken without rank or title, and joins a figure it already is:
    a tracked one written longer or shorter, or a hidden one with initials for
    a middle name, or one spelled nearly the same who holds the same post
    (Donny Oskaria, Dony Oskaria). A single word names no one; a name the curator turned down,
    or an address a retired figure holds, stays out. Those go to /kandidat as
    before (feed_candidates)."""
    from .mentions import _add_alias, slugify
    find = _tracked(conn)
    # Every active figure by name and role, for _same_person and _near_name;
    # only hidden ones (made by Sonnet) learn a new spelling as an alias.
    known = [tuple(r) for r in conn.execute("SELECT id, name, role FROM figures WHERE active = 1")]
    made = {r[0] for r in conn.execute(
        "SELECT id FROM figures WHERE origin = 'sonnet' AND active = 1")}
    stats = {"created": 0, "joined": 0}
    now = _now()
    for r in conn.execute(_SPEAKERS_SQL).fetchall():
        raw = " ".join(r["name"].split())
        name = clean_name(raw)
        if len(name.split()) < 2:
            continue
        fig = find(name) or next((fid for fid, n, _ in known if _same_person(n, name)), None)
        if fig is None:
            near = [fid for fid, n, role in known
                    if _near_name(n, name) and _same_role(role, r["role"])]
            fig = near[0] if len(near) == 1 else None  # two fit: not ours to pick
        if fig is not None:
            # A hidden figure learns the spelling; a tracked one is left as
            # the curator has it.
            if fig in made:
                _add_alias(conn, fig, name)
            _speaker_is(conn, r["point_id"], fig, f"(Nama {raw} cocok dengan tokoh {fig}.)")
            stats["joined"] += 1
            continue
        slug = slugify(name)
        if not slug or conn.execute("SELECT 1 FROM figures WHERE id = ?", (slug,)).fetchone():
            continue  # an address a retired figure holds
        cand = conn.execute("SELECT status FROM figure_candidates WHERE slug = ?", (slug,)).fetchone()
        if cand is not None and cand["status"] in ("rejected", "ignored"):
            continue
        aliases = sorted({name, raw})
        conn.execute(
            """INSERT INTO figures (id, name, role, aliases, active, origin, created_at, listed)
               VALUES (?, ?, ?, ?, 1, 'sonnet', ?, 0)""",
            (slug, name, (r["role"] or "").strip(), json.dumps(aliases, ensure_ascii=False), now))
        conn.execute(
            """INSERT INTO figure_candidates (slug, name, status, promoted_at) VALUES (?, ?, 'tracked', ?)
               ON CONFLICT (slug) DO UPDATE SET status = 'tracked', promoted_at = excluded.promoted_at""",
            (slug, name, now))
        known.append((slug, name, r["role"]))
        made.add(slug)
        _speaker_is(conn, r["point_id"], slug, f"(Dibuat sebagai tokoh tersembunyi: {name}.)")
        stats["created"] += 1
    conn.commit()
    return stats


def list_speakers(conn: sqlite3.Connection) -> dict[str, int]:
    """Show the hidden speakers who now speak, or are Terkait, in
    LIST_MIN_RECORDS records; 'sonnet_listed' keeps who was listed when."""
    from .curation_points import _get_state, _set_state
    hidden = [r[0] for r in conn.execute(
        "SELECT id FROM figures WHERE origin = 'sonnet' AND active = 1 AND listed = 0")]
    listed, _ = _get_state(conn, SONNET_LISTED_KEY)
    n = 0
    for fid in hidden:
        (records,) = conn.execute(
            """SELECT count(*) FROM (
                 SELECT event_id FROM event_quotes WHERE figure_id = ?
                 UNION SELECT event_id FROM record_figures WHERE figure_id = ? AND role != 'removed')""",
            (fid, fid)).fetchone()
        if records >= LIST_MIN_RECORDS:
            conn.execute("UPDATE figures SET listed = 1 WHERE id = ?", (fid,))
            listed[fid] = _now()
            n += 1
    if n:
        _set_state(conn, SONNET_LISTED_KEY, listed)
    conn.commit()
    return {"listed": n, "hidden": len(hidden) - n}


def feed_candidates(conn: sqlite3.Connection) -> dict[str, int]:
    """Each untracked speaker Sonnet named becomes a candidate figure, with the
    article they speak in as a mention (role as Sonnet read it), so /kandidat
    asks about them. A name the curator rejected is not offered again."""
    from .mentions import slugify
    stats = {"candidates": 0, "mentions": 0}
    for r in conn.execute(_SPEAKERS_SQL).fetchall():
        name = " ".join(r["name"].split())
        slug = slugify(name)
        if not slug or r["article_found"] is None:
            continue  # no article, or it has since been deleted
        row = conn.execute("SELECT status FROM figure_candidates WHERE slug = ?", (slug,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO figure_candidates (slug, name, status) VALUES (?, ?, 'candidate')",
                         (slug, name))
            stats["candidates"] += 1
        elif row["status"] != "candidate":
            continue  # rejected, ignored, or already folded into a figure
        stats["mentions"] += conn.execute(
            """INSERT OR IGNORE INTO figure_mentions (slug, article_id, role, org_name, source, seen_at)
               VALUES (?, ?, ?, NULL, ?, ?)""",
            (slug, r["article_id"], (r["role"] or "").strip() or None, r["source"], r["published_at"]),
        ).rowcount
    conn.commit()
    return stats
