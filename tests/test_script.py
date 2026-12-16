import json

import pytest

from autopilot.models import Claim, Script, Section, Short, Source
from autopilot.script import edit_script, write_script
from fakes import FakeLLM


def script_dict(topic="whatever"):
    section = Section("word " * 900, "black hole", [Claim("a fact", "http://a", "a quote")])
    return Script(topic, "Title", "Desc", ["tag"], "THUMB", [section], [Short("word word", "")]).to_dict()


SOURCES = [Source("http://a", "A", "alpha text")]


def test_parses_valid_json():
    llm = FakeLLM([json.dumps(script_dict())])
    script = write_script("black holes", SOURCES, "playbook", llm)
    assert script.title == "Title"
    assert script.topic == "black holes"
    assert llm.calls == 1


def test_strips_code_fence():
    llm = FakeLLM(["```json\n" + json.dumps(script_dict()) + "\n```"])
    assert write_script("t", SOURCES, "p", llm).title == "Title"


def test_strips_single_line_fence():
    for fence in ("```json {}```", "```{}```"):
        llm = FakeLLM([fence.format(json.dumps(script_dict()))])
        assert write_script("t", SOURCES, "p", llm).title == "Title"


def test_retries_once_on_bad_json():
    llm = FakeLLM(["not json", json.dumps(script_dict())])
    assert write_script("t", SOURCES, "p", llm).title == "Title"
    assert llm.calls == 2
    assert "Expecting value" in llm.prompts[1]


def test_two_bad_answers_raise_valueerror():
    llm = FakeLLM(["not json", '{"title": 1}'])
    with pytest.raises(ValueError):
        write_script("t", SOURCES, "p", llm)
    assert llm.calls == 2


def test_prompt_contains_playbook_and_source_text():
    llm = FakeLLM([json.dumps(script_dict())])
    write_script("black holes", SOURCES, "MY PLAYBOOK", llm)
    prompt = llm.prompts[0]
    for part in ("MY PLAYBOOK", "black holes", "http://a", "alpha text", "each 120 to 170 words"):
        assert part in prompt


def test_source_text_cut_to_6000_chars():
    llm = FakeLLM([json.dumps(script_dict())])
    write_script("t", [Source("http://a", "A", "x" * 6000 + "TAILMARK")], "p", llm)
    assert "x" * 6000 in llm.prompts[0]
    assert "TAILMARK" not in llm.prompts[0]


def test_short_script_gets_one_expansion_retry():
    short = script_dict()
    short["sections"][0]["narration"] = "Too short."
    llm = FakeLLM([json.dumps(short), json.dumps(script_dict())])
    script = write_script("whatever", [], "playbook", llm)
    assert llm.calls == 2
    assert "only 2 words" in llm.prompts[1]
    assert len(script.narration().split()) >= 850


def test_still_short_after_retry_is_returned_for_the_checks_to_report():
    short = script_dict()
    short["sections"][0]["narration"] = "Too short."
    llm = FakeLLM([json.dumps(short), json.dumps(short), json.dumps(short)])
    assert write_script("whatever", [], "playbook", llm).sections[0].narration == "Too short."
    assert llm.calls == 3  # two chances to lengthen


def test_a_short_script_goes_back_with_its_draft_and_a_shorter_answer_is_not_taken():
    short = script_dict()
    short["sections"][0]["narration"] = "Too short but a little longer."
    shorter = script_dict()
    shorter["sections"][0]["narration"] = "Short."
    llm = FakeLLM([json.dumps(short), json.dumps(shorter), json.dumps(script_dict())])
    script = write_script("whatever", [], "playbook", llm)
    assert "PREVIOUS ANSWER" in llm.prompts[1] and "Too short but a little longer." in llm.prompts[1]
    assert "Too short but a little longer." in llm.prompts[2]  # the shorter answer was not kept
    assert len(script.narration().split()) >= 850


def test_prompt_has_questions_and_passages():
    llm = FakeLLM([json.dumps(script_dict())])
    sources = [Source("http://a", "A", "Intro line.\nThe canal was dug by hand.\nOther.")]
    write_script("t", sources, "p", llm, [{"question": "How was the canal dug?", "search": "canal"}])
    prompt = llm.prompts[0]
    assert "make sure the script answers these" in prompt and "- How was the canal dug?" in prompt
    assert "The canal was dug by hand." in prompt and "Intro line." not in prompt
    assert "never cross a [...] line" in prompt


QUOTED = [Source("http://a", "A", "Intro.\nThe tunnel was dug by miners using dynamite in the year 1851.\nEnd.")]
QUOTE = "tunnel was dug by miners using dynamite"


def good_script(title="First draft", quote=QUOTE) -> Script:
    sections = [Section("word " * 160, "q", [Claim("c", "http://a", quote)]) for _ in range(6)]
    return Script("t", title, "Desc", ["tag"], "THUMB", sections, [Short("word word word", "h"), Short("word word", "")])


def test_edit_keeps_original_when_unreadable():
    first = good_script()
    assert edit_script(first, "passages", "p", FakeLLM(["not json"]), QUOTED) is first
    assert edit_script(first, "passages", "p", FakeLLM(['{"title": 1}']), QUOTED) is first

    class Broken:
        calls = 0

        def complete(self, prompt):
            raise RuntimeError("quota")

    assert edit_script(first, "passages", "p", Broken(), QUOTED) is first


def test_edit_used_when_it_passes_the_checks():
    writer = FakeLLM([json.dumps(good_script("Better title").to_dict())])
    edited = edit_script(good_script(), "PASSAGES TEXT", "MY PLAYBOOK", writer, QUOTED)
    assert edited.title == "Better title" and edited.topic == "t"
    assert "PASSAGES TEXT" in writer.prompts[0] and "MY PLAYBOOK" in writer.prompts[0] and "First draft" in writer.prompts[0]


def test_edit_output_still_fact_checked():
    invented = good_script("Better title", quote="the tunnel was dug by invisible dragons overnight")
    first = good_script()
    assert edit_script(first, "p", "p", FakeLLM([json.dumps(invented.to_dict())]), QUOTED) is first
    short = good_script("Better title")
    short.sections[0].narration = "too short"  # fails the word limit
    assert edit_script(first, "p", "p", FakeLLM([json.dumps(short.to_dict())]), QUOTED) is first


def test_edit_is_told_about_bad_quotes_and_can_repair_them():
    bad = good_script(quote="tunnel was dug... in the year 1851")  # stitched quote: not word for word
    writer = FakeLLM([json.dumps(good_script("Repaired").to_dict())])
    edited = edit_script(bad, "p", "p", writer, QUOTED)
    assert edited.title == "Repaired"
    assert "Replace this quote" in writer.prompts[0] and "tunnel was dug..." in writer.prompts[0]


def test_edit_may_keep_a_bad_quote_but_not_add_one():
    bad = good_script(quote="tunnel was dug... in the year 1851")
    same = good_script("Kept bad quote", quote="tunnel was dug... in the year 1851")
    assert edit_script(bad, "p", "p", FakeLLM([json.dumps(same.to_dict())]), QUOTED).title == "Kept bad quote"


def test_edit_that_fixes_one_bad_quote_but_breaks_a_good_one_is_dropped():
    bad = good_script()
    bad.sections[0].claims[0].quote = "tunnel was dug... in the year 1851"
    broken = good_script("Edited")
    broken.sections[1].claims[0].quote = "miners built it with invisible dragons"
    assert edit_script(bad, "p", "p", FakeLLM([json.dumps(broken.to_dict())]), QUOTED) is bad


def test_shots_rule_tells_the_writer_to_name_the_place():
    llm = FakeLLM([json.dumps(script_dict())])
    write_script("black holes", SOURCES, "playbook", llm)
    assert "Pantheon Rome dome" in llm.prompts[0]


def _beat_script(beats, quote_text):
    section = Section("word " * 900, "q", [Claim("a fact", "http://a", "a quote")], beats=beats)
    return Script("t", "T", "D", ["tag"], "TH", [section], [Short("w w", "")]), [Source("http://a", "A", quote_text)]


def test_beat_quote_with_hyphen_matches_en_dash_source():
    from autopilot.script import clean_beats
    beat = {"type": "counter", "title": "x", "value": 1851, "quote": "dug in 1851 - a long, hard job"}
    script, sources = _beat_script([beat], "It was dug in 1851 \u2013 a long hard job by miners.")
    assert clean_beats(script, sources) == 0 and script.sections[0].beats == [beat]


def test_beat_number_must_be_in_its_quote_digits_or_spelled():
    from autopilot.script import clean_beats
    text = "The mortar lasted about two thousand years. Pliny wrote of 1,500 ships."
    ok_spelled = {"type": "counter", "title": "a", "value": 2000, "quote": "about two thousand years"}
    ok_comma = {"type": "counter", "title": "b", "value": 1500, "quote": "of 1,500 ships"}
    wrong = {"type": "counter", "title": "c", "value": 9000, "quote": "about two thousand years"}
    bars = {"type": "compare_bars", "title": "d", "items": [{"label": "x", "value": 2000.0, "quote": "about two thousand years"},
                                                         {"label": "y", "value": 7, "quote": "of 1,500 ships"}]}
    script, sources = _beat_script([ok_spelled, ok_comma, wrong, bars], text)
    assert clean_beats(script, sources) == 2
    assert script.sections[0].beats == [ok_spelled, ok_comma]


def test_write_script_reports_kept_and_dropped_graphics(capsys):
    s, sources = _beat_script([{"type": "counter", "title": "a", "value": 5, "quote": "not in any source at all"}], "alpha text")
    llm = FakeLLM([json.dumps(s.to_dict())])
    write_script("t", sources, "p", llm)
    assert "Graphics: 0 kept, 1 dropped (no word-for-word source quote or number not in its quote)" in capsys.readouterr().out
