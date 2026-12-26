"""The shows engine on GitHub's computers (sitcom/cloud.py), against a stand-in dashboard and storage."""
import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from autopilot.sitcom import cloud


def ago(**k):
    return (datetime.now(timezone.utc) - timedelta(**k)).isoformat()


class FakeDash:
    """Keeps episodes and shows the way the dashboard does, as far as the engine can tell."""
    on = True

    def __init__(self, episodes=(), shows=()):
        self.eps = {e["id"]: {"updated_at": ago(minutes=1), **e} for e in episodes}
        self.shows = {s["slug"]: s for s in shows}
        self.reports, self.calls = [], []

    def _call(self, path, body=None, timeout=15):
        self.calls.append((path, body))
        if path == "/api/shows":
            return {"shows": [dict(s) for s in self.shows.values()]}
        if path == "/api/episodes":
            return {"episodes": self.episodes()}
        if path.startswith("/api/episodes/"):
            return dict(self.eps[path.rsplit("/", 1)[1]])
        if path.startswith("/api/shows/") and body:
            self.shows.setdefault(path.split("/")[3], {"slug": path.split("/")[3]}).update(body)
        return {}

    def episodes(self):
        return [dict(e) for e in self.eps.values()]

    def report(self, run_id, **f):
        f = {k: v for k, v in f.items() if v is not None}
        self.reports.append((run_id, f))
        e = self.eps.setdefault(run_id, {"id": run_id, "updated_at": ago(minutes=0)})
        if f.pop("rerun_taken", None):
            e["rerun"] = 0
        if f.pop("resume_taken", None):
            e["resume"] = 0
        e.update({k: v for k, v in f.items() if k in ("status", "detail", "stage", "episode_file", "video_key")})
        return {"ok": True}


class FakeStorage:
    on = True

    def __init__(self, root: Path):
        self.root, self.fetched, self.saved, self.sent = root, [], [], []

    def fetch(self, key, dest):
        self.fetched.append(key)
        dest.mkdir(parents=True, exist_ok=True)
        for f in (self.root / key).rglob("*") if (self.root / key).exists() else []:
            if f.is_file():
                to = dest / f.relative_to(self.root / key)
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(f.read_bytes())

    def save(self, folder, key, changed_only=False):
        self.saved.append(key)

    def put(self, file, key):
        self.sent.append(key)


def ok(cmd, **k):
    if "-movflags" in cmd:
        Path(cmd[-1]).write_bytes(b"mp4")
    return subprocess.CompletedProcess(cmd, 0)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("YOUTUBE_CHANNELS", raising=False)
    show = tmp_path / "series" / "bangla-comedy"
    (show / "episodes").mkdir(parents=True)
    (show / "bible.md").write_text("# b", encoding="utf-8")
    (show / "episodes" / "ep01.json").write_text('{"title": "T"}', encoding="utf-8")
    return tmp_path


def engine(world, dash, act=lambda path, out: 0, **k):
    ran = []

    class R:
        def __init__(self, path, out):
            self.path, self.out = path, out

        def main(self):
            ran.append((self.path.as_posix(), self.out.as_posix()))
            return act(self.path, self.out)
    e = cloud.Engine(dash, FakeStorage(world / "bucket"), k.pop("clock", cloud.Clock()), runner=lambda p, o, d, s, c: R(p, o), run=ok, **k)
    e.ran = ran
    return e


def test_continue_picks_up_the_stored_run_and_delivers_the_video(world):
    stored = world / "bucket/shows/out/story-1"
    stored.mkdir(parents=True)
    (stored / "episode.json").write_text("{}", encoding="utf-8")
    dash = FakeDash([{"id": "story-1", "status": "stopped", "resume": 1, "episode_file": "out/story-1/episode.json"}])
    e = engine(world, dash)
    assert e.main() == 0
    assert e.ran == [("out/story-1/episode.json", "out/story-1")]
    key = dash.eps["story-1"]["video_key"]
    assert re.fullmatch(r"episodes/story-1/episode-[0-9a-f]{8}\.mp4", key) and e.storage.sent == [key]
    assert dash.eps["story-1"]["status"] == "awaiting_approval"
    assert "shows/out/story-1" in e.storage.saved


def test_a_long_wait_parks_the_run_and_it_is_not_tried_again_in_the_same_job(world):
    clock = cloud.Clock()
    dash = FakeDash([{"id": "ep01-v9", "status": "waiting", "episode_file": "series/bangla-comedy/episodes/ep01.json"}])
    e = engine(world, dash, act=lambda p, o: clock.sleep(1200), clock=clock)
    assert e.main() == 0
    assert len(e.ran) == 1 and dash.eps["ep01-v9"]["status"] == "waiting" and "14:00" in dash.eps["ep01-v9"]["detail"]
    assert "shows/out/ep01-v9" in e.storage.saved and e.storage.sent == []


def test_short_waits_are_waited_out_unless_time_runs_out():
    t, slept = [0.0], []
    clock = cloud.Clock(1, now=lambda: t[0], sleep=slept.append)
    clock.sleep(300)
    assert slept == [300]
    t[0] = 3500
    with pytest.raises(cloud.Paused, match="time ran out"):
        clock.sleep(300)


def test_start_over_runs_under_a_new_name_with_its_own_script(world):
    dash = FakeDash([{"id": "ep01-v4", "status": "approved", "rerun": 1, "episode_file": "series/bangla-comedy/episodes/ep01.json"},
                     {"id": "ep01-v4-r2", "status": "approved"}])
    e = engine(world, dash)
    assert e.main() == 0
    assert e.ran == [("out/ep01-v4-r3/episode.json", "out/ep01-v4-r3")]
    assert dash.eps["ep01-v4"]["status"] == "approved" and dash.eps["ep01-v4"]["rerun"] == 0


@pytest.mark.parametrize("path", ["../secret.json", "series/../../x.json", "/etc/passwd", "out/gone/episode.json"])
def test_start_over_refuses_a_script_that_is_not_ours_or_not_there(world, path):
    (world.parent / "secret.json").write_text("{}", encoding="utf-8")
    dash = FakeDash([{"id": "a", "status": "stopped", "rerun": 1, "episode_file": path}])
    e = engine(world, dash)
    assert e.main() == 1 and e.ran == [] and dash.eps["a"]["status"] == "failed"


def test_a_cut_off_run_is_marked_stopped_and_a_busy_one_is_left_alone(world):
    dash = FakeDash([{"id": "dead", "status": "running", "updated_at": ago(hours=3)}, {"id": "busy", "status": "running"}])
    e = engine(world, dash)
    assert e.main() == 0
    assert dash.eps["dead"]["status"] == "stopped" and dash.eps["busy"]["status"] == "running" and e.ran == []


def test_a_new_story_goes_through_the_writers_room_and_only_continue_signs_it_off(world, monkeypatch):
    asked = []
    monkeypatch.setattr(cloud.pc, "story", lambda dash, run_id, run, runner, resume: asked.append((run_id, resume)) or 1)
    dash = FakeDash([{"id": "new", "status": "queued", "brief": "b"}, {"id": "parked", "status": "waiting", "brief": "b"},
                     {"id": "held", "status": "stopped", "resume": 1, "brief": "b"}])
    engine(world, dash).main()
    assert asked == [("new", False), ("parked", False), ("held", True)]


def test_one_broken_run_does_not_stop_the_next_and_its_words_stay_out_of_the_log(world, capsys):
    def act(path, out):
        if out.name == "a":
            raise ValueError("a line from the script")
        return 0
    f = "series/bangla-comedy/episodes/ep01.json"
    dash = FakeDash([{"id": "a", "status": "waiting", "episode_file": f}, {"id": "b", "status": "waiting", "episode_file": f}])
    assert engine(world, dash, act=act).main() == 1
    assert dash.eps["a"]["status"] == "failed" and dash.eps["b"]["status"] == "awaiting_approval"
    assert "a line from the script" not in capsys.readouterr().out


def test_without_claude_nothing_is_picked_up(world):
    dash = FakeDash([{"id": "a", "status": "queued", "brief": "b"}])
    e = engine(world, dash, claude=False)
    assert e.main() == 1 and dash.reports == []


def test_a_show_waiting_for_paint_is_parked(world, monkeypatch):
    def build(dash, slug, sleep):
        sleep(3600)
    monkeypatch.setattr(cloud.pc, "build_show", build)
    dash = FakeDash(shows=[{"slug": "night-bus", "status": "queued"}])
    e = engine(world, dash)
    assert e.main() == 0 and "continues by itself" in dash.shows["night-bus"]["detail"]


def test_check_says_whether_anything_waits_and_an_unreachable_dashboard_is_an_error(monkeypatch):
    monkeypatch.delenv("YOUTUBE_CHANNELS", raising=False)
    assert cloud.check(FakeDash([{"id": "a", "status": "approved"}], [{"slug": "ok-show", "status": "ready"}])) is False
    assert cloud.check(FakeDash([{"id": "a", "status": "queued"}])) is True

    class Down(FakeDash):
        def _call(self, *a, **k):
            return None
    with pytest.raises(ConnectionError):
        cloud.check(Down())


def test_a_named_persons_run_leaves_posting_alone_and_counts_its_own_allowance(world, monkeypatch):
    monkeypatch.setenv("YOUTUBE_CHANNELS", "{}")
    dash = FakeDash([{"id": "a", "status": "approved"}])
    assert cloud.check(dash, "rai") is False and cloud.check(dash) is True  # posting is the owner's run, so nothing goes up twice
    e = engine(world, dash, person="rai")
    e.post = lambda: pytest.fail("posted twice")
    assert e.main() == 0
    assert "shows/usage-rai" in e.storage.fetched and "shows/usage" not in e.storage.fetched


def test_a_person_without_keys_is_skipped_quietly(monkeypatch, capsys):
    monkeypatch.setenv("DASHBOARD_PERSON", "rai")
    monkeypatch.setenv("KEYS_READY", "false")
    monkeypatch.setattr(cloud.pc, "Dashboard", lambda: FakeDash([{"id": "a", "status": "queued"}]))
    assert cloud.main(["check"]) == 0 and "work=false" in capsys.readouterr().out


@pytest.mark.parametrize("answer, work", [({}, "false"), ({"runner": ""}, "false"), ({"runner": "invite:Rai"}, "true")])
def test_a_dashboard_that_does_not_know_the_person_gives_them_no_work(monkeypatch, capsys, answer, work):
    """An older dashboard ignores the name and hands over the owner's work, which would then run twice."""
    class Dash(FakeDash):
        def _call(self, path, body=None, timeout=15):
            got = super()._call(path, body, timeout)
            return {**got, **answer} if path == "/api/episodes" else got
    monkeypatch.setenv("DASHBOARD_PERSON", "rai")
    monkeypatch.setattr(cloud.pc, "Dashboard", lambda: Dash([{"id": "a", "status": "queued"}]))
    assert cloud.main(["check"]) == 0 and f"work={work}" in capsys.readouterr().out


def test_the_dashboard_is_told_whose_run_it_is(monkeypatch):
    import io
    monkeypatch.setenv("DASHBOARD_PERSON", "rai")
    seen = []
    cloud.pc.Dashboard("https://d.example", "t", opener=lambda req, timeout: seen.append(req) or io.BytesIO(b"{}"))._call("/api/episodes")
    assert seen[0].get_header("X-person") == "rai"


def test_two_runs_at_once_never_put_back_each_others_old_files(world):
    env, seen = dict.fromkeys(cloud.S3_KEYS, "x"), []
    s = cloud.Storage(env, lambda cmd, **k: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
    s.fetch("shows/series", Path("series"))
    seen.clear()
    s.save(Path("series"), "shows/series", changed_only=True)
    assert seen == []  # nothing changed here, so nothing is sent
    (world / "series/bangla-comedy/places").mkdir()
    (world / "series/bangla-comedy/places/cafe.jpg").write_bytes(b"new")
    s.save(Path("series"), "shows/series", changed_only=True)
    cmd = seen[0]
    assert [cmd[i + 1] for i, a in enumerate(cmd) if a == "--include"] == ["bangla-comedy/places/cafe.jpg"]
    assert cmd.index("*.running") > cmd.index("--include") and "*.part.*" in cmd  # the last word wins: half-written files never go up


def test_personal_keys_in_the_workflows_always_name_a_person():
    """A key without a name would let one person's work run on the other's account."""
    root = Path(__file__).parents[1] / ".github/workflows"
    for name in ("shows-engine.yml", "engine-make.yml"):
        text = (root / name).read_text(encoding="utf-8")
        for key in ("CLAUDE_CODE_OAUTH_TOKEN", "GEMINI_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_AI_TOKEN"):
            assert f"secrets.{key}" not in text, (name, key)


def test_storage_keeps_keys_off_the_command_line_and_errors_quiet():
    env = {"S3_ENDPOINT": "https://s3.example", "S3_BUCKET": "bkt", "S3_REGION": "r", "S3_ACCESS_KEY_ID": "KID", "S3_SECRET_ACCESS_KEY": "SECRET"}
    seen = []

    def run(cmd, env, **k):
        seen.append(cmd)
        assert env["AWS_SECRET_ACCESS_KEY"] == "SECRET"
        return subprocess.CompletedProcess(cmd, 1, "", "bkt KID a-file-name")
    with pytest.raises(cloud.StorageError) as e:
        cloud.Storage(env, run).put(Path("x.mp4"), "episodes/a/episode.mp4")
    assert "SECRET" not in " ".join(seen[0]) and "KID" not in " ".join(seen[0]) and "bkt" not in str(e.value)
    assert not cloud.Storage({}, run).on


def test_the_real_runner_parks_a_step_that_outlives_the_job(world):
    t = [0.0]
    clock = cloud.Clock(1, now=lambda: t[0])
    out = world / "out" / "x"
    out.mkdir(parents=True)
    r = cloud.make_runner(world / "series/bangla-comedy/episodes/ep01.json", out, FakeDash(), Path("series/bangla-comedy"), clock)
    assert r.run(["json.tool", "--help"])[0] == 0
    t[0] = 3600
    with pytest.raises(cloud.Paused):
        r.run(["timeit", "-n", "1", "-r", "1", "import time; time.sleep(20)"])


@pytest.mark.parametrize("who, room", [("Nabila", True), ("Tahsin", False)])
def test_continue_sends_a_script_the_show_cannot_draw_back_to_the_writers(world, monkeypatch, who, room):
    script = {"title": "t", "scenes": [{"place": "bedroom", "lines": [{"who": who, "text": "x"}]}]}
    for f in ("out/s1/episode.json", "out/s1/room/script.json"):
        Path(f).parent.mkdir(parents=True, exist_ok=True)
        Path(f).write_text(json.dumps(script), encoding="utf-8")
    show = Path("series/bangla-comedy")
    (show / "places").mkdir(parents=True, exist_ok=True)
    (show / "places" / "bedroom.jpg").write_bytes(b"x")
    (show / "cast.json").write_text(json.dumps({"characters": {"tahsin": {"aliases": ["Tahsin"], "voice": "Puck"}}}), encoding="utf-8")
    asked = []
    monkeypatch.setattr(cloud.pc, "story", lambda dash, run_id, run, runner, resume: asked.append(run_id) or 1)
    dash = FakeDash([{"id": "s1", "status": "stopped", "resume": 1, "brief": "b", "series": "bangla-comedy", "episode_file": "out/s1/episode.json"}])
    engine(world, dash).main()
    assert (asked == ["s1"]) is room


def test_a_new_script_written_on_continue_still_waits_for_its_own_sign_off(world, monkeypatch):
    from autopilot.sitcom import dashboard as pc
    monkeypatch.setattr(pc, "playable", lambda script, show: False)
    room = Path("out/s2/room")
    room.mkdir(parents=True)
    (room / "script.json").write_text('{"title": "old"}', encoding="utf-8")

    def write(args, **kw):
        (room / "script.json").write_text(json.dumps({"title": "new", "flags": ["religion"], "scenes": []}), encoding="utf-8")
        return subprocess.CompletedProcess(args, 0)
    dash = FakeDash([{"id": "s2", "status": "stopped", "brief": "b"}])
    assert pc.story(dash, "s2", run=write, runner=object(), resume=True) == 1
    assert dash.eps["s2"]["status"] == "stopped" and "sign-off" in dash.eps["s2"]["detail"]


def test_a_script_check_that_keeps_failing_says_it_stopped(tmp_path):
    from autopilot.sitcom.run import Runner
    from autopilot.sitcom.dashboard import stage_of
    for tail, tries in (("Traceback: boom", 5), ("KeyError: \"'Nabila' is not in the cast file\"", 1)):
        r = Runner(tmp_path / "e.json", tmp_path, [], sleep=lambda s: None, dashboard=FakeDash())
        said, ran = [], []
        r.run, r.log = (lambda args, t=tail: ran.append(1) or (1, t)), said.append
        assert r.prepare_step() is False
        assert len(ran) == tries and stage_of(said[-1]) == ("logic", "stopped")
