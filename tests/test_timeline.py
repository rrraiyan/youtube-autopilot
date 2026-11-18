from autopilot.models import Short
from autopilot.timeline import (
    END_CARD, GAP_SECTION, GAP_SENTENCE, MAX_SHOT, MIN_SHOT, SHORT_MAX, SHORT_MIN,
    callout, cues, layout, plan_shots, short_spans, split_sentences, srt,
)


def test_split_sentences_keeps_abbreviation_fragments_together():
    assert split_sentences("It sailed for the U.S. Navy in 1914. Then it sank.") == [
        "It sailed for the U.S. Navy in 1914.", "Then it sank.",
    ]


def test_split_sentences_simple():
    assert split_sentences("One two three. Four five six! Seven eight nine?") == [
        "One two three.", "Four five six!", "Seven eight nine?",
    ]


def test_layout_tiles_sections_with_gaps():
    spoken, bounds = layout([[2.0, 3.0], [1.0]], [["a b c.", "d e f."], ["g h i."]])
    assert [(s.start, s.end) for s in spoken] == [(0.0, 2.0), (2.0 + GAP_SENTENCE, 5.0 + GAP_SENTENCE), (5.0 + GAP_SENTENCE + GAP_SECTION, 6.0 + GAP_SENTENCE + GAP_SECTION)]
    assert bounds[0] == (0.0, 5.0 + GAP_SENTENCE + GAP_SECTION)
    assert bounds[1][0] == bounds[0][1]


def _section(lengths):
    spoken, bounds = layout([lengths], [["w x y."] * len(lengths)])
    return spoken, bounds[0]


def test_shots_tile_section_and_respect_lengths():
    spoken, (a, b) = _section([1.5] * 40)
    shots = plan_shots(spoken, a, b)
    assert shots[0][0] == 0.0 and abs(shots[-1][1] - b) < 1 / 30
    assert all(s[1] == t[0] for s, t in zip(shots, shots[1:]))
    assert all(MIN_SHOT / 2 <= e - s <= MAX_SHOT + 0.01 for s, e in shots)
    assert len(shots) > 5


def test_shots_cut_only_where_sentences_begin_when_possible():
    spoken, (a, b) = _section([3.0] * 10)
    starts = {round(s.start * 30) / 30 for s in spoken}
    assert all(s in starts for s, _ in plan_shots(spoken, a, b))


def test_one_long_sentence_still_gets_new_pictures():
    spoken, (a, b) = _section([20.0])
    shots = plan_shots(spoken, a, b)
    assert len(shots) == 3
    assert all(e - s <= MAX_SHOT for s, e in shots)


def test_callout_finds_number_with_unit_percent_and_year():
    assert callout("Ships rise 26 metres in three locks.") == "26 metres"
    assert callout("About 40% of trade passes here.") == "40%"
    assert callout("It opened in 1914 after ten years.") == "10 years" or callout("It opened in 1914 after ten years.") == "1914"
    assert callout("Nothing to count here.") is None
    assert callout("It carries 1,200,000 tonnes a year.") == "1,200,000 tonnes"


def test_cues_stay_inside_their_sentence():
    spoken, _ = layout([[4.0, 2.0]], [["one two three four five six seven", "eight nine."]])
    result = cues(spoken, max_words=3)
    assert [c.text for c in result] == ["one two three", "four five six", "seven", "eight nine."]
    assert result[0].start == 0.0 and abs(result[2].end - 4.0) < 1e-9
    assert result[3].start == spoken[1].start


def test_srt_shifts_to_window():
    spoken, _ = layout([[2.0, 2.0]], [["a b.", "c d."]])
    text = srt(cues(spoken, 12), spoken[1].start, spoken[1].end)
    assert text.startswith("1\n00:00:00,000 --> 00:00:02,000\nc d.")


def _video(section_lengths):
    lengths = [[length] * count for length, count in section_lengths]
    return layout(lengths, [[f"Sentence {n} of section {m}." for n in range(len(s))] for m, s in enumerate(lengths)])


def _picks(*sections):  # changed with Step 3: Shorts name an opening sentence, not a section number
    return [Short(f"Sentence 0 of section {m}", "hook") for m in sections]


def test_shorts_from_long_sections_cut_at_whole_sentences():
    # the "before" video: every section is over a minute
    spoken, bounds = _video([(5.0, 14)] * 8)
    spans = short_spans(spoken, bounds, _picks(1, 4))
    assert [s.section for s in spans] == [1, 4]
    for span in spans:
        total = span.end - span.start + END_CARD
        assert SHORT_MIN <= total <= SHORT_MAX
        assert abs(span.start - bounds[span.section][0]) <= 1 / 60
        ends = [s.end for s in spoken]
        assert any(abs(span.end - 0.15 - e) < 1 / 30 for e in ends)


def test_shorts_cross_sections_when_sections_are_short_and_never_overlap():
    spoken, bounds = _video([(1.0, 10)] * 8)  # sections of about 13 seconds
    spans = short_spans(spoken, bounds, _picks(0, 1))
    assert len(spans) == 2
    assert spans[0].section == 0 and spans[1].section != 1
    assert spans[0].end <= spans[1].start
    assert all(SHORT_MIN <= s.end - s.start + END_CARD <= SHORT_MAX for s in spans)


def test_three_picks_give_three_shorts_when_room():
    spoken, bounds = _video([(5.0, 10)] * 8)
    assert len(short_spans(spoken, bounds, _picks(0, 3, 6))) == 3


def test_short_spans_start_at_opening_sentence():
    spoken, bounds = _video([(5.0, 14)] * 8)
    spans = short_spans(spoken, bounds, [Short("sentence 5 of SECTION 2!", "Big hook"), Short("sentence 0 of section 6", "")])
    assert [s.section for s in spans] == [2, 6]
    assert abs(spans[0].start - spoken[14 * 2 + 5].start) <= 1 / 30  # mid-section, on the named sentence
    assert [s.hook for s in spans] == ["Big hook", ""]
    # the opening may sit inside a longer sentence
    spoken2, bounds2 = layout([[5.0] * 14, [5.0] * 14], [["Intro here."] * 14, ["Then, the ship vanished at sea."] + ["More."] * 13])
    assert short_spans(spoken2, bounds2, [Short("the ship vanished", "h"), Short("zzz", "")])[0].section == 1


def test_short_spans_fallback_when_no_match():
    spoken, bounds = _video([(5.0, 14)] * 8)
    spans = short_spans(spoken, bounds, [Short("nothing like this", "a"), Short("", "b")])
    assert [s.section for s in spans] == [0, 1]  # today's behaviour: the next unused sections
    assert [s.hook for s in spans] == ["", ""]  # changed with Step 4: a fallback Short does not start on the hook's sentence, so no hook
    # a match that overlaps the first Short falls back too
    spans = short_spans(spoken, bounds, [Short("Sentence 0 of section 0", ""), Short("Sentence 3 of section 0", "")])
    assert len(spans) == 2 and spans[0].end <= spans[1].start
