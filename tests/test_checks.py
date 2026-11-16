import json

from autopilot.checks import check_claims, check_limits, check_media, check_policy, check_similarity
from autopilot.models import Claim, Script, Section, Source
from fakes import FakeLLM

TEXT = "The Event Horizon is the boundary beyond which nothing can escape - not even light."
SOURCES = [Source("http://a", "A", TEXT)]
GOOD_QUOTE = "boundary beyond which nothing can escape"


def script(claims=None, narration="word " * 1000, **kw):
    if claims is None:
        claims = [Claim("c", "http://a", GOOD_QUOTE)] * 3
    d = dict(
        topic="t", title="Title", description="Desc", tags=["tag"], thumbnail_text="T",
        sections=[Section(narration, "q", claims)] + [Section("filler", "q", [Claim("c", "http://a", GOOD_QUOTE)])] * 5, shorts=[1, 2],
    )
    d.update(kw)
    return Script(**d)


def test_exact_quote_passes():
    assert check_claims(script(), SOURCES) == []


def test_quote_differing_in_case_whitespace_curly_quotes_passes():
    text = "She said “no way” — it’s   a   huge\nchange in the world. " + TEXT
    sources = [Source("http://a", "A", text)]
    quote = "SHE SAID \"no way\" - it's a huge change in the world."
    assert check_claims(script([Claim("c", "http://a", quote)] * 3), sources) == []


def test_invented_quote_fails():
    issues = check_claims(script([Claim("c", "http://a", "this was never said anywhere")] * 3), SOURCES)
    assert len(issues) == 3
    assert issues[0].check == "claims"


def test_unknown_source_url_fails():
    issues = check_claims(script([Claim("c", "http://zzz", GOOD_QUOTE)] * 3), SOURCES)
    assert len(issues) == 3


def test_short_quote_fails():
    issues = check_claims(script([Claim("c", "http://a", "nothing can")] * 3), SOURCES)
    assert len(issues) == 3


def test_fewer_than_three_claims_fails():
    two = [Section("one", "q", [Claim("c", "http://a", GOOD_QUOTE)])] * 2
    issues = check_claims(script(sections=two), SOURCES)
    assert len(issues) == 1


def test_identical_narration_is_too_similar():
    s = script()
    assert len(check_similarity(s, [s.narration()])) == 1


def test_different_narration_passes():
    other = " ".join(f"unique{i}" for i in range(200))
    assert check_similarity(script(narration=" ".join(f"w{i}" for i in range(200))), [other]) == []


def test_title_over_100_chars_fails():
    issues = check_limits(script(title="x" * 101))
    assert [i.check for i in issues] == ["limits"]


def test_word_count_outside_850_1600_fails():
    # the five filler sections add 5 words to the first section's narration
    assert len(check_limits(script(narration="word " * 844))) == 1
    assert len(check_limits(script(narration="word " * 1596))) == 1
    assert check_limits(script(narration="word " * 845)) == []


def test_short_index_out_of_range_fails():
    assert len(check_limits(script(shorts=[1, 6]))) == 1


def test_quote_differing_only_in_punctuation_passes():
    src = [Source("http://a", "t", 'The largest ships measure about 400 metres (1,300 ft) and carry "dry freight" boxes.')]
    quote = "The largest ships, measure about 400 metres (1,300 ft) and carry 'dry freight' boxes"
    s = script()
    for sec in s.sections:
        sec.claims = [Claim("c", "http://a", quote)]
    assert check_claims(s, src) == []


def test_quote_with_a_changed_word_still_fails():
    src = [Source("http://a", "t", "The largest ships measure about 400 metres in length.")]
    s = script()
    for sec in s.sections:
        sec.claims = [Claim("c", "http://a", "The largest ships measure about 500 metres in length")]
    assert check_claims(s, src) != []


def test_policy_issues_returned():
    llm = FakeLLM([json.dumps([{"detail": "gives medical advice"}])])
    issues = check_policy(script(), llm)
    assert [(i.check, i.detail) for i in issues] == [("policy", "gives medical advice")]


def test_policy_unreadable_answer_fails_closed():
    issues = check_policy(script(), FakeLLM(["no idea"]))
    assert [i.detail for i in issues] == ["policy check unreadable"]


def test_missing_media_file_fails(tmp_path):
    assert len(check_media(tmp_path / "nope.mp4")) == 1


def test_corrupt_media_file_fails(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    assert len(check_media(bad)) == 1


def test_section_without_claim_fails():
    s = script()
    s.sections[2] = Section("filler", "q", [])
    issues = check_claims(s, SOURCES)
    assert len(issues) == 1
    assert "section 2" in issues[0].detail


def test_shorts_count_must_be_2_or_3():
    assert len(check_limits(script(shorts=[1]))) == 1
    assert len(check_limits(script(shorts=[1, 2, 3, 4]))) == 1
    assert check_limits(script(shorts=[1, 2, 3])) == []


def test_empty_section_narration_fails():
    s = script()
    s.sections[4] = Section("   ", "q", s.sections[4].claims)
    issues = check_limits(s)
    assert len(issues) == 1
    assert "section 4" in issues[0].detail
