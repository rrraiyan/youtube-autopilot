import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from autopilot import claude_cli
from autopilot.sitcom import director, logic, prepare, voices
from autopilot.writers_room import cast_names

ROOT = Path(__file__).resolve().parents[1] / "series" / "bangla-comedy"
CAST = json.loads((ROOT / "cast.json").read_text(encoding="utf-8"))
EP = json.loads((ROOT / "episodes" / "ep01.json").read_text(encoding="utf-8"))
BIBLE = (ROOT / "bible.md").read_text(encoding="utf-8")
NAMES = cast_names(BIBLE)
N = len(director.all_lines(EP))


class Fake:
    """A model that gives the queued answers in order and remembers the prompts."""

    def __init__(self, *answers):
        self.answers, self.prompts, self.calls = list(answers), [], 0

    def complete(self, prompt):
        self.calls += 1
        self.prompts.append(prompt)
        return json.dumps(self.answers.pop(0), ensure_ascii=False)


HOLE = {"holes": [{"lines": [0, 39], "problem": "info sold back to its source", "severity": "major"}],
        "changes": [{"line": 0, "text": "ভাইয়া, তোর schedule আম্মুর কাছে বিক্রি করসি। তোর phone এর reminder থেকে নিসি।", "why": "x"}],
        "staging_notes": [], "through_line": "t"}
CLEAN = {"holes": [{"lines": [5], "problem": "small", "severity": "minor"}], "changes": [], "staging_notes": [], "through_line": "t"}
DIRECTION = {"through_line": "t", "arcs": {k: "starts calm, ends cornered" for k in
                                           {voices.character(CAST, ln["who"]) for ln in director.all_lines(EP)}},
             "lines": [{"line": i, "beat": "b", "delivery": "tense"} for i in range(N)]}


def test_changes_must_point_at_real_lines_and_keep_the_script_valid():
    assert logic.check_answer(EP, HOLE, NAMES) == []
    assert logic.check_answer(EP, {"changes": [{"line": N, "text": "x"}]}, NAMES)
    assert logic.check_answer(EP, {"changes": [{"line": 1, "text": "এক"}, {"line": 1, "text": "দুই"}]}, NAMES)
    assert logic.check_answer(EP, {"changes": [{"line": 1, "text": " "}]}, NAMES)
    assert logic.check_answer(EP, {"holes": [{"lines": [1], "problem": "p", "severity": "huge"}]}, NAMES)


def test_fix_repeats_until_no_major_hole_and_keeps_every_speaker():
    llm = Fake(HOLE, CLEAN)
    fixed, passes = logic.fix(llm, EP, BIBLE)
    assert len(passes) == 2 and llm.calls == 2
    assert "earlier pass already fixed" in llm.prompts[1] and "info sold back" in llm.prompts[1]
    assert director.all_lines(fixed)[0]["text"].endswith("reminder থেকে নিসি।")
    assert [ln["who"] for ln in director.all_lines(fixed)] == [ln["who"] for ln in director.all_lines(EP)]
    assert "reminder" not in director.all_lines(EP)[0]["text"]  # the original is not changed
    assert "before:" in logic.report(EP, fixed, passes)


def test_prepare_fixes_then_directs_and_skips_an_unchanged_script(tmp_path):
    llm = Fake(HOLE, CLEAN, DIRECTION)
    ready = prepare.prepare(llm, EP, BIBLE, CAST, tmp_path, log=lambda m: None)
    assert director.all_lines(ready)[0]["text"].endswith("reminder থেকে নিসি।")  # the director saw the fixed script
    assert director.all_lines(ready)[3]["delivery"] == "tense"
    assert (tmp_path / "ready.json").exists() and (tmp_path / "logic-report.md").exists()
    again = Fake()
    prepare.prepare(again, EP, BIBLE, CAST, tmp_path, log=lambda m: None)
    assert again.calls == 0


def test_claude_cli_sends_the_prompt_on_stdin_and_reads_the_result():
    seen = {}

    def run(args, input, **kw):
        seen["args"], seen["input"] = args, input.decode("utf-8")
        return SimpleNamespace(returncode=0, stdout=json.dumps({"result": "```json\n{\"a\": 1}\n```"}).encode(), stderr=b"")

    out = claude_cli.ClaudeCLI("opus", run=run, binary="claude").complete("বাংলা prompt")
    assert out == '{"a": 1}' and seen["input"] == "বাংলা prompt" and "--tools" in seen["args"]


def test_claude_cli_reports_a_missing_sign_in():
    run = lambda *a, **k: SimpleNamespace(returncode=1, stdout=json.dumps(  # noqa: E731
        {"is_error": True, "result": "Not logged in · Please run /login"}).encode(), stderr=b"")
    with pytest.raises(claude_cli.ClaudeError, match="Not logged in"):
        claude_cli.ClaudeCLI(run=run, binary="claude").complete("x")


def test_a_fix_that_explains_the_plot_is_too_long():
    long = {"changes": [{"line": 38, "text": " ".join(["শব্দ"] * 20)}]}
    assert any("too long" in p for p in logic.check_answer(EP, long, NAMES))


def test_prepare_stops_before_voicing_when_a_major_hole_is_left(tmp_path):
    stuck = {**HOLE, "changes": []}
    with pytest.raises(prepare.LogicHoles):
        prepare.prepare(Fake(stuck, stuck, stuck), EP, BIBLE, CAST, tmp_path, log=lambda m: None)
    assert (tmp_path / "logic-report.md").exists() and not (tmp_path / "ready.json").exists()
