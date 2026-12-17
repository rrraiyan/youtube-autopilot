import pytest

from autopilot import __main__ as cli


@pytest.fixture
def captured(monkeypatch, tmp_path, fake_kit):
    seen = {}

    def fake_make_video(topic, urls, out, cache, playbook, *a, **k):
        seen["playbook"] = playbook
        return tmp_path, []

    monkeypatch.setattr(cli, "make_video", fake_make_video)
    monkeypatch.setattr(cli, "KokoroVoice", lambda *a: None)  # changed with Step 1: voice and speed are passed
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    return seen


def test_notes_appended_to_playbook(captured, tmp_path):
    notes = tmp_path / "notes.txt"
    notes.write_text("Titles: keep short", encoding="utf-8")
    assert cli.main(["--notes", str(notes), "--out", str(tmp_path), "--", "topic"]) == 0
    assert "## Learned from the owner's decisions\nTitles: keep short" in captured["playbook"]


def test_missing_notes_file_exits_2(captured, tmp_path, capsys):
    assert cli.main(["--notes", str(tmp_path / "nope.txt"), "--", "topic"]) == 2
    assert "Notes file not found" in capsys.readouterr().err
    assert "playbook" not in captured
