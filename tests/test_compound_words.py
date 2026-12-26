"""A compound the listener writes as two words (or the other way round) was still spoken: it must not fail a good recording."""
import pytest

from autopilot.align import Word, align_words
from autopilot.voice import missing_sentences

FIRST = "The matter does not vanish into another universe."
# the sentence that ended the first voice block of the 26 December test run
LAST = "It stays right here as a super-dense cosmic object."


def heard(text: str) -> list[Word]:
    return [Word(w, float(i), i + 0.5) for i, w in enumerate(text.split())]


@pytest.mark.parametrize("script, said", [
    (LAST, "It stays right here as a super dense cosmic object."),
    ("Matter bends the shape of space time.", "Matter bends the shape of spacetime."),
])
def test_a_compound_written_another_way_is_heard(script, said):
    lines = [FIRST, script]
    alignment = align_words(lines, heard(f"{FIRST} {said}"))
    assert missing_sentences(alignment, lines) == []
    assert all(alignment.matched[1])
    starts = [w.start for s in alignment.sentences for w in s.words]
    assert starts == sorted(starts)


def test_a_compound_takes_the_time_of_both_its_words():
    word = align_words([LAST], heard("It stays right here as a super dense cosmic object.")).sentences[0].words[6]
    assert (word.text, word.start, word.end) == ("super-dense", 6.0, 7.5)


@pytest.mark.parametrize("said", [
    "It stays right here as a super cosmic object.",  # half of the compound is missing
    "It stays right here as a very heavy cosmic object.",  # another word was said
    "It stays right here as a super dense",  # cut short
])
def test_words_that_were_not_said_are_still_missing(said):
    lines = [FIRST, LAST]
    assert missing_sentences(align_words(lines, heard(f"{FIRST} {said}")), lines) == [1]
