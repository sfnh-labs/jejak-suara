from jejak.candidate_queue import mention_context


def test_context_drops_markup_left_in_the_body():
    body = ('Jakarta - <img src="https://akcdn.detik.net.id/visual/2026/12/06/a.jpeg?w=360&amp;q=90" /> '
            'Mendagri Tito Karnavian dorong pemda &quot;jaga&quot; daya beli.')
    got = mention_context("Tito", None, body)
    assert "<" not in got and "src=" not in got and "akcdn" not in got
    assert 'Mendagri Tito Karnavian dorong pemda "jaga" daya beli.' in got


def test_context_of_plain_text_is_unchanged():
    assert mention_context("Dasco", "Sufmi Dasco Ahmad menyampaikan pesan.") == "Sufmi Dasco Ahmad menyampaikan pesan."


def test_a_name_only_inside_a_tag_is_not_a_mention():
    assert mention_context("Tito", '<a href="/tag/tito">Baca juga</a> Kabar lain.') is None
