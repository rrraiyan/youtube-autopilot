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

SLOW = 30.0  # seconds; a successful call slower than this is announced


class CallLog:
    def __init__(self, say=print):
        self._say = say
        self._lock = threading.Lock()
        self._records: list[dict] = []

    def clear(self) -> None:
        with self._lock:
            self._records.clear()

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


def timed():
    """(wall-clock start, a function giving the seconds since)."""
    t0 = time.monotonic()
    return time.time(), lambda: time.monotonic() - t0


# ---------- the run's steps and its whole printed log ----------

_run = {"t0": time.monotonic(), "lines": [], "lock": threading.Lock()}


def step(text: str) -> None:
    """A step of the run starts: printed with the clock and the minutes since the run began, so a slow step stands out."""
    print(f"== {datetime.now().strftime('%H:%M:%S')} (+{(time.monotonic() - _run['t0']) / 60:4.1f} min) {text}", flush=True)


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
