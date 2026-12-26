"""Google's decision model as a picture judge: it answers set questions with probabilities instead of writing text.

`gemini-decision-2` scores pictures on a ladder and picks one of several options. It is free with the same Gemini key and has its own
daily allowance (10,000 requests a day, 200 a minute; ai.google.dev, 23 December 2026), so it can judge a whole video after the small
Gemini models have used up theirs. It writes no reason: the ladder's own words are given instead.
"""
import base64
import json
import math
import time
from dataclasses import dataclass, field

import httpx

from autopilot.llm import CONNECT, PREFLIGHT_TIMEOUT, WAITS, ask_model

URL = "https://generativelanguage.googleapis.com/v1beta/decisions"
DECISION_MODEL = "gemini-decision-2"

# the picture judge's 1 to 5 ladder (judge.CHECK_PROMPT), lowest first
LADDER = [
    "Unrelated or misleading: a different meaning of a word (a fruit for the mineral lime), modern unrelated people, a game, a cartoon, "
    "an icon or animation, a wrong place or time.",
    "Barely related to what is said, or cut off so its subject cannot be seen, blurry, or with large text on it.",
    "Only on topic in general: a generic texture, rock, sky, abstract or stock filler that could sit in any video on the subject.",
    "Clearly the right subject or place. Modern experts, labs or building sites count here when the phrase is about the research or the building.",
    "Shows exactly the thing being said.",
]
NONE_FITS = ("None of the candidates fits: each is unrelated to the topic, a different meaning of a word, modern unrelated people, a game, "
             "an animation or an icon, or a wrong place.")


@dataclass
class PictureTask:
    """What the picture judge asks, as data: `items` are the pictures to score ({"said", "description", optional "sentence"}), or,
    when empty, the attached pictures are candidates for one shot (`said`, `description`)."""
    topic: str
    rules: str = ""
    items: list[dict] = field(default_factory=list)
    said: str = ""
    description: str = ""
    current_first: bool = False


def _spoken(said: str, sentence: str, description: str) -> str:
    inside = f' (in the sentence "{sentence}")' if sentence and sentence != said else ""
    return f'being said: "{said}"{inside}; searched for: "{description}"'


def questions(task: PictureTask, count: int) -> dict:
    if task.items:
        return {f"p{n}": {"type": "score", "criteria": LADDER, "instructions":
                          f"How well does picture {n} show what is being said while it is on screen? For picture {n}, "
                          + _spoken(i["said"], i.get("sentence", ""), i["description"])}
                for n, i in enumerate(task.items, 1)}
    options = {f"c{n}": f"Picture {n} shows it best." for n in range(1, count + 1)}
    if task.current_first:
        options["c1"] = "Picture 1, the one chosen now, stays: no other picture clearly shows what is said better."
    return {"best": {"type": "choice", "criteria": {**options, "none": NONE_FITS}, "instructions":
                     "Which candidate picture best shows what is being said and fits the topic? Prefer one that shows the named thing itself "
                     "over a generic one. The shot: " + _spoken(task.said, "", task.description)}}


def reply(task: PictureTask, answers: dict, count: int) -> str:
    """The model's answers in the JSON shape the picture judge reads. Raises ValueError when an answer is missing."""
    try:
        if not task.items:
            best = answers["best"]["choice"]
            if best != "none" and best not in {f"c{n}" for n in range(1, count + 1)}:
                raise ValueError("an unknown candidate was chosen")
            return json.dumps({"best": None if best == "none" else int(best[1:])})
        results = []
        for n in range(1, len(task.items) + 1):
            level = float(answers[f"p{n}"]["score"])  # 0 to 4, an average of the ladder's steps
            if not 0 <= level <= len(LADDER) - 1:
                raise ValueError("a score outside the ladder")
            step = math.ceil(level - 0.5)  # exactly half way counts as the lower step
            results.append({"picture": n, "score": step + 1, "reason": LADDER[step].split(":")[0]})
        return json.dumps({"results": results})
    except (KeyError, TypeError) as e:
        raise ValueError(f"the decision model's answer is incomplete ({type(e).__name__})") from None


class GeminiDecision:
    """gemini-decision-2 behind the picture judge's calls, with the same retries, quota rules and call log as GeminiLLM."""

    provider = "gemini"

    def __init__(self, api_key: str, model: str = DECISION_MODEL, client: httpx.Client | None = None, sleep=time.sleep,
                 waits: tuple[int, ...] = WAITS, role: str = "judge", timeout: float = 60):
        self._api_key, self.model, self.role = api_key, model, role
        self._client = client or httpx.Client(timeout=timeout)
        self._timeout, self._sleep, self._waits = timeout, sleep, waits
        self.calls = 0

    def _count(self) -> None:
        self.calls += 1

    def judge_pictures(self, task: PictureTask, jpegs: list[bytes]) -> str:
        intro = f"Pictures for a YouTube video about: {task.topic}\n" + (f"The channel's own picture rules:\n{task.rules}\n" if task.rules else "")
        answers = self._ask(intro, jpegs, questions(task, len(jpegs)))
        return reply(task, answers, len(jpegs))

    def ping(self, timeout: float = PREFLIGHT_TIMEOUT, jpeg: bytes | None = None) -> None:
        """One tiny call: no retries, not counted in `calls`. Raises when the model fails."""
        self._ask("A test.\n", [jpeg] if jpeg else [], {"ok": {"type": "noul", "instructions": "Is there an input?"}}, preflight=timeout)

    def _ask(self, intro: str, jpegs: list[bytes], asked: dict, preflight: float | None = None) -> dict:
        blocks = [{"type": "text", "text": intro}]
        for n, j in enumerate(jpegs, 1):
            blocks += [{"type": "text", "text": f"Picture {n}:\n"},
                       {"type": "image", "mime_type": "image/jpeg", "resolution": "medium", "data": base64.b64encode(j).decode("ascii")}]
        body = {"model": self.model, "input": blocks, "questions": asked}

        def parse(r) -> str:
            try:
                answers = r.json()["answers"]
            except (KeyError, TypeError, ValueError):
                answers = None
            if not isinstance(answers, dict) or set(asked) - set(answers):
                raise ValueError("the decision model left a question unanswered")
            return json.dumps(answers)

        return json.loads(ask_model(
            name="Gemini decision", provider=self.provider, model=self.model, role="preflight" if preflight else self.role,
            send=lambda: self._client.post(URL, json=body, headers={"x-goog-api-key": self._api_key},
                                           timeout=httpx.Timeout(preflight or self._timeout, connect=CONNECT)),
            parse=parse, waits=() if preflight else self._waits, sleep=self._sleep, on_call=None if preflight else self._count,
            asked=intro + "".join(f"Picture {n}: [a picture]\n" for n in range(1, len(jpegs) + 1)) + json.dumps(asked, ensure_ascii=False),
        ))
