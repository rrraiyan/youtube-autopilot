"""The decision model as a picture judge: what it is asked, how its answers are read, and its place in the line of models."""
import json

import httpx
import pytest

import autopilot.__main__ as cli
from autopilot.decisions import LADDER, GeminiDecision, PictureTask, questions, reply
from autopilot.judge import PictureJudge
from autopilot.llm import TryEach

ITEMS = [{"said": f"line {n}", "description": f"thing {n}", "jpeg": b"j%d" % n} for n in range(1, 4)]


def _model(answers, sent=None, status=200):
    def handler(request):
        if sent is not None:
            sent.append(json.loads(request.content))
        assert request.headers["x-goog-api-key"] == "k" and "k" != request.url.query.decode()
        return httpx.Response(status, json={"answers": answers} if status == 200 else {"error": {"message": "GenerateRequestsPerDay"}})

    return GeminiDecision("k", client=httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda s: None)


def _scores(*levels):
    return {f"p{n}": {"type": "score", "score": v} for n, v in enumerate(levels, 1)}


def test_pictures_are_scored_on_the_same_ladder_and_a_tie_goes_down():
    sent = []
    judge = PictureJudge(TryEach([_model(_scores(4, 2.5, 0.2), sent)]), say=lambda s: None)
    items = [dict(i) for i in ITEMS]
    assert judge.check("Rome", items) == [5, 3, 1]  # 2.5 is half way between "weak" and "good": weak
    assert items[2]["reason"].startswith("Unrelated")
    body = sent[0]
    assert body["model"] == "gemini-decision-2" and len(LADDER) == 5 and list(body["questions"]) == ["p1", "p2", "p3"]
    assert "line 2" in body["questions"]["p2"]["instructions"] and "Rome" in body["input"][0]["text"]
    assert [b["type"] for b in body["input"]] == ["text"] + ["text", "image"] * 3 and body["input"][3]["text"] == "Picture 2:\n"


@pytest.mark.parametrize("choice, best", [("c2", 1), ("none", None)])
def test_a_candidate_or_none_is_chosen(choice, best):
    judge = PictureJudge(TryEach([_model({"best": {"type": "choice", "choice": choice}})]), say=lambda s: None)
    assert judge.choose("Rome", "the harbour", "harbour wall", [b"a", b"b"]) == best


def test_the_picture_on_screen_is_kept_unless_another_is_clearly_better():
    asked = questions(PictureTask("T", said="s", description="d", current_first=True), 2)["best"]["criteria"]
    assert "stays" in asked["c1"] and set(asked) == {"c1", "c2", "none"}


@pytest.mark.parametrize("answers", [{}, _scores(1, 2), _scores(1, 2, 9), _scores(1, 2, None)])
def test_an_incomplete_answer_is_an_error_not_a_score(answers):
    with pytest.raises(ValueError):
        reply(PictureTask("T", items=ITEMS), answers, 3)


def test_it_takes_over_when_the_first_model_has_used_up_its_day():
    class Spent:
        model, calls = "gemini-3.5-flash-lite", 0

        def complete_images(self, prompt, jpegs):
            self.calls += 1
            raise RuntimeError("Gemini request failed with status 429: the daily quota is used up")

    spent = Spent()
    judge = PictureJudge(TryEach([spent, _model(_scores(3, 3, 3))]), say=lambda s: None)
    assert judge.check("T", [dict(i) for i in ITEMS]) == [4, 4, 4] and judge.check("T", [dict(i) for i in ITEMS]) == [4, 4, 4]
    assert spent.calls == 1 and not judge.skipped and judge.unjudged == 0


def test_a_used_up_decision_model_says_so():
    with pytest.raises(RuntimeError, match="daily quota"):
        _model({}, status=429).ping()


def test_a_judge_model_that_was_busy_at_the_start_goes_last_instead_of_out(monkeypatch):
    monkeypatch.setattr(cli, "check_models", lambda models, **k: [False, True, True, False, False])
    judge = cli._make_judge("k", ["busy", "ready"], {"OPENROUTER_API_KEY": "o"})
    names = [m.model for m in judge.llm.models]
    assert names[:3] == ["ready", "gemini-decision-2", "busy"] and len(names) == 5
    monkeypatch.setattr(cli, "check_models", lambda models, **k: [True] * len(models))
    assert [m.model for m in cli._make_judge("k", ["ready"], {"GEMINI_DECISION_MODEL": ""}).llm.models] == ["ready"]
