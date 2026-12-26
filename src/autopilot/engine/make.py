import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from autopilot import usage
from autopilot.engine.api import Api
from autopilot.package import slugify

MAX_ATTEMPTS = 3
MAX_AI_CALLS = 12
CALLS_PER_ATTEMPT = 6  # assumed when a run left no metadata.json to count from
STEP = re.compile(r"== \d\d:\d\d:\d\d \(\+ *[\d.]+ min\) (.+)")  # as printed by calllog.step
SIGNAL_EVERY = 60  # seconds; the dashboard warns after 15 minutes without one
S3_KEYS = ("S3_ENDPOINT", "S3_BUCKET", "S3_REGION", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY")


def choose_topic(state: dict, topic_id: int | None) -> dict | None:
    topics = state["topics"]
    if topic_id is not None:
        return next((t for t in topics if t["id"] == topic_id and t["status"] in ("approved", "proposed")), None)
    approved = [t for t in topics if t["status"] == "approved"]
    if approved:
        return min(approved, key=lambda t: (-t["priority"], t["id"]))
    if state["settings"].get("topic_mode") == "auto":
        proposed = [t for t in topics if t["status"] == "proposed" and t["source"] != "comment"]
        if proposed:
            return max(proposed, key=lambda t: t["score"])
    return None


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


@contextmanager
def _output(report: Callable[[str], None]):
    """A pipe for the video maker's output: every line is still printed, and the name of each step goes to `report`."""
    r, w = os.pipe()

    def read() -> None:
        with open(r, encoding="utf-8", errors="replace") as lines:
            for line in lines:
                print(line, end="", flush=True)
                step = STEP.match(line)
                if step:
                    try:
                        report(step[1])
                    except Exception as e:  # progress is a nicety: a dashboard that is down must not stop the video
                        print(f"Could not report the step: {type(e).__name__}")

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        with open(w, "w", encoding="utf-8") as pipe:
            yield pipe
    finally:
        reader.join()  # so a late step never overwrites the finished video's details


@contextmanager
def _signal(send: Callable[[], None]):
    """Calls `send` at once and then every minute, because one step can take far longer than the dashboard waits before it warns."""
    stop = threading.Event()

    def loop() -> None:
        while True:
            send()
            if stop.wait(SIGNAL_EVERY):
                return

    beat = threading.Thread(target=loop, daemon=True, name="signal")
    beat.start()
    try:
        yield
    finally:
        stop.set()
        beat.join(5)  # a slow dashboard must not hold up the end of the run


def run_maker(topic: dict, notes_file: Path, out: Path, run=subprocess.run, report=lambda step: None) -> tuple[Path | None, int, list[dict]]:
    # shortcut: the learned notes travel inside the topic dict (key "learned_notes"), because the signature has no other way in
    notes_file.write_text(f"{topic.get('learned_notes', '')}\n\n{topic.get('note', '')}".strip() + "\n", encoding="utf-8")
    urls = [line.strip() for line in topic.get("detail", "").splitlines() if line.strip().startswith("http")]
    cmd = [sys.executable, "-m", "autopilot", "--profile", topic["profile"], "--notes", str(notes_file), "--out", str(out)]
    for u in urls:
        cmd += ["--url", u]
    cmd += ["--", topic["title"]]
    package = out / slugify(topic["title"])
    calls = 0
    for attempt in range(1, MAX_ATTEMPTS + 1):
        for name in ("metadata.json", "issues.json"):  # never mistake a previous attempt's files for this one's
            (package / name).unlink(missing_ok=True)
        with _output(report) as pipe:
            code = run(cmd, check=False, stdout=pipe).returncode
        metadata, issues = _read(package / "metadata.json"), _read(package / "issues.json")
        used = metadata["llm_calls"] if metadata else CALLS_PER_ATTEMPT
        calls += used
        if code == 2 or (metadata is None and issues is None):
            return None, calls, [{"check": "run", "detail": f"video maker exit {code}"}]
        issues = issues or []
        script_only = bool(issues) and all(i["check"] not in ("media", "run") for i in issues)
        if not (code == 1 and script_only) or attempt == MAX_ATTEMPTS or calls + used > MAX_AI_CALLS:
            return package, calls, issues
    raise AssertionError("unreachable")


class UploadFailed(RuntimeError):
    def __init__(self, file: str, code: int, files: list[dict]):
        super().__init__(f"upload of {file} failed (aws exit {code})")
        self.file = file
        self.files = files  # every file; key is empty for those that did not upload


def upload(package: Path, outputs: list[dict], video_id: int, env: Mapping[str, str], run=subprocess.run) -> list[dict]:
    files = [*outputs, {"file": "metadata.json", "role": "metadata"}, {"file": "script.json", "role": "script"}]
    if not all(env.get(k) for k in S3_KEYS):
        return [{**f, "key": ""} for f in files]
    # credentials go only through the subprocess environment, never on the command line
    sub_env = {k: env[k] for k in ("PATH", "HOME", "SYSTEMROOT") if k in env} | {
        "AWS_ACCESS_KEY_ID": env["S3_ACCESS_KEY_ID"],
        "AWS_SECRET_ACCESS_KEY": env["S3_SECRET_ACCESS_KEY"],
        "AWS_DEFAULT_REGION": env["S3_REGION"],
        "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
        "AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required",
    }
    done = []
    for f in files:
        key = f"videos/{video_id}/{f['file']}"
        cmd = ["aws", "s3", "cp", str(package / f["file"]), f"s3://{env['S3_BUCKET']}/{key}",
               "--endpoint-url", env["S3_ENDPOINT"]]
        code = run(cmd, env=sub_env, check=False).returncode
        if code != 0:
            rest = [{**g, "key": ""} for g in files[len(done):]]
            raise UploadFailed(f["file"], code, [*done, *rest])
        done.append({**f, "key": key})
    return done


def make(api: Api, env: Mapping[str, str], topic_id: int | None, run=subprocess.run, now=time.monotonic) -> str:
    state = api.state()
    topic = choose_topic(state, topic_id)
    if topic is None:
        return "No topic chosen for this week"
    video = api.new_video(topic["id"], topic["profile"])
    started, began = now(), datetime.now(timezone.utc).replace(microsecond=0)

    def count_used() -> None:
        try:
            api.used(video, usage.today(since=began))
        except Exception as e:  # the count is a nicety: it must not stop the video
            print(f"Could not report the free allowance: {type(e).__name__}")

    try:
        with tempfile.TemporaryDirectory() as tmp, _signal(count_used):
            out = Path(tmp) / "out"
            try:
                package, calls, issues = run_maker(
                    {**topic, "learned_notes": state["settings"].get("learned_notes", "")}, Path(tmp) / "notes.txt", out, run,
                    lambda step: api.update_video(video, metadata={"title": topic["title"], "progress": step}),
                )
            finally:
                count_used()
            metadata = _read(package / "metadata.json") if package else None
            script = _read(package / "script.json") if package else None
            try:
                files = upload(package, metadata.get("outputs", []), video, env, run) if metadata else []
            except UploadFailed as e:
                files = e.files
                issues = [*issues, {"check": "media", "detail": f"upload failed: {e.file}"}]
            status = "needs_attention" if issues else "awaiting_approval"
            minutes = (now() - started) / 60
            api.update_video(
                video, slug=slugify(topic["title"]), metadata=metadata or {}, script=script or {}, files=files,
                issues=issues, ai_calls=calls, minutes=minutes, status=status,
            )
        api.set_topic(topic["id"], "failed" if issues else "made")
    except Exception as e:
        try:
            api.update_video(video, status="needs_attention", issues=[{"check": "run", "detail": f"{type(e).__name__}: {e}"}])
            api.set_topic(topic["id"], "failed")
        except Exception:  # shortcut: if the dashboard is down too, the original error is the one to show
            pass
        raise
    detail = f"Video {video} ({topic['title']}): {status}, {len(issues)} issues, AI calls: {calls}, {minutes:.1f} min"
    if files and not all(env.get(k) for k in S3_KEYS):
        detail += "; S3 settings missing, files stayed on the runner"
    return detail
