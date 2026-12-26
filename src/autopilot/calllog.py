"""A log of every AI model call: which job asked, which model answered, how long it took and how it ended.

Every attempt (a retry counts) is one record. The log prints a line live for each failure, each retry wait, each call slower than
SLOW seconds and each model switch, prints a table at the end of a run, and is saved in the package as model_calls.json (a summary
goes in metadata.json under "models"). Thread-safe: the long video and the reels call models from different threads.
"""
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from autopilot import trace

SLOW = 30.0  # seconds; a successful call slower than this is announced


class CallLog:
    def __init__(self, say=print):
        self._say = say
        self._lock = threading.Lock()
        self._records: list[dict] = []
        self._degraded: list[dict] = []
        self._source_errors: dict[str, int] = {}

    def clear(self) -> None:
        with self._lock:
            self._records.clear()
            self._degraded.clear()
            self._source_errors.clear()

    def degrade(self, kind: str, detail: str) -> None:
        """The run goes on in a weaker way (a fallback, a skipped step): printed at once as "DEGRADED (kind): detail" and listed in metadata.json."""
        row = {"kind": kind, "detail": detail, "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        with self._lock:
            self._degraded.append(row)
            trace.note(detail, ok=False)
            self._say(f"DEGRADED ({kind}): {detail}")

    def degraded(self) -> list[dict]:
        with self._lock:
            return list(self._degraded)

    def source_error(self, source: str) -> None:
        """A search of a picture source failed (it is answered as "no results"); counted for the end-of-run report."""
        with self._lock:
            self._source_errors[source] = self._source_errors.get(source, 0) + 1

    def report_source_errors(self) -> None:
        """degrade() once with the failed searches counted by source (nothing when none failed); the counts are then reset."""
        with self._lock:
            counts, self._source_errors = dict(self._source_errors), {}
        if counts:
            self.degrade("search_errors", "searches that failed and were counted as no results: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))

    def records(self) -> list[dict]:
        with self._lock:
            return list(self._records)

    def note(self, line: str) -> None:
        with self._lock:
            self._say(line)

    def record(self, role: str, provider: str, model: str, started: float, seconds: float, outcome: str, attempt: int = 1,
               detail: str = "", retry_in: float | None = None) -> None:
        """One model attempt. `started` is a time.time() value; `detail` is what the live line says instead of `outcome`."""
        row = {
            "role": role or model, "provider": provider, "model": model, "attempt": attempt,
            "started": datetime.fromtimestamp(started, timezone.utc).isoformat(timespec="seconds"),
            "seconds": round(seconds, 1), "outcome": outcome,
        }
        who = f"{provider.capitalize()} {model} ({row['role']})"
        line = None
        if outcome != "ok" and role != "preflight":  # a failed model check prints its own "Model check" line
            line = f"{who}: {detail or outcome}" + (f", retrying in {retry_in:g} s" if retry_in is not None else "")
        elif outcome == "ok" and seconds > SLOW:
            line = f"{who}: answered slowly ({seconds:.0f} s)"
        with self._lock:
            self._records.append(row)
            if line:
                self._say(line)

    def summary(self) -> list[dict]:
        """One row per role and model: calls that worked, calls that failed, average and longest seconds."""
        groups: dict[tuple[str, str], list[dict]] = {}
        for r in self.records():
            groups.setdefault((r["role"], r["model"]), []).append(r)
        return [
            {
                "role": role, "model": model, "ok": sum(r["outcome"] == "ok" for r in rs),
                "failed": sum(r["outcome"] != "ok" for r in rs),
                "average_seconds": round(sum(r["seconds"] for r in rs) / len(rs), 1),
                "longest_seconds": max(r["seconds"] for r in rs),
            }
            for (role, model), rs in groups.items()
        ]

    def table(self) -> str:
        rows = self.summary()
        if not rows:
            return ""
        wr, wm = max(len(r["role"]) for r in rows), max(len(r["model"]) for r in rows)
        lines = ["Model calls:"]
        for r in rows:
            lines.append(f"  {r['role']:<{wr}}  {r['model']:<{wm}}  {r['ok']} ok, {r['failed']} failed, "
                         f"average {r['average_seconds']:.1f} s, longest {r['longest_seconds']:.1f} s")
        return "\n".join(lines)

    def write(self, folder: Path) -> list[dict]:
        """Save model_calls.json in `folder`; returns the summary for metadata.json ([] and no file when nothing was called)."""
        records = self.records()
        if not records:
            return []
        (folder / "model_calls.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
        return self.summary()


LOG = CallLog()


def degrade(kind: str, detail: str) -> None:
    LOG.degrade(kind, detail)


def source_error(source: str) -> None:
    LOG.source_error(source)


def timed():
    """(wall-clock start, a function giving the seconds since)."""
    t0 = time.monotonic()
    return time.time(), lambda: time.monotonic() - t0


# ---------- the run's steps and its whole printed log ----------

_run = {"t0": time.monotonic(), "lines": [], "lock": threading.Lock()}


def step(text: str) -> None:
    """A step of the run starts: printed with the clock and the minutes since the run began, so a slow step stands out."""
    print(f"== {datetime.now().strftime('%H:%M:%S')} (+{(time.monotonic() - _run['t0']) / 60:4.1f} min) {text}", flush=True)
    trace.step(text)


class _Tee:
    """Writes through to the real stream and keeps every line, with the time it was printed, for run_log.txt."""

    def __init__(self, stream):
        self._stream, self._part = stream, ""

    def write(self, s: str) -> int:
        self._stream.write(s)
        with _run["lock"]:
            self._part += s
            *done, self._part = self._part.split("\n")
            stamp = datetime.now().strftime("%H:%M:%S")
            _run["lines"] += [f"{stamp}  {line}" for line in done]
        return len(s)

    def flush(self) -> None:
        self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def capture() -> None:
    """From now on, every line printed (stdout and stderr) is also kept for save_run_log; the run clock starts now."""
    import sys
    _run["t0"] = time.monotonic()
    _run["lines"].clear()
    if not isinstance(sys.stdout, _Tee):
        sys.stdout = _Tee(sys.stdout)
    if not isinstance(sys.stderr, _Tee):
        sys.stderr = _Tee(sys.stderr)


def save_run_log(folder: Path) -> None:
    """Write everything printed since capture() to run_log.txt in `folder` (nothing when the folder does not exist)."""
    if folder.is_dir():
        with _run["lock"]:
            text = "\n".join(_run["lines"]) + "\n"
        (folder / "run_log.txt").write_text(text, encoding="utf-8")
