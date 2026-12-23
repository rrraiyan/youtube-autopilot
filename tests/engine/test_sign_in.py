"""Google's sign-in page lets a person untick boxes: the sign-in must say so at once, not when an upload fails."""
import httpx
import pytest

from autopilot.engine import comments

SCOPE = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"


def sign_in(monkeypatch, granted):
    def opened(url):  # the person signs in, and Google sends them back with a code
        q = httpx.URL(url).params
        import threading
        threading.Thread(target=lambda: httpx.get(q["redirect_uri"], params={"state": q["state"], "code": "c"}, trust_env=False)).start()

    monkeypatch.setattr(comments.webbrowser, "open", opened)
    answer = {"refresh_token": "r", **({"scope": granted} if granted else {})}
    monkeypatch.setattr(comments.httpx, "post", lambda *a, **k: httpx.Response(200, json=answer))
    return comments.auth("id", "secret", SCOPE)


def test_every_box_ticked_or_not_reported_signs_in(monkeypatch):
    assert sign_in(monkeypatch, SCOPE) == "r"
    assert sign_in(monkeypatch, None) == "r"


def test_an_unticked_box_is_named(monkeypatch):
    with pytest.raises(RuntimeError, match="tick every box. Missing: youtube.upload"):
        sign_in(monkeypatch, SCOPE.split()[1])
