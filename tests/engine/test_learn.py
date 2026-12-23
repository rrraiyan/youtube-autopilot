from autopilot.engine.learn import learn
from fakes import FakeLLM


def test_learn_without_decisions_makes_no_ai_call():
    llm = FakeLLM([])
    state = {"settings": {"learned_notes": "Titles: short"}, "decisions": []}
    assert learn(state, llm) == "Titles: short"
    assert llm.calls == 0


def test_learn_prompt_contains_notes_and_decisions():
    llm = FakeLLM(["word " * 400])
    state = {
        "settings": {"learned_notes": "Titles: short"},
        "decisions": [{"kind": "video", "action": "edit", "before": "Long old title", "after": "Short"}],
    }
    out = learn(state, llm)
    assert "Titles: short" in llm.prompts[0] and "Long old title" in llm.prompts[0]
    assert len(out.split()) == 250


def test_learned_rules_come_out_as_plain_lines_when_the_model_answers_in_json():
    state = {"settings": {}, "decisions": [{"kind": "video", "action": "reject"}]}
    want = "Titles: short\nPictures: real photos"
    for answer in ('["Titles: short", "Pictures: real photos"]', '"Titles: short\\nPictures: real photos"',
                   '{"rules": ["Titles: short", "Pictures: real photos"]}', want):
        assert learn(state, FakeLLM([answer])) == want
