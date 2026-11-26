import pytest

from autopilot.align import MIN_RATIO, Word, align_words, spread_words


def heard(text, step=0.4):
    return [Word(w, i * step, i * step + 0.3) for i, w in enumerate(text.split())]


def test_perfect_match_ignores_case_punctuation_and_number_commas():
    a = align_words(["Hello, World.", "It cost 1,000 pounds!"], heard("hello world it cost 1000 pounds"))
    assert a.ratio == 1.0
    assert [w.text for w in a.sentences[1].words] == ["It", "cost", "1,000", "pounds!"]  # the script's own spelling
    assert (a.sentences[0].start, a.sentences[0].end) == pytest.approx((0.0, 0.7))
    assert (a.sentences[1].start, a.sentences[1].end) == pytest.approx((0.8, 2.3))


def test_a_skipped_word_lowers_the_ratio_and_gets_a_time_between_its_neighbours():
    script = ["The ship sailed north across the cold grey sea.", "Nobody saw it again."]
    spoken = "the ship sailed north across cold grey sea nobody saw it again"  # "the" (second) skipped
    a = align_words(script, heard(spoken))
    assert 0.85 < a.ratio < 1.0
    skipped = a.sentences[0].words[5]
    assert skipped.text == "the" and a.sentences[0].words[4].end <= skipped.start <= skipped.end <= a.sentences[0].words[6].start


def test_many_skipped_or_extra_words_fall_below_the_threshold():
    script = ["One two three four five six seven eight nine ten."]
    assert align_words(script, heard("one two three four five six seven eight nine ten")).ratio >= MIN_RATIO
    assert align_words(script, heard("one two three six seven ten")).ratio < MIN_RATIO  # skipped four
    assert align_words(script, heard("one one one two two two three four five six seven eight nine ten")).ratio < MIN_RATIO  # repeated
    assert align_words(script, heard("so one two three four five six seven eight nine ten and that is all")).ratio < MIN_RATIO  # extra


def test_nothing_heard_gives_ratio_zero():
    assert align_words(["Hello there."], []).ratio == 0.0


def test_sentence_times_come_from_the_first_and_last_matched_words():
    a = align_words(["Alpha beta.", "Gamma delta."], [Word("alpha", 1.0, 1.2), Word("beta", 1.3, 1.6), Word("gamma", 3.0, 3.3), Word("delta", 3.4, 3.9)])
    assert [(s.start, s.end) for s in a.sentences] == [(1.0, 1.6), (3.0, 3.9)]


def test_spread_words_share_the_sentence_by_letters():
    words = spread_words("aa bbbb", 1.0, 4.0)
    assert (words[0].start, words[0].end, words[1].end) == pytest.approx((1.0, 2.0, 4.0))
