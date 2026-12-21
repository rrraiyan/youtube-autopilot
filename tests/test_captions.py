import re

from autopilot.align import Word
from autopilot.captions import YELLOW, groups, karaoke_ass
from autopilot.timeline import Spoken


def sentence(text, start, step=0.4):
    words = [Word(w, start + i * step, start + i * step + 0.3) for i, w in enumerate(text.split())]
    return Spoken(0, text, start, words[-1].end, words)


def dialogue(ass):
    return [re.match(r"Dialogue: 0,([\d:.]+),([\d:.]+),Karaoke,,0,0,0,,(.*)", l).groups() for l in ass.splitlines() if l.startswith("Dialogue")]


def test_one_event_per_word_with_that_word_in_yellow():
    ass = karaoke_ass([sentence("The ship sailed north.", 0.0)], 0.0, 5.0)
    events = dialogue(ass)
    assert len(events) == 4
    first = events[0][2]
    assert first.startswith(r"{\c" + YELLOW + r"}The{\c&H00FFFFFF&} ship sailed north.")
    assert events[0][:2] == ("0:00:00.00", "0:00:00.40")  # the next word starts at 0.4: no blink in between
    assert "ship{" in events[1][2] and events[1][2].count(YELLOW) == 1
    assert events[3][1] == "0:00:01.55"  # the last word's end plus a short hold


def test_two_to_four_words_on_screen_and_never_across_sentences():
    s = [sentence("one two three four five six seven", 0.0), sentence("eight nine", 5.0)]
    sizes = [len(g) for g in groups(s, vertical=False)]
    assert sizes == [4, 3, 2] and all(2 <= n <= 4 for n in sizes)
    assert max(len(g) for g in groups(s, vertical=True)) == 3
    assert all(len({w.text for w in g} & {"seven", "eight"}) < 2 for g in groups(s, vertical=False))


def test_window_shifts_times_and_drops_words_outside_it():
    s = [sentence("alpha beta", 10.0), sentence("gamma delta", 20.0)]
    ass = karaoke_ass(s, 20.0, 30.0)
    events = dialogue(ass)
    assert events[0][0] == "0:00:00.00" and "gamma" in events[0][2] and "alpha" not in ass


def test_layout_for_horizontal_and_vertical():
    wide, tall = karaoke_ass([sentence("a b", 0)], 0, 2), karaoke_ass([sentence("a b", 0)], 0, 2, vertical=True)
    assert "PlayResX: 1920" in wide and "PlayResY: 1080" in wide and ",-1,0,0,0,100,100,0,0,1,7,0,2,60,60,108,1" in wide
    assert "PlayResX: 1080" in tall and "PlayResY: 1920" in tall and ",60,60,518,1" in tall  # about 70% down
    assert "Arial" in wide or "Archivo Black" in wide  # 22 Dec: the bundled font replaces DejaVu where Arial Black is missing


def test_sentences_without_word_times_are_spread_by_letters():
    ass = karaoke_ass([Spoken(0, "aa bb", 0.0, 2.0)], 0.0, 2.0)
    assert [e[:2] for e in dialogue(ass)] == [("0:00:00.00", "0:00:01.00"), ("0:00:01.00", "0:00:02.00")]


def test_no_two_lines_are_on_screen_at_once():
    s = [sentence("one two three four", 0.0, step=0.3), sentence("five six", 1.22, step=0.3)]  # 0.02 s between groups
    ev = dialogue(karaoke_ass(s, 0.0, 5.0))
    ends = [e[1] for e in ev]
    starts = [e[0] for e in ev]
    assert all(e <= st for e, st in zip(ends, starts[1:]))


def test_low_spans_move_a_vertical_group_to_the_bottom_style():
    s = [sentence("one two three", 0.0), sentence("four five six", 5.0)]
    tall = karaoke_ass(s, 0.0, 10.0, vertical=True, low=[(4.0, 8.0)])
    styles = [l.split(",")[3] for l in tall.splitlines() if l.startswith("Dialogue")]
    assert styles == ["Karaoke"] * 3 + ["KaraokeLow"] * 3
    assert ",60,60,115,1" in tall  # 6% of 1920 from the bottom
    plain = karaoke_ass(s, 0.0, 10.0, vertical=True)
    assert "KaraokeLow" not in plain and plain == karaoke_ass(s, 0.0, 10.0, vertical=True, low=[])
    assert "KaraokeLow" not in karaoke_ass(s, 0.0, 10.0, low=[(0.0, 10.0)])  # 16:9 is already low


def test_every_look_makes_valid_karaoke_and_marks_the_spoken_word():
    from autopilot import captions as cap
    from autopilot.align import Word
    from autopilot.timeline import Spoken
    sp = [Spoken(0, "Nothing escapes a black hole.", 0.0, 2.5, [Word(w, i * 0.5, i * 0.5 + 0.4) for i, w in enumerate("Nothing escapes a black hole.".split())])]
    try:
        for name, lk in cap.LOOKS.items():
            assert cap.set_look(name) == name
            ass = cap.karaoke_ass(sp, 0.0, 2.5)
            events = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
            assert events and all(lk.active in e for e in events)
            if lk.upper:
                assert "NOTHING" in ass
            if lk.font:
                assert cap.font("x")[1] == lk.font[0].parent and lk.font[0].is_file()
        assert cap.set_look("nope") == "classic"
    finally:
        cap.set_look("classic")


def test_bundled_fonts_have_their_licences():
    from autopilot.captions import ASSETS
    assert (ASSETS / "Anton-Regular.ttf").is_file() and (ASSETS / "OFL-anton.txt").is_file()
    assert (ASSETS / "ArchivoBlack-Regular.ttf").is_file() and (ASSETS / "OFL-archivoblack.txt").is_file()
