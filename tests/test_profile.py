import pytest

from autopilot import profile as prof
from autopilot.profile import available, load_profile
from autopilot.teach import main as teach


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(prof, "PROFILES", tmp_path)
    return tmp_path


def make(root, name, toml="", **files):
    d = root / name
    d.mkdir()
    (d / "profile.toml").write_text(toml, encoding="utf-8")
    (d / "playbook.md").write_text("PLAYBOOK " + name, encoding="utf-8")
    for fname, text in files.items():
        (d / fname).write_text(text, encoding="utf-8")
    return d


@pytest.mark.parametrize("name", ["geography", "history", "science"])
def test_real_profiles_load(name):
    p = load_profile(name)
    assert p.kind == "channel" and p.kokoro_voice[1:3] in ("f_", "m_") and p.brief().startswith(p.playbook)


def test_science_uses_nasa_and_others_do_not():
    assert load_profile("science").extra_image_sources == ["nasa"]
    assert load_profile("history").extra_image_sources == []


def test_default_without_name():
    p = load_profile(None)
    assert p.kokoro_voice == "af_heart" and p.speed == 1.0 and p.regions == ["US", "GB", "IN", "BD"] and p.playbook


def test_unknown_name_lists_available(capsys):
    with pytest.raises(SystemExit):
        load_profile("nope")
    err = capsys.readouterr().err
    assert "Unknown profile: nope" in err and "geography" in err and "_template" not in err


def test_template_is_not_a_profile():
    assert "_template" not in available() and (prof.PROFILES / "_template" / "profile.toml").is_file()


def test_brief_has_lessons_examples_and_brand(folder):
    d = make(folder, "shop", 'kind = "brand"\nweird = 1\n[brand]\nclaims_forbidden = ["cures all"]\n',
             **{"lessons.md": "- keep it short\n"})
    (d / "examples").mkdir()
    for i in range(4):
        (d / "examples" / f"{i}.txt").write_text(f"EX{i}" + "x" * 3000, encoding="utf-8")
    p = load_profile("shop")
    brief = p.brief()
    assert brief.startswith("PLAYBOOK shop") and "Lessons learned" in brief and "keep it short" in brief
    assert "EX0" in brief and "EX2" in brief and "EX3" not in brief and "x" * 1600 not in brief
    assert "Brand constraints" in brief and "cures all" in brief
    assert p.raw["weird"] == 1  # unknown keys are kept


def test_channel_brief_has_no_brand_section(folder):
    make(folder, "plain")
    assert load_profile("plain").brief() == "PLAYBOOK plain"


def test_teach_appends(folder):
    make(folder, "plain")
    assert teach(["--profile", "plain", "first"]) == 0
    teach(["--profile", "plain", "second"])
    lines = (folder / "plain" / "lessons.md").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and lines[0].startswith("- 20") and lines[0].endswith(": first") and lines[1].endswith(": second")
    assert "second" in load_profile("plain").brief()


def test_history_profile_fixes_three_reels_and_photographic_ai_pictures():
    p = load_profile("history")
    assert p.reel_count == 3 and p.max_ai_images == 50 and p.max_ai_reel_images == 30
    assert "photo" in p.ai_style and "no text" in p.ai_style and "painterly" not in p.ai_style
    assert load_profile("geography").reel_count is None
