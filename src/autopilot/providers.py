"""Other AI providers beside Gemini, through the one request shape most of them accept (OpenAI-style chat completions).

One client, OpenAIStyleLLM, talks to NVIDIA (Nemotron), Groq, OpenRouter or any other OpenAI-style endpoint. Which providers
are used comes from .env: a provider whose key is missing is simply left out, so with no new keys the run is Gemini only.

    NVIDIA_API_KEY      free key from build.nvidia.com (Nemotron). Trial terms: testing only, NOT for published videos; inputs may be recorded
    NVIDIA_MODEL        default nvidia/nemotron-3-ultra-550b-a55b (switch to Nemotron 4 here when it ships)
    GROQ_API_KEY        already used for word timing; GROQ_MODEL default openai/gpt-oss-120b
    OPENROUTER_API_KEY  OPENROUTER_MODEL default z-ai/glm-5.3:free (GLM 5.3, free variant; Nemotron 3 Ultra free when it is busy).
                        Free variants: 20 calls a minute, 50 a day (1000 a day once 10 credits were ever bought). Used after the
                        Gemini writers and before Groq; OPENROUTER_VISION_MODEL (default nvidia/nemotron-3.5-super-vl:free) is
                        the picture judge's last fallback
    ALT_LLM_BASE_URL, ALT_LLM_API_KEY, ALT_LLM_MODEL   any other OpenAI-style provider (a paid key later, a local server)
    LLM_CHECKER         which provider runs the cheap calls first: "nvidia", "groq", "openrouter", "alt" or "gemini" (default:
                        nvidia when its key is set, else gemini)
    LLM_WRITER          a provider to write before the Gemini writers, e.g. "openrouter" when Gemini is overloaded (default: none)

Voices and Bangla stay on Gemini; the picture judge is Gemini first, an OpenRouter vision model only when no Gemini model answers.
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import httpx

from autopilot import calllog
from autopilot.llm import CONNECT, PREFLIGHT_TIMEOUT, WAITS, Fallback, ask_model

THINKING = re.compile(r"<think>.*?</think>", re.S)
OPENROUTER_URL = "https://openrouter.ai/api/v1"
OPENROUTER_TEXT = "z-ai/glm-5.3:free"  # 23 Dec: accepts "answer in JSON", which the free Nemotron 3 Ultra does not list
OPENROUTER_TEXT_BACKUP = "nvidia/nemotron-3-ultra-550b-a55b:free"
OPENROUTER_VISION = "nvidia/nemotron-3.5-super-vl:free"


OPENROUTER_VISION_BACKUP = "google/gemma-4-31b-it:free"


def openrouter_vision(env, role: str = "judge", model: str = "") -> "OpenAIStyleLLM | None":
    """An OpenRouter picture model for the judge's fallbacks; None without OPENROUTER_API_KEY."""
    if not env.get("OPENROUTER_API_KEY"):
        return None
    p = Provider("openrouter", OPENROUTER_URL, model or env.get("OPENROUTER_VISION_MODEL") or OPENROUTER_VISION, "OPENROUTER_API_KEY",
                 timeout=60.0, preflight=60.0)
    return OpenAIStyleLLM(p, env["OPENROUTER_API_KEY"], role=role, timeout=p.timeout)


@dataclass
class Provider:
    name: str
    base_url: str
    model: str
    key_var: str
    extra: dict = field(default_factory=dict)  # added to the request body, e.g. switching a model's "thinking" off
    timeout: float = 120.0  # seconds for one call in the run
    preflight: float = 0.0  # seconds for the model check, when it needs more than the usual (a big model that thinks first)


def known_providers(env) -> list[Provider]:
    """The providers whose keys are set, strongest first: nvidia, openrouter (GLM 5.3 free), groq, alt."""
    found = []
    if env.get("NVIDIA_API_KEY"):
        found.append(Provider("nvidia", "https://integrate.api.nvidia.com/v1", env.get("NVIDIA_MODEL") or "nvidia/nemotron-3-ultra-550b-a55b",
                              "NVIDIA_API_KEY", {"chat_template_kwargs": {"enable_thinking": False}}))
    if env.get("OPENROUTER_API_KEY"):
        # 16 Dec: 19 s for a tiny question, so a 60 s model check; a whole script can take minutes, so 300 s a call
        model = env.get("OPENROUTER_MODEL") or OPENROUTER_TEXT
        # "models": OpenRouter itself asks the next name when the first is busy, in the same call
        found.append(Provider("openrouter", OPENROUTER_URL, model, "OPENROUTER_API_KEY",
                              {} if env.get("OPENROUTER_MODEL") else {"models": [model, OPENROUTER_TEXT_BACKUP]}, timeout=300.0, preflight=60.0))
    if env.get("GROQ_API_KEY"):
        found.append(Provider("groq", "https://api.groq.com/openai/v1", env.get("GROQ_MODEL") or "openai/gpt-oss-120b", "GROQ_API_KEY"))
    if env.get("ALT_LLM_BASE_URL") and env.get("ALT_LLM_MODEL"):
        found.append(Provider("alt", env["ALT_LLM_BASE_URL"].rstrip("/"), env["ALT_LLM_MODEL"], "ALT_LLM_API_KEY"))
    return found


def _json_text(text: str) -> str:
    """The JSON answer without any thinking text before it or code fences around it."""
    text = THINKING.sub("", text).strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    if text[:1] not in "{[":
        start = min((i for i in (text.find("{"), text.find("[")) if i >= 0), default=-1)
        if start >= 0:
            text = text[start:]
    return text


def _with_pictures(prompt: str, jpegs: list[bytes]) -> list[dict]:
    """OpenAI-style message content: the text, then each picture as a data URL."""
    import base64
    return [{"type": "text", "text": prompt},
            *({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(j).decode("ascii")}} for j in jpegs)]


class OpenAIStyleLLM:
    """One OpenAI-style chat model, answering in JSON, with the same waits, timeout and daily-quota rule as GeminiLLM."""

    def __init__(self, provider: Provider, api_key: str, client: httpx.Client | None = None, sleep=time.sleep,
                 waits: tuple[int, ...] = WAITS, role: str = "", timeout: float | None = None):
        self.provider, self._key = provider, api_key
        self.model = provider.model
        self.role = role or provider.model
        self._client = client or httpx.Client(timeout=timeout or 180)
        self._timeout = httpx.Timeout(timeout, connect=CONNECT) if timeout else None
        self._sleep, self._waits = sleep, waits
        self.calls = 0

    def _count(self) -> None:
        self.calls += 1

    def complete(self, prompt: str) -> str:
        return self._ask(prompt)

    def complete_images(self, prompt: str, jpegs: list[bytes]) -> str:
        """The prompt with pictures (a vision model only)."""
        return self._ask(_with_pictures(prompt, jpegs))

    def ping(self, timeout: float = PREFLIGHT_TIMEOUT, jpeg: bytes | None = None) -> None:
        """One tiny call (with a picture when `jpeg` is given): no retries, not counted in `calls`. Raises when the model fails."""
        prompt = 'Reply with the JSON {"ok": true}.'
        self._ask(_with_pictures(prompt, [jpeg]) if jpeg else prompt, preflight=max(timeout, self.provider.preflight))

    def _ask(self, prompt, preflight: float | None = None) -> str:
        p = self.provider
        body = {"model": p.model, "messages": [{"role": "user", "content": prompt}],
                "response_format": {"type": "json_object"}, "temperature": 0.6, **p.extra}
        body = {k: v for k, v in body.items() if v is not None}  # a None in `extra` takes a field out
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        timeout = httpx.Timeout(preflight, connect=CONNECT) if preflight else self._timeout
        extra = {"timeout": timeout} if timeout else {}

        def parse(r):
            try:
                text = r.json()["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError, ValueError):
                raise ValueError(f"{p.name} returned no text") from None
            text = _json_text(text)
            json.loads(text)  # a reply that is not JSON fails here, so a Fallback moves on to the next model
            return text

        return ask_model(
            name=p.name, provider=p.name, model=p.model, role="preflight" if preflight else self.role,
            send=lambda: self._client.post(f"{p.base_url}/chat/completions", json=body, headers=headers, **extra),
            parse=parse, waits=() if preflight else self._waits, sleep=self._sleep, on_call=None if preflight else self._count,
            asked=prompt if isinstance(prompt, str) else "\n".join(c.get("text", "[a picture]") for c in prompt),
        )


WRITER_PREFLIGHT = 120.0  # seconds a writer model gets to answer the model check (it thinks first, and is slow when busy)
BUSY_RETRY = 10.0  # seconds before a model that said 503 / high demand is asked once more


def _model_name(m) -> str:
    return getattr(m, "model", None) or type(m).__name__


def check_models(models: list, say=print, jpeg: bytes | None = None, timeout: float = PREFLIGHT_TIMEOUT) -> list[bool]:
    """Ask each model one tiny question at the same time (with a picture when `jpeg` is given); one "Model check" line each.

    True for a model that answered. A model with no ping() (a test fake) is asked with complete()."""
    def once(m):
        t0 = time.monotonic()
        # 16 Dec: a busy Gemini writer took 66 s for this tiny question and still wrote fine; 20 s dropped it
        limit = max(timeout, WRITER_PREFLIGHT) if getattr(m, "role", "") == "writer" else timeout
        try:
            if hasattr(m, "ping"):
                m.ping(limit, jpeg)
            else:
                m.complete('Reply with the JSON {"ok": true}.')
            return True, f"ok {time.monotonic() - t0:.1f} s"
        except TimeoutError:
            return False, f"timeout after {limit:g} s"
        except Exception as e:
            return False, f"failed ({' '.join(str(e).split())[:100] or type(e).__name__})"

    def one(m):
        ok, text = once(m)
        low = text.lower()
        # a moment of high demand, or of no network (17 Dec: a DNS failure knocked out both Gemini picture models), often passes in seconds
        if not ok and ("503" in text or "high demand" in low or "errno" in low or "getaddrinfo" in low or "connect" in low):
            time.sleep(BUSY_RETRY)
            ok, again = once(m)
            text = f"{again} (on the second try; first: {text})" if ok else f"{again} (also on a second try)"
        return ok, text

    if not models:
        return []
    with ThreadPoolExecutor(max_workers=len(models)) as pool:
        results = list(pool.map(one, models))
    for m, (_, text) in zip(models, results):
        say(f"Model check: {_model_name(m)}{' (pictures)' if jpeg else ''} {text}")
    return [ok for ok, _ in results]


def chain(*models):
    """Fallback over any number of models: the first that works answers, a failed one is skipped for the rest of the run."""
    models = [m for m in models if m is not None]
    head = models[-1]
    for m in reversed(models[:-1]):
        head = Fallback(m, head)
    return head


def _alive(models: list, ok: dict[int, bool], what: str, say) -> list:
    """The models that passed the preflight; the whole list when none did (a run with a dead chain still tries)."""
    kept = [m for m in models if ok.get(id(m), True)]
    if not kept:
        say(f"Warning: no {what} model answered the check; keeping them all and trying anyway")
        calllog.degrade("models", f"no {what} model answered the check; all of them are kept and tried anyway")
        return models
    if models and kept[0] is not models[0]:  # the best model of the chain did not answer: the run is weaker than planned
        calllog.degrade("models", f"the best {what} model ({_model_name(models[0])}) did not answer the check and is left out; "
                                  f"{_model_name(kept[0])} is first now")
    return kept


def build_models(env, gemini_cheap, gemini_writer, client: httpx.Client | None = None, preflight: bool = False, say=print):
    """(cheap model, writer model, other provider names) for a run: Gemini plus every provider whose key is set.

    `gemini_cheap` and `gemini_writer` are one model or a list in order of preference. Cheap calls (research plan, fact and
    policy checks, director): LLM_CHECKER's provider first (Nemotron by default when its key is set: a different model family
    checking Gemini's script), then Gemini, then the rest. The writer: Gemini's writer models, then the other providers, then
    Gemini's cheap models.

    With `preflight=True` every model first gets one tiny call at the same time (about 8 calls per run in all); a model that does
    not answer is left out of both chains, unless that would empty a chain."""
    cheap_list = list(gemini_cheap) if isinstance(gemini_cheap, (list, tuple)) else [gemini_cheap]
    writer_list = list(gemini_writer) if isinstance(gemini_writer, (list, tuple)) else [gemini_writer]
    others = {p.name: OpenAIStyleLLM(p, env.get(p.key_var, ""), client, timeout=p.timeout) for p in known_providers(env)}
    first = env.get("LLM_CHECKER") or ("nvidia" if "nvidia" in others else "gemini")
    lead = others.get(first)
    rest = [m for name, m in others.items() if m is not lead]
    cheap = [*([lead] if lead else []), *cheap_list, *rest]
    first_writer = others.get(env.get("LLM_WRITER") or "")  # e.g. LLM_WRITER=openrouter when Gemini is overloaded
    writer = list({id(m): m for m in [*([first_writer] if first_writer else []), *writer_list, *others.values(), *cheap_list]}.values())  # no model twice
    if preflight:
        every = list({id(m): m for m in [*writer, *cheap]}.values())
        ok = {id(m): r for m, r in zip(every, check_models(every, say))}
        cheap, writer = _alive(cheap, ok, "cheap", say), _alive(writer, ok, "writer", say)
    return chain(*cheap), chain(*writer), list(others)


