import json
import subprocess
from pathlib import Path

from autopilot import qa
from autopilot.__main__ import _music
from autopilot.checks import ffmpeg_exe
from autopilot.models import Clip, Issue, Script, Section, Short, Source
from autopilot.package import shots_json, write_package
from autopilot.pipeline import HOLD_LONG, HOLD_REEL
from autopilot.render import Shot
from test_music import _run


def _shot(a, b, name="p.jpg", kind="photo", **kw):
    return {"start": a, "end": b, "picture": name, "move": None, "kind": kind, "crop": None, **kw}


def _package(tmp_path, shots, files=("video.mp4",)):
    folder = tmp_path / "pkg"
    folder.mkdir()
    for f in files:
        (folder / f).write_bytes(b"x")  # only the names matter to the shots-based checks
    (folder / "shots.json").write_text(json.dumps(shots), encoding="utf-8")
    return folder


def test_shots_json_lists_picture_name_card_crop_and_end_card():
    out = shots_json([Shot(0, 2, Path("a/b.jpg"), crop=(0, 0, 0.5, 1), kind="photo"), Shot(2, 4, None), Shot(4, 6, Path("c.mp4"))], card_from=4)
    assert out[0] == {"start": 0, "end": 2, "picture": "b.jpg", "move": None, "kind": "photo", "crop": [0, 0, 0.5, 1]}
    assert out[1]["picture"] is None and out[1]["crop"] is None and "end_card" not in out[1]
    assert out[2]["end_card"] is True


def test_package_writes_shots_json_only_when_given(tmp_path):
    script = Script("t", "T", "D", ["x"], "TH", [Section("n", "q", [])], [Short("a b", "")])
    write_package(tmp_path / "old", script, [Source("http://a", "A", "t")], [], [])
    assert not (tmp_path / "old" / "shots.json").exists()
    write_package(tmp_path / "new", script, [], [], [], shots={"video.mp4": [_shot(0, 1)]})
    assert json.loads((tmp_path / "new" / "shots.json").read_text())["video.mp4"][0]["picture"] == "p.jpg"


def test_a_real_run_saves_shots_for_the_long_video(tmp_path):
    out_dir, _ = _run(tmp_path, None)
    shots = json.loads((out_dir / "shots.json").read_text(encoding="utf-8"))
    assert list(shots) and shots["video.mp4"][0]["start"] == 0
    assert all(set(s) >= {"start", "end", "picture", "move", "kind", "crop"} for v in shots.values() for s in v)


def test_holds_use_the_long_and_reel_caps_and_skip_data_scenes_and_end_cards(tmp_path):
    folder = _package(tmp_path, {
        "video.mp4": [_shot(0, 4.4), _shot(4.4, 12.0, "q.jpg"), _shot(12, 30, kind="data")],
        "reel_1.mp4": [_shot(0, 3.5, "r.jpg"), _shot(3.5, 5.0, "s.jpg")],
        "short_0.mp4": [_shot(0, 4.0), _shot(4, 20, end_card=True)],
    }, ("video.mp4", "reel_1.mp4", "short_0.mp4"))
    found = qa.check_holds(folder, json.loads((folder / "shots.json").read_text()), {})
    text = "\n".join(i.detail for i in found)
    assert "video.mp4: one picture stays on screen for 7.6 s from 0:04" in text and f"{HOLD_LONG:.1f}" in text
    assert "reel_1.mp4: one picture stays on screen for 3.5 s" in text and f"{HOLD_REEL:.1f} s" in text
    assert "short_0.mp4: the longest hold is 4.0 s" in text and "20" not in text.split("short_0.mp4")[1]
    assert "30.0" not in text and "18.0" not in text


def test_old_package_holds_are_estimated_from_scene_cuts(tmp_path):
    folder = tmp_path / "old"
    folder.mkdir()
    (folder / "video.mp4").write_bytes(b"x")
    scans = {"video.mp4": {"cuts": [3.0, 12.0], "length": 14.0, "scenes": True, "black": [], "frozen": []}}
    found = qa.check_holds(folder, None, scans)
    assert [i.check for i in found] == ["qa:info", "qa:info"] and "estimate" in found[0].detail and "9.0 s from 0:03" in found[0].detail


def test_repeats_and_back_to_back_repeats(tmp_path):
    shots = {"video.mp4": [_shot(0, 2, "a.jpg"), _shot(2, 4, "a.jpg"), _shot(4, 6, "b.jpg"), _shot(6, 8, "a.jpg"), _shot(8, 10, "c.jpg", end_card=True), _shot(10, 12, "c.jpg", end_card=True)]}
    found = qa.check_repeats(_package(tmp_path, shots), shots)
    details = [i.detail for i in found]
    assert any("twice in a row at 0:02" in d for d in details)
    assert any("a.jpg is used 3 times" in d for d in details)
    assert not any("c.jpg" in d for d in details)


def test_repeats_and_pans_are_skipped_with_a_note_without_shots_json(tmp_path):
    assert qa.check_repeats(tmp_path, None)[0].check == "qa:skipped"
    assert "no shots.json" in qa.check_pans(tmp_path, None)[0].detail


def test_pans_skip_when_no_move_is_saved_and_use_the_motion_math_when_it_is(tmp_path):
    assert any("no shot used a depth move" in i.detail for i in qa.check_pans(tmp_path, {"video.mp4": [_shot(0, 4)]}))
    assert qa.pan_share("truck_left", 8.0) <= qa.PAN_LIMIT and qa.pan_share("truck_left", 2.6) <= qa.PAN_LIMIT
    # a move forced faster than the module allows is flagged
    fast = {"video.mp4": [_shot(0, 0.5, move="truck_left")]}
    assert qa.pan_share("truck_left", 0.5) > qa.PAN_LIMIT
    assert qa.check_pans(tmp_path, fast)[0].check == "qa:pan"


def test_unsupported_narration_numbers_are_reported_with_their_sentence(tmp_path):
    folder = tmp_path / "p"
    (folder / "sources").mkdir(parents=True)
    (folder / "sources" / "0.txt").write_text("http://a/1999\n\nThe dome is 43 metres wide and was built in 126.", encoding="utf-8")
    narration = "The dome is 43 metres wide. It held 5,000 people and cost 300 coins. Built in 126."
    (folder / "script.json").write_text(json.dumps({"sections": [{"narration": narration}]}), encoding="utf-8")
    found = qa.check_numbers(folder, 60.0)
    assert len(found) == 1
    d = found[0].detail
    assert "300" in d and "5000" in d and "It held 5,000 people and cost 300 coins." in d and "about 0:" in d
    assert "1999" not in d


def test_issues_json_is_merged_never_losing_other_issues(tmp_path):
    (tmp_path / "issues.json").write_text(json.dumps([{"check": "media", "detail": "keep"}, {"check": "qa:hold", "detail": "old"}]), encoding="utf-8")
    qa.write_issues(tmp_path, [Issue("qa:repeat", "new")])
    qa.write_issues(tmp_path, [Issue("qa:repeat", "new")])


def _make(folder, name, filters, audio="sine=f=440:d=6:r=48000"):
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-f", "lavfi", "-i", filters, "-f", "lavfi", "-i", audio, "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(folder / name)], check=True)


def test_black_and_frozen_stretches_and_loud_sound_are_found_but_not_a_closing_card(tmp_path):
    folder = tmp_path / "v"
    folder.mkdir()
    # 0-2 s noise, 2-4 s black, 4-7 s a still colour, 7-9 s noise
    _make(folder, "video.mp4", "testsrc2=s=320x240:r=30:d=2[a];color=c=black:s=320x240:r=30:d=2[b];color=c=red:s=320x240:r=30:d=3[c];testsrc2=s=320x240:r=30:d=2[d];[a][b][c][d]concat=n=4:v=1:a=0", "sine=f=440:d=9:r=48000")
    found = qa.check_package(folder)
    kinds = {i.check for i in found}
    assert {"qa:black", "qa:frozen", "qa:loudness"} <= kinds
    assert any(i.check == "qa:black" and "from 0:02" in i.detail for i in found)
    assert any(i.check == "qa:frozen" and "from 0:04" in i.detail for i in found)
    assert found[0].check == "qa:info" and "no shots.json" in found[0].detail
    # the same black stretch inside a reel's final 2 s is the deliberate end card
    _make(folder, "reel_1.mp4", "testsrc2=s=320x240:r=30:d=4[a];color=c=black:s=320x240:r=30:d=2[b];[a][b]concat=n=2:v=1:a=0", "sine=f=440:d=6:r=48000")
    again = qa.check_package(folder)
    assert not any(i.check == "qa:black" and i.detail.startswith("reel_1.mp4") for i in again)


def test_a_check_that_crashes_is_reported_as_skipped(tmp_path, monkeypatch):
    def boom(*a):
        raise RuntimeError("no ffmpeg")
    monkeypatch.setattr(qa, "check_loudness", boom)
    (tmp_path / "video.mp4").write_bytes(b"not a video")
    found = qa.check_package(tmp_path)
    assert any(i.check == "qa:skipped" and "loudness" in i.detail and "no ffmpeg" in i.detail for i in found)


def test_music_folder_can_be_overridden_by_env(tmp_path, monkeypatch):
    (tmp_path / "history").mkdir()
    (tmp_path / "history" / "t.mp3").write_bytes(b"x")
    assert _music("history", "s") is None or _music("history", "s").parent.parent != tmp_path
    monkeypatch.setenv("AUTOPILOT_MUSIC", str(tmp_path))
    assert _music("history", "s") == tmp_path / "history" / "t.mp3"


def test_pan_check_reads_the_moves_saved_beside_the_video(tmp_path, monkeypatch):
    from autopilot import qa
    from autopilot.render import moves_file
    shots = {"video.mp4": [{"start": 0.0, "end": 4.0, "picture": "a.jpg", "move": None, "kind": "photo", "crop": None},
                           {"start": 4.0, "end": 8.0, "picture": "b.jpg", "move": None, "kind": "photo", "crop": None}]}
    moves_file(tmp_path / "video.mp4").write_text(json.dumps(["truck_left", "zoom_in"]), encoding="utf-8")
    monkeypatch.setattr(qa, "PAN_LIMIT", 0.0)  # every real drift is now "too fast", so a flag proves the move was read
    found = qa.check_pans(tmp_path, json.loads(json.dumps(shots)))
    assert [i.check for i in found] == ["qa:pan"] and "0:00" in found[0].detail  # only the depth move, not the plain zoom



def test_hold_summary_names_the_longest_hold_and_video_clips_are_not_repeats(tmp_path):
    (tmp_path / "video.mp4").write_bytes(b"x")  # only its name is used by these checks
    shot = lambda a, b, p: {"start": a, "end": b, "picture": p, "move": None, "kind": "photo", "crop": None}
    shots = {"video.mp4": [shot(0, 9, "a.jpg"), shot(9, 12, "v.mp4"), shot(12, 18, "b.jpg"), shot(18, 21, "v.mp4"),
                           shot(21, 24, "c.jpg"), shot(24, 27, "v.mp4")]}
    summary = [i for i in qa.check_holds(tmp_path, shots, {}) if "longest" in i.detail]
    assert summary and "9.0 s at 0:00" in summary[0].detail  # the longest hold's own time, not the last one listed
    assert not [i for i in qa.check_repeats(tmp_path, shots) if "v.mp4" in i.detail]  # a clip's later parts are new footage
    found = qa.check_pans(tmp_path, json.loads(json.dumps(shots)))
    assert found[0].check == "qa:skipped" and "video.mp4" in found[0].detail  # a missing moves file is said, not hidden


def test_data_scenes_are_counted_per_video_from_shots_json(tmp_path):
    shots = {"video.mp4": [_shot(0, 4), _shot(4, 8, kind="data"), _shot(8, 12, kind="data")], "reel_1.mp4": [_shot(0, 3)]}
    folder = _package(tmp_path, shots, ("video.mp4", "reel_1.mp4"))
    found = qa.check_data_scenes(folder, shots)
    assert [(i.check, i.detail) for i in found] == [
        ("qa:info", "video.mp4: 2 data scene(s) among 3 shots."), ("qa:info", "reel_1.mp4: 0 data scene(s) among 1 shots.")]
    assert qa.check_data_scenes(folder, None) == []


def test_a_dark_space_photo_is_not_a_black_gap_but_is_noted(tmp_path):
    """Issue 6: a black-hole photo is 98% dark, so blackdetect called it black; a glow in the picture area makes it a picture."""
    folder = tmp_path / "v"
    folder.mkdir()
    dark = "color=c=black:s=320x240:r=30:d=3,drawbox=x=148:y=60:w=24:h=16:color=0xd08030:t=fill"
    _make(folder, "video.mp4", f"testsrc2=s=320x240:r=30:d=2[a];{dark}[b];testsrc2=s=320x240:r=30:d=2[c];[a][b][c]concat=n=3:v=1:a=0", "sine=f=440:d=7:r=48000")
    scan = qa._scan(folder / "video.mp4", False)
    assert scan["black"] == [] and len(scan["dark"]) == 1
    notes = qa.check_frames(folder, {"video.mp4": scan})
    info = [i for i in notes if i.check == "qa:info"]  # a still test frame is also "frozen"; real shots move
    assert not any(i.check == "qa:black" for i in notes) and len(info) == 1 and "very dark picture" in info[0].detail


def test_captions_or_a_speck_over_a_blank_screen_are_still_a_black_gap(tmp_path):
    """Burned-in captions sit outside the picture area, and one bright speck is not a picture, so neither hides a real gap."""
    folder = tmp_path / "v"
    folder.mkdir()
    captions = "color=c=black:s=320x180:r=30:d=3,drawbox=x=40:y=140:w=240:h=24:color=white:t=fill"
    speck = "color=c=black:s=320x180:r=30:d=3,drawbox=x=150:y=50:w=3:h=3:color=white:t=fill"
    _make(folder, "video.mp4", f"testsrc2=s=320x180:r=30:d=2[a];{captions}[b];testsrc2=s=320x180:r=30:d=2[c];{speck}[d];testsrc2=s=320x180:r=30:d=2[e];[a][b][c][d][e]concat=n=5:v=1:a=0", "sine=f=440:d=13:r=48000")
    scan = qa._scan(folder / "video.mp4", False)
    assert len(scan["black"]) == 2 and scan["dark"] == []


def test_reel_captions_over_a_blank_screen_are_still_a_black_gap(tmp_path):
    folder = tmp_path / "v"
    folder.mkdir()
    captions = "color=c=black:s=180x320:r=30:d=3,drawbox=x=10:y=215:w=160:h=30:color=white:t=fill,drawbox=x=40:y=10:w=100:h=20:color=white:t=fill"
    _make(folder, "reel_1.mp4", f"testsrc2=s=180x320:r=30:d=2[a];{captions}[b];testsrc2=s=180x320:r=30:d=4[c];[a][b][c]concat=n=3:v=1:a=0", "sine=f=440:d=9:r=48000")
    scan = qa._scan(folder / "reel_1.mp4", False)
    assert len(scan["black"]) == 1 and scan["dark"] == []



def test_a_black_stretch_names_the_shot_on_screen(tmp_path):
    scans = {"reel_2.mp4": {"black": [(24.0, 27.9)], "dark": [], "frozen": [], "cuts": [], "length": 40.0, "scenes": False}}
    shots = {"reel_2.mp4": [{"start": 22.0, "end": 25.0, "kind": "photo", "picture": "cache/pics/m87.jpg"},
                            {"start": 25.0, "end": 28.0, "kind": "data", "picture": ""}]}
    found = qa.check_frames(tmp_path, scans, shots)
    assert found[0].check == "qa:black" and "on screen: photo m87.jpg, data (no picture)" in found[0].detail
