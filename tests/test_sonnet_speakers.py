"""jejak/point_review.py: speakers Sonnet names outside its roster."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jejak import candidate_queue, point_review  # noqa: E402
from test_point_review import _point, conn  # noqa: E402,F401

SPEAKER = {"speaker": "Wakil Ketua MPR", "quote_ids": [10], "figure_id": None}


def _named(c, pid, name, role="Wakil Ketua MPR"):
    _point(c, pid, "pembicara", 1, {**SPEAKER, "n": pid})
    proposal = c.execute("SELECT proposal FROM curation_points WHERE id = ?", (pid,)).fetchone()[0]
    c.execute("INSERT INTO point_reviews (point_id, proposal, answer, figure_id, name, role, confidence, "
              "reason, model, reviewed_at) VALUES (?, ?, 'bukan', NULL, ?, ?, 'tinggi', 'Ia berkata.', "
              "'claude/test', '2026-12-01')", (pid, proposal, name, role))
    c.commit()


def test_a_tracked_figure_left_off_its_list_becomes_a_yes(conn):
    _named(conn, 1, "Oesman  Sapta Odang")
    _named(conn, 2, "OSO")
    _named(conn, 3, "Bambang Wuryanto")
    assert point_review.resolve_names(conn) == 2
    rows = conn.execute("SELECT point_id, answer, figure_id FROM point_reviews ORDER BY point_id").fetchall()
    assert [tuple(r) for r in rows] == [(1, "ya", "oso"), (2, "ya", "oso"), (3, "bukan", None)]
    assert "cocok dengan tokoh" in conn.execute("SELECT reason FROM point_reviews WHERE point_id = 1").fetchone()[0]


def test_an_untracked_speaker_is_queued_first_even_from_one_outlet(conn):
    _named(conn, 1, "Bambang Wuryanto")
    _named(conn, 2, "Bambang Wuryanto")
    assert point_review.feed_candidates(conn) == {"candidates": 1, "mentions": 1}
    m = conn.execute("SELECT role, source FROM figure_mentions WHERE slug = 'bambang-wuryanto'").fetchone()
    assert tuple(m) == ("Wakil Ketua MPR", "Detik")
    assert candidate_queue.refresh(conn) == 1
    r = conn.execute("SELECT name, outlets, speaks FROM candidate_review").fetchone()
    assert tuple(r) == ("Bambang Wuryanto", 1, 1)


def test_a_rejected_name_is_not_offered_again(conn):
    conn.execute("INSERT INTO figure_candidates (slug, name, status) VALUES ('bambang-wuryanto', "
                 "'Bambang Wuryanto', 'rejected')")
    _named(conn, 1, "Bambang Wuryanto")
    assert point_review.feed_candidates(conn) == {"candidates": 0, "mentions": 0}
    assert candidate_queue.refresh(conn) == 0


def test_once_made_a_figure_the_waiting_answers_name_them(conn):
    _named(conn, 1, "Bambang Wuryanto")
    point_review.feed_candidates(conn)
    conn.execute("INSERT INTO figures (id, name, role, aliases, active) VALUES "
                 "('bambang-wuryanto', 'Bambang Wuryanto', 'Wakil Ketua MPR', '[]', 1)")
    assert point_review.resolve_names(conn) == 1
    assert point_review.speakers(conn) == {}
    assert candidate_queue.refresh(conn) == 0


def test_titles_and_degrees_are_not_part_of_the_name():
    assert point_review.clean_name("AKBP Syarif M Fitriansyah") == "Syarif M Fitriansyah"
    assert point_review.clean_name("Prof. Dr. Ir. Siti Aminah, S.H., M.H.") == "Siti Aminah"
    assert point_review.clean_name("Kombes Pol Budi Hermanto") == "Budi Hermanto"


def test_the_same_person_written_shorter_or_with_initials():
    assert point_review._same_person("Benny K Harman", "Benny Kabur Harman")
    assert point_review._same_person("Deddy Sitorus", "Deddy Yevri Sitorus")
    assert not point_review._same_person("Budi Santoso", "Budi Gunadi Sadikin")
    assert not point_review._same_person("Agus Harimurti Yudhoyono", "Agus Gumiwang Yudhoyono")
    assert point_review._same_person("M Iftitah Sulaiman Suryanagara", "Iftitah Suryanagara")
    assert point_review._same_person("Deddy Yevri Sitorus", "Deddy Yevry Sitorus")
    assert not point_review._same_person("Hari Wuryanto", "Heri Wuryanto")  # too short to call a typo
    assert not point_review._same_person("Joko Widodo", "Ari Widodo")


def test_an_untracked_speaker_becomes_a_hidden_figure_and_the_answer_names_them(conn):
    _named(conn, 1, "Kombes Pol Budi Hermanto", role="Kabid Humas Polda")
    _named(conn, 2, "Budi Hermanto")
    _named(conn, 3, "Benny K Harman")
    _named(conn, 4, "Benny Kabur Harman")
    _named(conn, 5, "Hengki")  # one word: left for /kandidat
    assert point_review.create_speakers(conn) == {"created": 2, "joined": 2}
    figs = {r["id"]: r for r in conn.execute(
        "SELECT id, name, role, origin, active, listed, aliases FROM figures WHERE origin = 'sonnet'")}
    assert set(figs) == {"budi-hermanto", "benny-k-harman"}
    b = figs["budi-hermanto"]
    assert (b["name"], b["role"], b["active"], b["listed"]) == ("Budi Hermanto", "Kabid Humas Polda", 1, 0)
    assert "Benny Kabur Harman" in figs["benny-k-harman"]["aliases"]
    rows = conn.execute("SELECT point_id, answer, figure_id FROM point_reviews ORDER BY point_id").fetchall()
    assert [tuple(r) for r in rows] == [
        (1, "ya", "budi-hermanto"), (2, "ya", "budi-hermanto"),
        (3, "ya", "benny-k-harman"), (4, "ya", "benny-k-harman"), (5, "bukan", None)]
    assert conn.execute("SELECT status FROM figure_candidates WHERE slug = 'budi-hermanto'").fetchone()[0] == "tracked"
    assert point_review.feed_candidates(conn)["candidates"] == 1  # Hengki


def test_a_turned_down_or_retired_name_is_not_made_a_figure(conn):
    conn.execute("INSERT INTO figure_candidates (slug, name, status) VALUES "
                 "('budi-hermanto', 'Budi Hermanto', 'rejected')")
    conn.execute("INSERT INTO figures (id, name, role, aliases, active) VALUES "
                 "('benny-harman', 'Benny Harman', '', '[]', 0)")
    _named(conn, 1, "Budi Hermanto")
    _named(conn, 2, "Benny Harman")
    assert point_review.create_speakers(conn) == {"created": 0, "joined": 0}


def test_a_hidden_speaker_is_listed_at_three_records(conn):
    _named(conn, 1, "Budi Hermanto")
    point_review.create_speakers(conn)
    for event_id in (1, 2):
        conn.execute("INSERT INTO event_quotes (event_id, quote, figure_id, found_at) "
                     "VALUES (?, 'kata', 'budi-hermanto', '2026-12-01')", (event_id,))
    assert point_review.list_speakers(conn) == {"listed": 0, "hidden": 1}
    conn.execute("INSERT INTO event_quotes (event_id, quote, figure_id, found_at) "
                 "VALUES (3, 'kata', 'budi-hermanto', '2026-12-01')")
    assert point_review.list_speakers(conn) == {"listed": 1, "hidden": 0}
    assert conn.execute("SELECT listed FROM figures WHERE id = 'budi-hermanto'").fetchone()[0] == 1


BUMN = "Kepala BP BUMN sekaligus Chief Operating Officer (COO) Danantara"


def test_a_near_alike_name_is_a_spelling_or_one_letter():
    near = point_review._near_name
    assert near("Donny Oskaria", "Dony Oskaria") and near("Dony Oskaria", "Doni Oskaria")
    assert near("Rizky Dwiyanto", "Riski Dwiyanto")
    assert near("Al Muzzammil Yusuf", "Almuzzammil Yusuf")
    assert near("Asrorun Ni'am Sholeh", "Asrorun Niam Sholeh")
    assert near("Hari Wuryanto", "Heri Wuryanto")  # why the role has to agree too
    assert not near("Rudi Setiawan", "Budi Setiawan")
    assert not near("Ari Widodo", "Joko Widodo")
    assert not near("Prabowo", "Prabowo")  # one word names no one


def test_the_same_post_written_shorter_or_longer():
    same = point_review._same_role
    assert same(BUMN, "Chief Operating Officer (COO) Badan Pengelola Investasi (BPI) Danantara")
    assert same(BUMN, "Kepala Badan Pengaturan Badan Usaha Milik Negara (BP BUMN)")
    assert same("Presiden PKS", "Presiden Partai Keadilan Sejahtera (PKS)")
    assert same("Kuasa hukum keluarga Bharatu Laurentius", "Pengacara keluarga Bharatu Laurentius")
    assert same("Kasie Humas Polres Metro Jakarta Selatan (AKP)", "Kasi Humas Polres Metro Jakarta Selatan")
    assert same("Seskab", "Sekretaris Kabinet")


def test_a_post_many_hold_or_another_post_is_not_the_same_role():
    same = point_review._same_role
    assert not same("Ketua", "Ketua")
    assert not same("Anggota DPR RI", "Anggota DPR RI")
    assert not same("Warga Desa Sukamekar", "Warga Desa Sukamekar")
    assert not same("Ketua KPK", "Wakil Ketua KPK")
    assert not same("Mantan Kapolres Bogor Tengah", "Kapolres Bogor Tengah")
    assert not same("Kapolsek Bogor Tengah", "Camat Bogor Tengah")
    assert not same("", None)


def test_a_near_alike_name_in_the_same_post_joins_the_figure(conn):
    conn.execute("INSERT INTO figures (id, name, role, aliases, active) VALUES "
                 "('dony-oskaria', 'Dony Oskaria', ?, '[]', 1)", (BUMN,))
    _named(conn, 1, "Donny Oskaria", role="Kepala Badan Pengaturan Badan Usaha Milik Negara (BP BUMN)")
    _named(conn, 2, "Heri Purwanto", role="Kapolsek Waringinkurung")
    _named(conn, 3, "Hari Purwanto", role="Kepala KSOP Banjarmasin")
    assert point_review.create_speakers(conn) == {"created": 2, "joined": 1}
    rows = conn.execute("SELECT point_id, figure_id FROM point_reviews ORDER BY point_id").fetchall()
    assert [tuple(r) for r in rows] == [(1, "dony-oskaria"), (2, "heri-purwanto"), (3, "hari-purwanto")]
    # A figure the curator keeps is not given the spelling.
    assert conn.execute("SELECT aliases FROM figures WHERE id = 'dony-oskaria'").fetchone()[0] == "[]"


def test_a_near_alike_name_that_fits_two_figures_joins_neither(conn):
    for slug, name in (("hari-wuryanto", "Hari Wuryanto"), ("heri-wuryanto", "Heri Wuryanto")):
        conn.execute("INSERT INTO figures (id, name, role, aliases, active) VALUES "
                     "(?, ?, 'Bupati Madiun', '[]', 1)", (slug, name))
    _named(conn, 1, "Harry Wuryanto", role="Bupati Madiun")
    assert point_review.create_speakers(conn) == {"created": 1, "joined": 0}
