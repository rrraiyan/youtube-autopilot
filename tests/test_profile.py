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
    assert load_profile("geography").reel_count == 3  # 22 Dec: the shared settings give every category three reels


# 22 Dec: settings tuned on history used to stay with history; science fell back to old defaults and broke (issue 6)
CHANNELS = [n for n in available() if load_profile(n).kind == "channel"]  # series (lighthouse-tales) use the story pipeline


@pytest.mark.parametrize("name", CHANNELS)
def test_every_category_gets_the_shared_tuned_settings(name):
    p = load_profile(name)
    assert p.concept and p.reel_count == 3 and not p.text_overlays
    assert p.max_ai_images == 50 and p.max_ai_reel_images == 30
    assert (p.long_pacing.min_shot, p.long_pacing.max_shot) == (3.0, 4.0)
    assert p.ai_style and p.bank_padding and p.picture_rules  # each playbook has picture rules the director and judge follow


@pytest.mark.parametrize("name", [n for n in CHANNELS if n != "history"])
def test_backup_searches_carry_no_history_words_outside_history(name):
    words = " ".join(load_profile(name).bank_padding).lower()
    assert not any(w in words for w in ("history", "museum", "ruins"))


def test_a_profile_key_beats_the_shared_one_and_other_shared_keys_stay(folder):
    (folder / "_shared.toml").write_text('[visuals]\nmax_ai_images = 50\nai_style = "photo"\n[reels]\ncount = 3\n', encoding="utf-8")
    make(folder, "toys", '[visuals]\nai_style = "wooden toys"\n')
    p = load_profile("toys")
    assert p.ai_style == "wooden toys" and p.max_ai_images == 50 and p.reel_count == 3
    assert "visuals" in p.raw and "reels" not in p.raw  # raw keeps the profile's own file


def test_lighthouse_keeps_its_own_look():
    assert "figurines" in load_profile("lighthouse-tales").ai_style


def test_picture_rules_are_the_pictures_section():
    from autopilot.profile import picture_rules
    assert picture_rules("# T\n\n## Pictures\n\n- real photos\n\n## Never do\n\n- x\n") == "- real photos"
    assert picture_rules("# T\n## Other\n") == ""


@pytest.mark.parametrize("name", CHANNELS)
def test_every_category_uses_the_chosen_caption_look(name):
    assert load_profile(name).caption_look == "marker"  # 22 Dec: the owner's pick, one look across the channel
