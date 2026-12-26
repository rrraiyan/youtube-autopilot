import contextlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from autopilot import calllog
from autopilot.engine.make import choose_topic, make, run_maker, upload
from autopilot.package import slugify

S3 = {
    "S3_ENDPOINT": "https://s3.example", "S3_BUCKET": "bkt", "S3_REGION": "auto",
    "S3_ACCESS_KEY_ID": "AKID", "S3_SECRET_ACCESS_KEY": "SECRETKEY", "PATH": "/bin",
}


def topic(id, status="approved", priority=0, score=0.0, source="manual", **extra):
    return {"id": id, "profile": "geography", "title": f"Topic {id}", "source": source, "detail": "",
            "score": score, "priority": priority, "status": status, "note": "", **extra}


def state(topics, mode="manual", notes=""):
    return {"topics": topics, "settings": {"topic_mode": mode, "learned_notes": notes}}


class FakeApi:
    def __init__(self, st):
        self.st = st
        self.new = []
        self.updates = []
        self.topic_status = []
        self.used_calls = []

    def used(self, run, usage):
        self.used_calls.append((run, usage))

    def state(self):
        return self.st

    def new_video(self, topic_id, profile):
        self.new.append((topic_id, profile))
        return 42

    def update_video(self, video_id, **fields):
        self.updates.append((video_id, fields))

    def set_topic(self, topic_id, status, note=""):
        self.topic_status.append((topic_id, status))


class Maker:
    """Fake subprocess.run: pretends to be the video maker (scripted per attempt) and the aws tool."""

    def __init__(self, attempts=((0, [], 3),)):
        self.attempts = list(attempts)  # (exit code, issues or None for no files, llm_calls)
        self.maker_cmds: list[list[str]] = []
        self.aws: list[tuple[list[str], dict]] = []
        self.notes_seen = ""
        self.fail_upload = "<none>"  # never matches; set to a file name to make its upload fail

    def __call__(self, cmd, **kw):
        if cmd[0] == "aws":
            self.aws.append((cmd, kw.get("env")))
            return SimpleNamespace(returncode=1 if self.fail_upload in cmd[3] else 0)
        self.maker_cmds.append(cmd)
        self.notes_seen = Path(cmd[cmd.index("--notes") + 1]).read_text(encoding="utf-8")
        code, issues, calls = self.attempts[len(self.maker_cmds) - 1]
        if issues is not None:
            package = Path(cmd[cmd.index("--out") + 1]) / slugify(cmd[-1])
            package.mkdir(parents=True, exist_ok=True)
            (package / "issues.json").write_text(json.dumps(issues))
            (package / "metadata.json").write_text(json.dumps(
                {"title": "T", "llm_calls": calls, "outputs": [{"file": "video.mp4", "role": "long"}]}))
            (package / "script.json").write_text(json.dumps({"title": "T"}))
        return SimpleNamespace(returncode=code)


def test_manual_mode_picks_highest_priority_then_oldest():
    topics = [topic(1, priority=1), topic(2, priority=5), topic(3, priority=5), topic(4, "proposed", score=0.9)]
    assert choose_topic(state(topics), None)["id"] == 2
    assert choose_topic(state(topics), 4)["id"] == 4
    assert choose_topic(state(topics), 99) is None
    assert choose_topic(state([topic(5, "made")]), 5) is None
    assert choose_topic(state([topic(4, "proposed")]), None) is None


def test_auto_mode_skips_comment_topics():
    topics = [topic(1, "proposed", score=0.9, source="comment"), topic(2, "proposed", score=0.3, source="trend"),
              topic(3, "proposed", score=0.6, source="trend")]
    assert choose_topic(state(topics, "auto"), None)["id"] == 3
    assert choose_topic(state(topics[:1], "auto"), None) is None
    assert choose_topic(state(topics + [topic(9, priority=0)], "auto"), None)["id"] == 9  # approved still wins


def test_no_topic_reports_ok():
    api = FakeApi(state([]))
    assert make(api, {}, None, run=Maker()) == "No topic chosen for this week"
    assert api.new == []


def test_command_has_double_dash_and_urls(tmp_path):
    maker = Maker()
    t = topic(1, title="Why --help is odd", detail="reason\nhttps://a.example/x\n  http://b.example\nnot a url")
    run_maker(t, tmp_path / "n.txt", tmp_path / "out", maker)
    cmd = maker.maker_cmds[0]
    assert cmd[-2:] == ["--", "Why --help is odd"]
    assert [cmd[i + 1] for i, c in enumerate(cmd) if c == "--url"] == ["https://a.example/x", "http://b.example"]
    assert cmd[cmd.index("--profile") + 1] == "geography"


def test_retries_script_issues_within_budget(tmp_path):
    bad = [{"check": "claims", "detail": "x"}]
    maker = Maker([(1, bad, 4), (1, bad, 4), (1, bad, 4)])
    package, calls, issues = run_maker(topic(1), tmp_path / "n.txt", tmp_path / "out", maker)
    assert len(maker.maker_cmds) == 3 and calls == 12 and issues == bad
    maker = Maker([(1, bad, 5), (1, bad, 5), (1, bad, 5)])  # a third run would pass 12 calls
    _, calls, _ = run_maker(topic(1), tmp_path / "n.txt", tmp_path / "out2", maker)
    assert len(maker.maker_cmds) == 2 and calls == 10
    maker = Maker([(1, bad, 4), (0, [], 4)])
    _, _, issues = run_maker(topic(1), tmp_path / "n.txt", tmp_path / "out3", maker)
    assert len(maker.maker_cmds) == 2 and issues == []


def test_media_issue_not_retried(tmp_path):
    for issues in ([{"check": "media", "detail": "x"}], [{"check": "claims", "detail": "x"}, {"check": "media", "detail": "y"}]):
        maker = Maker([(1, issues, 4), (0, [], 4)])
        _, _, got = run_maker(topic(1), tmp_path / "n.txt", tmp_path / "out", maker)
        assert len(maker.maker_cmds) == 1 and got == issues


def test_exit_2_not_retried(tmp_path):
    maker = Maker([(2, None, 0), (0, [], 4)])
    package, calls, issues = run_maker(topic(1), tmp_path / "n.txt", tmp_path / "out", maker)
    assert package is None and len(maker.maker_cmds) == 1
    assert issues == [{"check": "run", "detail": "video maker exit 2"}]


def test_upload_env_only_credentials(tmp_path):
    maker = Maker()
    files = upload(tmp_path, [{"file": "video.mp4", "role": "long"}], 42, S3, maker)
    assert [f["key"] for f in files] == ["videos/42/video.mp4", "videos/42/metadata.json", "videos/42/script.json"]
    cmd, env = maker.aws[0]
    assert cmd == ["aws", "s3", "cp", str(tmp_path / "video.mp4"), "s3://bkt/videos/42/video.mp4",
                   "--endpoint-url", "https://s3.example"]
    assert "AKID" not in " ".join(cmd) and "SECRETKEY" not in " ".join(cmd)
    assert env["AWS_ACCESS_KEY_ID"] == "AKID" and env["AWS_SECRET_ACCESS_KEY"] == "SECRETKEY"
    assert env["AWS_DEFAULT_REGION"] == "auto"
    assert env["AWS_REQUEST_CHECKSUM_CALCULATION"] == "when_required"
    assert env["AWS_RESPONSE_CHECKSUM_VALIDATION"] == "when_required"
    assert "S3_SECRET_ACCESS_KEY" not in env


def test_no_s3_settings_skips_upload():
    maker = Maker()
    api = FakeApi(state([topic(1)]))
    detail = make(api, {}, None, run=maker)
    assert maker.aws == []
    video_id, fields = api.updates[0]
    assert video_id == 42 and fields["status"] == "awaiting_approval" and fields["issues"] == []
    assert all(f["key"] == "" for f in fields["files"]) and fields["files"][0]["file"] == "video.mp4"
    assert fields["ai_calls"] == 3 and fields["slug"] == "topic-1" and fields["script"] == {"title": "T"}
    assert "files stayed on the runner" in detail and api.topic_status == [(1, "made")]


def test_issues_mark_needs_attention_and_topic_failed():
    api = FakeApi(state([topic(1)]))
    make(api, S3, None, run=Maker([(1, [{"check": "media", "detail": "x"}], 3)]))
    assert api.updates[0][1]["status"] == "needs_attention" and api.topic_status == [(1, "failed")]
    assert api.updates[0][1]["files"][0]["key"] == "videos/42/video.mp4"


def test_crash_marks_failed_and_needs_attention():
    api = FakeApi(state([topic(1)]))

    def crash(cmd, **kw):
        raise OSError("disk full")

    with pytest.raises(OSError):
        make(api, {}, None, run=crash)
    assert api.updates == [(42, {"status": "needs_attention", "issues": [{"check": "run", "detail": "OSError: disk full"}]})]
    assert api.topic_status == [(1, "failed")]


def _maker_with_steps(maker):
    printed = io.StringIO()  # filled before the run: redirecting stdout during it would also catch the reader thread's printing
    with contextlib.redirect_stdout(printed):
        calllog.step("Script: writing (writer model)")
        print("an ordinary line")
        calllog.step("Long video: rendering 7 sections")

    def run(cmd, **kw):
        if cmd[0] != "aws":
            kw["stdout"].write(printed.getvalue())
        return maker(cmd, **kw)
    return run


def test_each_step_is_sent_to_the_dashboard_and_the_log_is_still_printed(capfd):
    api = FakeApi(state([topic(1)]))
    make(api, {}, None, run=_maker_with_steps(Maker()))
    assert [f["metadata"] for _, f in api.updates[:-1]] == [
        {"title": "Topic 1", "progress": "Script: writing (writer model)"},
        {"title": "Topic 1", "progress": "Long video: rendering 7 sections"}]
    assert api.updates[-1][1]["metadata"]["title"] == "T" and "progress" not in api.updates[-1][1]["metadata"]
    assert "an ordinary line" in capfd.readouterr().out


def test_a_dashboard_that_drops_out_during_a_step_does_not_stop_the_video():
    api = FakeApi(state([topic(1)]))
    keep = api.update_video

    def update(video_id, **fields):
        if "status" not in fields:
            raise RuntimeError("dashboard API: 503")
        keep(video_id, **fields)

    api.update_video = update
    make(api, {}, None, run=_maker_with_steps(Maker()))
    assert api.updates[0][1]["status"] == "awaiting_approval"


def test_notes_file_has_learned_notes_and_topic_note():
    maker = Maker()
    api = FakeApi(state([topic(1, note="Focus on the border")], notes="Titles: short"))
    make(api, {}, None, run=maker)
    assert "Titles: short" in maker.notes_seen and "Focus on the border" in maker.notes_seen


def test_upload_failure_keeps_results_and_flags_media_issue():
    maker = Maker()
    maker.fail_upload = "script.json"
    api = FakeApi(state([topic(1)]))
    make(api, S3, None, run=maker)
    fields = api.updates[0][1]
    assert fields["status"] == "needs_attention" and api.topic_status == [(1, "failed")]
    assert {"check": "media", "detail": "upload failed: script.json"} in fields["issues"]
    assert [f["key"] for f in fields["files"]] == ["videos/42/video.mp4", "videos/42/metadata.json", ""]
    assert fields["slug"] == "topic-1" and fields["script"] == {"title": "T"} and fields["metadata"]["title"] == "T"
    assert fields["ai_calls"] == 3 and "minutes" in fields


def test_estimate_is_six_calls_when_a_run_left_no_metadata(tmp_path):
    # changed with Step 3: a run now makes up to 6 AI calls (plan, script, retry, edit, facts, policy)
    def maker(cmd, **kw):
        package = Path(cmd[cmd.index("--out") + 1]) / slugify(cmd[-1])
        package.mkdir(parents=True, exist_ok=True)
        (package / "issues.json").write_text(json.dumps([{"check": "claims", "detail": "x"}]))
        return SimpleNamespace(returncode=1)

    _, calls, _ = run_maker(topic(1), tmp_path / "n.txt", tmp_path / "out", maker)
    assert calls == 12  # two attempts of 6; a third would pass the cap of 12


def test_an_explainer_reports_only_what_its_own_run_used():
    from datetime import datetime, timedelta, timezone

    from autopilot import usage
    usage.count("voice", datetime.now(timezone.utc) - timedelta(minutes=5))  # left in the shared cache by another run
    api, maker = FakeApi(state([topic(1)])), Maker()

    def run(cmd, **kw):
        if cmd[0] != "aws":
            usage.count("voice")
        return maker(cmd, **kw)
    make(api, S3, 1, run)
    run_id, counts = api.used_calls[-1]
    assert run_id == 42 and [c["used"] for c in counts if c["label"] == "Voice requests"] == [1]


def test_a_count_that_cannot_be_sent_does_not_stop_the_video():
    api = FakeApi(state([topic(1)]))

    def used(run, usage):
        raise RuntimeError("dashboard API /api/engine: 403")
    api.used = used
    make(api, S3, 1, Maker())
    assert api.updates[-1][1]["status"] == "awaiting_approval"


def test_the_count_is_sent_under_the_persons_name():
    import httpx

    from autopilot.engine.api import Api
    seen = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200, json={})))
    Api("https://d.example", "t", client, person="raiyan").used(42, [])
    Api("https://d.example", "t", client).used(42, [])
    assert seen[0].url.path == "/api/engine" and json.loads(seen[0].content) == {"run": 42, "usage": []}
    assert seen[0].headers["X-Person"] == "raiyan" and "X-Person" not in seen[1].headers


def test_an_explainer_says_every_minute_that_it_is_alive(monkeypatch):
    import threading

    from autopilot.engine import make as m
    monkeypatch.setattr(m, "SIGNAL_EVERY", 0.01)
    api, maker, several = FakeApi(state([topic(1)])), Maker(), threading.Event()
    api.used = lambda run_id, counts: api.used_calls.append(run_id) or (len(api.used_calls) > 3 and several.set())

    def run(cmd, **kw):  # one long step that prints nothing
        assert several.wait(5)
        return maker(cmd, **kw)
    make(api, S3, 1, run)
    assert set(api.used_calls) == {42}
    assert not [x for x in threading.enumerate() if x.name == "signal"]  # it ends with the video
