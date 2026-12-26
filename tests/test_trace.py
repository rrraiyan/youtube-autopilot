"""The video's full log (autopilot.trace) and the choice of AI for each step (autopilot.choices). No network."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from autopilot import choices, claude_cli, trace, writers_room
from autopilot.llm import GeminiLLM
from autopilot.sitcom import voices
from autopilot.voice import VoiceError


@pytest.fixture
def sent(monkeypatch):
    """Entries as the dashboard would get them."""
    got = []
    monkeypatch.setenv("AUTOPILOT_LOG", "1")
    monkeypatch.setattr(trace, "SENDER", SimpleNamespace(add=lambda ref, e: got.append({"ref": ref, **e})))
    trace.start("e:ep1")
    return got


def pick(monkeypatch, **chosen):
    monkeypatch.setattr(choices, "picks", lambda: {k.replace("_", "."): v for k, v in chosen.items()})


class Says:
    provider, calls = "gemini", 0

    def __init__(self, model, *answers):
        self.model, self.answers = model, list(answers)

    def complete(self, prompt):
        self.calls += 1
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a


def test_a_gemini_call_is_logged_with_question_answer_and_failure(sent):
    replies = iter([httpx.Response(503, text="busy"), httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})])
    llm = GeminiLLM("k", "gemini-3.8-flash", httpx.Client(transport=httpx.MockTransport(lambda r: next(replies))), sleep=lambda s: None, role="writer")
    with trace.doing("Rewrite the script"):
        llm.complete("make it funnier")
    done = [e for e in sent if "ok" in e]
    assert [(e["ok"], e["task"], e["model"], e["asked"]) for e in done] == [(False, "Rewrite the script", "gemini-3.8-flash", "make it funnier"),
                                                                           (True, "Rewrite the script", "gemini-3.8-flash", "make it funnier")]
    assert "busy" in done[0]["error"] and done[1]["answered"] == "{}"
    assert {e["uid"] for e in sent if "ok" not in e} == {e["uid"] for e in done}  # shown as at work first, then replaced


def test_claude_calls_are_logged(sent):
    run = lambda *a, **k: SimpleNamespace(returncode=0, stdout=json.dumps({"result": "fine"}).encode(), stderr=b"")  # noqa: E731
    claude_cli.ClaudeCLI("opus", run=run, binary="claude", role="Judge the script").complete("score it")
    assert (sent[-1]["provider"], sent[-1]["task"], sent[-1]["asked"], sent[-1]["answered"]) == ("claude", "Judge the script", "score it", "fine")


def test_no_key_reaches_the_log(sent, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "very-private-value")
    trace.note("failed with very-private-value and AIza" + "x" * 35, error="Bearer abcdefghijklmnopqrstuvwxyz")
    assert "private" not in str(sent) and "AIza" not in str(sent) and "abcdefghij" not in str(sent)


def test_nothing_is_logged_or_printed_without_a_dashboard_or_work(monkeypatch, capsys):
    monkeypatch.setattr(trace, "SENDER", SimpleNamespace(add=lambda *a: pytest.fail("sent")))
    trace.note("x")  # no work named
    trace.start("e:1")
    trace.note("x")  # switched off
    assert capsys.readouterr().out == ""


def test_the_sender_keeps_order_and_tries_again():
    calls, answers = [], iter([None, {"ok": True}, {"ok": True}])

    def call(path, body):
        calls.append((path, body["ref"], [e["n"] for e in body["entries"]]))
        return next(answers)

    s = trace.Sender(call, sleep=lambda x: None)
    s._queue = [("e:1", {"n": 1}), ("e:1", {"n": 2})]
    s.add("s:2", {"n": 3})
    s.flush(5)
    assert calls == [("/api/log", "e:1", [1, 2]), ("/api/log", "e:1", [1, 2]), ("/api/log", "s:2", [3])]


def test_when_an_ai_runs_out_the_next_one_takes_over_and_the_log_says_why(sent):
    first, second = Says("a", RuntimeError("the daily quota is used up")), Says("b", "{}")
    c = choices.Chain([first, second], "Write the script", sleep=lambda s: None)
    assert c.complete("x") == "{}" and c.complete("y") == "{}"
    assert first.calls == 1  # not asked again today
    assert [(e["was"], e["model"], e["note"]) for e in sent] == [("gemini:a", "b", "its allowance is used up")]


def test_a_passing_failure_gets_a_second_try_before_another_ai(sent):
    first = Says("a", RuntimeError("status 503"), "one", RuntimeError("status 503"))
    c = choices.Chain([first, Says("b", "two")], sleep=lambda s: None)
    assert c.complete("x") == "one" and sent == []
    assert c.complete("x") == "two" and first.calls == 4


def test_when_every_ai_fails_the_last_error_is_raised(sent):
    with pytest.raises(RuntimeError, match="b broke"):
        choices.Chain([Says("a", RuntimeError("a broke")), Says("b", RuntimeError("b broke"))], sleep=lambda s: None).complete("x")


def test_todays_setup_is_claude_first_and_a_choice_goes_in_front(monkeypatch, sent):
    monkeypatch.setattr(claude_cli, "find_claude", lambda: "claude")
    env = {"GEMINI_API_KEY": "k"}
    pick(monkeypatch)
    assert [trace.name_of(m) for m in choices.chain("show.write", env).models] == ["claude:opus", "claude:sonnet", choices.G38, choices.G36]
    pick(monkeypatch, show_write=choices.HELIUM)
    assert [trace.name_of(m) for m in choices.chain("show.write", env).models][:2] == [choices.HELIUM, "claude:opus"]
    assert sent == []


def test_a_choice_that_is_not_connected_is_skipped_and_said(monkeypatch, sent):
    monkeypatch.setattr(claude_cli, "find_claude", lambda: "claude")
    pick(monkeypatch, show_write=choices.GLM)
    assert trace.name_of(choices.chain("show.write", {}).models[0]) == "claude:opus"
    assert (sent[0]["was"], sent[0]["note"]) == (choices.GLM, "it isn't connected")


def test_claude_is_never_used_for_work_its_owner_did_not_ask_for(monkeypatch):
    monkeypatch.setattr(claude_cli, "find_claude", lambda: "claude")
    with pytest.raises(choices.NotConnected):
        choices.text_ai("claude:opus", "writer", {choices.NO_CLAUDE: "1"})


def test_only_ais_offered_for_a_step_are_taken_from_the_dashboard(monkeypatch):
    monkeypatch.setenv("AUTOPILOT_LOG", "1")
    answer = {"choices": {"show.voice": "claude:opus", "show.write": "claude:haiku", "odd": "x"}}
    monkeypatch.setattr(choices, "dashboard", lambda: SimpleNamespace(_call=lambda path: answer))
    assert choices.picks() == {"show.write": "claude:haiku"}
    monkeypatch.setattr(choices, "dashboard", lambda: SimpleNamespace(_call=lambda path: None))
    assert choices.picks() == {}


def test_the_dashboard_offers_the_same_ais():
    page = (Path(__file__).parents[1] / "dashboard/src/ais.ts").read_text(encoding="utf-8")
    for job, j in choices.JOBS.items():
        assert f'"{job}"' in page
        for ai in {*j["options"], *j["order"]}:
            assert f'"{ai}": "' in page, ai


def test_the_voices_switch_when_the_allowance_is_used_up(sent):
    made = []

    def cast_of(model):
        def speak():
            made.append(model)
            if model == "a":
                raise VoiceError("a: HTTP 429")
            return 3.0
        return speak

    v = voices.Voices(["a", "b"], cast_of)
    assert v.record(lambda f: f()) == 3.0 and v.record(lambda f: f()) == 3.0
    assert made == ["a", "b", "b"] and sent[0]["note"] == "it was too busy"
    with pytest.raises(VoiceError, match="a: HTTP 429"):
        voices.Voices(["a"], cast_of).record(lambda f: f())


def test_an_answer_that_fails_the_checks_is_in_the_log(sent):
    llm = SimpleNamespace(complete=lambda p, it=iter(["{}", '{"ok": 1}']): next(it))
    writers_room.ask_json(llm, "x", lambda a: [] if a.get("ok") else ["ok is missing"])
    assert "asked again" in sent[0]["note"] and sent[0]["error"] == "ok is missing"


def test_an_explainer_nobody_asked_for_runs_without_claude(monkeypatch):
    from autopilot.engine import make
    seen = {}

    class Stop(Exception):
        pass

    class Api:
        def __init__(self, asked_by):
            self.topic = {"id": 4, "title": "T", "profile": "p", "status": "approved", "priority": 1, "asked_by": asked_by}

        def state(self):
            return {"topics": [self.topic], "settings": {}}

        def new_video(self, *a):
            seen.update(ref=os.environ.get("AUTOPILOT_LOG_REF"), off=os.environ.get("AUTOPILOT_NO_CLAUDE"), token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))
            raise Stop

    for asked_by, off, token in (("", None, "tok"), ("invite:rai", "1", None), (None, "1", None)):
        monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "tok")
        with pytest.raises(Stop):
            make.make(Api(asked_by), {}, None)
        assert seen == {"ref": "t:4", "off": off, "token": token}


def test_an_explainers_chosen_writer_leads_and_the_usual_ones_take_over(monkeypatch, sent):
    from autopilot import __main__ as cli
    usual = Says("usual", "{}")
    assert cli._lead("explainer.write", "writer", usual, {}) is usual
    pick(monkeypatch, explainer_write=choices.OPUS)
    monkeypatch.setattr(choices, "text_ai", lambda ai, role, env: Says("opus", claude_cli.ClaudeError("claude: You've hit your limit")))
    lead = cli._lead("explainer.write", "writer", usual, {})
    assert lead.complete("x") == "{}" and lead.complete("x") == "{}" and lead.primary.calls == 1
    assert sent[0]["note"] == "its allowance is used up"
