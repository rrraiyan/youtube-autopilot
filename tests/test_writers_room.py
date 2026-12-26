import json
from pathlib import Path

import pytest

from autopilot import writers_room as wr

BIBLE = Path(__file__).resolve().parents[1] / "series" / "bangla-comedy" / "bible.md"


def line(who="Tahsin", text="আম্মু, কাল আমার office এ meeting!", **kw):
    return {"who": who, "text": text, "expression": "worried", "pose": "stop", "camera": "pan", **kw}


def episode(n_lines=40, **kw):
    ln = line(text="আম্মু কাল আমার office এ একটা বড় meeting আছে বুঝছো")  # 9 words
    return {"title": "রিশতা vs Meeting", "logline": "A rishta lands on presentation day.", "flags": [],
            "scenes": [{"place": "family flat", "lines": [dict(ln) for _ in range(n_lines)]}],
            "reels": [{"from_line": 0, "to_line": 5, "why": "own hook"}], **kw}


class FakeLLM:
    def __init__(self, answers):
        self.answers, self.prompts, self.calls = list(answers), [], 0

    def complete(self, prompt):
        self.prompts.append(prompt)
        self.calls += 1
        a = self.answers.pop(0)
        return a if isinstance(a, str) else json.dumps(a, ensure_ascii=False)


def verdict(score, v="pass", **kw):
    return {"score": score, "verdict": v, "notes": [] if v == "pass" else ["weak ending"], "fixes": [], "best": "x", **kw}


def test_cast_names_include_nicknames():
    names = wr.cast_names(BIBLE.read_text(encoding="utf-8"))
    for n in ("Tahsin", "Nabila", "Shahana", "Ammu", "Kamrul", "Abbu", "Zubu", "Mahmud"):
        assert n in names


def test_good_episode_passes_free_checks():
    assert wr.validate(episode(), ["Tahsin"]) == []


@pytest.mark.parametrize("change, problem", [
    (dict(who="Raju"), "not in the cast"),
    (dict(expression="furious"), "expression"),
    (dict(pose="dab"), "pose"),
    (dict(camera="drone"), "camera"),
])
def test_bad_lines_are_caught(change, problem):
    ep = episode()
    ep["scenes"][0]["lines"][3].update(change)
    assert any(problem in p for p in wr.validate(ep, ["Tahsin"]))


def test_mostly_bangla_but_english_lines_allowed():
    ep = episode()
    ep["scenes"][0]["lines"][0]["text"] = "Synergy is the key, Tahsin!"
    assert wr.validate(ep, ["Tahsin"]) == []
    for ln in ep["scenes"][0]["lines"][:20]:
        ln["text"] = "this whole line is in English now ok"
    assert any("Bangla script" in p for p in wr.validate(ep, ["Tahsin"]))


def test_failed_rewrite_keeps_the_last_draft():
    writer = FakeLLM([episode(), "bad", "bad", "bad"])
    judges = FakeLLM([verdict(5, "fix")] * len(wr.JUDGES))
    history = wr.run_room(writer, judges, BIBLE.read_text(encoding="utf-8"), "pilot", rounds=3)
    assert len(history) == 1


def test_length_and_reels_are_checked():
    assert any("spoken words" in p for p in wr.validate(episode(n_lines=5), ["Tahsin"]))
    assert any("reel" in p for p in wr.validate(episode(reels=[{"from_line": 3, "to_line": 99}]), ["Tahsin"]))


def test_room_rewrites_until_the_panel_passes():
    writer = FakeLLM([episode(), episode(title="রিশতা vs Meeting 2")])
    judges = FakeLLM([verdict(6, "fix")] + [verdict(8)] * (len(wr.JUDGES) - 1) + [verdict(9)] * len(wr.JUDGES))
    history = wr.run_room(writer, judges, BIBLE.read_text(encoding="utf-8"), "pilot", rounds=3)
    assert len(history) == 2 and wr.passed(history[-1].verdicts)
    assert "weak ending" in writer.prompts[1]  # the rewrite saw the panel's notes
    assert history[-1].script["title"].endswith("2")


def test_room_stops_after_the_last_round():
    writer = FakeLLM([episode(), episode()])
    judges = FakeLLM([verdict(5, "fix")] * 2 * len(wr.JUDGES))
    history = wr.run_room(writer, judges, BIBLE.read_text(encoding="utf-8"), "pilot", rounds=2)
    assert len(history) == 2 and not wr.passed(history[-1].verdicts)


def test_writer_gets_a_second_go_after_failing_checks():
    writer = FakeLLM(["not json", episode()])
    judges = FakeLLM([verdict(9)] * len(wr.JUDGES))
    wr.run_room(writer, judges, BIBLE.read_text(encoding="utf-8"), "pilot", rounds=1)
    assert writer.calls == 2 and "failed these checks" in writer.prompts[1]


def test_religion_or_group_needs_owner_signoff():
    ep = episode()
    assert not wr.needs_signoff(ep, {"safety": verdict(9, needs_owner_signoff=False)})
    assert wr.needs_signoff(ep, {"safety": verdict(9, needs_owner_signoff=True)})
    assert wr.needs_signoff(episode(flags=["Eid relatives"]), {})


def test_report_shows_scores_and_signoff():
    r = wr.Round(episode(), {"hook_plot": verdict(9), "safety": verdict(9, needs_owner_signoff=True)})
    text = wr.report([r], "gemini")
    assert "Owner sign-off needed:** yes" in text and "| 1 | 9 pass | 9 pass | 9.0 |" in text


def test_patient_retries_a_busy_model_then_gives_up():
    class Flaky:
        calls = 0

        def complete(self, prompt):
            self.calls += 1
            if self.calls < 3:
                raise RuntimeError("503")
            return "{}"

    waited = []
    assert wr.Patient(Flaky(), waits=(1, 2, 3), sleep=waited.append).complete("x") == "{}" and waited == [1, 2]

    class Dead:
        calls = 0

        def complete(self, prompt):
            raise TimeoutError

    with pytest.raises(wr.RoomError):
        wr.Patient(Dead(), waits=(1,), sleep=lambda s: None).complete("x")


ABLE = {"cast": json.loads(BIBLE.with_name("cast.json").read_text(encoding="utf-8")), "places": ["bedroom", "office"]}


def test_a_script_may_only_use_people_and_places_the_show_can_draw():
    """26 December 2026: a script gave lines to Nabila, who is in the bible but has no drawing or voice, and its run died."""
    ep = episode()
    ep["scenes"][0]["place"] = "office"
    ep["scenes"][0]["lines"][3]["who"] = "Mahmud sir"
    assert wr.not_shown(ep, ABLE) == []
    ep["scenes"][0]["lines"][4]["who"] = "Nabila"
    ep["scenes"][0]["place"] = "a café"
    problems = wr.validate(ep, ["Tahsin", "Nabila", "Mahmud"], {**wr.profile_for(None), "able": ABLE})
    assert any("'Nabila' has no drawing or voice" in p for p in problems) and any("'a café' has no picture" in p for p in problems)


def test_the_writer_is_told_who_and_where_and_a_wrong_draft_goes_back():
    bad, good = episode(), episode()
    good["scenes"][0]["place"] = "bedroom"
    bad["scenes"][0]["lines"][0]["who"] = "Nabila"
    writer = FakeLLM([bad, good])
    judges = FakeLLM([verdict(9, needs_owner_signoff=False, reasons=[]) for _ in wr.JUDGES])
    history = wr.run_room(writer, judges, BIBLE.read_text(encoding="utf-8"), "an idea", profile={**wr.profile_for(None), "able": ABLE})
    assert history[-1].script["scenes"][0]["place"] == "bedroom"
    assert "Only these characters can speak or appear: Tahsin, Ammu, Samira, Abbu, Mahmud" in writer.prompts[0]
    assert "'Nabila' has no drawing or voice" in writer.prompts[1]


def test_painted_shows_get_their_places_painted_so_only_the_cast_is_limited(tmp_path):
    (tmp_path / "places").mkdir()
    (tmp_path / "places" / "hut.jpg").write_bytes(b"x")
    assert wr.can_show(tmp_path, "painted") == {}
    assert wr.can_show(tmp_path, "rig") == {"places": ["hut"]}
