"""jejak/summarize.py: a record whose summary says its figure said and did
nothing stays off the site."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import db, summarize  # noqa: E402

NOW = "2026-12-28T10:00:00+00:00"
EMPTY = ("Tidak tercatat berucap atau bertindak",
         "- Dokumen ini hanya memuat pernyataan pihak lain. [Sumber 1]")
FULL = ("Menolak kenaikan pajak", "- Ia menyampaikannya di Jakarta. [Sumber 1]\n- Kedua. [Sumber 2]")


@pytest.fixture
def conn(tmp_path):
    path = tmp_path / "test.db"
    db.init_db(path)
    c = db.connect(path)
    c.execute("INSERT INTO figures (id, name) VALUES ('ferry', 'Ferry Juliantono')")
    c.execute("INSERT INTO events (id, figure_id, kind, title, event_date, status, created_at) "
              "VALUES (1, 'ferry', 'record', 'Judul berita', ?, 'new', ?)", (NOW, NOW))
    c.execute("INSERT INTO articles (id, figure_id, source, url, title, fetched_at, published_at, event_id) "
              "VALUES ('a1', 'ferry', 'Kompas', 'http://x', 'Judul berita', ?, ?, 1)", (NOW, NOW))
    c.commit()
    yield c
    c.close()


def _summarize(conn, monkeypatch, draft):
    monkeypatch.setattr(summarize, "summarize_grounded",
                        lambda *a, **k: (draft[0], "Pernyataan", draft[1], [], "test"))
    return summarize.summarize_event(conn, 1)


def _state(conn):
    ev = conn.execute("SELECT status, curated FROM events WHERE id = 1").fetchone()
    label = conn.execute("SELECT reasons, note FROM curation_labels WHERE event_id = 1").fetchone()
    return tuple(ev), tuple(label) if label else None


@pytest.mark.parametrize("title, bullet", [
    EMPTY,
    ("Tidak ada ucapan atau perbuatan yang tercatat", "- Ia hanya disebut namanya. [Sumber 1]"),
    ("Tidak ditemukan ucapan atau tindakan dalam dokumen", "- Yang bicara orang lain. [Sumber 1]"),
    ("Belum tercatat melakukan tindakan atau menyampaikan pernyataan", "- Hanya disebut. [Sumber 1]"),
    ("Tidak disebut dalam dokumen sumber yang diberikan", "- Terdakwa lain namanya. [Sumber 1]"),
    # The model left the heading out, so the outlet's headline stayed.
    (None, "- Dokumen yang diberikan tidak memuat ucapan atau perbuatan Prabowo Subianto. [Sumber 1]"),
    (None, "- Antonio Guterres tidak tercatat menyampaikan ucapan atau melakukan tindakan apa pun. [Sumber 1]"),
])
def test_a_draft_that_says_nothing(title, bullet):
    assert summarize.says_nothing(title, bullet)


@pytest.mark.parametrize("title, summary", [
    FULL,
    ("Menyatakan tidak ada kenaikan pajak", "- Menolak kenaikan pajak apa pun. [Sumber 1]"),
    ("Tidak menghadiri jamuan BRICS", "- Menolak hadir dalam jamuan makan malam. [Sumber 1]"),
    ("Tak hadiri KTT G20 di Afrika Selatan", "- Ia diwakili Gibran. [Sumber 1]"),
    ("Menanggapi calon menteri", "- Petikan dokumen tidak memuat isi tanggapannya. [Sumber 1]"),
    # More to tell than that: the entry stands.
    ("Memveto rancangan undang-undang", "- Vetonya diteken Senin. [Sumber 1]\n"
     "- Dokumen tidak memuat pernyataan atau tindakan lanjutan. [Sumber 1]"),
    (None, None),
])
def test_a_draft_that_says_something(title, summary):
    assert not summarize.says_nothing(title, summary)


def test_an_empty_record_stays_off_the_site(conn, monkeypatch):
    assert _summarize(conn, monkeypatch, EMPTY)["empty"] is True
    state, label = _state(conn)
    assert state == ("approved", "rejected")
    assert label[0] == '["not_their_action"]' and label[1].startswith(summarize.EMPTY_NOTE)
    assert summarize.summarize_pending(conn) == []  # and is not written again


def test_it_comes_back_once_an_article_has_something(conn, monkeypatch):
    _summarize(conn, monkeypatch, EMPTY)
    assert _summarize(conn, monkeypatch, EMPTY)["empty"] is True  # still nothing: still down
    assert _summarize(conn, monkeypatch, FULL)["empty"] is False
    assert _state(conn) == (("approved", None), None)


def test_a_curators_verdict_is_left_alone(conn, monkeypatch):
    conn.execute("UPDATE events SET curated = 'approved'")
    assert _summarize(conn, monkeypatch, EMPTY)["empty"] is False
    assert _state(conn) == (("approved", "approved"), None)
    conn.execute("UPDATE events SET curated = 'rejected'")
    conn.execute("INSERT INTO curation_labels (event_id, verdict, reasons, note, decided_at) "
                 "VALUES (1, 'rejected', '[]', 'salah orang', ?)", (NOW,))
    _summarize(conn, monkeypatch, FULL)
    assert _state(conn) == (("approved", "rejected"), ("[]", "salah orang"))


@pytest.mark.parametrize("change", ["kind = 'peristiwa', figure_id = NULL", "framing = 'about'"])
def test_only_a_record_of_their_own_acts_can_be_empty(conn, monkeypatch, change):
    conn.execute(f"UPDATE events SET {change}")
    assert _summarize(conn, monkeypatch, EMPTY)["empty"] is False
    assert _state(conn)[0] == ("approved", None)
