"""The full log of a video, for the dashboard: every AI call (who was asked what, what came back, how long it took), every
switch to another AI with the reason, and the steps done by ordinary code.

    trace.start("e:<run>")   # which work this is: e:<episode>, s:<show>, t:<explainer topic>; child processes inherit it

It goes only to the dashboard, never to the screen: the repository's job logs are public. Values of keys and tokens are
taken out first. A dashboard that is down never stops or slows a run: entries wait in a queue and are sent in the background.
"""
import atexit
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

REF = "AUTOPILOT_LOG_REF"
OFF = "AUTOPILOT_LOG"  # "0" sends nothing (tests)
TEXT_MAX = 60_000  # characters kept of one question or answer
BATCH, BATCH_CHARS = 20, 400_000
QUEUE_MAX = 2000
FLUSH = 20.0  # seconds a finished process waits for its last entries to arrive
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|ACCOUNT_ID|YOUTUBE_CHANNELS|S3_ENDPOINT|S3_BUCKET", re.I)
SECRET_LOOK = re.compile(r"AIza[\w-]{30,}|sk-[\w-]{20,}|gsk_\w{20,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|te_[\w-]{30,}|Bearer\s+[\w.-]{16,}")
# the AI will not answer again in this run: its allowance is used up, or nobody is signed in to it
GONE = re.compile(r"daily|quota|usage limit|hit your|credit|not logged in|not found|not connected", re.I)
ROLES = {"writer": "Writing", "checks": "Checking", "judge": "Looking at pictures", "preflight": "Checking that it answers"}

_doing: ContextVar[str] = ContextVar("doing", default="")
_state = {"step": ""}


def clean(text) -> str:
    """The text without any key or token, cut to a sensible length."""
    text = str(text or "")
    for name, value in os.environ.items():
        if len(value) >= 8 and SECRET_NAME.search(name):
            text = text.replace(value, "[hidden]")
    text = SECRET_LOOK.sub("[hidden]", text)
    return text if len(text) <= TEXT_MAX else text[:TEXT_MAX] + f"\n[cut here: {len(text) - TEXT_MAX} more characters]"


class Sender:
    """Sends entries to the dashboard from one background thread. An entry has its own id, so sending it twice adds it once."""

    def __init__(self, call=None, sleep=time.sleep):
        self._call, self._sleep = call, sleep
        self._queue: list[tuple[str, dict]] = []
        self._lock, self._wake = threading.Lock(), threading.Event()
        self._thread: threading.Thread | None = None
        self._busy = False

    def _dash(self):
        if self._call is None:
            from autopilot.choices import dashboard
            self._call = dashboard()._call
        return self._call

    def add(self, ref: str, entry: dict) -> None:
        with self._lock:
            if len(self._queue) >= QUEUE_MAX:
                return
            self._queue.append((ref, entry))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._loop, daemon=True)
                self._thread.start()
        self._wake.set()

    def _next(self) -> tuple[str, list[dict]]:
        """The first entries in line that belong to the same work, as many as fit in one request."""
        with self._lock:
            ref, out, size = (self._queue[0][0] if self._queue else ""), [], 0
            for r, e in self._queue[:BATCH]:
                size += len(e.get("asked", "")) + len(e.get("answered", ""))
                if r != ref or (out and size > BATCH_CHARS):
                    break
                out.append(e)
            self._busy = bool(out)
            return ref, out

    def _loop(self) -> None:
        misses = 0
        while True:
            self._wake.clear()
            ref, entries = self._next()
            if not entries:
                self._wake.wait()
                self._sleep(0.5)  # entries that come together travel together
                continue
            try:
                sent = self._dash()("/api/log", {"ref": ref, "entries": entries})
            except Exception:
                sent = None
            with self._lock:
                misses = 0 if sent is not None else misses + 1
                if sent is not None or misses >= 5:  # one bad batch must not hold up the rest for ever
                    del self._queue[: len(entries)]
                    misses = 0
                self._busy = False
            if misses:
                self._sleep(min(60, 5 * misses))

    def flush(self, seconds: float = FLUSH) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with self._lock:
                if not self._queue and not self._busy:
                    return
            time.sleep(0.05)


SENDER = Sender()
atexit.register(lambda: SENDER.flush())


def start(ref: str) -> None:
    """From now on this process, and those it starts, log to this piece of work."""
    os.environ[REF] = ref
    _state["step"] = ""


def on() -> bool:
    return bool(os.environ.get(REF)) and os.environ.get(OFF) != "0"


@contextmanager
def doing(task: str):
    """What the AI calls inside are for, in plain words ("Judge: humour")."""
    token = _doing.set(task)
    try:
        yield
    finally:
        _doing.reset(token)


def _add(kind: str, *, at: float | None = None, uid: str = "", **fields) -> None:
    if not on():
        return
    try:
        entry = {"uid": uid or uuid.uuid4().hex, "at": datetime.fromtimestamp(at or time.time(), timezone.utc).isoformat(timespec="milliseconds"),
                 "kind": kind, "step": _state["step"], **{k: clean(v) if isinstance(v, str) else v for k, v in fields.items()}}
        SENDER.add(os.environ[REF], entry)
    except Exception:  # a log must never stop a run
        pass


def begin(role: str, provider: str, model: str, started: float) -> str:
    """An AI has just been asked, so the dashboard can show who is at work. Give the returned id to ai() when it is done."""
    uid = uuid.uuid4().hex
    _add("ai", uid=uid, at=started, task=_doing.get() or ROLES.get(role, role), provider=provider, model=model)
    return uid


def ai(role: str, provider: str, model: str, started: float, seconds: float, ok: bool, asked: str = "", answered: str = "", error: str = "",
       uid: str = "") -> None:
    """One question to one AI, and what became of it."""
    _add("ai", uid=uid, at=started, task=_doing.get() or ROLES.get(role, role), provider=provider, model=model, seconds=round(seconds, 1), ok=ok,
         asked=asked, answered=answered, error=error)


def switch(role: str, was: str, now: str, why: str, error: str = "") -> None:
    """Another AI takes over. `was` and `now` are "provider:model"."""
    provider, _, model = now.partition(":")
    _add("switch", task=_doing.get() or ROLES.get(role, role), provider=provider, model=model, was=was, note=why, error=error)


def note(text: str, ok: bool = True, error: str = "") -> None:
    _add("note", task=_doing.get(), note=text, ok=ok, error=error)


def step(text: str) -> None:
    """A new step of an explainer; the calls after it are listed under it."""
    _state["step"] = text
    _add("step", task=text)


@contextmanager
def work(task: str):
    """Something ordinary code does (drawing, putting a video together), with how long it took."""
    t0, at, ok, error = time.monotonic(), time.time(), True, ""
    result = {}
    try:
        yield result
        ok = result.get("ok", True)
        error = result.get("error", "")
    except BaseException as e:
        ok, error = False, f"{type(e).__name__}: {e}"
        raise
    finally:
        _add("work", at=at, task=task, seconds=round(time.monotonic() - t0, 1), ok=ok, error=error)


def name_of(model) -> str:
    """ "provider:model" of a model object."""
    p = getattr(model, "provider", "")
    return f"{getattr(p, 'name', p) or 'unknown'}:{getattr(model, 'model', type(model).__name__)}"


def why(e: BaseException) -> str:
    """The reason of a failure in plain words. The exact error goes beside it in the log."""
    t = f"{type(e).__name__} {e}".lower()
    if "not logged in" in t or "not found" in t or "not connected" in t or "401" in t:
        return "it isn't connected"
    if getattr(e, "daily", False) or "daily" in t or "quota" in t or "usage limit" in t or "hit your" in t or "credit" in t:
        return "its allowance is used up"
    if "timeout" in t or "timed out" in t:
        return "it took too long"
    if "429" in t or "503" in t or "high demand" in t or "overloaded" in t:
        return "it was too busy"
    if "json" in t or "no text" in t or "no audio" in t or "bad reply" in t:
        return "its answer couldn't be used"
    return "it failed"
