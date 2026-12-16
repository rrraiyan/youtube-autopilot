import json

import pytest

from autopilot.models import Claim, Concept, Script, Section, Short, Source
from autopilot.script import clean_beats, edit_script, plan_concept, write_script
from fakes import FakeLLM

TEXT = ("The Great Pyramid stands 146.6 metres tall. Khafre's pyramid is 143.5 metres tall. "
        "It was built in about 2560 BC. The stone came by boat from Aswan to Giza.")
SOURCES = [Source("http://a", "Britannica", TEXT)]
PLAN = {
    "hook": "A boy counts boats on the Nile.", "question": "How did they lift it?",
    "reveals": ["Ramps", "Boats", "Why it matters"],
    "beats": [{"type": t, "section": n, "what": "w", "guess": n == 2} for n, t in
              enumerate(["compare_bars", "counter", "timeline", "map_route"], 1)],
}
GOOD_BEATS = [
    {"type": "compare_bars", "title": "Heights", "unit": "m", "source_url": "http://a", "source": "Britannica",
     "items": [{"label": "Great", "value": 146.6, "quote": "stands 146.6 metres tall"},
               {"label": "Khafre", "value": 143.5, "quote": "is 143.5 metres tall"}]},
    {"type": "counter", "title": "Age", "value": 2560, "unit": "BC", "quote": "built in about 2560 BC"},
    {"type": "timeline", "events": [{"label": "Built", "year": "2560 BC", "quote": "built in about 2560 BC"},
                                    {"label": "Boats", "year": "", "quote": "came by boat from Aswan"}]},
    {"type": "map_route", "points": [{"label": "Aswan", "quote": "from Aswan to Giza"},
                                     {"label": "Giza", "quote": "Aswan to Giza"}]},
    {"type": "process", "steps": [{"label": "invented", "quote": "ramps were used to lift it"}]},  # not in the source
    {"type": "counter", "value": 9, "quote": ""},  # no quote
]


def script_dict(beats=()):
    sections = [Section("word " * 900, "q", [Claim("a", "http://a", "built in about 2560 BC")], beats=list(b))
                for b in (beats, [], [], [], [], [])]
    return Script("t", "Title", "D", ["x"], "T", sections, [Short("word word", "")]).to_dict()


def test_concept_step_returns_hook_question_three_reveals_and_beats():
    llm = FakeLLM([json.dumps(PLAN)])
    concept, plan = plan_concept("pyramids", SOURCES, "playbook", llm)
    assert concept == Concept("A boy counts boats on the Nile.", "How did they lift it?", ["Ramps", "Boats", "Why it matters"])
    assert len(plan) >= 4 and llm.calls == 1
    assert "playbook" in llm.prompts[0] and "http://a" in llm.prompts[0]


def test_concept_step_retries_then_fails_clearly():
    bad = dict(PLAN, reveals=["one", "two"])
    llm = FakeLLM([json.dumps(bad), json.dumps(PLAN)])
    assert len(plan_concept("t", SOURCES, "p", llm)[0].reveals) == 3 and llm.calls == 2
    with pytest.raises(ValueError, match="concept step failed"):
        plan_concept("t", SOURCES, "p", FakeLLM(["nope", json.dumps(dict(PLAN, beats=PLAN["beats"][:2]))]))


def test_script_gets_concept_and_beats_with_source_quotes_only():
    concept, plan = plan_concept("t", SOURCES, "p", FakeLLM([json.dumps(PLAN)]))
    llm = FakeLLM([json.dumps(script_dict(GOOD_BEATS))])
    script = write_script("pyramids", SOURCES, "p", llm, concept=concept, plan=plan)
    assert script.concept.hook == concept.hook and len(script.concept.reveals) == 3
    kept = [b for s in script.sections for b in s.beats]
    assert [b["type"] for b in kept] == ["compare_bars", "counter", "timeline", "map_route"]  # the unsupported two are dropped
    assert all(v["quote"] for b in kept for v in (b.get("items") or b.get("events") or b.get("points") or [b]))
    prompt = llm.prompts[0]
    assert "How did they lift it?" in prompt and "pause and guess" in prompt and "section 2: counter" in prompt


def test_script_without_concept_still_writes_and_loads():
    script = write_script("t", SOURCES, "p", FakeLLM([json.dumps(script_dict())]))
    assert script.concept == Concept() and all(s.beats == [] for s in script.sections)
    old = script_dict()
    del old["concept"]
    for s in old["sections"]:
        del s["beats"]
    assert Script.from_dict(old).concept == Concept()


def test_clean_beats_counts_dropped():
    script = Script.from_dict(script_dict(GOOD_BEATS))
    assert clean_beats(script, SOURCES) == 2


def test_edit_pass_keeps_concept_and_beats():
    concept = Concept("h", "q", ["a", "b", "c"])
    script = Script.from_dict(script_dict(GOOD_BEATS[:2]))
    script.concept = concept
    edited = script_dict()  # the editor returned no beats and no concept
    edited["review"] = {}
    out = edit_script(script, "alpha", "p", FakeLLM([json.dumps(edited)]), SOURCES)
    assert out.concept == concept and len(out.sections[0].beats) == 2


def test_a_beat_with_no_values_is_dropped():
    from autopilot.script import clean_beats
    s = Script.from_dict(script_dict())
    s.sections[0].beats = [{"type": "compare_bars", "items": []}]
    assert clean_beats(s, []) == 1 and s.sections[0].beats == []


def test_a_near_exact_quote_counts_when_the_number_is_in_the_source_and_a_bad_bar_is_dropped_alone():
    src = Source("u", "t", "Roman harbour walls have stood in seawater for about 2,000 years. Modern concrete lasts 50 years at sea.")
    s = Script.from_dict(script_dict())
    s.sections[0].beats = [{"type": "compare_bars", "title": "t", "items": [
        {"label": "Roman", "value": 2000, "quote": "Roman harbour walls have lasted in seawater for about 2,000 years"},  # one word changed
        {"label": "Modern", "value": 50, "quote": "Modern concrete lasts 50 years at sea"},
        {"label": "Made up", "value": 900, "quote": "Modern concrete lasts 900 years at sea"}]}]  # the number is not in the source
    assert clean_beats(s, [src]) == 0
    assert [i["label"] for i in s.sections[0].beats[0]["items"]] == ["Roman", "Modern"]
