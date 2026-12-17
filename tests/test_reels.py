import json

import httpx
import pytest

from autopilot import hooks, profile as prof
from autopilot.models import Claim, Reel, Script, Section
from autopilot.profile import load_profile
from autopilot.reels import hook_ok, reel_problems, write_reels
from autopilot.timeline import LONG, REEL, Pacing, layout, plan_shots
from autopilot.voice import VoiceSlot
from fakes import FakeLLM
from test_voice_slot import FakeTTS, fake_align

URL = "http://example.com/a"


def script(years="In 1453 the city fell and 3 gates held."):
    section = Section(
        f"{years} Then the siege ended after 53 days.", "city", [Claim("c", URL, "the siege ended")], "Fall", ["a city wall"],
    )
    return Script("Fall of a city", "The fall", "d", ["t"], "FALL", [section] * 6, [])


def reel_dict(n, hook="Why did nobody see it coming?", extra_words=3):
    lines = ["The siege began in 1453."] * 8 + ["The wall held for 53 days."] * 3
    filler = [" ".join(["word"] * 8) + "."] * extra_words
    return {
        "title": f"Part {n} of the fall", "hook": hook, "hook_variants": ["What broke the wall?", "3 gates held, then none."],
        "lines": lines + filler, "shots": ["a city wall"] * 12, "cliffhanger": "Part 2 shows what happened next.",
    }


def answer(count=3, **kw):
    return json.dumps({"reels": [reel_dict(i + 1, **kw) for i in range(count)]})


def test_hook_check_accepts_question_number_and_loop():
    assert hook_ok("Why did nobody see it coming?")
    assert hook_ok("In 1453 a wall fell in one hour")
    assert hook_ok("The wall held, until one gate opened")
    assert hook_ok("The reason the city fell is not the one you know")


def test_hook_check_rejects_flat_and_long_hooks():
    assert not hook_ok("The city was old and large")
    assert not hook_ok("")
    assert not hook_ok("Why " + "very " * 12 + "long")  # 13 words


def test_good_answer_gives_numbered_reels_and_one_call():
    llm = FakeLLM([answer(4)])
    reels = write_reels(script(), "playbook text", llm)
    assert [(r.part, r.of) for r in reels] == [(1, 4), (2, 4), (3, 4), (4, 4)]
    assert llm.calls == 1 and "playbook text" in llm.prompts[0] and "only place your facts" in llm.prompts[0]
    assert reels[0].label() == "Part 1/4" and reels[0].spoken().startswith("Why did nobody see it coming?")


def test_fenced_json_and_bare_list_are_read():
    fenced = "```json\n" + answer(3) + "\n```"
    assert len(write_reels(script(), "p", FakeLLM([fenced]))) == 3
    assert len(write_reels(script(), "p", FakeLLM([json.dumps(json.loads(answer(3))["reels"])]))) == 3


def test_invalid_json_is_asked_again_once_then_gives_up():
    llm = FakeLLM(["not json", answer(3)])
    assert len(write_reels(script(), "p", llm)) == 3 and "rejected because" in llm.prompts[1]
    with pytest.raises(ValueError):
        write_reels(script(), "p", FakeLLM(["not json", "{}"]))


def test_too_few_reels_or_wrong_length_is_invalid():
    s = script()
    reels = [Reel.from_dict(reel_dict(1))] * 2
    assert any("2 reels" in p for p in reel_problems(s, reels))
    short = Reel.from_dict({**reel_dict(1), "lines": ["Only this."]})
    assert any("words" in p for p in reel_problems(s, [short] * 3))
    with pytest.raises(ValueError):
        write_reels(s, "p", FakeLLM([answer(2), answer(2)]))


def test_a_number_the_script_lacks_is_invalid():
    bad = {**reel_dict(1), "lines": reel_dict(1)["lines"] + ["It took 9999 men."]}
    assert any("9999" in p for p in reel_problems(script(), [Reel.from_dict(bad)] * 3))


def test_failing_hook_is_regenerated_once_then_kept_with_a_note():
    flat = "The city was old and large"
    first = json.loads(answer(3))
    first["reels"][1]["hook"] = flat
    better = json.loads(answer(3))
    better["reels"][1]["hook"] = "Who opened the gate?"
    llm = FakeLLM([json.dumps(first), json.dumps(better)])
    reels = write_reels(script(), "p", llm)
    assert llm.calls == 2 and reels[1].hook == "Who opened the gate?" and "reel 2" in llm.prompts[1]
    # still flat after the one regeneration: kept, never a third call
    llm = FakeLLM([json.dumps(first), json.dumps(first)])
    reels = write_reels(script(), "p", llm)
    assert llm.calls == 2 and reels[1].hook == flat and not hook_ok(reels[1].hook)


def test_reels_survive_script_json_round_trip():
    s = script()
    s.reels = write_reels(s, "p", FakeLLM([answer(3)]))
    again = Script.from_dict(json.loads(json.dumps(s.to_dict())))
    assert again.reels == s.reels and again.reels[2].hook_variants[0] == "What broke the wall?"
    old = s.to_dict()
    del old["reels"]
    assert Script.from_dict(old).reels == []  # a package saved before reels existed


def test_all_reels_are_voiced_in_one_call_and_split_back_by_text(tmp_path):
    s = script()
    s.reels = write_reels(s, "p", FakeLLM([answer(4)]))
    from autopilot import timeline as tl

    texts = [tl.split_sentences(r.spoken()) for r in s.reels]
    tts = FakeTTS("gemini-a")
    slot = VoiceSlot([tts], None, align=fake_align())
    out = slot.voice_script(texts, tmp_path, None)
    assert tts.calls == 1 and out.calls == 1  # four reels, one request
    assert "\n\n" in tts.texts[0]  # a blank line between reels is the pause
    assert [len(p) for p in out.paths] == [len(t) for t in texts]  # every sentence back in its own reel


def test_pacing_is_per_output():
    spoken, bounds = layout([[2.5] * 12], [[f"w x y {i}." for i in range(12)]])
    a, b = bounds[0]
    long_shots = plan_shots(spoken, a, b)  # default: the long video's 4 to 8 s
    reel_shots = plan_shots(spoken, a, b, REEL)
    assert all(e - s <= 8.01 for s, e in long_shots) and min(e - s for s, e in long_shots[:-1]) >= 4 - 0.05
    assert all(e - s <= 3.2 for s, e in reel_shots) and len(reel_shots) >= 2 * len(long_shots)
    assert plan_shots(spoken, a, b, Pacing(10, 20)) != long_shots  # a profile's [pacing] changes it


def test_profile_pacing_budget_queries_and_titles(tmp_path, monkeypatch):
    monkeypatch.setattr(prof, "PROFILES", tmp_path)
    d = tmp_path / "x"
    (d / "examples").mkdir(parents=True)
    (d / "profile.toml").write_text(
        '[pacing]\nreel_shot_max = 4.0\n[visuals]\nmax_ai_images = 7\n[listen]\nqueries = ["a b", "c"]\n', encoding="utf-8",
    )
    (d / "playbook.md").write_text("PLAY", encoding="utf-8")
    p = load_profile("x")
    assert p.reel_pacing == Pacing(2.0, 4.0) and p.long_pacing == LONG
    assert (p.max_ai_images, p.max_ai_reel_images, p.queries) == (7, 20, ["a b", "c"])
    assert "Titles that performed" not in p.brief()


def test_brief_shows_mined_titles_best_first_and_trimmed(tmp_path, monkeypatch):
    monkeypatch.setattr(prof, "PROFILES", tmp_path)
    d = tmp_path / "x"
    (d / "examples").mkdir(parents=True)
    (d / "profile.toml").write_text("", encoding="utf-8")
    (d / "playbook.md").write_text("PLAY", encoding="utf-8")
    (d / "examples" / "top_titles.txt").write_text("".join(f"{1000 - i:,} | Title number {i}\n" for i in range(40)), encoding="utf-8")
    p = load_profile("x")
    brief = p.brief()
    assert p.examples == []  # the titles file is not one of the three "examples to imitate"
    assert "Titles that performed recently" in brief and "Title number 0" in brief and "Title number 24" in brief
    assert "Title number 25" not in brief and brief.index("Title number 0") < brief.index("Title number 1\n")


def search_page(*pairs):
    return {"items": [{"id": {"videoId": v}, "snippet": {"title": t}} for v, t in pairs]}


def fake_youtube(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["x-goog-api-key"] == "KEY" and "KEY" not in str(request.url)
        q = dict(request.url.params)
        if request.url.path.endswith("/search"):
            assert q["type"] == "video" and q["order"] == "viewCount" and q["q"] == "ancient | lost" and q["publishedAfter"].endswith("Z")
            return httpx.Response(200, json=search_page((f"{q['regionCode']}1", f"Why &amp; how {q['regionCode']}"), ("dup", "Same title")))
        ids = q["id"].split(",")
        stats = {"US1": 500, "GB1": 9000, "IN1": 70, "dup": 100}
        return httpx.Response(200, json={"items": [{"id": i, "statistics": {"viewCount": str(stats[i])}} for i in ids]})

    return handler


def test_hook_mining_with_a_fake_client_keeps_top_titles_and_few_calls(tmp_path, monkeypatch, capsys):
    seen = []
    client = httpx.Client(transport=httpx.MockTransport(fake_youtube(seen)))
    top = hooks.mine(["ancient", "lost"], ["US", "GB", "IN", "BD"], client, "KEY")
    assert [t for _, t in top] == ["Why & how GB", "Why & how US", "Same title", "Why & how IN"]
    assert top[0] == (9000, "Why & how GB") and len(top) == 4  # the duplicate title counts once
    searches = [r for r in seen if r.url.path.endswith("/search")]
    assert len(searches) == 3 and {r.url.params["regionCode"] for r in searches} == {"US", "GB", "IN"}  # never a fourth, never BD

    monkeypatch.setattr(prof, "PROFILES", tmp_path)
    monkeypatch.setattr(hooks, "PROFILES", tmp_path)
    d = tmp_path / "x"
    d.mkdir()
    (d / "profile.toml").write_text('regions = ["US", "GB", "IN"]\n[listen]\nqueries = ["ancient", "lost"]\n', encoding="utf-8")
    (d / "playbook.md").write_text("PLAY", encoding="utf-8")
    monkeypatch.setenv("YOUTUBE_API_KEY", "KEY")
    assert hooks.main(["--profile", "x"], client) == 0
    lines = (d / "examples" / "top_titles.txt").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "9,000 | Why & how GB" and len(lines) == 4
    assert "9,000 | Why & how GB" in capsys.readouterr().out
    assert "Why & how GB" in load_profile("x").brief()


def test_hook_mining_needs_a_key_and_queries(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(prof, "PROFILES", tmp_path)
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    d = tmp_path / "x"
    d.mkdir()
    (d / "profile.toml").write_text("", encoding="utf-8")
    (d / "playbook.md").write_text("PLAY", encoding="utf-8")
    assert hooks.main(["--profile", "x"]) == 2 and "YOUTUBE_API_KEY" in capsys.readouterr().err
    monkeypatch.setenv("YOUTUBE_API_KEY", "KEY")
    assert hooks.main(["--profile", "x"]) == 2 and "queries" in capsys.readouterr().err


def test_real_profiles_and_template_have_listen_queries():
    for name in ("history", "science", "geography"):
        assert load_profile(name).queries, name
    import tomllib

    template = tomllib.loads((prof.PROFILES / "_template" / "profile.toml").read_text(encoding="utf-8"))
    assert template["listen"]["queries"] and template["pacing"]["reel_shot_max"] == 3.0
    assert template["visuals"]["max_ai_images"] == 30


# ---- the pipeline: reels instead of Shorts, with the Shorts fallback ----

from autopilot import pipeline  # noqa: E402
from autopilot.pipeline import make_video  # noqa: E402
from test_pipeline import ANSWERS, FakeVoice, URL as PAGE, client  # noqa: E402


def pipeline_reels(count=3):
    lines = [f"The stone gate number {i} stood tall above the quiet river." for i in range(12)]
    reels = [
        {
            "title": f"Gate story {n}", "hook": "Why did nobody guard the gate?", "hook_variants": ["The gate stood open until dawn.", "Who forgot the gate?"],
            "lines": lines, "shots": ["Stone gate"] * 13 + ["old river"], "cliffhanger": f"Part {n + 1} shows who did it.",
        }
        for n in range(count)
    ]
    return json.dumps({"reels": reels})


def run_reels(tmp_path, answers, voice=None):
    llm = FakeLLM(answers)
    voice = voice or FakeVoice()
    out, issues = make_video("Black holes", [PAGE], tmp_path / "out", tmp_path / "cache", "playbook", llm, voice, lambda *a: None, client(), reels=True)
    return out, issues, llm, voice, json.loads((out / "metadata.json").read_text(encoding="utf-8"))


def test_make_video_renders_reels_instead_of_shorts(tmp_path):
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)])
    assert [i for i in issues if not i.detail.endswith("no fitting picture was left")] == []
    names = sorted(p.name for p in out.glob("reel_*.mp4"))
    assert names == ["reel_1.mp4", "reel_2.mp4", "reel_3.mp4"] and not list(out.glob("short_*.mp4"))
    assert [o["role"] for o in meta["outputs"]] == ["long", "reel", "reel", "reel"] and meta["outputs"][2]["part"] == 2
    assert meta["llm_calls"] == 6  # plan, script, edit, facts, policy + ONE reel call
    made = meta["reels"]["made"]
    assert made[0]["hook"] == "Why did nobody guard the gate?" and made[0]["hook_variants"][1] == "Who forgot the gate?"
    assert made[1]["cliffhanger"] == "Part 2 shows who did it." and made[0]["hook_check"] == "ok"
    assert "reel_calls" in meta["voice"]
    assert len(json.loads((out / "script.json").read_text(encoding="utf-8"))["reels"]) == 3


def test_rerender_of_a_saved_script_keeps_its_reels(tmp_path):
    out, *_ = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)])
    script, sources = pipeline.load_package(out)
    assert len(script.reels) == 3
    again = tmp_path / "again"
    pipeline.render_package(again, script, sources, FakeVoice(), lambda *a: None, voice_cache=tmp_path / "cache" / "voice")
    assert len(list(again.glob("reel_*.mp4"))) == 3 and not list(again.glob("short_*.mp4"))


def test_invalid_reels_twice_fall_back_to_shorts(tmp_path):
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, "nope", "still nope"])
    assert not list(out.glob("reel_*.mp4")) and len(list(out.glob("short_*.mp4"))) == 2
    assert [o["role"] for o in meta["outputs"]] == ["long", "short", "short"]
    assert "Shorts were cut" in meta["reels"]["fallback"] and meta["llm_calls"] == 7


def test_a_failing_reel_render_falls_back_to_shorts_and_removes_partial_reels(tmp_path, monkeypatch):
    def boom(*args, **kw):
        (tmp_path / "out" / "black-holes" / "reel_1.mp4").write_bytes(b"x")
        raise RuntimeError("tts quota")

    monkeypatch.setattr(pipeline, "_render_reels", boom)
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)])
    assert not list(out.glob("reel_*.mp4")) and len(list(out.glob("short_*.mp4"))) == 2
    assert "could not be made" in meta["reels"]["fallback"]


def test_reels_are_off_unless_asked_for(tmp_path):
    llm = FakeLLM(ANSWERS)
    out, issues = make_video("Black holes", [PAGE], tmp_path / "out", tmp_path / "cache", "playbook", llm, FakeVoice(), lambda *a: None, client())
    assert llm.calls == 5 and list(out.glob("short_*.mp4")) and not list(out.glob("reel_*.mp4"))


def test_reels_are_voiced_together_with_the_real_slot(tmp_path):
    """Through the pipeline with a voice slot: the long script takes its own calls, all reels together exactly one."""
    tts = FakeTTS("gemini-a")
    slot = VoiceSlot([tts], None, align=fake_align())
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, pipeline_reels(4)], voice=slot)
    assert meta["voice"]["reel_calls"] == 2 and meta["voice"]["calls"] == 3  # the long script (about 1,000 words) takes three chunks of up to 450, the reels together two
    assert tts.calls == 5 and len(list(out.glob("reel_*.mp4"))) == 4


# ---- review fixes: hooks, whole-list retry, spoken numbers, voice issues, metadata ----

def test_hook_check_needs_a_question_a_number_or_a_curiosity_word():
    assert not hook_ok("Here is how the canal was built")
    assert not hook_ok("I want to talk about one canal")
    assert not hook_ok("Ancient kings searched every ship for books.")  # no curiosity word in the list: fails
    assert hook_ok("Why did Rome's concrete outlast ours?")
    assert hook_ok("How the canal was built")  # starts with a question word
    assert hook_ok("Ancient kings never stopped searching ships")  # "never"
    assert hook_ok("Five thousand workers died there")  # number word


def test_hook_retry_takes_the_whole_new_list_only_when_it_is_valid_and_better():
    flat = "The city was old and large"
    first = json.loads(answer(3))
    first["reels"][0]["hook"] = first["reels"][1]["hook"] = flat
    first["reels"][1]["cliffhanger"] = "Part 3 shows the first answer."
    better = json.loads(answer(3))
    better["reels"][0]["hook"] = flat  # one still fails, but fewer than before
    better["reels"][1]["cliffhanger"] = "Part 3 shows the second answer."
    reels = write_reels(script(), "p", FakeLLM([json.dumps(first), json.dumps(better)]))
    assert [r.hook for r in reels] == [flat, "Why did nobody see it coming?", "Why did nobody see it coming?"]
    assert reels[1].cliffhanger == "Part 3 shows the second answer."  # from the retried list, not mixed
    # not fewer failing hooks: the first list stays whole
    same = json.loads(answer(3))
    same["reels"][0]["hook"] = same["reels"][1]["hook"] = flat
    same["reels"][2]["cliffhanger"] = "Part 4 shows the other answer."
    reels = write_reels(script(), "p", FakeLLM([json.dumps(first), json.dumps(same)]))
    assert reels[1].cliffhanger == "Part 3 shows the first answer." and reels[2].cliffhanger != "Part 4 shows the other answer."
    # a retried list that fails reel_problems is thrown away whole, even with all hooks fixed
    broken = json.loads(answer(3))
    broken["reels"][2]["lines"] = broken["reels"][2]["lines"] + ["It took 9999 men."]
    reels = write_reels(script(), "p", FakeLLM([json.dumps(first), json.dumps(broken)]))
    assert [r.hook for r in reels[:2]] == [flat, flat]


def test_spoken_numbers_count_like_digits():
    s = script()
    three = lambda extra: [Reel.from_dict({**reel_dict(1), "lines": reel_dict(1)["lines"] + [extra]})] * 3
    assert any("5000" in p for p in reel_problems(s, three("Five thousand workers died.")))
    assert not any("numbers" in p for p in reel_problems(s, three("Parts 2 and 3 show more.")))
    known = Script("T", "T", "d", ["t"], "T", [Section("It was the nineteenth century, with twenty-one gates and 5,000 men. In 1453 the siege began and lasted 53 days.", "c", [Claim("c", URL, "x")], "H", [])] * 6, [])
    ok = [Reel.from_dict({**reel_dict(1), "lines": reel_dict(1)["lines"] + ["The 19th century had 21 gates and five thousand men. Part two shows more."]})] * 3
    assert not any("numbers" in p for p in reel_problems(known, ok))


def test_voice_issues_become_media_issues_for_long_video_and_reels(tmp_path, monkeypatch):
    real = pipeline.narrate

    def lossy(*a, **kw):
        n = real(*a, **kw)
        n.issues = ["voice: this sentence is missing from the recording: 'Gone.'"]
        n.engine, n.voice = "fake-engine", "fake-voice"
        return n

    monkeypatch.setattr(pipeline, "narrate", lossy)
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)])
    missing = [i for i in issues if i.check == "media" and "missing from the recording" in i.detail]
    assert len(missing) == 2  # one from the long video, one from the reels
    assert meta["voice"]["reel_engine"] == "fake-engine" and meta["voice"]["reel_voice"] == "fake-voice"
    assert "reel_calls" in meta["voice"]


def test_a_failed_reel_write_gives_its_reason_in_metadata(tmp_path):
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, "nope", "still nope"])
    fallback = meta["reels"]["fallback"]
    assert "could not be written" in fallback and "no valid reels" in fallback and "Shorts were cut" in fallback


def test_reel_shots_rule_tells_the_writer_to_name_the_place():
    llm = FakeLLM([answer(3)])
    write_reels(script(), "playbook text", llm)
    assert "Pantheon Rome dome" in llm.prompts[0]


# ---- the reels' chain runs beside the long video ----

import threading  # noqa: E402


class SignalLLM(FakeLLM):
    """The reels call announces itself, then waits (5 s at most) for the long video's voice to have started."""

    def __init__(self, responses, voice_started):
        super().__init__(responses)
        self.began, self.voice_started, self.saw_voice = threading.Event(), voice_started, None

    def complete(self, prompt):
        answer = super().complete(prompt)
        if answer.startswith('{"reels"'):
            self.began.set()
            self.saw_voice = self.voice_started.wait(5)
        return answer


class WaitingVoice(FakeVoice):
    """The long video's first sentence announces itself, then waits (5 s at most) for the reels writer to have begun."""

    def __init__(self):
        super().__init__()
        self.started, self.began, self.saw_writer = threading.Event(), None, None

    def speak(self, text, out_path):
        if self.saw_writer is None:
            self.started.set()
            self.saw_writer = self.began.wait(5)
        return super().speak(text, out_path)


class ExclusiveVoice(FakeVoice):
    def __init__(self):
        super().__init__()
        self.busy, self.overlapped = 0, False

    def speak(self, text, out_path):
        self.busy += 1
        self.overlapped = self.overlapped or self.busy > 1
        try:
            threading.Event().wait(0.01)
            return super().speak(text, out_path)
        finally:
            self.busy -= 1


def test_reels_are_written_while_the_long_video_is_voiced(tmp_path):
    voice = WaitingVoice()
    llm = SignalLLM([*ANSWERS, pipeline_reels(3)], voice.started)
    voice.began = llm.began
    out, issues = make_video("Black holes", [PAGE], tmp_path / "out", tmp_path / "cache", "playbook", llm, voice, lambda *a: None, client(), reels=True)
    assert voice.saw_writer is True and llm.saw_voice is True and len(list(out.glob("reel_*.mp4"))) == 3


def test_voicing_never_overlaps(tmp_path):
    voice = ExclusiveVoice()
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)], voice=voice)
    assert voice.overlapped is False and len(list(out.glob("reel_*.mp4"))) == 3


def test_reel_writer_failure_keeps_shorts_and_the_same_text(tmp_path):
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, "nope", "still nope"])
    assert meta["reels"]["fallback"].startswith("reels could not be written (") and meta["reels"]["fallback"].endswith("); Shorts were cut from the long video")
    assert json.loads((out / "script.json").read_text(encoding="utf-8"))["reels"] == []
    assert len(list(out.glob("short_*.mp4"))) == 2


def test_the_reels_branch_never_lets_an_exception_escape(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "_render_reels", lambda *a, **k: (_ for _ in ()).throw(KeyError("boom")))
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)])
    assert meta["reels"]["fallback"] == "reels could not be made; Shorts were cut from the long video"
    assert len(list(out.glob("short_*.mp4"))) == 2


def _saved_script(tmp_path):
    out, *_ = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)])
    script, sources = pipeline.load_package(out)
    return script, sources


def test_a_failed_long_video_stops_the_reels_branch_promptly(tmp_path, monkeypatch):
    """The long video fails while the branch still waits for the reels: it re-raises at once, voices and moves nothing."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    script, sources = _saved_script(tmp_path)
    script.reels = []
    pool = ThreadPoolExecutor(max_workers=1)
    slow = pool.submit(lambda: (time.sleep(3), pipeline_reel_list(script))[1])
    voiced = []
    monkeypatch.setattr(pipeline, "_render_reels", lambda *a, **k: voiced.append(1))
    monkeypatch.setattr(pipeline, "join_wavs", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("long failed")))
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="long failed"):
        pipeline.render_package(tmp_path / "again", script, sources, FakeVoice(), lambda *a: None, reels_future=slow)
    pool.shutdown()
    assert voiced == [] and not list((tmp_path / "again").glob("reel_*.mp4"))
    assert time.monotonic() - started < 6  # the writer itself still takes 3 s; the branch did not go on after it


def pipeline_reel_list(script):
    return write_reels(script, "playbook", FakeLLM([pipeline_reels(3)]))


def test_the_long_video_is_voiced_before_the_reels_on_a_saved_script(tmp_path):
    script, sources = _saved_script(tmp_path)
    script.reels = pipeline_reel_list(script)
    order = []

    class Ordered(FakeVoice):
        def speak(self, text, out_path):
            order.append("long" if threading.current_thread() is threading.main_thread() else "reel")
            return super().speak(text, out_path)

    pipeline.render_package(tmp_path / "again", script, sources, Ordered(), lambda *a: None, voice_cache=None)
    assert "reel" in order and order.index("reel") > max(i for i, k in enumerate(order) if k == "long")


def test_the_reel_writer_call_is_counted_and_timings_are_printed(tmp_path, capsys):
    out, issues, llm, voice, meta = run_reels(tmp_path, [*ANSWERS, pipeline_reels(3)])
    assert meta["llm_calls"] == llm.calls == 6
    assert "reels branch:" in capsys.readouterr().out


def _graphic_script():
    s = script()
    s.sections[0] = Section(s.sections[0].narration, "city", s.sections[0].claims, "Fall", ["a city wall"],
                            [{"type": "counter", "title": "Days of siege", "value": 53, "quote": "the siege ended after 53 days"},
                             {"type": "timeline", "title": "Fall dates", "events": []}])
    return s


def test_reel_prompt_numbers_the_beats_and_chosen_beats_are_copied_to_the_reel():
    first = [{**reel_dict(1), "beats": [2, 1, 1, 9, "x", True]}, {**reel_dict(2), "beats": [1]}, {**reel_dict(3), "beats": "bad"}]
    llm = FakeLLM([json.dumps({"reels": first})])
    reels = write_reels(_graphic_script(), "p", llm)
    assert "1. counter: Days of siege" in llm.prompts[0] and "2. timeline: Fall dates" in llm.prompts[0]
    assert [b["title"] for b in reels[0].beats] == ["Fall dates", "Days of siege"]  # 9, "x", True and the repeat are ignored
    assert [b["title"] for b in reels[1].beats] == ["Days of siege"] and reels[2].beats == []
    assert reels[0].label() == "Part 1/3" and reels[0].cliffhanger.startswith("Part 2")


def test_reels_without_beats_in_the_answer_get_none():
    reels = write_reels(_graphic_script(), "p", FakeLLM([answer(3)]))
    assert all(r.beats == [] for r in reels)


def test_a_fixed_reel_count_is_asked_for_and_enforced():
    llm = FakeLLM([answer(4), answer(3)])
    reels = write_reels(script(), "p", llm, count=3)
    assert len(reels) == 3 and "exactly 3 reels" in llm.prompts[0] and "there were 4 reels" in llm.prompts[1]
    plain = FakeLLM([answer(4)])
    assert len(write_reels(script(), "p", plain)) == 4 and "3 to 5 reels" in plain.prompts[0]



def test_with_text_overlays_off_only_the_part_label_is_drawn():
    from autopilot.pipeline import _shown
    from autopilot.render import Overlay

    overlays = [Overlay(0, 1, "Hook", "title"), Overlay(0, 9, "Part 1/3", "label"), Overlay(2, 3, "2,000", "callout"), Overlay(8, 9, "Next?", "card")]
    assert _shown(overlays, True) == overlays
    assert [o.text for o in _shown(overlays, False)] == ["Part 1/3"]


def test_the_part_tag_is_left_out_while_a_chart_is_on_screen():
    from autopilot.pipeline import _outside
    assert _outside([(3.0, 7.0)], 20.0) == [(0.0, 3.0), (7.0, 20.0)]
    assert _outside([(0.0, 4.0), (19.8, 20.0)], 20.0) == [(4.0, 19.8)]
    assert _outside([], 10.0) == [(0.0, 10.0)]
