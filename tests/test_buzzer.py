"""jejak/buzzer.py: behaviour signals on unique comments, groups judged by the model."""
from __future__ import annotations

import pytest

from jejak import buzzer, db

PASTE = "Program ini luar biasa sekali, rakyat kecil sangat terbantu, lanjutkan terus pak presiden"
CONDOLENCE = "Innalilahi wa inna ilaihi rajiun semoga almarhum husnul khotimah dan keluarga tabah"


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "jejak.db"
    db.init_db(path)
    c = db.connect(path)
    for eid in range(1, 6):
        c.execute("INSERT INTO events (id, figure_id, title, event_date, status, created_at) "
                  "VALUES (?, 'p', 'T', '2026-12-01', 'approved', '2026-12-01')", (eid,))
    yield c
    c.close()


_n = iter(range(1, 10_000))


def _comment(conn, eid, author, text, video="v1", at="2026-12-01T10:00:00Z", comment_id=None):
    n = next(_n)
    conn.execute(
        "INSERT INTO comments (event_id, comment_id, video_id, author_id, text, published_at, collected_at) "
        "VALUES (?, ?, ?, ?, ?, ?, '2026-12-01')",
        (eid, comment_id or f"c{n}", video, author, text, at))


def _filler(conn, eid, count, video="v1"):
    for i in range(count):
        _comment(conn, eid, f"warga{eid}-{i}", f"komentar biasa nomor {i} tentang berita {eid}", video)


def _verdicts(mapping):
    def ask(group):
        text = group["comments"][0]["text"]
        return {"verdict": mapping(text), "reason": "uji"}
    return ask


def test_ordinary_sections_are_not_flagged(conn):
    # Regulars on several records, disagreement, and short stock phrases: none is a signal.
    for eid in (1, 2, 3):
        _filler(conn, eid, 5)
        _comment(conn, eid, "langganan", "mantap pak", video=f"v{eid}", at=f"2026-12-0{eid}T10:00:00Z")
    out = buzzer.analyze_all(conn, ask=_verdicts(lambda t: "kampanye"))
    assert out["flagged"] == 0
    assert conn.execute("SELECT count(*) FROM buzzer_signals WHERE anomaly_pct > 0").fetchone()[0] == 0


def test_a_pasted_campaign_counts_only_once_the_model_calls_it_one(conn):
    _filler(conn, 1, 6)
    for i, a in enumerate(("a", "b", "c")):
        _comment(conn, 1, a, PASTE + ("!" * i))
    _filler(conn, 2, 6)
    for a in ("d", "e", "f"):
        _comment(conn, 2, a, CONDOLENCE)
    ask = _verdicts(lambda t: "kampanye" if "Program" in t else "wajar")
    out = buzzer.analyze_all(conn, ask=ask)
    assert out["groups"] == {"copypasta:kampanye": 1, "copypasta:wajar": 1}
    rows = dict(conn.execute("SELECT event_id, signals_triggered FROM buzzer_signals"))
    assert rows[1] == "copypasta" and rows[2] == ""
    assert conn.execute("SELECT anomaly_pct FROM buzzer_signals WHERE event_id = 1").fetchone()[0] == 33.3


def test_groups_are_judged_once(conn):
    for a in ("a", "b", "c"):
        _comment(conn, 1, a, PASTE)
    asked = []
    ask = lambda g: asked.append(g) or {"verdict": "wajar", "reason": "uji"}  # noqa: E731
    buzzer.analyze_all(conn, ask=ask)
    buzzer.analyze_all(conn, ask=ask)
    assert len(asked) == 1


def test_one_account_pasting_under_many_videos_is_spam(conn):
    for v in ("v1", "v2", "v3"):
        _comment(conn, 1, "bot", PASTE, video=v, at=f"2026-12-0{v[1]}T10:00:00Z")
    out = buzzer.analyze_all(conn, ask=_verdicts(lambda t: "spam"))
    assert out["groups"] == {"repeat:spam": 1}
    assert conn.execute("SELECT signals_triggered FROM buzzer_signals").fetchone()[0] == "repeat"


def test_one_comment_filed_under_two_records_is_not_velocity(conn):
    # The same YouTube comment stored for two records is one comment, not an
    # account active on two records within the hour.
    for eid in (1, 2, 3):
        _comment(conn, eid, "x", "komentar yang sama untuk video yang sama", comment_id="yt1")
    assert buzzer.analyze_all(conn, ask=_verdicts(lambda t: "wajar"))["flagged"] == 0


def test_velocity_needs_three_videos_within_an_hour(conn):
    for i, v in enumerate(("v1", "v2", "v3")):
        _comment(conn, i + 1, "cepat", f"pendapat berbeda nomor {i}", video=v, at=f"2026-12-01T10:{i * 20:02d}:00Z")
    _comment(conn, 4, "lambat", "satu", video="v1", at="2026-12-01T10:00:00Z")
    _comment(conn, 4, "lambat", "dua", video="v2", at="2026-12-01T12:00:00Z")
    _comment(conn, 4, "lambat", "tiga", video="v3", at="2026-12-01T14:00:00Z")
    buzzer.analyze_all(conn, ask=_verdicts(lambda t: "wajar"))
    rows = dict(conn.execute("SELECT event_id, signals_triggered FROM buzzer_signals"))
    assert rows[1] == rows[2] == rows[3] == "velocity" and rows[4] == ""


def test_volume_needs_a_busy_section(conn):
    _filler(conn, 1, 3)
    for i in range(3):
        _comment(conn, 1, "cerewet", f"catatan ke {i}")
    _filler(conn, 2, 16)
    for i in range(6):
        _comment(conn, 2, "cerewet2", f"catatan ke {i}")
    buzzer.analyze_all(conn, ask=_verdicts(lambda t: "wajar"))
    rows = dict(conn.execute("SELECT event_id, signals_triggered FROM buzzer_signals"))
    assert rows[1] == "" and rows[2] == "volume"


def test_a_record_that_stops_matching_is_cleared(conn):
    conn.execute("INSERT INTO buzzer_signals (event_id, anomaly_score, anomaly_pct, suspicious_ids_json, "
                 "signals_triggered, analyzed_at) VALUES (1, 0.8, 60, '[1]', 'cross_event,extremity', 'x')")
    _filler(conn, 1, 4)
    buzzer.analyze_all(conn, ask=_verdicts(lambda t: "wajar"))
    assert tuple(conn.execute("SELECT anomaly_pct, signals_triggered FROM buzzer_signals WHERE event_id = 1"
                        ).fetchone()) == (0.0, "")


def test_ollama_down_leaves_groups_waiting(conn):
    for a in ("a", "b", "c"):
        _comment(conn, 1, a, PASTE)

    def down(group):
        raise RuntimeError("Ollama not reachable")
    out = buzzer.analyze_all(conn, ask=down)
    assert out["waiting"] == 1 and out["flagged"] == 0
    assert conn.execute("SELECT count(*) FROM buzzer_groups").fetchone()[0] == 0


def test_a_record_no_longer_approved_loses_its_old_signal(conn):
    conn.execute("UPDATE events SET status = 'expired' WHERE id = 5")
    conn.execute("INSERT INTO buzzer_signals (event_id, anomaly_score, anomaly_pct, suspicious_ids_json, "
                 "signals_triggered, analyzed_at) VALUES (5, 0.5, 100, '[1]', 'volume', 'x')")
    buzzer.analyze_all(conn, ask=_verdicts(lambda t: "wajar"))
    assert tuple(conn.execute("SELECT anomaly_pct, signals_triggered FROM buzzer_signals WHERE event_id = 5"
                              ).fetchone()) == (0.0, "")
