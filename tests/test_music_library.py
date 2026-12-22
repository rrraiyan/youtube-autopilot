import subprocess
from pathlib import Path

import httpx

from autopilot import library, music


def _client(routes):
    def handle(request):
        for match, answer in routes:
            if match(request):
                return answer(request)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handle))


SONG = b"ID3" + b"x" * 60_000


def test_own_folder_wins_and_is_stable(tmp_path):
    (tmp_path / "own" / "science").mkdir(parents=True)
    for n in ("a.mp3", "b.mp3", "notes.txt"):
        (tmp_path / "own" / "science" / n).write_bytes(b"x")
    a = music.find_track("science", "", "slug-1", tmp_path / "cache", client=_client([]), env={}, local_root=tmp_path / "own")
    b = music.find_track("science", "", "slug-1", tmp_path / "cache", client=_client([]), env={}, local_root=tmp_path / "own")
    assert a.path == b.path and a.path.suffix == ".mp3" and a.credit == ""


S3 = {"S3_ENDPOINT": "https://r2.example", "S3_BUCKET": "b", "S3_REGION": "auto", "S3_ACCESS_KEY_ID": "i", "S3_SECRET_ACCESS_KEY": "s"}


def _fake_sync(files, code=0):
    calls = []
    def run(cmd, **kw):
        calls.append(cmd)
        dest = Path(cmd[4])
        for name, data in files.items():
            (dest / name).write_bytes(data)
        return subprocess.CompletedProcess(cmd, code, "", "")
    return run, calls


def test_library_track_from_the_team_bucket(tmp_path, monkeypatch):
    monkeypatch.setattr(library.shutil, "which", lambda name: "/usr/bin/aws")
    run, calls = _fake_sync({"space.mp3": SONG})
    monkeypatch.setattr(library.subprocess, "run", run)
    t = music.find_track("science", "", "s", tmp_path, client=_client([]), env=S3)
    assert t.path.name == "space.mp3" and calls[0][3] == "s3://b/library/music/science/"


def test_library_not_set_up_or_failing_falls_back_quietly(tmp_path, monkeypatch):
    assert library.fetch("music", "science", tmp_path / "x", env={}) is None  # no settings: nothing is asked
    monkeypatch.setattr(library.shutil, "which", lambda name: "/usr/bin/aws")
    run, _ = _fake_sync({}, code=1)
    assert library.fetch("music", "science", tmp_path / "x", env=S3, run=run) is None


def test_example_scripts_from_the_library(tmp_path, monkeypatch):
    monkeypatch.setattr(library.shutil, "which", lambda name: "/usr/bin/aws")
    run, _ = _fake_sync({"a.md": b"Script A", "b.txt": b"Script B", "c.jpg": b"x"})
    assert library.example_scripts("science", tmp_path, env=S3, run=run) == ["Script A", "Script B"]
    assert library.example_scripts("science", tmp_path, env={}) == []


def test_web_music_only_free_licences_long_enough_with_credit(tmp_path):
    results = [
        {"id": "nc", "license": "by-nc", "url": "https://a/nc.mp3", "duration": 200000, "title": "NC", "creator": "X"},
        {"id": "short", "license": "cc0", "url": "https://a/s.mp3", "duration": 30000, "title": "Short", "creator": "X"},
        {"id": "ok", "license": "by", "license_version": "4.0", "url": "https://a/ok.mp3", "duration": 180000, "filetype": "mp3",
         "title": "Deep Space", "creator": "Ann Smith", "foreign_landing_url": "https://jamendo.example/ok"},
    ]
    seen = {}
    def search(r):
        seen["params"] = dict(r.url.params)
        return httpx.Response(200, json={"results": results})
    client = _client([(lambda r: "openverse" in r.url.host, search),
                      (lambda r: r.url.path.endswith("ok.mp3"), lambda r: httpx.Response(200, content=SONG))])
    t = music.find_track("science", "calm space", "s", tmp_path, client=client, env={})
    assert seen["params"]["license"] == "cc0,by" and seen["params"]["q"] == "calm space"
    assert t.credit.startswith('"Deep Space" by Ann Smith (CC BY 4.0)') and "jamendo" in t.credit
    assert t.path.with_name(t.path.name + ".credit").read_text(encoding="utf-8") == t.credit


def test_nothing_found_is_no_music_not_a_failure(tmp_path):
    client = _client([(lambda r: True, lambda r: httpx.Response(500))])
    assert music.find_track("science", "", "s", tmp_path, client=client, env={}) is None


def test_web_music_falls_back_to_plain_words_when_the_mood_finds_nothing(tmp_path):
    """A long mood phrase can match nothing on Openverse (the first cloud run): plainer words are tried next."""
    asked = []
    def search(r):
        q = r.url.params["q"]
        asked.append(q)
        if q != "ambient":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(200, json={"results": [{"id": "amb", "license": "cc0", "url": "https://a/amb.mp3", "duration": 240000,
                                                      "title": "Drift", "creator": "B"}]})
    client = _client([(lambda r: "openverse" in r.url.host, search),
                      (lambda r: r.url.path.endswith("amb.mp3"), lambda r: httpx.Response(200, content=SONG))])
    t = music.find_track("science", "calm wondrous unhurried space documentary", "s", tmp_path, client=client, env={})
    assert asked == ["calm wondrous unhurried space documentary", "ambient"] and t.credit.startswith('"Drift" by B (CC0')
    assert not list((tmp_path / "music").glob("openverse_*.json"))[1:]  # only the search that found tracks is cached
