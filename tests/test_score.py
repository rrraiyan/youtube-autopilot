import json

from autopilot.score import ROWS, main
from fakes import FakeLLM


def _package(tmp_path):
    folder = tmp_path / "out" / "x"
    folder.mkdir(parents=True)
    script = {
        "title": "T", "sections": [
            {"narration": "One two three. Four five.", "shots": ["calm sea", "Gatun Lake"],
             "claims": [{"text": "c", "source_url": "u", "quote": "q"}]},
        ],
    }
    (folder / "script.json").write_text(json.dumps(script), encoding="utf-8")
    (folder / "metadata.json").write_text(
        json.dumps({"description": "d\n\nFootage:\nNASA - https://images.nasa.gov/details/x"}), encoding="utf-8"
    )
    return folder


def _answer(score=4):
    return json.dumps({k: {"score": score, "why": "ok"} for k in ROWS})


def test_score_writes_scorecard(tmp_path, capsys):
    folder = _package(tmp_path)
    llm = FakeLLM([_answer()])
    assert main([str(folder)], llm=llm) == 0
    card = json.loads((folder / "scorecard.json").read_text(encoding="utf-8"))
    assert card["total"] == 20 and card["out_of"] == 25 and set(card["scores"]) == set(ROWS)
    assert "cannot see" in card["note"]
    assert "NASA - https://images.nasa.gov" in llm.prompts[0] and "Gatun Lake" in llm.prompts[0]
    assert '"total": 20' in capsys.readouterr().out


def test_score_unreadable_answer_reports_error(tmp_path, capsys):
    folder = _package(tmp_path)
    for bad in ("not json", _answer(9), "[]"):
        assert main([str(folder)], llm=FakeLLM([bad])) == 1
    assert not (folder / "scorecard.json").exists()
    err = capsys.readouterr().err
    assert "Could not score" in err and "Traceback" not in err


def test_score_missing_package_reports_error(tmp_path):
    assert main([str(tmp_path / "nope")], llm=FakeLLM([])) == 1
