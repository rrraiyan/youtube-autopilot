import time
from typing import Protocol

import httpx

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
WAITS = (5, 20, 60)


def _daily_quota_used_up(r: httpx.Response) -> bool:
    """True when a 429 says the DAILY quota is gone (Gemini names the quota, e.g. "GenerateRequestsPerDayPerProjectPerModel"),
    so waiting a minute cannot help. A per-minute limit, a body naming both, or one we cannot read counts as retryable."""
    try:
        text = r.text.lower()
    except Exception:
        return False
    daily = "perday" in text or "per day" in text or "daily" in text
    minute = "perminute" in text or "per minute" in text
    return daily and not minute


class LLM(Protocol):
    calls: int

    def complete(self, prompt: str) -> str: ...


class GeminiLLM:
    def __init__(
        self, api_key: str, model: str, client: httpx.Client | None = None, sleep=time.sleep,
        waits: tuple[int, ...] = WAITS,
    ):
        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(timeout=120)
        self._sleep = sleep
        self._waits = waits
        self.calls = 0

    def complete(self, prompt: str) -> str:
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        for wait in (*self._waits, None):
            self.calls += 1
            r = self._client.post(
                URL.format(model=self._model), json=body, headers={"x-goog-api-key": self._api_key}
            )
            if r.status_code != 429 and r.status_code < 500:
                r.raise_for_status()
                try:
                    return r.json()["candidates"][0]["content"]["parts"][0]["text"]
                except (KeyError, IndexError, TypeError):
                    raise ValueError("Gemini returned no text") from None
            if r.status_code == 429 and _daily_quota_used_up(r):
                raise RuntimeError("Gemini request failed with status 429: the daily quota is used up")
            if wait is None:
                raise RuntimeError(f"Gemini request failed with status {r.status_code}")
            self._sleep(wait)


class Fallback:
    """Asks the primary model; after its first failure, asks only the backup for the rest of the run."""

    def __init__(self, primary: LLM, backup: LLM):
        self.primary, self.backup = primary, backup
        self._failed = False

    @property
    def calls(self) -> int:
        return self.primary.calls + self.backup.calls

    def complete(self, prompt: str) -> str:
        if not self._failed:
            try:
                return self.primary.complete(prompt)
            except Exception:  # any failure, quota included: the backup always works
                self._failed = True
        return self.backup.complete(prompt)
