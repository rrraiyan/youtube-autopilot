import json
import shutil
import subprocess
import wave

import httpx
import pytest

from autopilot.__main__ import main
from autopilot.checks import ffmpeg_exe
from autopilot.models import Clip
from autopilot.pipeline import make_video
from autopilot.package import slugify
from fakes import FakeLLM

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


def run(tmp_path, llm, voice, find=lambda query, seconds, avoid: None, topic="Black holes"):
    return make_video(topic, [URL], tmp_path / "out", tmp_path / "cache", "playbook", llm, voice, find, client())


def test_slugify_removes_illegal_characters():
    assert slugify('What? A:B/C "x"') == "what-a-b-c-x"


def test_slugify_empty_gives_video():
    assert slugify("???") == "video"


def test_happy_path_writes_video_shorts_and_metadata(tmp_path):
    llm = FakeLLM([script_json(), "[]"])
    out_dir, issues = run(tmp_path, llm, FakeVoice())
    assert issues == []
    assert out_dir == tmp_path / "out" / "black-holes"
    for name in ("video.mp4", "short_0.mp4", "short_1.mp4", "script.json", "issues.json", "metadata.json", "sources/0.txt"):
        assert (out_dir / name).exists(), name
    assert not (out_dir / "work").exists()
    metadata = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["title"] == "Black holes explained"
    assert metadata["tags"] == ["space"]
    assert metadata["thumbnail_text"] == "BLACK HOLES"
    assert metadata["altered_or_synthetic"] is True
    assert metadata["llm_calls"] == 2


def test_script_issue_skips_rendering(tmp_path):
    earlier = tmp_path / "out" / "other"
    earlier.mkdir(parents=True)
    (earlier / "script.json").write_text(script_json("Other"), encoding="utf-8")
    voice = FakeVoice()
    out_dir, issues = run(tmp_path, FakeLLM([script_json(), "[]"]), voice)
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
    clip = Clip(clip_file, "http://pexels.example/v/1", "Ann Author")
    out_dir, issues = run(tmp_path, FakeLLM([script_json(), "[]"]), FakeVoice(), lambda query, seconds, avoid: clip)
    assert issues == []
    description = json.loads((out_dir / "metadata.json").read_text(encoding="utf-8"))["description"]
    assert description.startswith("All about black holes.")
    assert f"Sources:\n{URL}" in description
    assert "Footage:\nAnn Author - http://pexels.example/v/1" in description


def test_finder_gets_clips_already_used_in_the_video(tmp_path):
    clip_file = tmp_path / "clip.mp4"
    subprocess.run(
        [ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x240:r=30", "-t", "2", str(clip_file)],
        check=True,
    )
    seen = []

    def find(query, seconds, avoid):
        seen.append(set(avoid))
        path = tmp_path / f"clip_{len(seen)}.mp4"
        shutil.copy(clip_file, path)
        return Clip(path, "http://pexels.example/v/1", "Ann Author")

    out_dir, issues = run(tmp_path, FakeLLM([script_json(), "[]"]), FakeVoice(), find)
    assert issues == []
    assert seen[0] == set()
    assert seen[1] == {tmp_path / "clip_1.mp4"}
    assert seen[-1] == {tmp_path / f"clip_{i}.mp4" for i in range(1, len(seen))}


def test_rerun_overwrites_cleanly(tmp_path):
    out_dir, issues = run(tmp_path, FakeLLM([script_json(), "[]"]), FakeVoice())
    assert issues == []
    (out_dir / "short_5.mp4").write_bytes(b"stale")
    out_dir, issues = run(tmp_path, FakeLLM([script_json(), "[]"]), FakeVoice())
    assert issues == []
    assert sorted(p.name for p in out_dir.glob("short_*.mp4")) == ["short_0.mp4", "short_1.mp4"]
    assert not (out_dir / "work").exists()


def test_missing_key_exits_2_and_names_variable(monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert main(["topic"]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_runs_without_any_clip_key(tmp_path, capsys):
    from autopilot.__main__ import choose_finder

    finder = choose_finder({"GEMINI_API_KEY": "x"}, tmp_path, None)
    assert finder("sea", 8, set()) is None
    assert "plain title cards" in capsys.readouterr().out


def test_pixabay_key_preferred_over_pexels(monkeypatch, tmp_path):
    import autopilot.__main__ as cli

    calls = []
    monkeypatch.setattr(cli, "find_clip_pixabay", lambda *a, **k: calls.append(("pixabay", a, k)) or "p")
    monkeypatch.setattr(cli, "find_clip", lambda *a, **k: calls.append(("pexels", a, k)) or "x")
    env = {"PIXABAY_API_KEY": "pk", "PEXELS_API_KEY": "xk"}
    assert cli.choose_finder(env, tmp_path, "client")("sea", 8, {"u"}) == "p"
    assert calls == [("pixabay", ("sea", 8, tmp_path, "pk", "client"), {"avoid": {"u"}})]
    calls.clear()
    assert cli.choose_finder({"PEXELS_API_KEY": "xk"}, tmp_path, "client")("sea", 8, {"u"}) == "x"
    assert calls == [("pexels", ("sea", 8, tmp_path, "xk", "client"), {"avoid": {"u"}})]


def test_exception_exits_1_with_plain_message(monkeypatch, tmp_path, capsys):
    import autopilot.__main__ as cli

    def boom(*args, **kwargs):
        raise RuntimeError("ffmpeg failed: oops")

    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini")
    monkeypatch.setenv("PIXABAY_API_KEY", "secret-pixabay")
    monkeypatch.setattr(cli, "KokoroVoice", lambda: None)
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
        run(tmp_path, FakeLLM(["not json", "still not json"]), FakeVoice())
    assert not (out_dir / "issues.json").exists()
    assert not (out_dir / "metadata.json").exists()


def test_short_pick_longer_than_59_seconds_is_replaced_by_a_shorter_section(tmp_path):
    llm = FakeLLM([script_json(), "[]"])
    out_dir, issues = run(tmp_path, llm, FakeVoice(seconds=[70.0]))  # section 0, an AI pick, is too long
    assert issues == []
    assert sorted(p.name for p in out_dir.glob("short_*.mp4")) == ["short_1.mp4", "short_2.mp4"]
