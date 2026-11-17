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
