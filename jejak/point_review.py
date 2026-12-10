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
  - is what auto-answering will apply once a kind clears that gate.

Tested against the curator's answers before this was built (Dec 2026):
pembicara 11/11 (with the full article; 7/11 from the paragraph alone),
tentang 7/8, peristiwa 8/8, terkait 4/7 (all three misses duplicate figures),
lini 1/4 (the curator links whole series, the question asks for a direct
follow-up).

Each run reviews up to REVIEW_BUDGET points: those the curator answered
first (they calibrate it), then the last RECENT_DAYS, newest first, then the
backlog. A point is asked again only when its proposal changes.

    python -m jejak.cli review-points [--budget N]
"""
from __future__ import annotations

import html
import json
import os
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import llm

KINDS = ("pembicara", "tentang", "terkait", "peristiwa", "lini")
REVIEW_BUDGET = int(os.environ.get("JEJAK_REVIEW_BUDGET", "1000"))
RECENT_DAYS = 30
PARALLEL = 4
EFFORT = "medium"
MAX_BODY = 15000
AGREEMENT_KEY = "sonnet_agreement"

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


def _due(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    """Points with no review of their current proposal: those the curator
    answered first, then the recent ones newest first, then the rest."""
    marks = ",".join("?" * len(KINDS))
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
             LIMIT ?""", (*KINDS, f"-{RECENT_DAYS} days", limit)).fetchall()


def review_points(conn: sqlite3.Connection, budget: int | None = None) -> dict:
    """Ask Sonnet up to `budget` due points; stops early when Claude is off
    (out of usage, not signed in): the next run carries on."""
    budget = REVIEW_BUDGET if budget is None else budget
    stats = {"reviewed": 0, "failed": 0, "left": 0}
    if llm.ENGINE != "claude" or llm.claude_bin() is None:
        stats["skipped"] = "Claude is not the engine or the CLI is missing"
        return stats
    due = _due(conn, budget)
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
    stats["left"] = len(_due(conn, 1_000_000))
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
    is never applied and so is not counted against it."""
    out: dict[str, dict] = {k: {"agreed": 0, "answered": 0, "unsure": 0} for k in KINDS}
    for row in conn.execute(
        """SELECT p.*, r.answer AS r_answer, r.figure_id AS r_figure FROM curation_points p
             JOIN point_reviews r ON r.point_id = p.id
            WHERE p.answered_by = 'curator' AND p.status IN ('ya', 'bukan', 'koreksi', 'auto_wrong')"""):
        ruled = truth(conn, row)
        if ruled is None or row["kind"] not in out:
            continue
        s = out[row["kind"]]
        if row["r_answer"] == "tidak_jelas":
            s["unsure"] += 1
            continue
        s["answered"] += 1
        s["agreed"] += agrees(row["kind"], {"answer": row["r_answer"], "figure_id": row["r_figure"]}, ruled)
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
