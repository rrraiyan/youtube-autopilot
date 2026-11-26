from autopilot.package import _short_author


def test_a_long_creator_is_cut_but_the_licence_and_source_stay_whole():
    tail = " (CC BY 2.0, Openverse)"
    out = _short_author("A" * 120 + tail)
    assert out.endswith(tail) and out.startswith("A" * 79 + "…") and len(out) == 80 + len(tail)


def test_short_and_unbracketed_authors_are_unchanged_or_cut_whole():
    assert _short_author("Ann (CC BY 2.0, Openverse)") == "Ann (CC BY 2.0, Openverse)"
    assert _short_author("B" * 100) == "B" * 79 + "…"
