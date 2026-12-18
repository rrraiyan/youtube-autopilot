import io
import json
from pathlib import Path

from autopilot.sitcom import dashboard as d
from autopilot.sitcom.run import Runner


class FakeOpen:
    def __init__(self, reply=None, fail=False):
        self.calls, self.reply, self.fail = [], reply or {}, fail

    def __call__(self, req, timeout):
        if self.fail:
            raise OSError("offline")
        self.calls.append((req.get_method(), req.full_url, json.loads(req.data) if req.data else None,
                           req.headers.get("Authorization")))
        return io.BytesIO(json.dumps(self.reply).encode())


def test_stage_of_reads_runner_lines():
    assert d.stage_of("run started") == ("logic", "running")
    assert d.stage_of("prepare: major story holes left; not voicing (see logic-report.md)") == ("logic", "stopped")
    assert d.stage_of("voices: stopped (attempt 1); waiting 20 min. x") == ("voices", "waiting")
    assert d.stage_of("voices: all lines ready") == ("render", "running")
    assert d.stage_of("voices: cuts keep failing after re-recording; stopping so the allowance is not wasted") == ("voices", "stopped")
    assert d.stage_of("render: FAILED, see the lines above") == ("render", "failed")
    assert d.stage_of("render: episode.mp4 and the reels are ready in out/x") == ("done", "awaiting_approval")
    assert d.stage_of("something else") == (None, None)


def test_off_without_settings_does_nothing():
    fake = FakeOpen()
    assert d.Dashboard("", "", opener=fake).report("ep01", stage="logic") is None
    assert fake.calls == []


def test_report_sends_token_and_drops_empty_fields():
    fake = FakeOpen({"ok": True})
    d.Dashboard("https://dash.example/", "tok", opener=fake).report("ep01", stage="voices", status=None)
    method, url, body, auth = fake.calls[0]
    assert (method, url, body, auth) == ("POST", "https://dash.example/api/episodes/ep01", {"stage": "voices"}, "Bearer tok")


def test_dashboard_offline_never_breaks_a_run():
    assert d.Dashboard("https://dash.example", "tok", opener=FakeOpen(fail=True)).report("ep01", stage="logic") is None


def test_runner_reports_its_log_lines(tmp_path):
    fake = FakeOpen()
    ep = tmp_path / "bangla-comedy" / "episodes" / "ep09.json"
    ep.parent.mkdir(parents=True)
    ep.write_text(json.dumps({"title": "T"}), encoding="utf-8")
    r = Runner(ep, tmp_path / "ep09-v1", [], dashboard=d.Dashboard("https://dash.example", "tok", opener=fake))
    r.out.mkdir()
    (r.out / "logic-report.md").write_text("# report", encoding="utf-8")
    r.log("voices: stopped (attempt 1); waiting 20 min.")
    body = fake.calls[-1][2]
    assert fake.calls[-1][1].endswith("/api/episodes/ep09-v1")
    assert body["stage"] == "voices" and body["status"] == "waiting" and body["logic_report"] == "# report"


def test_watch_starts_a_fresh_run_for_a_rerun(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("out/ep01-v4-r2").mkdir(parents=True)
    fake = FakeOpen({"episodes": [{"id": "ep01-v4-r2", "rerun": 1, "episode_file": "series/x/episodes/ep01.json"},
                                  {"id": "ep02", "rerun": 0, "episode_file": "e2.json"}]})
    started = []
    d.watch(d.Dashboard("https://dash.example", "tok", opener=fake), start=lambda cmd, **k: started.append(cmd), once=True)
    assert len(started) == 1 and started[0][-1] == str(Path("out/ep01-v4-r3"))
    assert any(c[2] and c[2].get("rerun_taken") for c in fake.calls)


class FakeRun:
    def __init__(self, room_out: dict | None, code=0):
        self.room_out, self.code, self.cmds = room_out, code, []

    def __call__(self, cmd, **kw):
        self.cmds.append(cmd)
        if self.room_out is not None:
            room = Path(cmd[cmd.index("--out") + 1])
            (room / "script.json").write_text(json.dumps(self.room_out), encoding="utf-8")
        class R: returncode = self.code
        return R()


class StubRunner:
    ran = False

    def main(self):
        StubRunner.ran = True
        return 0


def test_watch_picks_up_a_new_story(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake = FakeOpen({"episodes": [{"id": "s1", "status": "queued", "brief": "idea", "rerun": 0}]})
    started = []
    d.watch(d.Dashboard("https://dash.example", "tok", opener=fake), start=lambda cmd, **k: started.append(cmd), once=True)
    assert started[0][-2:] == ["story", "s1"]
    assert fake.calls[-1][2]["status"] == "running"


def test_story_writes_then_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake = FakeOpen({"brief": "Abbu vs the landlord"})
    run = FakeRun({"title": "T", "scenes": [], "flags": []})
    assert d.story(d.Dashboard("https://dash.example", "tok", opener=fake), "s1", run=run, runner=StubRunner()) == 0
    assert "--brief" in run.cmds[0] and "Abbu vs the landlord" in run.cmds[0]
    assert StubRunner.ran and Path("out/s1/episode.json").exists()


def test_story_stops_for_sign_off_when_flagged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake = FakeOpen({"brief": "x"})
    run = FakeRun({"title": "T", "scenes": [], "flags": ["religion"]})
    assert d.story(d.Dashboard("https://dash.example", "tok", opener=fake), "s1", run=run, runner=StubRunner()) == 1
    assert fake.calls[-1][2]["status"] == "stopped"


def test_story_reports_a_failed_room(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake = FakeOpen({"brief": "x"})
    assert d.story(d.Dashboard("https://dash.example", "tok", opener=fake), "s1", run=FakeRun(None, code=1)) == 1
    assert fake.calls[-1][2]["status"] == "failed"
