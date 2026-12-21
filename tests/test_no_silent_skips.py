"""Nothing is skipped quietly: a skip or fallback is logged as "degraded", and the steps that cannot be skipped stop the run."""
import json

import pytest
from PIL import Image

import autopilot.__main__ as cli
import autopilot.pipeline as pipeline
from autopilot import calllog, relevance
from autopilot.judge import PictureJudge
from autopilot.models import Clip
from autopilot.pipeline import _Footage, _judge_shots, render_package
from test_picture_judge import JudgeLLM, Pool, SAID, _pics, _shots
from test_pictures import _script, _stub_render
from test_pipeline import FakeVoice


def kinds():
    return [d["kind"] for d in calllog.LOG.degraded()]


def test_degrade_prints_lists_and_clears(capsys):
    calllog.degrade("x", "something weaker")
    assert "DEGRADED (x): something weaker" in capsys.readouterr().out
    (row,) = calllog.LOG.degraded()
    assert row["kind"] == "x" and row["detail"] == "something weaker" and row["time"]
    calllog.LOG.clear()
    assert calllog.LOG.degraded() == []


def test_metadata_lists_what_degraded(tmp_path, monkeypatch):
    _stub_render(monkeypatch, [])
    calllog.degrade("music", "no music")
    render_package(tmp_path / "out", _script(), [], FakeVoice(), lambda *a: None, find_image=Pool(tmp_path / "p", 80), cache_dir=tmp_path / "c")
    meta = json.loads((tmp_path / "out" / "metadata.json").read_text(encoding="utf-8"))
    assert meta["degraded"][0]["kind"] == "music" and all({"kind", "detail", "time"} <= d.keys() for d in meta["degraded"])


def test_a_judge_that_stopped_still_replaces_a_rejected_picture(tmp_path):
    made = _pics(tmp_path / "ai", 1)
    footage = _Footage(Pool(tmp_path / "pics", 8), find_ai=lambda q, w, used: Clip(made[0], "u", "ai", 5.0, frozenset(w)))
    shots = _shots(footage, SAID)
    judge = PictureJudge(JudgeLLM(fail_at=2, why="Gemini request failed with status 429: the daily quota is used up"), wait=lambda s: None)
    out = _judge_shots(footage, shots, judge, "T")  # the check works, the choose call ends the judge
    assert judge.skipped and out[1].clip == made[0] and judge.stats["replaced"] == 1


def test_rejected_pictures_that_nothing_can_replace_are_reported(tmp_path):
    footage = _Footage(Pool(tmp_path / "pics", 4))  # no fresh pictures, no AI, nothing accepted to repeat
    shots = _shots(footage, ["wrong one.", "wrong two.", "wrong three.", "wrong four."])
    _judge_shots(footage, shots, PictureJudge(JudgeLLM(best=None)), "T")
    assert any("could not be replaced" in d["detail"] for d in calllog.LOG.degraded())


def test_the_reels_have_their_own_call_budget():
    judge = PictureJudge(JudgeLLM(), max_calls=1)
    reels = judge.scoped("reels", 1)
    items = [{"description": "d", "said": "s", "jpeg": b"x"}]
    assert judge.check("T", items) == [4] and reels.check("T", items) == [4]  # one call each, neither starved
    assert judge.calls == 1 and reels.calls == 1 and judge.summary()["calls"] == 2
    judge.check("T", items)  # the long video's limit is reached, said once
    judge.check("T", items)
    assert sum("reached its limit" in d["detail"] for d in calllog.LOG.degraded()) == 1


def test_a_failed_batch_is_asked_again_and_leftovers_are_counted():
    judge = PictureJudge(JudgeLLM(fail_at=1), batch=2, wait=lambda s: None, say=lambda s: None)
    judge.llm.fail_at = None
    first = {"n": 0}
    real = judge.llm.complete_images

    def flaky(prompt, jpegs):
        first["n"] += 1
        if first["n"] == 1:
            raise RuntimeError("503")
        return real(prompt, jpegs)

    judge.llm.complete_images = flaky
    items = [{"description": "d", "said": "s", "jpeg": b"x"}] * 2
    assert judge.check("T", items) == [4, 4] and first["n"] == 2 and judge.unjudged == 0
    dead = PictureJudge(JudgeLLM(fail_at=1), say=lambda s: None)
    assert dead.check("T", items) == [None, None] and dead.unjudged == 2
    assert any("2 of 2 pictures unjudged" in d["detail"] for d in calllog.LOG.degraded())


def test_no_judge_model_after_a_second_try_stops_the_run(monkeypatch):
    waits, answers = [], iter([[False], [False]])
    monkeypatch.setattr(cli, "check_models", lambda models, **k: next(answers))
    assert cli._make_judge("k", ["m"], {}, retry_wait=20, sleep=waits.append) is None and waits == [20]
    answers = iter([[False], [True]])
    monkeypatch.setattr(cli, "check_models", lambda models, **k: next(answers))
    assert cli._make_judge("k", ["m"], {}, retry_wait=20, sleep=waits.append) is not None


def test_build_kit_stops_without_a_judge_or_without_clip(monkeypatch, fake_kit):
    from autopilot.profile import load_profile

    profile = load_profile(None)
    env = {"GEMINI_API_KEY": "k"}
    monkeypatch.setattr(cli, "_make_judge", lambda *a, **k: None)
    with pytest.raises(cli.RunStopped, match="picture judge"):
        cli.build_kit(profile, env)
    monkeypatch.setattr(relevance, "status", lambda: {"available": False, "reason": "no internet"})
    with pytest.raises(cli.RunStopped, match="CLIP"):
        cli.build_kit(profile, env)


def test_a_run_with_no_judge_fails_with_issues_and_a_run_log(monkeypatch, tmp_path, fake_kit):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(cli, "_make_judge", lambda *a, **k: None)
    assert cli.main(["topic", "--out", str(tmp_path / "out")]) == 1
    folder = tmp_path / "out" / "topic"
    assert "RunStopped" in (folder / "issues.json").read_text(encoding="utf-8") and (folder / "run_log.txt").is_file()


def test_a_rerender_builds_the_judge_directs_missing_shots_and_writes_reels(monkeypatch, tmp_path, fake_kit):
    script = _script()
    for s in script.sections:
        s.shots = []
    src = tmp_path / "old"
    (src / "sources").mkdir(parents=True)
    (src / "script.json").write_text(json.dumps(script.to_dict()), encoding="utf-8")
    (src / "avoid.json").write_text(json.dumps({"x y": ["lemon"]}), encoding="utf-8")
    seen = {}
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(cli, "_direct_sections", lambda s, llm, avoid, missing_only=False: seen.update(director=missing_only, avoid=dict(avoid)) or (1, 1))
    monkeypatch.setattr(cli, "_write_reels", lambda *a: [])
    monkeypatch.setattr(cli, "render_package", lambda out_dir, *a, **k: seen.update(kw=k, out=out_dir) or [])
    assert cli.main(["new topic", "--from-package", str(src), "--out", str(tmp_path / "out"), "--cache", str(tmp_path / "cache")]) == 0
    assert fake_kit["judge_made"] and seen["kw"]["judge"] is fake_kit["judge"] and seen["kw"]["reels_future"] is not None
    assert seen["director"] is True and seen["avoid"] == {"x y": ["lemon"]} and seen["kw"]["avoid"] == {"x y": ["lemon"]}
    assert (tmp_path / "out" / "new-topic" / "run_log.txt").is_file()


def test_a_failed_rerender_writes_issues_like_a_run(monkeypatch, tmp_path, fake_kit):
    src = tmp_path / "old"
    (src / "sources").mkdir(parents=True)
    (src / "script.json").write_text(json.dumps(_script().to_dict()), encoding="utf-8")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(cli, "render_package", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert cli.main(["t", "--from-package", str(src), "--out", str(tmp_path / "out")]) == 1
    assert "boom" in (tmp_path / "out" / "t" / "issues.json").read_text(encoding="utf-8")


def test_the_director_result_is_saved_with_avoid_terms(tmp_path):
    script = _script()
    pipeline.save_directed(tmp_path / "o", script, {"a b": ["c"]})
    assert pipeline.load_avoid(tmp_path / "o") == {"a b": ["c"]} and (tmp_path / "o" / "script.json").is_file()
    assert pipeline.load_avoid(tmp_path / "none") == {}


def test_the_ai_finder_rests_then_asks_again_and_says_when_capped(tmp_path, monkeypatch):
    from autopilot import aiimage

    now, calls = [0.0], []
    img = tmp_path / "i.jpg"
    Image.new("RGB", (8, 8)).save(img)
    results = iter([None, None, img, img])
    monkeypatch.setattr(aiimage, "generate", lambda *a: calls.append(a[0]) or next(results))
    find = cli.ai_finder({"CLOUDFLARE_ACCOUNT_ID": "a", "CLOUDFLARE_AI_TOKEN": "t"}, tmp_path, None, limit=1, pause=60, clock=lambda: now[0])
    assert [find("a"), find("b"), find("c")] == [None] * 3 and calls == ["a", "b"] and "ai_pictures" in kinds()
    now[0] = 61
    assert find("d") is not None and calls[-1] == "d"
    assert find("e") is None and "the limit of 1" in calllog.LOG.degraded()[-1]["detail"]


def test_search_errors_are_counted_by_source_and_reported():
    calllog.source_error("openverse")
    calllog.source_error("openverse")
    calllog.source_error("met museum")
    calllog.LOG.report_source_errors()
    assert "met museum 1, openverse 2" in calllog.LOG.degraded()[-1]["detail"]
    calllog.LOG.report_source_errors()
    assert len(calllog.LOG.degraded()) == 1


def test_research_edit_and_director_skips_are_degraded():
    from autopilot.judge import direct_pictures
    from autopilot.research import research_plan
    from autopilot.script import edit_script
    from test_script import FakeLLM, SOURCES  # noqa: F401

    assert research_plan("t", "p", FakeLLM(["[]"])) == [] and "research_plan" in kinds()
    direct_pictures("T", [(["a."], ["x"])], FakeLLM(["nope", "nope"]))
    assert "director" in kinds()


def test_the_end_summary_lists_degraded_and_saves_qa_notes(tmp_path, capsys, monkeypatch):
    out = tmp_path / "o"
    out.mkdir()
    (out / "metadata.json").write_text("{}", encoding="utf-8")
    calllog.degrade("music", "no music")
    cli._save_late_notes(out, [])
    cli._print_degraded()
    meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert meta["degraded"][0]["kind"] == "music" and meta["qa"] == []
    assert "Degraded: 1 place" in capsys.readouterr().out
    calllog.LOG.clear()
    cli._print_degraded()
    assert "Degraded: none" in capsys.readouterr().out


def test_cloudflare_daily_allocation_stops_ai_pictures_for_the_run(tmp_path):
    import httpx
    from autopilot import aiimage, calllog

    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, json={"errors": [{"code": 4006, "message": "AiError: you have used up your daily free allocation of 10,000 neurons"}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    calllog.LOG.clear()
    try:
        assert aiimage.generate("a stone arch", tmp_path, client, "acc", "tok") is None
        assert aiimage.generate("a stone wall", tmp_path, client, "acc", "tok") is None
        assert len(calls) == 1  # not asked again once the day's allocation is gone
        assert [d["kind"] for d in calllog.LOG.degraded()] == ["ai_pictures"]
    finally:
        aiimage.USED_UP.clear()


def test_openverse_throttling_turns_it_off_for_the_run(tmp_path):
    import httpx
    from autopilot import archives, calllog

    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, json={"detail": "Request was throttled. Expected available in 76657 seconds."})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    calllog.LOG.clear()
    try:
        assert archives.openverse_search("roman harbor", tmp_path, client) == []
        assert archives.openverse_search("roman arch", tmp_path, client) == []
        assert len(calls) == 1
        assert [d["kind"] for d in calllog.LOG.degraded()] == ["photo_search"]
    finally:
        archives.OPENVERSE_OFF.clear()


def test_a_clip_that_fades_in_from_black_starts_after_the_black(tmp_path):
    import subprocess
    from autopilot.checks import ffmpeg_exe
    from autopilot.pipeline import _lead_black

    clip = tmp_path / "fade.mp4"
    subprocess.run([ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=160x90:d=1.5", "-f", "lavfi",
                    "-i", "color=red:s=160x90:d=1.5", "-filter_complex", "[0][1]concat=n=2:v=1", str(clip)], check=True)
    assert 1.4 <= _lead_black(clip) <= 1.7
    assert _lead_black(tmp_path / "missing.mp4") == 0.0


def test_loudness_reaches_the_target_when_the_limiter_takes_most_of_each_raise(tmp_path, monkeypatch):
    import types
    import autopilot.pipeline as p

    state = {"gain": 0.0}
    monkeypatch.setattr(p, "ffmpeg_exe", lambda: "ffmpeg")

    def run(cmd, **kw):  # the level chain: the gain is in the filter text
        state["gain"] = float(cmd[cmd.index("-af") + 1].split("volume=")[1].split("dB")[0])
        return types.SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(p.subprocess, "run", run)
    calls = iter([(-15.1, -1.5)])
    monkeypatch.setattr(p, "measure_loudness", lambda path: next(calls, None) or (-22.0 + 0.35 * (state["gain"] + 6), -3.6))
    p.calllog.LOG.clear()
    p.normalize_loudness(tmp_path / "in.wav", tmp_path / "out.wav")
    assert abs(-22.0 + 0.35 * (state["gain"] + 6) + 14.0) <= p.LEVEL_CLOSE
    assert p.calllog.LOG.degraded() == []


def test_a_short_openverse_throttle_does_not_turn_it_off(tmp_path):
    import httpx
    from autopilot import archives

    client = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(429, json={"detail": "Request was throttled. Expected available in 3 seconds."})))
    assert archives.openverse_search("roman harbor", tmp_path, client) == []
    assert not archives.OPENVERSE_OFF.is_set()


def test_openverse_signs_in_once_and_sends_the_token(tmp_path, monkeypatch):
    import httpx
    from autopilot import archives

    monkeypatch.setenv("OPENVERSE_CLIENT_ID", "id")
    monkeypatch.setenv("OPENVERSE_CLIENT_SECRET", "secret")
    monkeypatch.setattr(archives, "_TOKEN", {"value": None, "until": 0.0, "failed": False})
    seen = []

    def handler(request):
        if request.url.path.endswith("/token/"):
            seen.append("token")
            return httpx.Response(200, json={"access_token": "abc", "expires_in": 43200})
        seen.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"results": []})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    archives.openverse_search("roman harbor", tmp_path, client)
    archives.openverse_search("roman arch", tmp_path, client)
    assert seen == ["token", "Bearer abc", "Bearer abc"]


def test_openverse_searches_anonymously_when_sign_in_fails(tmp_path, monkeypatch):
    import httpx
    from autopilot import archives, calllog

    monkeypatch.setenv("OPENVERSE_CLIENT_ID", "id")
    monkeypatch.setenv("OPENVERSE_CLIENT_SECRET", "wrong")
    monkeypatch.setattr(archives, "_TOKEN", {"value": None, "until": 0.0, "failed": False})
    headers = []

    def handler(request):
        if request.url.path.endswith("/token/"):
            return httpx.Response(401, json={"error": "invalid_client"})
        headers.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"results": []})

    calllog.LOG.clear()
    archives.openverse_search("roman harbor", tmp_path, httpx.Client(transport=httpx.MockTransport(handler)))
    assert headers == [None]
    assert [d["kind"] for d in calllog.LOG.degraded()] == ["photo_search"]
