import time
from typing import Protocol

import httpx

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
WAITS = (5, 20, 60)


class LLM(Protocol):
    calls: int

    def complete(self, prompt: str) -> str: ...


class GeminiLLM:
    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None, sleep=time.sleep):
        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(timeout=120)
        self._sleep = sleep
        self.calls = 0

    def complete(self, prompt: str) -> str:
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"},
        }
        for wait in (*WAITS, None):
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
            if wait is None:
                raise RuntimeError(f"Gemini request failed with status {r.status_code}")
            self._sleep(wait)
