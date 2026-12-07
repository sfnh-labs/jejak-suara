from jejak.summarize import merge_repeated_bullets


def test_repeated_bullet_folds_into_the_first_with_its_citation():
    text = ("- Dasco diutus Prabowo bertemu Megawati, sampaikan pesan rahasia [Sumber 1]\n"
            "- Dasco diutus Prabowo bertemu Megawati, sampaikan pesan rahasia [Sumber 2]")
    assert merge_repeated_bullets(text) == (
        "- Dasco diutus Prabowo bertemu Megawati, sampaikan pesan rahasia [Sumber 1] [Sumber 2]")


def test_distinct_bullets_and_prose_are_untouched():
    text = "Pembuka.\n- Satu hal [Sumber 1]\n- Hal lain [Sumber 1]"
    assert merge_repeated_bullets(text) == text


def test_repeat_with_the_same_citation_adds_nothing():
    assert merge_repeated_bullets("- A terjadi. [Sumber 1]\n- A terjadi [Sumber 1]") == "- A terjadi. [Sumber 1]"
