import json

import pytest

from autopilot.models import Claim, Script, Section, Source
from autopilot.script import write_script
from fakes import FakeLLM


def script_dict(topic="whatever"):
    section = Section("word " * 900, "black hole", [Claim("a fact", "http://a", "a quote")])
    return Script(topic, "Title", "Desc", ["tag"], "THUMB", [section], [0]).to_dict()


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
    llm = FakeLLM([json.dumps(short), json.dumps(short)])
    assert write_script("whatever", [], "playbook", llm).sections[0].narration == "Too short."


def test_prompt_has_questions_and_passages():
    llm = FakeLLM([json.dumps(script_dict())])
    sources = [Source("http://a", "A", "Intro line.\nThe canal was dug by hand.\nOther.")]
    write_script("t", sources, "p", llm, [{"question": "How was the canal dug?", "search": "canal"}])
    prompt = llm.prompts[0]
    assert "make sure the script answers these" in prompt and "- How was the canal dug?" in prompt
    assert "The canal was dug by hand." in prompt and "Intro line." not in prompt
    assert "never cross a [...] line" in prompt
