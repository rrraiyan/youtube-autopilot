import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from autopilot import usage, youtube


class Dash:
    on = True

    def __init__(self, todo=None, refuse=()):
        self.todo, self.said, self.refuse = todo or {}, [], refuse

    def _call(self, path, body=None, timeout=15):
        if body is None:
            return self.todo
        self.said.append((path, body))
        return None if body.get("status") in self.refuse else {"ok": True}


@pytest.fixture
def pc(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(youtube, "_setting", lambda name: "x")
    out = tmp_path / "out" / "ep"
    out.mkdir(parents=True)
    (out / "short 1.mp4").write_bytes(b"0123456789")
    (out / "shorts.json").write_text(json.dumps({"shorts": [{"drawn": "cut1"}]}), encoding="utf-8")
    (tmp_path / ".youtube").mkdir()
    (tmp_path / ".youtube" / "com.json").write_text('{"refresh_token": "r"}', encoding="utf-8")
    return tmp_path


POST = {"id": 7, "show": "com", "episode": "ep", "n": 1, "title": "A <b>", "description": "D", "tags": "one two three four",
        "stamp": "cut1", "genre": "comedy", "language": "bangla", "slot_at": "2030-01-01T07:00:00.000Z"}


def google(put, start=None, seen=None):
    """A stand-in for Google: `put` answers each PUT in turn."""
    puts = iter(put)

    def answer(req):
        body = req.read()
        if seen is not None:
            seen.append((req.method, str(req.url), dict(req.headers), body))
        if "oauth2" in str(req.url):
            return httpx.Response(200, json={"access_token": "t"})
        if req.method == "POST":
            return start or httpx.Response(200, headers={"location": "https://up.example/1"})
        if req.method == "PUT":
            r = next(puts)
            if isinstance(r, Exception):
                raise r
            return r
        return httpx.Response(200, json={"items": []})
    return httpx.Client(transport=httpx.MockTransport(answer))


OK = httpx.Response(200, json={"id": "abcdef12345"})
states = lambda d: [b.get("status") for p, b in d.said if p == "/api/posts/7"]  # noqa: E731


def test_uploads_private_with_its_go_live_time(pc):
    d, seen = Dash({"due": [POST]}), []
    youtube.run(d, google([OK], seen=seen), sleep=lambda s: None)
    assert states(d) == ["uploading", "uploaded"] and d.said[-1][1]["youtube_id"] == "abcdef12345"
    meta = json.loads(next(b for m, u, h, b in seen if "/upload/" in u))
    assert meta["status"] == {"privacyStatus": "private", "publishAt": POST["slot_at"], "selfDeclaredMadeForKids": False}
    assert meta["snippet"]["title"] == "A b" and meta["snippet"]["description"].endswith("#one #two #three")
    assert next(b for m, u, h, b in seen if m == "PUT") == b"0123456789"


def test_a_dropped_connection_sends_only_the_rest(pc):
    d, seen = Dash({"due": [POST]}), []
    youtube.run(d, google([httpx.ConnectError("x"), httpx.Response(308, headers={"range": "bytes=0-3"}), OK], seen=seen), sleep=lambda s: None)
    last = [x for x in seen if x[0] == "PUT"][-1]
    assert last[3] == b"456789" and last[2]["content-range"] == "bytes 4-9/10" and states(d)[-1] == "uploaded"


def test_never_sent_twice_when_unsure(pc):
    d = Dash({"due": [POST]})
    youtube.run(d, google([httpx.ConnectError("x")] * 20), sleep=lambda s: None)
    assert states(d) == ["uploading", "failed"] and "Check YouTube Studio" in d.said[-1][1]["error"]


def test_out_of_allowance_waits_and_stops_the_round(pc):
    no = httpx.Response(403, json={"error": {"errors": [{"reason": "quotaExceeded"}]}})
    d = Dash({"due": [POST, POST | {"id": 8}]})
    youtube.run(d, google([], start=no), sleep=lambda s: None)
    assert states(d) == ["uploading", "scheduled"] and "quotaExceeded" in d.said[-1][1]["error"]
    assert not [p for p, _ in d.said if p.endswith("/8")]


def test_only_the_approved_cut_goes_out(pc):
    d, seen = Dash({"due": [POST | {"stamp": "older"}]}), []
    youtube.run(d, google([OK], seen=seen), sleep=lambda s: None)
    assert states(d) == ["uploading", "failed"] and not [s for s in seen if s[0] == "PUT"]


@pytest.mark.parametrize("name", ["../../secret", "..", "a/b"])
def test_a_strange_name_never_reaches_a_file(pc, name):
    with pytest.raises(youtube.NotSent):
        youtube.video_file(POST | {"episode": name})


def test_taken_by_another_copy_is_left_alone(pc):
    d, seen = Dash({"due": [POST]}, refuse=("uploading",)), []
    youtube.run(d, google([OK], seen=seen), sleep=lambda s: None)
    assert states(d) == ["uploading"] and not [s for s in seen if s[0] == "PUT"]


def test_expired_sign_in_is_said_and_nothing_is_taken(pc):
    d = Dash({"due": [POST]})
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"error": "invalid_grant"})))
    youtube.run(d, client)
    assert states(d) == [] and "expired" in d.said[0][1]["problem"]


def test_results(pc):
    def answer(req):
        if "oauth2" in str(req.url):
            return httpx.Response(200, json={"access_token": "t"})
        if "analytics" in str(req.url):
            return httpx.Response(200, json={"rows": [["abcdef12345", 90, 61.5, 2]]})
        return httpx.Response(200, json={"items": [{"id": "abcdef12345", "statistics": {"viewCount": "120", "likeCount": "9"}}]})
    live = {"id": 7, "show": "com", "youtube_id": "abcdef12345", "slot_at": "2026-12-01T07:00:00Z", "stats_at": ""}
    fresh = live | {"id": 9, "stats_at": datetime.now(timezone.utc).isoformat()}
    d = Dash({"due": [], "live": [live, fresh]})
    youtube.run(d, httpx.Client(transport=httpx.MockTransport(answer)))
    assert d.said == [("/api/posts/7", {"stats": {"views": 120, "likes": 9, "minutes": 90, "avg_pct": 61.5, "subs": 2}})]


def test_connect_keeps_the_sign_in_on_this_pc_only(pc, capsys):
    (pc / "series" / "new").mkdir(parents=True)
    d = Dash()
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "t", "items": [{"id": "UC1", "snippet": {"title": "My channel"}}]})))
    assert youtube.connect(d, "new", client, sign_in=lambda i, s, scope: "very-secret") == 0
    assert d.said == [("/api/youtube/new", {"channel": "My channel"})]
    assert "very-secret" not in capsys.readouterr().out and "very-secret" in Path(".youtube/new.json").read_text()


def test_free_days_start_at_the_right_hour():
    winter, summer = datetime(2026, 12, 23, 9, tzinfo=timezone.utc), datetime(2026, 7, 1, 9, tzinfo=timezone.utc)
    assert usage.day_start("voice", winter).hour == 8 and usage.day_start("voice", summer).hour == 7  # 14:00 and 13:00 in Dhaka
    usage.count("voice", winter - timedelta(hours=2))
    usage.count("voice", winter)
    assert usage.today(winter)[0]["used"] == 1


def test_a_channel_connected_on_the_dashboard_posts_with_its_pass(pc, monkeypatch):
    (pc / ".youtube" / "com.json").unlink()

    class Away(Dash):
        passes = {"access_token": "hour"}

        def _call(self, path, body=None, timeout=15):
            if path == "/api/youtube":
                return {"shows": ["com", "../bad"]}
            if path.endswith("/pass"):
                return self.passes
            return super()._call(path, body, timeout)

    seen = []
    dash = Away({"due": [POST], "live": []})
    said = youtube.run(dash, google([httpx.Response(200, json={"id": "abcdefghijk"})], seen=seen), sleep=lambda s: None)
    assert "ep#1: uploaded" in said
    assert not any("oauth2" in url for _, url, _, _ in seen)  # the lasting permission stays with the dashboard
    assert all(h["authorization"] == "Bearer hour" for _, _, h, _ in seen)

    dash = Away({"due": [POST], "live": []})
    dash.passes = {"problem": "ended"}
    assert "sign-in expired" in youtube.run(dash, google([]))
    assert dash.said == []
