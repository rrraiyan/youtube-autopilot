import json
from datetime import datetime

import httpx

from autopilot.engine.api import Conflict
from autopilot.engine.comments import (
    classify, fetch_comments, run_comments, safe_to_autopost, video_id,
)
from fakes import FakeLLM

YT = "dQw4w9WgXcQ"
NOW = datetime(2026, 11, 17, 6, 0)
OAUTH = {"YOUTUBE_CLIENT_ID": "id", "YOUTUBE_CLIENT_SECRET": "sec", "YOUTUBE_REFRESH_TOKEN": "refresh"}


def thread(cid, text, channel="UCme", author_channel="UCfan", likes=0, published="2026-11-16T10:00:00Z"):
    return {"snippet": {"channelId": channel, "topLevelComment": {"id": cid, "snippet": {
        "authorDisplayName": "Fan", "textDisplay": text, "likeCount": likes, "publishedAt": published,
        "authorChannelId": {"value": author_channel},
    }}}}


class FakeApi:
    def __init__(self, replies=(), known=(), posted_today=0, settings=None, videos=None, conflicts=()):
        self.conflicts = set(conflicts)
        self.settings = {"active_profile": "geography", "reply_approval": "on", "reply_daily_cap": "20",
                         "learned_notes": "", **(settings or {})}
        self.replies = [dict(r) for r in replies]
        self.known = list(known)
        self.posted_today = posted_today
        self.videos = videos if videos is not None else []
        self.events: list[tuple] = []
        self.added_comments: list[dict] = []
        self.added_topics: list[dict] = []

    def state(self):
        return {"settings": self.settings, "videos": self.videos, "replies": [dict(r) for r in self.replies],
                "known_comment_ids": self.known, "replies_posted_today": self.posted_today, "topics": [], "decisions": []}

    def set_comment(self, cid, status, reply=""):
        if cid in self.conflicts:
            raise Conflict("409")
        self.events.append(("set", cid, status))
        for r in self.replies:
            if r["id"] == cid:
                r["reply_status"] = status

    def add_comments(self, comments):
        self.added_comments += comments
        return len(comments)

    def add_topics(self, topics):
        self.added_topics += topics
        return len(topics)


def reply(cid, status="approved", category="thanks", text="Great video", body="Thank you!"):
    return {"id": cid, "video_id": 1, "category": category, "text": text, "reply_status": status, "reply": body}


class Net:
    """Fake Google: records every call and answers the three endpoints."""

    def __init__(self, threads=(), token_status=200, token_error="", api=None):
        self.threads, self.token_status, self.token_error, self.api = list(threads), token_status, token_error, api
        self.calls: list[str] = []
        self.client = httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request):
        url = str(request.url)
        if "oauth2.googleapis.com" in url:
            self.calls.append("token")
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": self.token_error})
            return httpx.Response(200, json={"access_token": "at"})
        if "commentThreads" in url:
            self.calls.append("fetch")
            return httpx.Response(200, json={"items": self.threads})
        self.calls.append("post")
        if self.api:
            self.api.events.append(("youtube", json.loads(request.content)["snippet"]["parentId"]))
        return httpx.Response(200, json={})


def test_video_id_formats():
    assert video_id(f"https://www.youtube.com/watch?v={YT}") == YT
    assert video_id(f"https://youtube.com/watch?feature=x&v={YT}&t=3") == YT
    assert video_id(f"https://youtu.be/{YT}") == YT
    assert video_id(f"https://www.youtube.com/shorts/{YT}") == YT
    assert video_id("https://youtu.be/short") is None
    assert video_id("https://example.com/watch?v=" + YT) is None


def test_fetch_skips_channel_own_comments():
    net = Net([thread("c1", "hello"), thread("c2", "mine", author_channel="UCme")])
    found = fetch_comments(net.client, "key", YT)
    assert [c["id"] for c in found] == ["c1"]
    assert found[0] == {"id": "c1", "author": "Fan", "text": "hello", "likes": 0, "published_at": "2026-11-16T10:00:00Z"}


def test_classify_drafts_only_allowed_categories():
    comments = [{"id": n, "text": "t", "likes": 0} for n in ("a", "b", "c", "d")]
    answer = json.dumps([
        {"id": "a", "category": "thanks", "draft": "Thanks!"},
        {"id": "b", "category": "criticism", "draft": "Sorry about that"},
        {"id": "c", "category": "spam", "draft": "buy"},
        {"id": "d", "category": "suggestion", "draft": "Noted!", "topic": "Why the Dead Sea is salty"},
    ])
    out = classify(comments, "rules", "", FakeLLM([answer]))
    assert [(c["category"], c["draft"]) for c in out] == [
        ("thanks", "Thanks!"), ("criticism", ""), ("spam", ""), ("suggestion", "Noted!")]
    assert out[3]["topic"] == "Why the Dead Sea is salty" and out[0]["topic"] == ""


def test_suggestion_becomes_topic_proposal():
    api = FakeApi(videos=[{"id": 1, "youtube_url": f"https://youtu.be/{YT}"}])
    net = Net([thread("c1", "Please cover Lake Baikal", likes=10)])
    answer = json.dumps([{"id": "c1", "category": "suggestion", "draft": "Noted, thanks!", "topic": "Lake Baikal"}])
    llm = FakeLLM([answer])
    run_comments(api, llm, net.client, {"YOUTUBE_API_KEY": "k"}, NOW)
    assert api.added_topics == [{
        "profile": "geography", "title": "Lake Baikal", "source": "comment",
        "detail": 'Viewer Fan wrote: "Please cover Lake Baikal"', "score": 0.5,
    }]
    assert api.added_comments[0]["draft"] == "Noted, thanks!" and llm.calls == 1


def test_safe_to_autopost_rules():
    ok = {"category": "thanks", "text": "Love it"}
    assert safe_to_autopost(ok, "Thank you!")
    assert safe_to_autopost({**ok, "category": "answered"}, "Yes, it is.")
    assert not safe_to_autopost({**ok, "category": "suggestion"}, "Noted")
    assert not safe_to_autopost(ok, "")
    assert not safe_to_autopost(ok, "x" * 301)
    assert safe_to_autopost(ok, "x" * 300)
    for bad in ("see http://a.b", "go to www.a.b", "thanks @bob"):
        assert not safe_to_autopost(ok, bad)
    assert not safe_to_autopost({**ok, "text": "visit www.spam.com"}, "Thanks")
    assert not safe_to_autopost({**ok, "text": "https://x.y"}, "Thanks")


def test_approved_reply_posted_once():
    api = FakeApi(replies=[reply("c1")])
    net = Net()
    run_comments(api, FakeLLM([]), net.client, dict(OAUTH), NOW)
    run_comments(api, FakeLLM([]), net.client, dict(OAUTH), NOW)
    assert net.calls.count("post") == 1
    assert api.replies[0]["reply_status"] == "posted"


def test_posting_status_set_before_youtube_call():
    api = FakeApi(replies=[reply("c1")])
    net = Net(api=api)
    run_comments(api, FakeLLM([]), net.client, dict(OAUTH), NOW)
    assert api.events == [("set", "c1", "posting"), ("youtube", "c1"), ("set", "c1", "posted")]


def test_auto_mode_respects_cap_and_categories():
    replies = [
        reply("t1", "drafted", "thanks"),
        reply("a1", "drafted", "answered", body="Yes."),
        reply("link", "drafted", "thanks", body="see http://x.y"),
        reply("sug", "drafted", "suggestion", body="Noted!"),
        reply("t2", "drafted", "thanks"),
    ]
    api = FakeApi(replies=replies, posted_today=18, settings={"reply_approval": "off", "reply_daily_cap": "20"})
    net = Net()
    detail = run_comments(api, FakeLLM([]), net.client, dict(OAUTH), NOW)
    status = {r["id"]: r["reply_status"] for r in api.replies}
    assert status == {"t1": "posted", "a1": "posted", "link": "drafted", "sug": "drafted", "t2": "drafted"}
    assert net.calls.count("post") == 2 and "2 replies posted" in detail


def test_missing_oauth_leaves_replies_waiting():
    api = FakeApi(replies=[reply("c1")])
    net = Net()
    detail = run_comments(api, FakeLLM([]), net.client, {}, NOW)
    assert "replies waiting for YouTube sign-in" in detail
    assert api.replies[0]["reply_status"] == "approved" and net.calls == []


def test_invalid_grant_reports_expired_sign_in():
    api = FakeApi(replies=[reply("c1")])
    net = Net(token_status=400, token_error="invalid_grant")
    detail = run_comments(api, FakeLLM([]), net.client, dict(OAUTH), NOW)
    assert "YouTube sign-in expired: run the auth command again" in detail
    assert api.replies[0]["reply_status"] == "approved" and "post" not in net.calls


def test_known_comments_not_reclassified():
    api = FakeApi(known=["c1"], videos=[{"id": 1, "youtube_url": f"https://youtu.be/{YT}"}])
    net = Net([thread("c1", "hello")])
    llm = FakeLLM([])
    run_comments(api, llm, net.client, {"YOUTUBE_API_KEY": "k"}, NOW)
    assert llm.calls == 0 and api.added_comments == []


def test_auto_mode_without_token_approves_nothing():
    api = FakeApi(replies=[reply("t1", "drafted")], settings={"reply_approval": "off"})
    net = Net(token_status=400, token_error="invalid_grant")
    detail = run_comments(api, FakeLLM([]), net.client, dict(OAUTH), NOW)
    assert api.events == [] and api.replies[0]["reply_status"] == "drafted"
    assert "sign-in expired" in detail
    api = FakeApi(replies=[reply("t1", "drafted")], settings={"reply_approval": "off"})
    run_comments(api, FakeLLM([]), Net().client, {}, NOW)
    assert api.events == []


def test_conflict_skips_reply_and_continues():
    api = FakeApi(replies=[reply("c1"), reply("c2")], conflicts=["c1"])
    net = Net()
    detail = run_comments(api, FakeLLM([]), net.client, dict(OAUTH), NOW)
    assert net.calls.count("post") == 1 and "1 replies posted" in detail
    assert api.events == [("set", "c2", "posting"), ("set", "c2", "posted")] or ("set", "c2", "posted") in api.events
    assert api.replies[0]["reply_status"] == "approved"
