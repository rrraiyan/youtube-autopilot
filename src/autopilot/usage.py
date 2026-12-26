"""Counts requests to the free services, so the dashboard can show what is left today.

One line per request in cache/usage/<service>.txt. Google starts a new day at midnight in California, Cloudflare at
midnight UTC. Counting must never stop a run, so every error here is swallowed."""
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

FOLDER = Path("cache/usage")
# the free daily limits as measured on this account; the real limit is the service's own answer
LIMITS = {"voice": 10, "pictures": 80}
LABELS = {"voice": "Voice requests", "pictures": "Pictures"}
# A FLUX.1 schnell picture (1024x1024, 4 steps) costs about 58 of Cloudflare's 10,000 free units a day, a painted FLUX.2 klein
# one 104 to 125 (developers.cloudflare.com/workers-ai/platform/pricing, 26 December 2026), so it counts as half a picture.
COSTS = {"voice": {"voice": 1}, "pictures": {"pictures": 1, "simple_pictures": 0.5}}


def _california(now: datetime) -> datetime:
    """California time without needing a time-zone database (Windows has none): summer time runs from the second Sunday
    of March to the first Sunday of November."""
    def sunday(month: int, nth: int) -> datetime:
        first = datetime(now.year, month, 1, 10, tzinfo=timezone.utc)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (nth - 1))
    summer = sunday(3, 2) <= now < sunday(11, 1)
    return now.astimezone(timezone(timedelta(hours=-7 if summer else -8)))


def day_start(service: str, now: datetime) -> datetime:
    local = _california(now) if service == "voice" else now.astimezone(timezone.utc)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def count(service: str, now: datetime | None = None) -> None:
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        with (FOLDER / f"{service}.txt").open("a", encoding="utf-8") as f:
            f.write((now or datetime.now(timezone.utc)).isoformat(timespec="seconds") + "\n")
    except OSError:
        pass


def _since(service: str, start: datetime) -> int:
    try:
        stamps = (FOLDER / f"{service}.txt").read_text(encoding="utf-8").split()
        return sum(datetime.fromisoformat(s) >= start for s in stamps)
    except (OSError, ValueError):
        return 0


def today(now: datetime | None = None, since: datetime | None = None) -> list[dict]:
    """since: count only from then on, for one run's own share."""
    now = now or datetime.now(timezone.utc)
    out = []
    for service, limit in LIMITS.items():
        start = day_start(service, now)
        used = math.ceil(sum(cost * _since(name, max(start, since or start)) for name, cost in COSTS[service].items()))
        out.append({"label": LABELS[service], "used": used, "limit": limit, "resets": (start + timedelta(days=1)).isoformat()})
    return out
