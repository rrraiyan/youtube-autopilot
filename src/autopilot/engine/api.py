from collections.abc import Callable

import httpx


class Conflict(RuntimeError):
    """The dashboard refused a change because the owner (or an earlier step) already moved the item on."""


class Api:
    def __init__(self, base_url: str, token: str, client: httpx.Client, person: str = ""):
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}", **({"X-Person": person} if person else {})}
        self._client = client

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        r = self._client.request(method, self._base + path, json=body, headers=self._headers)
        if r.status_code == 409:
            raise Conflict(f"dashboard API {path}: 409")
        if not r.is_success:
            raise RuntimeError(f"dashboard API {path}: {r.status_code}")
        try:
            return r.json()
        except ValueError:
            raise RuntimeError(
                f"dashboard API {path}: got a non-JSON reply (a login page?). "
                "Check the Cloudflare Access Bypass rule for /api/*"
            ) from None

    def state(self) -> dict:
        return self._call("GET", "/api/state")

    def add_topics(self, topics: list[dict]) -> int:
        return self._call("POST", "/api/topics", {"topics": topics})["added"]

    def set_topic(self, topic_id: int, status: str, note: str = "") -> None:
        self._call("POST", f"/api/topics/{topic_id}", {"status": status, **({"note": note} if note else {})})

    def new_video(self, topic_id: int, profile: str) -> int:
        return self._call("POST", "/api/videos", {"topic_id": topic_id, "profile": profile})["id"]

    def update_video(self, video_id: int, **fields) -> None:
        self._call("POST", f"/api/videos/{video_id}", fields)

    def used(self, video_id: int, usage: list[dict]) -> None:
        """What this video has used so far of its maker's free allowance."""
        self._call("POST", "/api/engine", {"run": video_id, "usage": usage})

    def add_comments(self, comments: list[dict]) -> int:
        return self._call("POST", "/api/comments", {"comments": comments})["added"]

    def set_comment(self, comment_id: str, reply_status: str, reply: str = "") -> None:
        self._call("POST", f"/api/comments/{comment_id}", {"reply_status": reply_status, "reply": reply})

    def set_notes(self, text: str) -> None:
        self._call("POST", "/api/settings", {"key": "learned_notes", "value": text})

    def run(self, job: str, status: str, detail: str = "") -> None:
        self._call("POST", f"/api/runs/{job}", {"status": status, "detail": detail})


def run_job(job: str, api: Api, fn: Callable[[], str]) -> int:
    api.run(job, "started")
    try:
        detail = fn()
    except Exception as e:
        detail = f"{type(e).__name__}: {e}"
        print(f"{job} failed: {detail}")
        try:
            api.run(job, "failed", detail)
        except Exception as e2:  # shortcut: if the dashboard is unreachable the failure is only printed
            print(f"Could not report to the dashboard: {e2}")
        return 1
    print(detail)
    api.run(job, "ok", detail)
    return 0
