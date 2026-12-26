import json
from pathlib import Path

import pytest

from autopilot import writers_room as wr

BIBLE = Path(__file__).resolve().parents[1] / "series" / "bangla-comedy" / "bible.md"


def line(who="Tahsin", text="আম্মু, কাল আমার office এ meeting!", **kw):
    return {"who": who, "text": text, "expression": "worried", "pose": "stop", "camera": "pan", **kw}


def episode(n_lines=17, **kw):
    ln = line(text="আম্মু কাল আমার office এ একটা বড় meeting আছে বুঝছো")  # 9 words
    return {"title": "রিশতা vs Meeting", "logline": "A rishta lands on presentation day.", "flags": [],
            "scenes": [{"place": "bedroom", "start": ["Tahsin"], "lines": [dict(ln, pause=1, reactions={"Tahsin": "sad"}), *(dict(ln) for _ in range(n_lines - 1))]}],
            "reels": [{"from_line": 0, "to_line": 5, "why": "own hook"}], **kw}


COMEDY = wr.profile_for(None)


class FakeLLM:
    def __init__(self, answers):
        self.answers, self.prompts, self.calls = list(answers), [], 0

    def complete(self, prompt):
        self.prompts.append(prompt)
        self.calls += 1
        a = self.answers.pop(0)
        return a if isinstance(a, str) else json.dumps(a, ensure_ascii=False)


def verdict(score, v="pass", **kw):
    return {"score": score, "verdict": v, "notes": [] if v == "pass" else ["weak ending"], "fixes": [], "best": "x", "retell": "He has a meeting.", **kw}


def test_cast_names_include_nicknames():
    names = wr.cast_names(BIBLE.read_text(encoding="utf-8"))
    for n in ("Tahsin", "Nabila", "Shahana", "Ammu", "Kamrul", "Abbu", "Zubu", "Mahmud"):
        assert n in names


def test_good_episode_passes_free_checks():
    assert wr.validate(episode(), ["Tahsin"], COMEDY) == []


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
    assert wr.validate(ep, ["Tahsin"], COMEDY) == []
    for ln in ep["scenes"][0]["lines"][:10]:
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
    bad["scenes"][0]["lines"][0]["who"] = "Nabila"
    writer = FakeLLM([bad, good])
    judges = FakeLLM([verdict(9, needs_owner_signoff=False, reasons=[]) for _ in wr.JUDGES])
    history = wr.run_room(writer, judges, BIBLE.read_text(encoding="utf-8"), "an idea", profile={**wr.profile_for(None), "able": ABLE})
    assert history[-1].script["scenes"][0]["lines"][0]["who"] == "Tahsin"
    assert "Only these characters can speak or appear: Tahsin, Ammu, Samira, Abbu, Mahmud" in writer.prompts[0]
    assert "'Nabila' has no drawing or voice" in writer.prompts[1]


def test_painted_shows_get_their_places_painted_so_only_the_cast_is_limited(tmp_path):
    (tmp_path / "places").mkdir()
    (tmp_path / "places" / "hut.jpg").write_bytes(b"x")
    assert wr.can_show(tmp_path, "painted") == {}
    assert wr.can_show(tmp_path, "rig") == {"places": ["hut"]}


SAMPLE = json.loads((BIBLE.parent / "episodes" / "ep02.json").read_text(encoding="utf-8"))
SHOW = {**COMEDY, "able": ABLE}


def broken(line, **change):
    ep = json.loads(json.dumps(SAMPLE))
    wr.lines(ep)[line].update(change)
    return wr.validate(ep, wr.cast_names(BIBLE.read_text(encoding="utf-8")), SHOW)


def test_the_approved_sample_passes_every_free_check():
    assert broken(0) == []


@pytest.mark.parametrize("line, change, problem", [
    (0, dict(enter=["Ammu"]), "kept from Ammu, who is standing in the room"),  # the fault of the first cloud episode
    (2, dict(enter=[]), "Abbu speaks but is not in the room"),
    (6, dict(offscreen=False), "Ammu speaks but is not in the room"),
    (8, dict(offscreen=True), "voice cannot come from outside"),
    (6, dict(reactions={"Ammu": "angry"}), "reacts but is not in the room"),
    (6, dict(reactions={}), "a pause needs"),
    (6, dict(pause=9), "pause must be"),
    (6, dict(sound="explosion"), "sound"),
    (1, dict(show={"phone": {"from": "Ammu", "text": "এক " * 20}}), "1 to 12 words"),
    (1, dict(show={"car": 1}), "one \"phone\" or one \"money\""),
    (3, dict(exit=["Mahmud sir"]), "leaves but was not in the room"),
    (3, dict(enter="Ammu"), "must be a list of names"),
])
def test_staging_that_does_not_fit_the_words_is_caught(line, change, problem):
    assert any(problem in p for p in broken(line, **change)), broken(line, **change)


def test_one_situation_has_a_size():
    ep = episode(n_lines=40)
    ep["scenes"][0]["lines"][0].update(pause=0, reactions={})
    problems = " ".join(wr.validate(ep, ["Tahsin"], COMEDY))
    assert "40 lines" in problems and "spoken words" in problems and "no pause anywhere" in problems


def test_the_first_time_viewer_sees_only_what_a_viewer_sees_and_the_plot_judge_hears_the_retelling():
    llm = FakeLLM([verdict(9, retell="A son hides money.")] + [verdict(9)] * (len(wr.JUDGES) - 1))
    wr.judge(llm, "THE-BIBLE", SAMPLE, SHOW)
    viewer, plot = llm.prompts[:2]
    assert "THE-BIBLE" not in viewer and SAMPLE["logline"] not in viewer and "kept from" not in viewer
    assert "[Abbu comes in]" in viewer and "heard from outside the room" in viewer
    assert "A son hides money." in plot and SAMPLE["logline"] in plot and "kept from Ammu" in plot


def test_a_viewer_who_does_not_retell_is_asked_again():
    llm = FakeLLM([verdict(9, retell=""), verdict(9)] + [verdict(9)] * (len(wr.JUDGES) - 1))
    wr.judge(llm, "B", SAMPLE, SHOW)
    assert "retell is missing" in llm.prompts[1]


def test_a_saved_script_is_made_as_it_is_when_its_title_is_the_idea(tmp_path, monkeypatch):
    from unicodedata import normalize
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(wr, "ask_json", lambda *a, **k: pytest.fail("no model may be asked"))
    idea = " " + normalize("NFD", SAMPLE["title"]) + "\n"
    assert wr.main(["write", "--bible", str(BIBLE), "--brief", idea, "--out", str(tmp_path), "--name", "script"]) == 0
    assert json.loads((tmp_path / "script.json").read_text(encoding="utf-8")) == SAMPLE
    assert "not asked" in (tmp_path / "script.md").read_text(encoding="utf-8")
    assert wr.saved_script(BIBLE.parent, SAMPLE["title"] + " again") is None and wr.saved_script(BIBLE.parent, "") is None


def test_the_approved_episode_is_the_standard_for_writer_and_ear_but_not_for_the_first_time_viewer():
    example = wr.examples(BIBLE.parent)
    assert SAMPLE["title"] in example and example.count("TITLE:") == 1  # ep01 is not marked approved
    writer, judges = FakeLLM([episode()]), FakeLLM([verdict(9)] * len(wr.JUDGES))
    wr.judge(judges, "B", episode(), {**COMEDY, "example": example})
    seen = {name: SAMPLE["title"] in p for name, p in zip(wr.JUDGES, judges.prompts)}
    assert seen["humour"] and seen["bangla_ear"] and not seen["viewer"]
    wr.run_room(writer, FakeLLM([verdict(9)] * len(wr.JUDGES)), BIBLE.read_text(encoding="utf-8"), "an idea", profile={**COMEDY, "example": example})
    assert SAMPLE["title"] in writer.prompts[0] and "Never reuse its situation" in writer.prompts[0]


def test_a_worse_rewrite_does_not_replace_a_better_draft():
    good, bad = wr.Round({"title": "first"}, {"a": verdict(9), "b": verdict(7, "fix")}), wr.Round({"title": "second"}, {"a": verdict(7, "fix"), "b": verdict(7, "fix")})
    assert wr.best([good, bad]) is good and wr.best([bad, good]) is good
    assert wr.report([good, bad], "x").startswith("# first")
