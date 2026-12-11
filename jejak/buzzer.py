"""Buzzer / coordinated-engagement detection.

Looks at the comments the sentiment stage stored for patterns of
coordinated behaviour. It is pattern detection about comments, never a label
on an account.

Signals, each over unique comments (a YouTube comment filed under two
records is one comment, not an account active on two records):

  copypasta  near-identical text (8+ words) from 3+ different accounts
  repeat     one account posting the same text (8+ words) under 3+ videos
  velocity   one account commenting under 3+ different videos within an hour
  volume     one account writing over 20% of a busy section (20+ comments)

A copypasta or repeat group only counts once the local model has read it
and judged it a campaign or spam rather than a common phrase people write
on their own ("Innalilahi wa inna ilaihi raji'un", "Sehat selalu Pak").
The model only judges these small groups: asked to find coordination in a
whole comment section, qwen2.5:7b called 48 angry comments about poisoned
schoolchildren a campaign. Each group is judged once and kept in
buzzer_groups.

Replaced (Dec 2026): authors on 3+ records, any minority stance
("extremity"), and copypasta over every pair of 15+ character comments.
Those flagged 97% of records, mostly regular commenters, disagreement, and
the same comment filed under two records; copypasta's all-pairs check took
46 minutes a run.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

MIN_WORDS = 8              # shorter texts are too often the same by chance
MIN_ACCOUNTS = 3           # different accounts writing the same text
REPEAT_VIDEOS = 3          # videos one account pastes the same text under
SIMILARITY = 85            # rapidfuzz token_sort_ratio for "near-identical"
SHINGLE = 4                # words per shingle when finding candidate pairs
SHINGLE_MAX = 40           # a shingle in more comments than this is a stock phrase
VELOCITY_VIDEOS = 3
VELOCITY_WINDOW = timedelta(hours=1)
VOLUME_PCT = 20
VOLUME_MIN_COMMENTS = 20
JUDGE_LIMIT = 60           # groups the model judges per run; the rest wait

WEIGHTS = {"copypasta": 0.4, "repeat": 0.3, "velocity": 0.2, "volume": 0.1}
COUNTED = ("kampanye", "spam")  # model verdicts that make a group count

SYSTEM = (
    "Kamu memeriksa sekelompok komentar YouTube yang isinya hampir sama. Putuskan:\n"
    "- \"kampanye\": akun-akun berbeda menempelkan pesan yang sama untuk mendorong klaim, "
    "slogan, promosi, atau serangan tertentu;\n"
    "- \"spam\": satu akun menempelkan teks yang sama di banyak video (iklan, ajakan, tautan, "
    "atau teks yang sama berulang);\n"
    "- \"wajar\": ungkapan umum yang memang ditulis banyak orang sendiri-sendiri, misalnya "
    "belasungkawa, doa, ucapan selamat, atau reaksi singkat yang lazim.\n"
    "Jika ragu, pilih \"wajar\". Jawab JSON: {\"verdict\": \"kampanye|spam|wajar\", "
    "\"reason\": \"satu kalimat\"}"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _words(text: str) -> list[str]:
    text = re.sub(r"https?://\S+|@\S+", " ", (text or "").lower())
    return re.findall(r"[^\W_]+", text)


def _get_comments(conn: sqlite3.Connection) -> tuple[list[dict], dict[str, set[int]]]:
    """Unique comments of approved records, and the records each one is filed under."""
    rows = conn.execute(
        """SELECT c.id, c.event_id, c.comment_id, c.video_id, c.author_id, c.text, c.published_at
             FROM comments c JOIN events e ON e.id = c.event_id
            WHERE e.status = 'approved'
            ORDER BY c.id""").fetchall()
    unique: dict[str, dict] = {}
    events: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        key = r["comment_id"] or f"row:{r['id']}"
        unique.setdefault(key, {**dict(r), "key": key})
        events[key].add(r["event_id"])
    return list(unique.values()), events


def _near_groups(comments: list[dict]) -> list[list[dict]]:
    """Comments whose text is near-identical, joined transitively.

    Only pairs sharing two uncommon 4-word shingles are compared, so this is
    seconds where comparing every pair took most of an hour."""
    from rapidfuzz import fuzz

    items = []
    for c in comments:
        w = _words(c["text"])
        if len(w) >= MIN_WORDS:
            items.append((c, " ".join(w), w))
    by_shingle: dict[str, list[int]] = defaultdict(list)
    for i, (_, _, w) in enumerate(items):
        for s in {" ".join(w[k:k + SHINGLE]) for k in range(len(w) - SHINGLE + 1)}:
            by_shingle[s].append(i)
    shared: Counter = Counter()
    for ids in by_shingle.values():
        if 2 <= len(ids) <= SHINGLE_MAX:
            for a in range(len(ids)):
                for b in range(a + 1, len(ids)):
                    shared[(ids[a], ids[b])] += 1
    parent = list(range(len(items)))

    def root(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for (a, b), n in shared.items():
        if n >= 2 and fuzz.token_sort_ratio(items[a][1], items[b][1]) >= SIMILARITY:
            parent[root(a)] = root(b)
    groups: dict[int, list[dict]] = defaultdict(list)
    for i, (c, _, _) in enumerate(items):
        groups[root(i)].append(c)
    return [g for g in groups.values() if len(g) > 1]


def candidate_groups(comments: list[dict]) -> list[dict]:
    """copypasta and repeat groups, before the model has judged them."""
    out = []
    for g in _near_groups(comments):
        accounts = {c["author_id"] for c in g if c["author_id"]}
        if len(accounts) >= MIN_ACCOUNTS:
            out.append({"kind": "copypasta", "comments": g})
        by_account: dict[str, list[dict]] = defaultdict(list)
        for c in g:
            by_account[c["author_id"]].append(c)
        for aid, mine in by_account.items():
            if aid and len({c["video_id"] for c in mine}) >= REPEAT_VIDEOS:
                out.append({"kind": "repeat", "comments": mine})
    for grp in out:
        keys = sorted(c["key"] for c in grp["comments"])
        grp["key"] = grp["kind"] + ":" + hashlib.sha1("|".join(keys).encode()).hexdigest()[:16]
    return out


def _velocity(comments: list[dict]) -> set[str]:
    """Accounts commenting under VELOCITY_VIDEOS different videos within an hour."""
    times: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for c in comments:
        if not (c["author_id"] and c["published_at"] and c["video_id"]):
            continue
        try:
            t = datetime.fromisoformat(c["published_at"].replace("Z", "+00:00"))
        except ValueError:
            continue
        times[c["author_id"]].append((t, c["video_id"]))
    fast = set()
    for aid, seen in times.items():
        if len({v for _, v in seen}) < VELOCITY_VIDEOS:
            continue
        seen.sort()
        lo = 0
        for hi in range(len(seen)):
            while seen[hi][0] - seen[lo][0] > VELOCITY_WINDOW:
                lo += 1
            if len({v for _, v in seen[lo:hi + 1]}) >= VELOCITY_VIDEOS:
                fast.add(aid)
                break
    return fast


def _ask_model(group: dict) -> dict:
    from .sentiment import _ollama_chat

    sample = group["comments"][:8]
    accounts = len({c["author_id"] for c in group["comments"]})
    videos = len({c["video_id"] for c in group["comments"]})
    doc = "\n".join(f"- {' '.join(c['text'].split())[:300]}" for c in sample)
    r = _ollama_chat([
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"{len(group['comments'])} komentar dari {accounts} akun "
                                    f"di {videos} video:\n{doc}"},
    ], temperature=0)
    try:
        out = json.loads(re.search(r"\{.*\}", r["message"]["content"], re.S).group(0))
    except (AttributeError, ValueError, KeyError):
        return {"verdict": None, "reason": None}
    verdict = out.get("verdict") if out.get("verdict") in ("kampanye", "spam", "wajar") else None
    return {"verdict": verdict, "reason": (out.get("reason") or "")[:300] or None}


def judge(conn: sqlite3.Connection, groups: list[dict], limit: int = JUDGE_LIMIT,
          ask=_ask_model) -> dict:
    """The model's verdict on every group not judged yet, up to `limit`."""
    known = {r["key"]: r for r in conn.execute("SELECT key, verdict, reason FROM buzzer_groups")}
    stats = {"judged": 0, "waiting": 0, "failed": 0}
    for g in groups:
        ids = json.dumps(sorted(c["id"] for c in g["comments"]))
        if g["key"] in known and known[g["key"]]["verdict"]:
            g.update(verdict=known[g["key"]]["verdict"], reason=known[g["key"]]["reason"])
            continue
        if stats["judged"] + stats["failed"] >= limit:
            stats["waiting"] += 1
            g.update(verdict=None, reason=None)
            continue
        try:
            v = ask(g)
        except RuntimeError as e:  # Ollama down: the rest waits for the next run
            print(f"buzzer: model unavailable ({e})")
            limit = 0
            stats["waiting"] += 1
            g.update(verdict=None, reason=None)
            continue
        stats["judged" if v["verdict"] else "failed"] += 1
        g.update(v)
        conn.execute(
            """INSERT INTO buzzer_groups (key, kind, comment_ids_json, verdict, reason, judged_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (key) DO UPDATE SET comment_ids_json = excluded.comment_ids_json,
                   verdict = excluded.verdict, reason = excluded.reason, judged_at = excluded.judged_at""",
            (g["key"], g["kind"], ids, v["verdict"], v["reason"], _now()))
    conn.commit()
    return stats


def score_events(comments: list[dict], filed: dict[str, set[int]], groups: list[dict]) -> dict[int, dict]:
    """Per record: which signals fired and the share of its comments involved."""
    by_event: dict[int, list[dict]] = defaultdict(list)
    for c in comments:
        for eid in filed[c["key"]]:
            by_event[eid].append(c)
    flagged: dict[str, set[str]] = defaultdict(set)  # comment key -> signals
    for g in groups:
        if g.get("verdict") in COUNTED:
            for c in g["comments"]:
                flagged[c["key"]].add(g["kind"])
    fast = _velocity(comments)
    out = {}
    for eid, mine in by_event.items():
        signals: set[str] = set()
        suspicious: set[int] = set()
        counts = Counter(c["author_id"] for c in mine if c["author_id"])
        loud = ({a for a, n in counts.items() if n / len(mine) * 100 > VOLUME_PCT}
                if len(mine) >= VOLUME_MIN_COMMENTS else set())
        for c in mine:
            hit = set(flagged.get(c["key"], ()))
            if c["author_id"] in fast:
                hit.add("velocity")
            if c["author_id"] in loud:
                hit.add("volume")
            if hit:
                signals |= hit
                suspicious.add(c["id"])
        out[eid] = {
            "event_id": eid,
            "anomaly_score": round(min(1.0, sum(WEIGHTS[s] for s in signals)), 3),
            "anomaly_pct": round(len(suspicious) / len(mine) * 100, 1),
            "suspicious_ids": sorted(suspicious),
            "signals_triggered": [s for s in WEIGHTS if s in signals],
        }
    return out


def analyze_all(conn: sqlite3.Connection, judge_limit: int = JUDGE_LIMIT, ask=_ask_model) -> dict:
    """Recompute every record's signals (seconds now) and store those that changed."""
    comments, filed = _get_comments(conn)
    groups = candidate_groups(comments)
    judged = judge(conn, groups, judge_limit, ask)
    results = score_events(comments, filed, groups)
    old = {r["event_id"]: (r["anomaly_score"], r["anomaly_pct"], r["signals_triggered"] or "")
           for r in conn.execute("SELECT event_id, anomaly_score, anomaly_pct, signals_triggered "
                                 "FROM buzzer_signals")}
    now, changed = _now(), 0
    for eid, r in results.items():
        new = (r["anomaly_score"], r["anomaly_pct"], ",".join(r["signals_triggered"]))
        if old.get(eid) == new:
            continue
        conn.execute(
            """INSERT INTO buzzer_signals (event_id, anomaly_score, anomaly_pct, suspicious_ids_json,
                                           signals_triggered, analyzed_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (event_id) DO UPDATE SET anomaly_score = excluded.anomaly_score,
                   anomaly_pct = excluded.anomaly_pct, suspicious_ids_json = excluded.suspicious_ids_json,
                   signals_triggered = excluded.signals_triggered, analyzed_at = excluded.analyzed_at""",
            (eid, *new[:2], json.dumps(r["suspicious_ids"]), new[2], now))
        changed += 1
    # A record no longer approved (expired, dissolved) or left without comments
    # keeps no signal from an earlier run.
    for eid, (score, pct, sigs) in old.items():
        if eid not in results and (score or pct or sigs):
            conn.execute("UPDATE buzzer_signals SET anomaly_score = 0, anomaly_pct = 0, "
                         "suspicious_ids_json = '[]', signals_triggered = '', analyzed_at = ? "
                         "WHERE event_id = ?", (now, eid))
            changed += 1
    conn.commit()
    flagged = sum(1 for r in results.values() if r["anomaly_pct"] > 0)
    return {"records": len(results), "flagged": flagged, "changed": changed,
            "groups": Counter(f"{g['kind']}:{g.get('verdict') or 'menunggu'}" for g in groups),
            **judged}
