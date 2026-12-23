import base64
import json
import wave

import httpx
import pytest

from autopilot.align import Alignment, SentenceTimes, Word, spread_words
from autopilot import calllog, voice as voice_module
from autopilot.align import align_words
from autopilot.voice import CHUNK_WORDS, Narration, even_pace, GeminiVoice, quiet_point, VoiceError, VoiceSlot, cache_key, chunk_text, make_chunks, voice_sentences, wav_seconds


def write_wav(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(bytes(2 * round(24000 * seconds)))


class FakeTTS:
    """Stands for a Gemini model (or Kokoro): 0.3 s per word; `fail` is how many of its first calls raise."""

    def __init__(self, engine, fail=0, voice="Charon"):
        self.engine, self.voice_name, self.style_tags, self.name = engine, voice, "[tense]", engine
        self.fail, self.calls, self.texts = fail, 0, []

    def speak(self, text, path):
        self.calls += 1
        self.texts.append(text)
        if self.calls <= self.fail:
            raise VoiceError(f"{self.engine}: HTTP 429")
        write_wav(path, 0.3 * len(text.split()))
        return 0.0


def fake_align(*ratios):
    """An aligner that says every word lasts 0.3 s and reports the given match ratios, one per call (then 1.0)."""
    queue = list(ratios)

    def align(path, sentences):
        ratio, t, out = (queue.pop(0) if queue else 1.0), 0.0, []
        for s in sentences:
            words = spread_words(s, t, t + 0.3 * len(s.split()))
            out.append(SentenceTimes(words[0].start, words[-1].end, words))
            t = words[-1].end
        return Alignment(ratio, out)

    return align


TEXTS = [["One two three.", "Four five six."], ["Seven eight nine ten."], ["Eleven twelve."]]


def test_chunks_are_whole_sections_up_to_the_word_cap():
    assert [len(c) for c in make_chunks(TEXTS, cap=900)] == [4]  # everything fits: one call
    # sections 0 (6 words) and 1 (4) fit in 10 words; section 2 starts a new chunk
    chunks = make_chunks(TEXTS, cap=10)
    assert [[(n, j) for n, j, _ in c] for c in chunks] == [[(0, 0), (0, 1), (1, 0)], [(2, 0)]]


def test_a_section_over_the_cap_is_cut_between_sentences():
    chunks = make_chunks([["a b c.", "d e f.", "g h i."]], cap=6)
    assert [[j for _, j, _ in c] for c in chunks] == [[0, 1], [2]]


def test_chunk_text_has_a_blank_line_between_sections():
    assert chunk_text(make_chunks(TEXTS)[0]) == "One two three. Four five six.\n\nSeven eight nine ten.\n\nEleven twelve."


def test_cache_key_changes_with_engine_voice_style_and_text():
    base = cache_key("m1", "Charon", "[low]", "text")
    assert base == cache_key("m1", "Charon", "[low]", "text")
    assert len({base, cache_key("m2", "Charon", "[low]", "text"), cache_key("m1", "Puck", "[low]", "text"),
                cache_key("m1", "Charon", "[high]", "text"), cache_key("m1", "Charon", "[low]", "other")}) == 5


def test_one_call_voices_the_script_and_each_sentence_gets_its_own_file(tmp_path):
    a = FakeTTS("model-a")
    slot = VoiceSlot([a], None, align=fake_align())
    out = slot.voice_script(TEXTS, tmp_path, None)
    info = out.info()
    assert a.calls == 1 and {k: info[k] for k in ("engine", "voice", "calls")} == {"engine": "model-a", "voice": "Charon", "calls": 1}
    assert info["pace"]["target_wpm"] == 155 and set(info["pace"]["before"]) == {0, 1, 2}  # 0.3 s a word (200 wpm): slowed toward the 155 cap
    assert [len(p) for p in out.paths] == [2, 1, 1]
    assert out.lengths[0][0] == pytest.approx(0.9 / 0.88, abs=0.04)  # three words of 0.3 s, slowed by the most allowed (12%)
    assert [w.text for w in out.words[0][0]] == ["One", "two", "three."]
    assert out.words[0][0][0].start == pytest.approx(0.0, abs=0.01)  # times count from the start of the sentence's file


def test_falls_to_the_next_model_when_one_fails(tmp_path):
    a, b = FakeTTS("model-a", fail=9), FakeTTS("model-b")
    out = VoiceSlot([a, b], None, align=fake_align()).voice_script(TEXTS, tmp_path, None)
    assert (a.calls, b.calls) == (2, 1)  # a is asked once more after a wait, then b takes over
    assert out.engine == "model-b" and out.calls == 3


def test_a_mismatched_recording_is_made_once_more_then_the_next_model_takes_it(tmp_path):
    a, b = FakeTTS("model-a"), FakeTTS("model-b")
    out = VoiceSlot([a, b], None, align=fake_align(0.5, 0.95)).voice_script(TEXTS, tmp_path, None)
    assert a.calls == 2 and b.calls == 0 and out.engine == "model-a"  # the second try matched
    a, b = FakeTTS("model-a"), FakeTTS("model-b")
    out = VoiceSlot([a, b], None, align=fake_align(0.5, 0.5, 0.95)).voice_script(TEXTS, tmp_path, None)
    assert a.calls == 2 and b.calls == 1 and out.engine == "model-b"


def test_words_the_voice_made_up_are_noticed_even_in_a_long_recording():
    script = [f"Sentence number {n} says something about gravity and light today." for n in range(40)]
    heard = [Word(w, i * 0.3, i * 0.3 + 0.3) for i, w in enumerate(" ".join(script).split())]
    made_up = "Would you rather be torn apart atom by atom or watch the whole universe vanish".split()
    spoilt = align_words(script, heard[:200] + [Word(w, 0, 0) for w in made_up] + heard[200:])
    assert spoilt.ratio > 0.95 and "torn apart" in spoilt.extra  # the ratio alone lets it through
    assert align_words(script, heard).extra == ""
    number = align_words(["The value is 10^-25 metres wide."], [Word(w, 0, 0) for w in "The value is 10 to the negative 25 metres wide".split()])
    assert number.extra == ""


def test_a_recording_with_made_up_words_is_made_again(tmp_path):
    good, takes = fake_align(), []

    def align(path, sentences):
        a = good(path, sentences)
        takes.append(path)
        a.extra = "would you rather" if len(takes) == 1 else ""
        return a

    a, cache = FakeTTS("model-a"), tmp_path / "cache"
    out = VoiceSlot([a], None, align=align).voice_script(TEXTS, tmp_path, cache)
    assert a.calls == 2 and out.engine == "model-a" and len(list(cache.glob("*.wav"))) == 1


def test_whole_video_goes_to_kokoro_when_gemini_cannot_finish_it(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOPILOT_ALLOW_KOKORO", "1")
    class Flaky(FakeTTS):  # the first chunk works, the second never does
        def speak(self, text, path):
            if "Eleven" in text:
                self.calls += 1
                raise VoiceError("HTTP 429")
            return super().speak(text, path)

    a, b, kokoro = Flaky("model-a"), Flaky("model-b"), FakeTTS("kokoro", voice="af_heart")
    slot = VoiceSlot([a, b], lambda: kokoro, align=fake_align(), cap=10)
    out = slot.voice_script(TEXTS, tmp_path, None)
    assert out.engine == "kokoro" and out.voice == "af_heart"  # one voice for the whole video
    assert kokoro.calls == 4  # every sentence again, none of the Gemini chunk 1 audio kept
    assert out.calls == 4 + 6  # kokoro's sentences plus the Gemini requests already spent (each model: 1 ok, 2 refused)
    assert any(d["kind"] == "voice" for d in calllog.LOG.degraded())
    assert [len(p) for p in out.paths] == [2, 1, 1]
    assert out.words[0][0][-1].end == pytest.approx(out.lengths[0][0])  # words spread over the sentence


def test_no_engine_left_is_an_error(tmp_path):
    with pytest.raises(VoiceError):
        VoiceSlot([FakeTTS("a", fail=9)], None, align=fake_align()).voice_script(TEXTS, tmp_path, None)


def test_chunks_are_cached_and_a_bad_recording_is_not(tmp_path):
    cache = tmp_path / "cache"
    a = FakeTTS("model-a")
    VoiceSlot([a], None, align=fake_align()).voice_script(TEXTS, tmp_path, cache)
    again = VoiceSlot([a], None, align=fake_align()).voice_script(TEXTS, tmp_path, cache)
    assert a.calls == 1 and again.calls == 0  # the second run is free
    assert len(list(cache.glob("*.wav"))) == 1
    b, cache2 = FakeTTS("model-b"), tmp_path / "cache2"
    with pytest.raises(VoiceError):
        VoiceSlot([b], None, align=fake_align(0.2, 0.2)).voice_script(TEXTS, tmp_path, cache2)
    assert not list(cache2.glob("*.wav"))


def test_plain_voice_speaks_sentence_by_sentence_with_spread_words(tmp_path):
    k = FakeTTS("kokoro", voice="af_heart")
    out = voice_sentences(k, TEXTS, tmp_path, None)
    assert k.calls == 4 and out.info()["engine"] == "kokoro"
    assert wav_seconds(out.paths[1][0]) == pytest.approx(1.2, abs=0.01)
    assert out.words[1][0][0].start == 0.0


def reply(pcm):
    return {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(pcm).decode()}}]}}]}


def test_gemini_voice_posts_the_style_tag_and_voice_name_and_writes_a_wav(tmp_path):
    seen = {}

    def handler(request):
        seen["body"], seen["key"], seen["url"] = json.loads(request.content), request.headers["x-goog-api-key"], str(request.url)
        return httpx.Response(200, json=reply(bytes(48000)))

    v = GeminiVoice("k-secret", "gemini-3.8-flash-tts", "Charon", "[low, tense]", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert v.speak("Hello there.", tmp_path / "o.wav") == pytest.approx(1.0)
    assert seen["body"]["contents"][0]["parts"][0]["text"] == "[low, tense] Hello there."
    assert seen["body"]["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Charon"
    assert seen["key"] == "k-secret" and "k-secret" not in seen["url"] and "gemini-3.8-flash-tts:generateContent" in seen["url"]


def test_gemini_voice_keeps_only_the_sound_when_the_answer_is_a_whole_wav_file(tmp_path):
    sound = bytes(range(256)) * 188  # 48128 bytes, about 1 second
    fmt = (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + (24000).to_bytes(4, "little") + (48000).to_bytes(4, "little") \
        + (2).to_bytes(2, "little") + (16).to_bytes(2, "little")
    meta = b"C2PA perceptible SynthID watermark metadata"  # odd length: padded
    chunks = b"fmt " + len(fmt).to_bytes(4, "little") + fmt + b"data" + len(sound).to_bytes(4, "little") + sound \
        + b"meta" + len(meta).to_bytes(4, "little") + meta + b"\0"
    answer = b"RIFF" + (4 + len(chunks)).to_bytes(4, "little") + b"WAVE" + chunks
    v = GeminiVoice("k", "m", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=reply(answer)))))
    v.speak("Hello.", tmp_path / "o.wav")
    with wave.open(str(tmp_path / "o.wav")) as w:
        assert w.readframes(w.getnframes()) == sound  # no header click, no metadata crackle


@pytest.mark.parametrize("response", [httpx.Response(429, text="quota"), httpx.Response(503), httpx.Response(200, json={"candidates": []}),
                                      httpx.Response(200, json=reply(b"\0\0"))])
def test_gemini_voice_errors_become_voice_errors(tmp_path, response):
    v = GeminiVoice("k", "m", client=httpx.Client(transport=httpx.MockTransport(lambda r: response)))
    with pytest.raises(VoiceError):
        v.speak("Hello there.", tmp_path / "o.wav")


def test_gemini_voice_timeout_becomes_a_voice_error_without_the_key(tmp_path):
    def slow(request):
        raise httpx.ReadTimeout("timed out", request=request)

    v = GeminiVoice("k-secret", "m", client=httpx.Client(transport=httpx.MockTransport(slow)))
    with pytest.raises(VoiceError) as e:
        v.speak("Hello there.", tmp_path / "o.wav")
    assert "k-secret" not in str(e.value)


LONG = [[f"Sentence {k} says word{k} again and again and again." for k in range(100)]]  # 100 sentences of 9 words


def heard_words(skip_from=None, tail_cut=0):
    """What a recognizer would hear for LONG: every word 0.3 s apart, optionally nothing from word index skip_from on."""
    words = [w for s in LONG[0] for w in s.split()]
    if skip_from is not None:
        words = words[:skip_from]
    return [Word(w, 0.3 * i, 0.3 * i + 0.25) for i, w in enumerate(words)]


def test_a_voice_that_drops_the_last_tenth_is_caught_even_though_the_whole_chunk_ratio_passes(tmp_path):
    a = FakeTTS("model-a")
    heard = heard_words(skip_from=810)  # last 90 of 900 words never spoken
    full = align_words(LONG[0], heard)
    assert full.ratio >= 0.85  # the old check would have accepted this
    slot = VoiceSlot([a], None, align=lambda path, lines: align_words(lines, heard), cap=900)  # one 900-word take
    out = slot.voice_script(LONG, tmp_path, None)  # the only engine: kept as the last resort, but the loss is named
    assert len(out.issues) == 10


def test_missing_sentences_become_issues_when_nothing_else_can_voice_the_script(tmp_path):
    a = FakeTTS("model-a")
    heard = heard_words(skip_from=810)
    slot = VoiceSlot([a], None, align=lambda path, lines: align_words(lines, heard), cap=900)  # one 900-word take
    out = slot._gemini_script(a, LONG, tmp_path, None, True)  # the last engine, no Kokoro behind it: keep the audio, name what is lost
    assert len(out.issues) == 10 and "Sentence 99" in out.issues[-1]


def test_all_chunks_use_one_engine_and_a_failure_restarts_with_the_next(tmp_path):
    class FailsSecondChunk(FakeTTS):
        def speak(self, text, path):
            if "Eleven" in text:
                self.calls += 1
                raise VoiceError("HTTP 429")
            return super().speak(text, path)

    a, b = FailsSecondChunk("model-a"), FakeTTS("model-b")
    out = VoiceSlot([a, b], None, align=fake_align(), cap=10).voice_script(TEXTS, tmp_path, None)
    assert out.engine == "model-b" and (a.calls, b.calls) == (3, 2)  # model-b voiced both chunks, not "a+b"


def test_cached_chunks_are_reused_when_the_script_restarts(tmp_path):
    class FailsSecondChunk(FakeTTS):
        def speak(self, text, path):
            if "Eleven" in text:
                self.calls += 1
                raise VoiceError("HTTP 429")
            return super().speak(text, path)

    cache, a = tmp_path / "cache", FailsSecondChunk("model-a")
    with pytest.raises(VoiceError):
        VoiceSlot([a], None, align=fake_align(), cap=10).voice_script(TEXTS, tmp_path, cache)
    again = FakeTTS("model-a")
    out = VoiceSlot([again], None, align=fake_align(), cap=10).voice_script(TEXTS, tmp_path, cache)
    assert again.calls == 1 and out.engine == "model-a"  # chunk 1 came from the cache


def test_no_aligner_keeps_the_gemini_audio_and_estimates_times_before_any_paid_call(tmp_path):
    a, order = FakeTTS("model-a"), []
    ready = lambda: order.append(a.calls) or False

    def never(path, lines):
        raise AssertionError("must not be asked")

    out = VoiceSlot([a], None, align=never, aligner_ready=ready).voice_script(TEXTS, tmp_path, None)
    assert order == [0] and a.calls == 1 and out.engine == "model-a"  # checked before the first request
    assert "estimated" in out.note and out.info()["note"] == out.note
    assert out.words[0][0][-1].end == pytest.approx(out.lengths[0][0], abs=0.4)


def test_gemini_voice_retries_once_on_429_after_retry_after(tmp_path, monkeypatch):
    waits, answers = [], [httpx.Response(429, headers={"retry-after": "100"}), httpx.Response(200, json=reply(bytes(48000)))]
    monkeypatch.setattr(voice_module, "_sleep", waits.append)
    v = GeminiVoice("k", "m", client=httpx.Client(transport=httpx.MockTransport(lambda r: answers.pop(0))))
    assert v.speak("Hello there.", tmp_path / "o.wav") == pytest.approx(1.0)
    assert waits == [30.0]  # capped at 30 s


def test_gemini_voice_retry_default_wait_and_second_failure(tmp_path, monkeypatch):
    waits, calls = [], []
    monkeypatch.setattr(voice_module, "_sleep", waits.append)

    def handler(request):
        calls.append(1)
        return httpx.Response(503)

    v = GeminiVoice("k", "m", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(VoiceError):
        v.speak("Hello there.", tmp_path / "o.wav")
    assert waits == [5.0] and len(calls) == 2


def test_punctuation_only_tokens_are_not_words():
    out = align_words(["Rome — fell."], [Word("Rome", 0, 1), Word("fell", 1, 2)])
    assert [w.text for w in out.sentences[0].words] == ["Rome", "fell."] and out.matched == [[True, True]]


def test_cuts_fall_at_the_quietest_moment_between_sentences():
    rate = 24000
    loud = array_of(rate, 1.0, 8000) + array_of(rate, 0.3, 40) + array_of(rate, 0.7, 8000)  # a faint breath inside the gap
    cut = quiet_point(loud, rate, 0.9, 1.9)  # whisper said sentence 1 ended at 0.9 and 2 began at 1.9
    assert 1.0 <= cut <= 1.3  # inside the quiet part, not at the 0.9 s end or the middle of the gap
    assert quiet_point(bytes(48000), rate, 0.2, 0.4) == pytest.approx(0.3, abs=0.01)  # all silence: the middle


def array_of(rate, seconds, amplitude):
    import struct

    return struct.pack("<h", amplitude) * round(rate * seconds)


# ---- steady pace: sections are stretched to the median pace ----

def pace_narration(tmp_path, specs):
    """specs: per section (words, seconds) of one sentence each; the WAV is a tone so ffmpeg has sound to stretch."""
    out = Narration()
    for n, (count, seconds) in enumerate(specs):
        path = tmp_path / f"s{n}_0.wav"
        write_wav(path, seconds)
        out.paths.append([path])
        out.lengths.append([seconds])
        out.words.append([spread_words(" ".join(["w"] * count), 0.0, seconds)])
    return out


def test_chunk_cap_is_450_words():
    assert CHUNK_WORDS == 450
    lines = [["w " * 100 + "end."] for _ in range(6)]  # six sections of 101 words
    assert [len(c) for c in make_chunks(lines)] == [4, 2]


def test_slow_section_is_sped_up_and_word_times_shrink(tmp_path):
    # 10 words/s, 10 w/s, 8.4 w/s (slow): median 10 -> factor 1.19 clamps to 1.12? use 9 w/s -> factor 1.11
    out = pace_narration(tmp_path, [(100, 10.0), (100, 10.0), (100, 11.1)])
    old_end = out.words[2][0][-1].end
    even_pace(out)
    f = (100 / 10.0) / (100 / 11.1)
    assert out.lengths[2][0] == pytest.approx(11.1 / f, abs=0.05) and out.lengths[0][0] == 10.0
    assert out.words[2][0][-1].end == pytest.approx(old_end / f, abs=0.05)
    assert wav_seconds(out.paths[2][0]) == pytest.approx(11.1 / f, abs=0.05)
    assert out.pace["target_wpm"] == 600 and out.pace["after"][2] == 600 and out.pace["before"][2] < 600
    assert "pace" in out.info()


def test_section_within_four_percent_is_untouched(tmp_path):
    out = pace_narration(tmp_path, [(100, 10.0), (100, 10.0), (100, 10.3)])
    even_pace(out)
    assert out.lengths[2][0] == 10.3 and wav_seconds(out.paths[2][0]) == pytest.approx(10.3, abs=0.001)


def test_pace_change_is_clamped(tmp_path):
    out = pace_narration(tmp_path, [(100, 10.0), (100, 10.0), (100, 20.0)])
    even_pace(out)
    assert out.lengths[2][0] == pytest.approx(20.0 / 1.12, abs=0.05)


def test_the_even_pace_never_goes_above_the_cap(tmp_path):
    # issue 6: three even sections at 600 wpm with a 540 wpm cap are each slowed by 10%
    out = pace_narration(tmp_path, [(100, 10.0), (100, 10.0), (100, 10.0)])
    even_pace(out, max_wpm=540)
    assert out.pace["target_wpm"] == 540 and all(out.lengths[n][0] == pytest.approx(10.0 / 0.9, abs=0.05) for n in range(3))


def test_ffmpeg_failure_keeps_the_original(tmp_path, monkeypatch, capsys):
    out = pace_narration(tmp_path, [(100, 10.0), (100, 10.0), (100, 12.0)])
    monkeypatch.setattr(voice_module, "_stretch_wav", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    even_pace(out)
    assert out.lengths[2][0] == 12.0 and wav_seconds(out.paths[2][0]) == pytest.approx(12.0, abs=0.001)
    assert "Voice pace: section 2 left as is (boom)" in capsys.readouterr().out


def test_reaching_kokoro_stops_the_run_unless_it_is_allowed(tmp_path, monkeypatch):
    monkeypatch.delenv("AUTOPILOT_ALLOW_KOKORO", raising=False)
    kokoro = FakeTTS("kokoro", voice="af_heart")
    with pytest.raises(VoiceError, match="AUTOPILOT_ALLOW_KOKORO"):
        VoiceSlot([FakeTTS("a", fail=9)], lambda: kokoro, align=fake_align()).voice_script(TEXTS, tmp_path, None)
    assert kokoro.calls == 0
    # a profile that has no Gemini voice at all uses Kokoro on purpose
    assert VoiceSlot([], lambda: kokoro, align=fake_align()).voice_script(TEXTS, tmp_path, None).engine == "kokoro"


def test_the_reels_start_with_the_engine_that_voiced_the_long_video(tmp_path):
    a, b = FakeTTS("model-a", fail=9), FakeTTS("model-b")
    slot = VoiceSlot([a, b], None, align=fake_align())
    assert slot.voice_script(TEXTS, tmp_path, None).engine == "model-b"
    a_calls = a.calls
    assert slot.voice_script(TEXTS, tmp_path, None).engine == "model-b" and a.calls == a_calls  # b first this time: a is not asked


def test_a_failed_chunk_waits_then_asks_the_same_model_again(tmp_path):
    a = FakeTTS("model-a", fail=1)
    out = VoiceSlot([a], None, align=fake_align()).voice_script(TEXTS, tmp_path, None)
    assert a.calls == 2 and out.engine == "model-a"


def test_a_missing_aligner_is_its_own_error_not_a_voice_failure(tmp_path, monkeypatch):
    from autopilot.align import AlignerError

    def deaf(path, lines):
        raise AlignerError("no way to listen")

    kokoro = FakeTTS("kokoro")
    monkeypatch.setenv("AUTOPILOT_ALLOW_KOKORO", "1")
    with pytest.raises(AlignerError):
        VoiceSlot([FakeTTS("a"), FakeTTS("b")], lambda: kokoro, align=deaf).voice_script(TEXTS, tmp_path, None)
    assert kokoro.calls == 0
