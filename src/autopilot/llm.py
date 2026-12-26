import base64
import time
from typing import Callable, Protocol

import httpx

from autopilot import calllog, trace

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
WAITS = (5, 15)  # at most two retries of a busy (429 per minute) or failing (5xx) model
CONNECT = 10  # seconds to open a connection
PREFLIGHT_TIMEOUT = 20


def _daily_quota_used_up(r: httpx.Response) -> bool:
    """True when a 429 says the DAILY quota is gone (Gemini names the quota, e.g. "GenerateRequestsPerDayPerProjectPerModel"),
    so waiting a minute cannot help. A per-minute limit, a body naming both, or one we cannot read counts as retryable."""
    try:
        text = r.text.lower()
    except Exception:
        return False
    daily = "perday" in text or "per day" in text or "per-day" in text or "daily" in text  # OpenRouter: "free-models-per-day"
    minute = "perminute" in text or "per minute" in text
    return daily and not minute


def _body(r) -> str:
    try:
        return r.text
    except Exception:
        return ""


def ask_model(*, name: str, provider: str, model: str, role: str, send: Callable[[], httpx.Response],
              parse: Callable[[httpx.Response], str], waits: tuple[float, ...], sleep, on_call: Callable[[], None] | None = None,
              asked: str = "") -> str:
    """One model request with every attempt written to the call log.

    A timeout or a network error raises at once (waiting on the same model would only stall the run; a Fallback moves on to the
    next one). A 429 for the per-minute limit and a 5xx are retried after each of `waits`; a daily-quota 429 is not."""
    for attempt, wait in enumerate((*waits, None), 1):
        if on_call:
            on_call()
        started, since = calllog.timed()
        uid = trace.begin(role, provider, model, started)

        def rec(outcome, detail="", retry_in=None, answered="", body=""):
            calllog.LOG.record(role, provider, model, started, since(), outcome, attempt, detail, retry_in)
            trace.ai(role, provider, model, started, since(), outcome == "ok", asked, answered,
                     "" if outcome == "ok" else f"{detail or outcome}\n{body[:2000]}".strip(), uid=uid)

        try:
            r = send()
        except httpx.TimeoutException:
            reason = f"timeout after {since():.0f} s"
            rec("timeout", reason)
            raise TimeoutError(reason) from None
        except httpx.RequestError as e:
            rec(f"network: {type(e).__name__}")
            raise
        code = r.status_code
        if code == 429 and _daily_quota_used_up(r):
            rec("429 daily quota", body=_body(r))
            raise RuntimeError(f"{name} request failed with status 429: the daily quota is used up")
        if code == 429 or code >= 500:
            outcome = "429 per-minute" if code == 429 else f"5xx {code}"
            if wait is None:
                rec(outcome, body=_body(r))
                raise RuntimeError(f"{name} request failed with status {code}")
            rec(outcome, str(code) if code >= 500 else outcome, retry_in=wait, body=_body(r))
            sleep(wait)
            continue
        if code >= 300:
            rec(f"http {code}", body=_body(r))
            r.raise_for_status()
        try:
            text = parse(r)
        except ValueError:
            rec("bad reply", body=_body(r))
            raise
        rec("ok", answered=text)
        return text


def tiny_jpeg() -> bytes:
    """A 32x32 JPEG for checking that a model accepts pictures."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (32, 32), (120, 160, 200)).save(buf, "JPEG")
    return buf.getvalue()


DEFAULT_CHEAP = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-flash-lite-latest"


def _names(env, var: str, default: str, *old: str) -> list[str]:
    """A comma list of model names from `var`; when it is unset, the older single-name settings in `old` (if any are set), else `default`."""
    text = env.get(var)
    if not text:
        text = ",".join(env[o] for o in old if env.get(o)) or default
    return [n.strip() for n in text.split(",") if n.strip()]


class LLM(Protocol):
    calls: int

    def complete(self, prompt: str) -> str: ...


class GeminiLLM:
    """One Gemini model. `role` names the job in the call log (default: the model name); `timeout` is the seconds one request may
    take (connect: 10 s). Without `timeout` the client's own timeout applies (120 s for the default client)."""

    provider = "gemini"

    def __init__(
        self, api_key: str, model: str, client: httpx.Client | None = None, sleep=time.sleep,
        waits: tuple[int, ...] = WAITS, role: str = "", timeout: float | None = None,
    ):
        self._api_key = api_key
        self.model = model
        self._model = model
        self.role = role or model
        self._client = client or httpx.Client(timeout=timeout or 120)
        self._timeout = httpx.Timeout(timeout, connect=CONNECT) if timeout else None
        self._sleep = sleep
        self._waits = waits
        self.calls = 0

    def _count(self) -> None:
        self.calls += 1

    def complete(self, prompt: str) -> str:
        return self._ask([{"text": prompt}])

    def complete_images(self, prompt: str, jpegs: list[bytes]) -> str:
        """The prompt followed by the pictures (JPEG bytes, in order), answered as JSON; the same retries and quota rules as complete()."""
        pictures = [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(j).decode("ascii")}} for j in jpegs]
        return self._ask([{"text": prompt}, *pictures])

    def ping(self, timeout: float = PREFLIGHT_TIMEOUT, jpeg: bytes | None = None) -> None:
        """One tiny call (with a picture when `jpeg` is given): no retries, not counted in `calls`. Raises when the model fails."""
        parts = [{"text": 'Reply with the JSON {"ok": true}.'}]
        if jpeg:
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jpeg).decode("ascii")}})
        self._ask(parts, preflight=timeout)

    def _ask(self, parts: list[dict], preflight: float | None = None) -> str:
        body = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        timeout = httpx.Timeout(preflight, connect=CONNECT) if preflight else self._timeout
        extra = {"timeout": timeout} if timeout else {}

        def send():
            return self._client.post(URL.format(model=self._model), json=body, headers={"x-goog-api-key": self._api_key}, **extra)

        def parse(r):
            try:
                return r.json()["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError, TypeError):
                raise ValueError("Gemini returned no text") from None

        return ask_model(
            name="Gemini", provider=self.provider, model=self.model, role="preflight" if preflight else self.role, send=send,
            parse=parse, waits=() if preflight else self._waits, sleep=self._sleep, on_call=None if preflight else self._count,
            asked="\n".join(p.get("text", "[a picture]") for p in parts),
        )


def _leaf(m):
    while isinstance(m, Fallback):
        m = m.backup if m._failed else m.primary
    return m


def _is_daily(e: Exception) -> bool:
    """Whether a failure says the model's DAILY quota is used up (it will not answer again today)."""
    return bool(getattr(e, "daily", False)) or "daily" in str(e).lower()


class AllModelsFailed(RuntimeError):
    """Every model of a TryEach failed this call. `daily` is True only when every one of them is out for the day."""

    def __init__(self, message: str, daily: bool):
        super().__init__(message)
        self.daily = daily


def _why(e: Exception) -> str:
    return " ".join(str(e).split())[:120] or type(e).__name__


class TryEach:
    """Every call goes to the first model; when it fails, the same call goes to the next, and so on. A model whose daily
    quota is used up is left out for the rest of the run; a passing failure (a 503) is not. Raises only when every model failed."""

    def __init__(self, models: list):
        self.models = list(models)
        self.model = "+".join(getattr(m, "model", type(m).__name__) for m in self.models)

    @property
    def calls(self) -> int:
        return sum(getattr(m, "calls", 0) for m in self.models)

    def _switched(self, m, still, e: Exception) -> None:
        """Tells the video's log who takes over from `m`. `still` is `m` when it stays in the line, else None."""
        line = self.models
        after = line[(line.index(still) + 1) % len(line)] if still in line else line[0]
        trace.switch(getattr(m, "role", ""), trace.name_of(m), trace.name_of(after), trace.why(e), _why(e))

    def _ask(self, how):
        errors, daily = [], []
        for m in list(self.models):
            try:
                return how(m)
            except Exception as e:
                errors.append(f"{getattr(m, 'model', type(m).__name__)}: {_why(e)}")
                daily.append(_is_daily(e))
                if daily[-1] and len(self.models) > 1 and m in self.models:
                    try:
                        self.models.remove(m)
                    except ValueError:  # the other thread removed it first
                        pass
                    self._switched(m, None, e)
                    calllog.LOG.note(f"{getattr(m, 'model', 'model')} left out for the rest of the run: its daily quota is used up")
                elif m is not self.models[-1]:
                    self._switched(m, m, e)
                    calllog.LOG.note(f"{getattr(m, 'model', 'model')} failed ({_why(e)}); the next model answers this call")
        # "daily" only when every model that was asked is out for the day: one used-up model among 503s is not the end of the judge
        raise AllModelsFailed("every model failed" + (" (every model's daily quota is used up)" if all(daily) else "") + ": " + "; ".join(errors),
                              all(daily))

    def complete(self, prompt: str) -> str:
        return self._ask(lambda m: m.complete(prompt))

    def complete_images(self, prompt: str, jpegs: list[bytes]) -> str:
        return self._ask(lambda m: m.complete_images(prompt, jpegs))

    def judge_pictures(self, task, prompt: str, jpegs: list[bytes]) -> str:
        """A picture question for models of both kinds: a decision model gets `task` as set questions, the others the written `prompt`."""
        return self._ask(lambda m: m.judge_pictures(task, jpegs) if hasattr(m, "judge_pictures") else m.complete_images(prompt, jpegs))


class Fallback:
    """Asks the primary model first on every call; when it fails, only that call goes to the backup (and says so). A primary whose
    daily quota is used up is left out for the rest of the run, because it cannot answer again today."""

    def __init__(self, primary: LLM, backup: LLM):
        self.primary, self.backup = primary, backup
        self._failed = False  # the primary is out for the rest of the run (daily quota, or 2 timeouts in a row)
        self._timeouts = 0

    @property
    def calls(self) -> int:
        return self.primary.calls + self.backup.calls

    def complete(self, prompt: str) -> str:
        if not self._failed:
            try:
                answer = self.primary.complete(prompt)
                self._timeouts = 0
                return answer
            except Exception as e:  # any failure, quota included: the backup always works
                old, new = _leaf(self.primary), _leaf(self.backup)
                self._timeouts = self._timeouts + 1 if isinstance(e, TimeoutError) else 0
                self._failed = _is_daily(e) or self._timeouts >= 2
                trace.switch(getattr(old, "role", ""), trace.name_of(old), trace.name_of(new), trace.why(e), _why(e))
                after = "for the rest of the run" if self._failed else "for this call"
                calllog.LOG.note(
                    f"{getattr(old, 'role', '') or 'model'}: {getattr(old, 'model', type(old).__name__)} failed ({_why(e)}); "
                    f"using {getattr(new, 'model', type(new).__name__)} {after}"
                )
        return self.backup.complete(prompt)
