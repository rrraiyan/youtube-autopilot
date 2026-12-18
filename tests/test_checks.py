import json

from autopilot.checks import check_claims, check_facts, check_limits, check_media, check_policy, check_similarity
from autopilot.models import Claim, Script, Section, Short, Source
from fakes import FakeLLM

TEXT = "The Event Horizon is the boundary beyond which nothing can escape - not even light."
SOURCES = [Source("http://a", "A", TEXT)]
GOOD_QUOTE = "boundary beyond which nothing can escape"


def shorts(n):  # changed with Step 3: Shorts are objects with an opening, not section numbers
    return [Short(f"opening words of short number {i}", "hook") for i in range(n)]


def script(claims=None, narration="word " * 1000, **kw):
    if claims is None:
        claims = [Claim("c", "http://a", GOOD_QUOTE)] * 3
    d = dict(
        topic="t", title="Title", description="Desc", tags=["tag"], thumbnail_text="T",
        sections=[Section(narration, "q", claims)] + [Section("filler", "q", [Claim("c", "http://a", GOOD_QUOTE)])] * 5, shorts=shorts(2),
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


def test_old_short_index_out_of_range_is_a_limits_issue():
    # changed with Step 3: an old package's section number outside the script becomes an empty opening
    d = script().to_dict()
    d["shorts"] = [1, 6]
    issues = check_limits(Script.from_dict(d))
    assert [i.check for i in issues] == ["limits"] and "short 1" in issues[0].detail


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
    issues = check_policy(script(), FakeLLM(["no idea", "still no idea"]))  # asked twice, then it fails closed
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
    assert len(check_limits(script(shorts=shorts(1)))) == 1
    assert len(check_limits(script(shorts=shorts(4)))) == 1
    assert check_limits(script(shorts=shorts(3))) == []


def test_empty_section_narration_fails():
    s = script()
    s.sections[4] = Section("   ", "q", s.sections[4].claims)
    issues = check_limits(s)
    assert len(issues) == 1
    assert "section 4" in issues[0].detail


def test_check_facts_issues_and_unreadable():
    llm = FakeLLM(['[{"detail": "claim 2 contradicts its quote"}]', "```json\n[]\n```", "not json", "not json"])
    issues = check_facts(script(), llm)
    assert [(i.check, i.detail) for i in issues] == [("facts", "claim 2 contradicts its quote")]
    assert "boundary beyond which nothing can escape" in llm.prompts[0]  # the quote is shown beside its claim
    assert check_facts(script(), llm) == []
    assert [(i.check, i.detail) for i in check_facts(script(), llm)] == [("facts", "fact review unreadable")]  # asked twice, then a problem
    again = FakeLLM(["not json", "[]"])
    assert check_facts(script(), again) == [] and len(again.prompts) == 2  # an unreadable review is asked once more, not a problem


def test_a_quote_joining_two_places_keeps_its_longest_piece_when_both_are_in_the_source():
    from autopilot.checks import trim_joined_quotes
    from autopilot.models import Claim, Source

    text = ("Roman concrete was in widespread use from about 150 BC. Other words sit here. "
            "Nero's new building code largely called for brick-faced concrete after the fire.")
    joined = Claim("Romans used concrete", "https://a", "Roman concrete was in widespread use [...] Nero's new building code largely called for brick-faced concrete")
    other = Claim("Romans used steel", "https://a", "Roman concrete was in widespread use [...] steel rods were common in Roman walls")
    invented = Claim("Romans used iron", "https://a", "iron rods held every Roman wall [...] and iron beams every Roman roof")
    assert trim_joined_quotes(script([joined, other, invented]), [Source("https://a", "A", text)]) == 2
    assert joined.quote == "Nero's new building code largely called for brick-faced concrete"
    assert other.quote == "Roman concrete was in widespread use"  # the piece not in the source is dropped, not kept
    assert "[...]" in invented.quote  # no piece in the source: left for check_claims to block
