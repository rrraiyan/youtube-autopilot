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


def test_batched_voicing_makes_one_request_per_character(tmp_path):
    ep = {"scenes": [{"lines": [{"who": "Tahsin", "text": "এক দুই"}, {"who": "Ammu", "text": "তিন"}, {"who": "Tahsin", "text": "চার পাঁচ"}]}]}
    asked = []

    def speak(key, text, path):
        asked.append((key, text.count(voices.PAUSE) + 1))
        tone_then_silence(path, [(0.8, 1.2)] * (text.count(voices.PAUSE)) + [(0.8, 0.2)])

    paths = voices.voice_batched(ep, CAST, tmp_path, speak, sleep=lambda s: None)
    assert asked == [("tahsin", 2), ("ammu", 1)] and all(p.exists() for p in paths)


def test_each_batched_line_carries_its_own_emotion_cue(tmp_path):
    ep = {"scenes": [{"lines": [{"who": "Tahsin", "text": "এক", "expression": "shocked"},
                                {"who": "Tahsin", "text": "দুই", "expression": "neutral"}]}]}
    sent = []

    def speak(key, text, path):
        sent.append(text)
        tone_then_silence(path, [(0.8, 1.2), (0.8, 0.2)])

    voices.voice_batched(ep, CAST, tmp_path, speak, sleep=lambda s: None)
    assert sent == [f"[shocked] এক{voices.PAUSE}দুই"]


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
