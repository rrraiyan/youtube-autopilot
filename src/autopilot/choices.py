"""Which AI does which step. The dashboard's "AIs" page holds the choices of the person whose engine this is; a step without
a choice runs on the first AI of its list here, which is how things were set up before there was a choice.

When an AI fails or its allowance is used up, the next one of the list takes over and the log says so. Claude is always the
Claude signed in on this engine, so work never runs on another person's Claude. No paid AI is in the lists.

The same names are in dashboard/src/ais.ts, which adds the words people see.
"""
import os
import time

from autopilot import trace

OPUS, SONNET, HAIKU = "claude:opus", "claude:sonnet", "claude:haiku"
HELIUM, HYDROGEN, G38, G36 = "gemini:gemini-helium", "gemini:gemini-4-hydrogen", "gemini:gemini-3.8-flash", "gemini:gemini-3.6-flash"
LITE = "gemini:gemini-3.5-flash-lite"
GLM, NEMOTRON = "openrouter:z-ai/glm-5.3:free", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"
TTS, TTS_LITE = "gemini:gemini-3.8-flash-tts", "gemini:gemini-3.8-flash-lite-tts"

TEXT = (OPUS, SONNET, HAIKU, HELIUM, HYDROGEN, G38, G36, GLM, NEMOTRON)
STORY = {"options": TEXT, "order": (OPUS, SONNET, G38, G36, GLM)}  # order: today's AI first, then who takes over
JOBS = {
    "show.write": STORY, "show.judge": STORY, "show.check": STORY, "show.direct": STORY, "show.shorts": STORY,
    "show.ideas": STORY, "show.create": STORY,
    "show.voice": {"options": (TTS, TTS_LITE), "order": (TTS, TTS_LITE)},
    "show.listen": {"options": (G36, HELIUM, HYDROGEN, LITE), "order": (G36, HELIUM, HYDROGEN, LITE)},
    # the explainers' own lists of stand-ins are in __main__.py and providers.py; a choice goes in front of them
    "explainer.write": {"options": TEXT, "order": ()},
    "explainer.check": {"options": (*TEXT, LITE), "order": ()},
    "explainer.pictures": {"options": (LITE, "gemini:gemini-decision-2", "openrouter:nvidia/nemotron-3.5-super-vl:free",
                                       "openrouter:google/gemma-4-31b-it:free"), "order": ()},
    "explainer.voice": {"options": (TTS, TTS_LITE), "order": ()},
}
NAMES = {"show.write": "Write the script", "show.judge": "Judge the script", "show.check": "Check the story", "show.direct": "Direct the lines",
         "show.shorts": "Pick the Shorts", "show.ideas": "Suggest episode ideas", "show.create": "Create the show",
         "show.voice": "Speak the lines", "show.listen": "Listen to the recordings"}
NO_CLAUDE = "AUTOPILOT_NO_CLAUDE"  # set for work that its owner did not start: it must not run on their Claude
AGAIN = 20.0  # seconds before a failed AI is asked once more


class NotConnected(RuntimeError):
    """This engine has no key or sign-in for the AI."""


def dashboard():
    from autopilot.sitcom.dashboard import Dashboard, _setting
    return Dashboard(token=_setting("DASHBOARD_ENGINE_TOKEN") or _setting("ENGINE_TOKEN"))


def picks() -> dict[str, str]:
    """The choices on the dashboard, read afresh for each step so that a change counts from the next step on."""
    if os.environ.get(trace.OFF) == "0":
        return {}
    got = (dashboard()._call("/api/ais") or {}).get("choices")
    return {j: a for j, a in got.items() if a in JOBS.get(j, {}).get("options", ())} if isinstance(got, dict) else {}


def picked(job: str) -> str:
    """The AI chosen for a step ("provider:model"), or "" for today's setup."""
    return picks().get(job, "")


def order(job: str) -> list[str]:
    """The AIs for a step, best first: the chosen one, then the usual ones."""
    first = picked(job)
    return [*([first] if first else []), *(a for a in JOBS[job]["order"] if a != first)]


def text_ai(ai: str, role: str, env=None, timeout: float = 360):
    """The model behind "provider:model". Raises NotConnected when this engine cannot use it."""
    env = os.environ if env is None else env
    provider, _, model = ai.partition(":")
    if provider == "claude":
        if env.get(NO_CLAUDE):
            raise NotConnected("not connected: Claude is only used on work its own owner asked for")
        from autopilot.claude_cli import ClaudeCLI, ClaudeError, find_claude
        try:
            find_claude()
        except ClaudeError as e:
            raise NotConnected(f"not connected: {e}") from None
        return ClaudeCLI(model, role=role)
    if provider == "gemini" and env.get("GEMINI_API_KEY"):
        from autopilot.llm import GeminiLLM
        return GeminiLLM(env["GEMINI_API_KEY"], model, role=role, timeout=timeout, waits=())
    if provider == "openrouter" and env.get("OPENROUTER_API_KEY"):
        from autopilot.providers import OPENROUTER_URL, OpenAIStyleLLM, Provider
        # the free Nemotron does not take "answer in JSON" as a setting; the prompt asks for it anyway
        extra = {"response_format": None} if "nemotron" in model else {}
        return OpenAIStyleLLM(Provider("openrouter", OPENROUTER_URL, model, "OPENROUTER_API_KEY", extra), env["OPENROUTER_API_KEY"],
                              role=role, timeout=timeout, waits=())
    raise NotConnected(f"not connected: no key for {provider}")


class Chain:
    """Several AIs for one step. The first answers; when it fails (asked twice), the next one answers instead and the log
    says why. One whose allowance is used up or that isn't connected is not asked again in this run."""

    def __init__(self, models: list, role: str = "", sleep=time.sleep):
        self.models, self.role, self._sleep = list(models), role, sleep

    @property
    def calls(self) -> int:
        return sum(getattr(m, "calls", 0) for m in self.models)

    def _one(self, m, prompt: str) -> str:
        try:
            return m.complete(prompt)
        except Exception as e:
            if trace.GONE.search(str(e)) or "timeout" in type(e).__name__.lower():
                raise
        self._sleep(AGAIN)
        return m.complete(prompt)

    def complete(self, prompt: str) -> str:
        line = [m for m in self.models if not getattr(m, "_out", False)] or self.models[-1:]
        for m, after in zip(line, [*line[1:], None]):
            try:
                return self._one(m, prompt)
            except Exception as e:
                m._out = bool(trace.GONE.search(str(e)))
                if after is None:
                    raise
                trace.switch(self.role, trace.name_of(m), trace.name_of(after), trace.why(e), str(e))
        raise AssertionError("unreachable")


def chain(job: str, env=None) -> Chain:
    """The AIs of a show's writing step, ready to use."""
    models, missing, names = [], {}, order(job)
    for ai in names:
        try:
            models.append(text_ai(ai, NAMES[job], env))
        except NotConnected as e:
            missing[ai] = str(e)
    if not models:  # nothing is connected: Claude's own error says what to do
        from autopilot.claude_cli import ClaudeCLI
        models = [ClaudeCLI("opus", role=NAMES[job])]
    elif names[0] in missing:
        trace.switch(NAMES[job], names[0], trace.name_of(models[0]), "it isn't connected", missing[names[0]])
    return Chain(models, NAMES[job])
