import shutil
import json
import re
import subprocess
import wave

import httpx
import pytest

from autopilot.__main__ import main
from autopilot.checks import ffmpeg_exe
from autopilot.models import Clip
from autopilot.pipeline import make_video
from autopilot.package import slugify
from fakes import NOPIC, FakeLLM

URL = "http://example.com/a"
TEXT = (
    "The Event Horizon is the boundary beyond which nothing can escape - not even light. "
    "Another sentence about stars and their long lives in the galaxy. "
    "A third sentence describing how telescopes collect faint light over many hours."
)
QUOTES = ["boundary beyond which nothing can escape", "Another sentence about stars", "telescopes collect faint light"]


def sentences(tag: str, n: int) -> str:
    return " ".join(f"Sentence {tag} number {j} says something distinct." for j in range(n))


def script_json(topic="Black holes", tag="a") -> str:
    # 2 short sections of 98 words, 4 long ones of 196: 980 words, within 850-1600
    sections = [
        {
            "narration": sentences(f"{tag}{i}", 14 if i < 2 else 28),
            "visual_query": "space",
            "claims": [{"text": "c", "source_url": URL, "quote": QUOTES[i % 3]}],
        }
        for i in range(6)
    ]
    return json.dumps({
        "topic": topic, "title": "Black holes explained", "description": "All about black holes.",
        "tags": ["space"], "thumbnail_text": "BLACK HOLES", "sections": sections, "shorts": [0, 1],
    })


def answers(**kw) -> list[str]:
    """What a full run asks the AI, in order: plan, script, edit, facts, policy."""
    return ["[]", script_json(**kw), script_json(**kw), "[]", "[]"]


ANSWERS = answers()


class FakeVoice:
    def __init__(self, seconds=()):
        self.calls = 0
        self.seconds = list(seconds)  # reported length per call; 1.0 once exhausted

    def speak(self, text, out_path):
        self.calls += 1
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\0\0" * 24000)
        return self.seconds.pop(0) if self.seconds else 1.0


def client():
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=f"<p>{TEXT}</p>")))


def run(tmp_path, llm, voice, find=lambda *args: None, topic="Black holes"):
    return make_video(topic, [URL], tmp_path / "out", tmp_path / "cache", "playbook", llm, voice, find, client())


def test_slugify_removes_illegal_characters():
    assert slugify('What? A:B/C "x"') == "what-a-b-c-x"


def test_slugify_empty_gives_video():
    assert slugify("???") == "video"


def test_happy_path_writes_video_shorts_and_metadata(tmp_path):
    llm = FakeLLM(ANSWERS)  # changed with Step 3: plan, script, edit, facts, policy
    out_dir, issues = run(tmp_path, llm, FakeVoice())
    assert NOPIC(issues) == []
    assert out_dir == tmp_path / "out" / "black-holes"
    # changed with quality plan Step 1: a Short now starts at a section and may run into the next ones,
    # so the second Short starts further on than section 1
    for name in ("video.mp4", "short_0.mp4", "script.json", "issues.json", "metadata.json", "sources/0.txt"):
        assert (out_dir / name).exists(), name
    assert not (out_dir / "work").exists()
    metadata = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["title"] == "Black holes explained"
    assert metadata["tags"] == ["space"]
    assert metadata["thumbnail_text"] == "BLACK HOLES"
    assert metadata["altered_or_synthetic"] is True
    assert metadata["llm_calls"] == 5  # changed with Step 3: plan, script, edit, facts, policy
    assert metadata["relevance"] == {"scored": 0, "rejected": 0, "unjudged": 0, "available": False, "reason": "model not loaded"}
    shorts = [o["file"] for o in metadata["outputs"] if o["role"] == "short"]
    assert len(shorts) == 2 and shorts[0] == "short_0.mp4"
    assert sorted(p.name for p in out_dir.glob("short_*.mp4")) == sorted(shorts)


def test_script_issue_skips_rendering(tmp_path):
    earlier = tmp_path / "out" / "other"
    earlier.mkdir(parents=True)
    (earlier / "script.json").write_text(script_json("Other"), encoding="utf-8")
    voice = FakeVoice()
    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), voice)  # changed with Step 3: plan, script, edit, facts, policy
    assert [i.check for i in issues] == ["similarity"]
    assert voice.calls == 0
    assert not (out_dir / "video.mp4").exists()
    assert json.loads((out_dir / "issues.json").read_text(encoding="utf-8"))[0]["check"] == "similarity"


def test_metadata_lists_sources_and_footage_credits(tmp_path):
    clip_file = tmp_path / "clip.mp4"
    subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=30", "-t", "2", str(clip_file)],
        check=True,
    )
    def find(query, words, used):  # a new clip tagged with exactly what is described always fits
        # a fresh file each time: since Lane C the same picture is never held on into the next shot, so one clip alone gives cards
        copy = tmp_path / f"clip{len(used)}.mp4"
        if not copy.exists():
            shutil.copy(clip_file, copy)
        return Clip(copy, "http://pexels.example/v/1", "Ann Author", tags=frozenset(words))
    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), FakeVoice(), find)  # changed with Step 3: plan, script, edit, facts, policy
    assert issues == []
    description = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["description"]
    assert description.startswith("All about black holes.")
    assert f"Sources:\n{URL}" in description
    assert "Footage:\nAnn Author - http://pexels.example/v/1" in description


def test_rerun_overwrites_cleanly(tmp_path):
    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), FakeVoice())  # changed with Step 3: plan, script, edit, facts, policy
    assert NOPIC(issues) == []
    (out_dir / "short_5.mp4").write_bytes(b"stale")
    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), FakeVoice())  # changed with Step 3: plan, script, edit, facts, policy
    assert NOPIC(issues) == []
    expected = [o["file"] for o in json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["outputs"][1:]]
    assert sorted(p.name for p in out_dir.glob("short_*.mp4")) == sorted(expected)
    assert "short_5.mp4" not in expected
    assert not (out_dir / "work").exists()


def test_missing_key_exits_2_and_names_variable(monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert main(["topic"]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_runs_without_any_clip_key(tmp_path, capsys):
    from autopilot.__main__ import choose_finder

    finder = choose_finder({"GEMINI_API_KEY": "x"}, tmp_path, None)
    assert finder("sea", {"sea"}, set()) is None
    assert "plain title cards" in capsys.readouterr().out


def test_pixabay_key_preferred_over_pexels(monkeypatch, tmp_path):
    # changed with quality plan Step 1: the finder now searches once and picks an unused, best-matching clip
    import autopilot.__main__ as cli

    calls = []
    monkeypatch.setattr(cli, "pixabay_candidates", lambda *a: calls.append(("pixabay", a)) or [])
    monkeypatch.setattr(cli, "pexels_candidates", lambda *a: calls.append(("pexels", a)) or [])
    env = {"PIXABAY_API_KEY": "pk", "PEXELS_API_KEY": "xk"}
    assert cli.choose_finder(env, tmp_path, "client")("sea", {"sea"}, set()) is None
    assert calls == [("pixabay", ("sea", tmp_path, "pk", "client"))]
    calls.clear()
    assert cli.choose_finder({"PEXELS_API_KEY": "xk"}, tmp_path, "client")("sea", {"sea"}, set()) is None
    assert calls == [("pexels", ("sea", tmp_path, "xk", "client"))]


def test_exception_exits_1_with_plain_message(monkeypatch, tmp_path, capsys, fake_kit):
    import autopilot.__main__ as cli

    def boom(*args, **kwargs):
        raise RuntimeError("ffmpeg failed: oops")

    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini")
    monkeypatch.setenv("PIXABAY_API_KEY", "secret-pixabay")
    monkeypatch.setattr(cli, "KokoroVoice", lambda *a: None)  # changed with Step 1: voice and speed are passed
    monkeypatch.setattr(cli, "make_video", boom)
    folder = tmp_path / "out" / "topic"
    folder.mkdir(parents=True)
    assert main(["topic", "--out", str(tmp_path / "out")]) == 1
    captured = capsys.readouterr()
    assert "Run failed: RuntimeError: ffmpeg failed: oops" in captured.err + captured.out
    assert "secret" not in captured.err + captured.out
    issues = json.loads((folder / "issues.json").read_text(encoding="utf-8"))
    assert issues == [{"check": "run", "detail": "RuntimeError: ffmpeg failed: oops"}]


def test_rerun_removes_stale_issues_and_metadata(tmp_path):
    out_dir = tmp_path / "out" / "black-holes"
    out_dir.mkdir(parents=True)
    (out_dir / "issues.json").write_text("[]", encoding="utf-8")
    (out_dir / "metadata.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        run(tmp_path, FakeLLM(["[]", "not json", "still not json"]), FakeVoice())  # changed with Step 2: plan answer first
    assert not (out_dir / "issues.json").exists()
    assert not (out_dir / "metadata.json").exists()


def test_shorts_still_made_when_every_section_is_over_a_minute(tmp_path):
    # changed with quality plan Step 1: the "before" video got no Shorts because every section ran over
    # 59 seconds; now a Short takes whole sentences from the start of a section, up to 60 seconds in all
    class SlowVoice(FakeVoice):
        def speak(self, text, out_path):
            with wave.open(str(out_path), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(24000)
                w.writeframes(bytes(2 * 24000 * 5))  # 5 seconds a sentence: sections of 70+ seconds
            return 5.0

    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), SlowVoice())  # changed with Step 3: plan, script, edit, facts, policy
    assert NOPIC(issues) == []
    names = sorted(p.name for p in out_dir.glob("short_*.mp4"))
    assert names == ["short_0.mp4", "short_1.mp4"]
    probe = subprocess.run([ffmpeg_exe(), "-i", str(out_dir / "short_0.mp4")], capture_output=True, text=True)
    hours, minutes, seconds = re.search(r"Duration: (\d+):(\d+):([\d.]+)", probe.stderr).groups()
    assert 30 <= float(seconds) + 60 * int(minutes) <= 60


def test_settings_defaults_without_profile():
    from autopilot.__main__ import load_settings

    assert load_settings(None) == {"voice": "af_heart", "speed": 1.0}
    for name in ("geography", "history", "science"):  # the shipped profiles parse
        assert load_settings(name)["voice"][1:3] in ("f_", "m_")


def test_free_checks_run_before_the_ai_reviews(tmp_path):
    earlier = tmp_path / "out" / "other"
    earlier.mkdir(parents=True)
    (earlier / "script.json").write_text(script_json("Other"), encoding="utf-8")
    llm = FakeLLM(["[]", script_json(), script_json()])  # a similarity issue: no facts or policy call is made
    out_dir, issues = run(tmp_path, llm, FakeVoice())
    assert [i.check for i in issues] == ["similarity"] and llm.calls == 3
    assert json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["llm_calls"] == 3


def test_fact_review_issue_stops_the_run_when_the_repair_does_not_fix_it(tmp_path):
    bad = '[{"detail": "a theory stated as fact"}]'
    # plan, script, edit, facts, policy, repair, facts again, policy again
    llm = FakeLLM(["[]", script_json(), script_json(), bad, "[]", script_json(), bad, "[]"])
    out_dir, issues = run(tmp_path, llm, FakeVoice())
    assert [(i.check, i.detail) for i in issues] == [("facts", "a theory stated as fact")]
    assert "a theory stated as fact" in llm.prompts[5]  # the writer was asked to repair it
    assert not (out_dir / "video.mp4").exists()


def test_a_repaired_fact_lets_the_run_go_on(tmp_path):
    llm = FakeLLM(["[]", script_json(), script_json(), '[{"detail": "a theory stated as fact"}]', "[]", script_json(), "[]", "[]"])
    out_dir, issues = run(tmp_path, llm, FakeVoice())
    assert not [i for i in issues if i.check in ("facts", "policy")]
    assert (out_dir / "video.mp4").exists()


def test_writer_used_for_script_and_edit(tmp_path):
    cheap = FakeLLM(["[]", "[]", "[]"])  # plan, facts, policy
    writer = FakeLLM([script_json(), script_json()])  # script, edit
    out_dir, issues = make_video(
        "Black holes", [URL], tmp_path / "out", tmp_path / "cache", "playbook", cheap, FakeVoice(),
        lambda *args: None, client(), writer=writer,
    )
    assert NOPIC(issues) == [] and (writer.calls, cheap.calls) == (2, 3)
    assert "Black holes" in writer.prompts[0] and "SCRIPT (JSON)" in writer.prompts[1]
    assert json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["llm_calls"] == 5


def test_hook_card_uses_short_hook(tmp_path, monkeypatch):
    import autopilot.pipeline as pipeline

    cards = []
    real = pipeline.render_window

    def spy(narration, a, b, shots, overlays, srt, out, vertical=False, **kw):
        if vertical:
            cards.append(next(o.text for o in overlays if o.start == 0.0))
        return real(narration, a, b, shots, overlays, srt, out, vertical=vertical, **kw)

    monkeypatch.setattr(pipeline, "render_window", spy)
    d = json.loads(script_json())
    d["shorts"] = [{"opening": "Sentence a0 number 0 says something", "hook": "THE HOOK"}, {"opening": "no match", "hook": ""}]
    text = json.dumps(d)
    out_dir, issues = run(tmp_path, FakeLLM(["[]", text, text, "[]", "[]"]), FakeVoice())
    assert NOPIC(issues) == []
    assert cards == ["THE HOOK", "BLACK HOLES"]  # an empty hook shows the thumbnail text


def test_voice_slot_engine_is_recorded_in_metadata(tmp_path):
    from test_voice_slot import FakeTTS, fake_align
    from autopilot.voice import VoiceSlot

    gemini = FakeTTS("gemini-3.8-flash-tts")
    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), VoiceSlot([gemini], None, align=fake_align()))
    assert NOPIC(issues) == [] and gemini.calls >= 1  # one call per chunk of up to 450 words, never one per sentence
    meta = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
    pace = meta["voice"].pop("pace")  # the pace per section, before and after the evening-out
    assert meta["voice"] == {"engine": "gemini-3.8-flash-tts", "voice": "Charon", "calls": gemini.calls} and pace["target_wpm"] > 0


def test_whole_video_falls_back_to_the_next_engine_in_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOPILOT_ALLOW_KOKORO", "1")  # Kokoro after Gemini failed is off unless allowed
    from test_voice_slot import FakeTTS, fake_align
    from autopilot.voice import VoiceSlot

    kokoro = FakeTTS("kokoro", voice="af_heart")
    out_dir, issues = run(tmp_path, FakeLLM(ANSWERS), VoiceSlot([FakeTTS("gemini-3.8-flash-tts", fail=9)], lambda: kokoro, align=fake_align()))
    assert NOPIC(issues) == []
    voice = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["voice"]
    assert voice["engine"] == "kokoro" and voice["voice"] == "af_heart" and voice["calls"] == kokoro.calls + 2  # Gemini was asked twice (one retry)


def test_concept_step_runs_only_when_asked_and_a_bad_concept_falls_back(tmp_path):
    cheap = FakeLLM(["[]", "[]", "[]"])  # plan, facts, policy
    writer = FakeLLM(["not json", "still not json", script_json(), script_json()])  # concept twice, script, edit
    out_dir, issues = make_video(
        "Black holes", [URL], tmp_path / "out", tmp_path / "cache", "playbook", cheap, FakeVoice(),
        lambda *args: None, client(), writer=writer, concept=True,
    )
    assert NOPIC(issues) == [] and writer.calls == 4  # the failed concept did not stop the video
    assert "CONCEPT" not in writer.prompts[2]  # so the script was written without one
