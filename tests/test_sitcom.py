import json
import wave
from pathlib import Path

import pytest

from autopilot.sitcom import animate, voices
from autopilot.voice import VoiceError

ROOT = Path(__file__).resolve().parents[1] / "series" / "bangla-comedy"
CAST = json.loads((ROOT / "cast.json").read_text(encoding="utf-8"))
EP = json.loads((ROOT / "episodes" / "ep01.json").read_text(encoding="utf-8"))


def test_script_names_map_to_cast_keys():
    assert voices.character(CAST, "Mahmud sir") == "mahmud"
    assert voices.character(CAST, "Ammu") == "ammu"
    with pytest.raises(KeyError):
        voices.character(CAST, "Raju")


def test_every_line_of_episode_1_has_a_drawable_voiced_character():
    from autopilot.sitcom import rig
    for ln in animate.load_lines(EP, CAST):
        c = CAST["characters"][ln.who]
        assert c["rig"] in rig.CAST and c["voice"]


def test_who_is_in_the_room_follows_entries_and_exits():
    lines = animate.load_lines(EP, CAST)
    st = EP["staging"]
    assert animate.present(st, 0, 0, lines) == ["samira", "tahsin"]
    assert "abbu" in animate.present(st, 0, 4, lines)
    assert "ammu" not in animate.present(st, 1, 10, lines) and "ammu" in animate.present(st, 1, 11, lines)
    assert "ammu" in animate.present(st, 1, 34, lines) and "ammu" not in animate.present(st, 1, 35, lines)


def test_listeners_keep_their_own_last_look():
    lines = animate.load_lines(EP, CAST)
    assert animate.last_look(lines, "abbu", 3) == ("neutral", "down", "down")  # has not spoken yet
    expr, _, pose = animate.last_look(lines, "tahsin", 2)
    assert (expr, pose) == (lines[1].expression, lines[1].pose)


def write_wav(path, seconds=0.5):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes(bytes(2 * round(24000 * seconds)))


def test_voices_are_cached_and_busy_errors_retry(tmp_path):
    ep = {"scenes": [{"lines": [{"who": "Tahsin", "text": "এক"}, {"who": "Ammu", "text": "দুই"}]}]}
    calls = []

    def speak(key, text, path):
        calls.append(key)
        if len(calls) == 1:
            raise VoiceError("503")
        write_wav(path)

    paths = voices.voice_episode(ep, CAST, tmp_path, speak, waits=(0,), sleep=lambda s: None)
    assert calls == ["tahsin", "tahsin", "ammu"] and all(p.exists() for p in paths)
    voices.voice_episode(ep, CAST, tmp_path, speak, sleep=lambda s: None)
    assert len(calls) == 3  # second run records nothing


def test_timeline_and_loudness(tmp_path):
    lines = animate.load_lines(EP, CAST)[:2]
    wavs = [tmp_path / "a.wav", tmp_path / "b.wav"]
    write_wav(wavs[0], 1.0), write_wav(wavs[1], 0.5)
    animate.join_voices(lines, wavs, tmp_path / "all.wav")
    assert lines[0].end == pytest.approx(1.0) and lines[1].start == pytest.approx(1.0 + animate.GAP)


def tone_then_silence(path, parts):
    """parts: (seconds of tone, seconds of silence) pairs."""
    import math
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        for tone, rest in parts:
            w.writeframes(b"".join(int(8000 * math.sin(i / 5)).to_bytes(2, "little", signed=True) for i in range(int(24000 * tone))))
            w.writeframes(bytes(2 * int(24000 * rest)))


def test_one_recording_is_cut_into_lines_at_the_long_pauses(tmp_path):
    # three lines; a short breath inside the second line must not become a cut
    tone_then_silence(tmp_path / "all.wav", [(1.0, 1.2), (0.8, 0.35), (0.8, 1.5), (0.6, 0.2)])
    clips = voices.split_on_pauses(tmp_path / "all.wav", ["এক দুই", "তিন চার পাঁচ", "ছয়"])
    secs = [len(c) / 2 / 24000 for c in clips]
    assert len(clips) == 3 and secs[0] == pytest.approx(1.0, abs=0.15) and secs[1] == pytest.approx(1.95, abs=0.2)


def test_missing_pause_is_an_error_not_a_bad_cut(tmp_path):
    tone_then_silence(tmp_path / "all.wav", [(2.0, 0.2)])
    with pytest.raises(VoiceError):
        voices.split_on_pauses(tmp_path / "all.wav", ["এক", "দুই"])


def test_a_line_cut_much_too_long_is_a_voice_error_the_run_can_retry(tmp_path):
    from autopilot.sitcom.run import CUT_ERRORS
    tone_then_silence(tmp_path / "all.wav", [(9.0, 1.2), (0.8, 0.2)])
    with pytest.raises(VoiceError, match="cut looks wrong") as e:
        voices.split_on_pauses(tmp_path / "all.wav", ["এক দুই তিন", "চার"], starts=[10.2])
    assert any(c in str(e.value) for c in CUT_ERRORS)


def test_the_listener_asks_the_next_model_when_one_is_busy(monkeypatch):
    import httpx
    asked = []

    def post(url, **kw):
        asked.append(url.split("/models/")[1].split(":")[0])
        return httpx.Response(503 if len(asked) == 1 else 200, json={"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})

    monkeypatch.setattr(httpx, "post", post)
    assert voices.GeminiListener("k", "one, two")("p", b"w") == "[]" and asked == ["one", "two"]
    asked.clear()
    with pytest.raises(VoiceError, match="HTTP 503"):
        voices.GeminiListener("k", "one")("p", b"w")


def test_batched_voicing_makes_one_request_per_character(tmp_path):
    ep = {"scenes": [{"lines": [{"who": "Tahsin", "text": "এক দুই"}, {"who": "Ammu", "text": "তিন"}, {"who": "Tahsin", "text": "চার পাঁচ"}]}]}
    asked = []

    def speak(key, items, path):
        asked.append((key, len(items)))
        tone_then_silence(path, [(0.8, 1.2)] * (len(items) - 1) + [(0.8, 0.2)])

    paths = voices.voice_batched(ep, CAST, tmp_path, speak, sleep=lambda s: None)
    assert asked == [("tahsin", 2), ("ammu", 1)] and all(p.exists() for p in paths)


def test_each_batched_line_carries_its_own_emotion_cue(tmp_path):
    ep = {"scenes": [{"lines": [{"who": "Tahsin", "text": "এক", "expression": "shocked"},
                                {"who": "Tahsin", "text": "দুই", "expression": "neutral"}]}]}
    sent = []

    def speak(key, items, path):
        sent.append(items)
        tone_then_silence(path, [(0.8, 1.2), (0.8, 0.2)])

    voices.voice_batched(ep, CAST, tmp_path, speak, sleep=lambda s: None)
    assert sent == [[("এক", "shocked"), ("দুই", "")]]  # the words alone; the delivery goes in its own field


def test_listener_starts_snap_cuts_to_the_nearest_pause(tmp_path):
    # pauses at 1.0-2.2 s and 4.15-5.65 s are between lines; 3.0-3.35 s is a breath inside line 2
    tone_then_silence(tmp_path / "all.wav", [(1.0, 1.2), (0.8, 0.35), (0.8, 1.5), (0.6, 0.2)])
    clips = voices.split_on_pauses(tmp_path / "all.wav", ["এক", "দুই তিন", "চার"], starts=[2.3, 5.5])
    secs = [len(c) / 2 / 24000 for c in clips]
    assert secs[0] == pytest.approx(1.0, abs=0.15) and secs[1] == pytest.approx(1.95, abs=0.2)


def test_listener_answers_are_checked(tmp_path):
    (tmp_path / "a.wav").write_bytes(b"x")
    texts = ["এক", "দুই", "তিন"]

    def answer(*starts):
        return lambda prompt, wav: json.dumps([{"line": i, "start": s} for i, s in enumerate(starts)])

    with pytest.raises(VoiceError):
        voices.heard_starts(tmp_path / "a.wav", texts, answer(0, 2.0, 1.0))  # out of order
    with pytest.raises(VoiceError):
        voices.heard_starts(tmp_path / "a.wav", texts, answer(0, 2.0))  # a line missing
    assert voices.heard_starts(tmp_path / "a.wav", texts, answer(0, 2.0, 4.5)) == [2.0, 4.5]


def test_a_saved_batch_recording_is_reused(tmp_path):
    ep = {"scenes": [{"lines": [{"who": "Tahsin", "text": "এক দুই"}, {"who": "Tahsin", "text": "চার পাঁচ"}]}]}
    tone_then_silence(tmp_path / "_tahsin_all.wav", [(0.8, 1.2), (0.8, 0.2)])
    asked = []
    voices.voice_batched(ep, CAST, tmp_path, lambda *a: asked.append(a), sleep=lambda s: None,
                         listen=lambda prompt, wav: json.dumps([{"line": 0, "start": 0}, {"line": 1, "start": 2.0}]))
    assert asked == []  # no new voice request


def test_director_delivery_replaces_the_emotion_cue_and_arcs_join_the_style(tmp_path):
    ep = {"scenes": [{"lines": [{"who": "Tahsin", "text": "এক", "expression": "shocked", "delivery": "panicking, still polite"},
                                {"who": "Tahsin", "text": "দুই", "expression": "sad"}]}]}
    sent = []

    def speak(key, items, path):
        sent.append(items)
        tone_then_silence(path, [(0.8, 1.2), (0.8, 0.2)])

    voices.voice_batched(ep, CAST, tmp_path, speak, sleep=lambda s: None)
    assert sent == [[("এক", "panicking, still polite"), ("দুই", "sad")]]
    assert voices.styled("[calm man]", "gets angrier") == "[calm man; in this episode: gets angrier]"
    assert voices.styled("[calm man]", None) == "[calm man]"


def test_a_note_read_aloud_before_the_first_line_is_caught(tmp_path):
    (tmp_path / "a.wav").write_bytes(b"x")
    ask = lambda p, w: json.dumps([{"line": 0, "start": 4.0}, {"line": 1, "start": 6.0}])  # noqa: E731
    with pytest.raises(VoiceError, match="spoken before"):
        voices.heard_starts(tmp_path / "a.wav", ["এক", "দুই"], ask)


def test_director_answer_is_checked_and_written_into_the_episode():
    from autopilot.sitcom import director
    n = len(director.all_lines(EP))
    speakers = {voices.character(CAST, ln["who"]) for ln in director.all_lines(EP)}
    good = {"through_line": "Tahsin tries to survive his first presentation.",
            "arcs": {k: "starts calm, ends cornered" for k in speakers},
            "lines": [{"line": i, "beat": "replies", "delivery": "tense"} for i in range(n)]}
    assert director.check(EP, CAST, good) == []
    out = director.apply(EP, good)
    assert out["direction"]["arcs"] == good["arcs"] and director.all_lines(out)[5]["delivery"] == "tense"
    assert "delivery" not in director.all_lines(EP)[5]  # the original is not changed
    bad = {**good, "lines": good["lines"][:-1] + [{"line": n - 1, "beat": "x", "delivery": "[loud] " + "very " * 12}]}
    assert any("delivery" in p for p in director.check(EP, CAST, bad))
    assert "Tahsin" in director.prompt(EP, "BIBLE", CAST)
    slow = {**good, "lines": good["lines"][:-1] + [{"line": n - 1, "beat": "x", "delivery": "hollow, slow, trailing off"}]}
    assert any("slowness" in p for p in director.check(EP, CAST, slow))


def test_long_parts_are_recorded_in_even_halves(tmp_path):
    keys = ["tahsin"] * 13 + ["ammu"] * 3
    plan = voices.batches(keys, tmp_path)
    assert [(k, len(m), p.name) for k, m, p in plan] == [("tahsin", 7, "_tahsin_part1.wav"), ("tahsin", 6, "_tahsin_part2.wav"),
                                                         ("ammu", 3, "_ammu_all.wav")]
    assert plan[1][1][0] == 7


def test_dead_air_inside_a_line_is_squeezed_and_a_gasped_word_passes(tmp_path):
    # a gasp, 2 s of dead air, the word; then the next line
    tone_then_silence(tmp_path / "all.wav", [(0.6, 2.0), (0.7, 1.5), (1.2, 0.2)])
    clips = voices.split_on_pauses(tmp_path / "all.wav", ["আম্মু!", "Sir, my growth"], starts=[4.8])
    first = len(clips[0]) / 2 / 24000
    assert first == pytest.approx(0.6 + 0.5 + 0.7, abs=0.2)


def test_a_start_heard_at_the_front_of_a_long_pause_still_snaps_to_it(tmp_path):
    tone_then_silence(tmp_path / "all.wav", [(1.0, 1.6), (1.0, 0.2)])  # the pause runs 1.0 to 2.6 s
    clips = voices.split_on_pauses(tmp_path / "all.wav", ["এক দুই", "তিন চার"], starts=[1.0])
    assert len(clips[0]) / 2 / 24000 == pytest.approx(1.0, abs=0.15)


def test_words_spoken_that_are_not_in_the_script_fail_the_recording(tmp_path):
    (tmp_path / "a.wav").write_bytes(b"x")
    starts = [{"line": 0, "start": 0.0}, {"line": 1, "start": 2.0}]
    ok = lambda p, w: json.dumps({"starts": starts, "extra": []})  # noqa: E731
    assert voices.heard_starts(tmp_path / "a.wav", ["এক", "দুই"], ok) == [2.0]
    bad = lambda p, w: json.dumps({"starts": starts, "extra": ["long pause"]})  # noqa: E731
    with pytest.raises(VoiceError, match="long pause"):
        voices.heard_starts(tmp_path / "a.wav", ["এক", "দুই"], bad)


def test_speak_lines_keeps_directions_out_of_the_spoken_text(tmp_path, monkeypatch):
    import base64
    import io

    from autopilot import voice as voice_mod
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000), w.writeframes(b"\x01\x00" * 24000)
    sent = {}

    class Client:
        def post(self, url, headers, json, timeout):
            sent["url"], sent["body"] = url, json
            data = base64.b64encode(buf.getvalue()).decode()
            return type("R", (), {"status_code": 200, "json": lambda s: {"steps": [{"content": [{"type": "audio", "data": data}]}]}})()

    v = voice_mod.GeminiVoice("k", "gemini-3.8-flash-tts", "Leda", "[cheeky sister; in this episode: cashes in]", client=Client())
    assert v.speak_lines([("এক", "smug"), ("দুই", "")], tmp_path / "o.wav") == pytest.approx(1.0)
    content = sent["body"]["input"][0]["content"]
    assert [c["text"] for c in content] == ["এক", "<long pause>", "দুই"]
    assert content[0]["annotations"][0]["style"] == "smug; cheeky sister; in this episode: cashes in"
    assert sent["url"].endswith("/interactions")


def test_a_script_without_staging_can_be_drawn_for_the_bangla_comedy():
    """Scripts from the dashboard have no hand-written staging, and may call Ammu by her name."""
    from autopilot.shows.paint import auto_staging
    show = Path("series/bangla-comedy")
    cast = json.loads((show / "cast.json").read_text(encoding="utf-8"))
    ep = {"scenes": [{"place": "bedroom", "lines": [{"who": "Tahsin"}, {"who": "Shahana"}, {"who": "Mahmud sir"}]}]}
    assert auto_staging(ep, show / "places", cast)["scenes"][0]["start"] == ["tahsin", "ammu", "mahmud"]
