"""Counts requests to the free services, so the dashboard can show what is left today.

One line per request in cache/usage/<service>.txt. Google starts a new day at midnight in California, Cloudflare at
midnight UTC. Counting must never stop a run, so every error here is swallowed."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

FOLDER = Path("cache/usage")
# the free daily limits as measured on this account; the real limit is the service's own answer
LIMITS = {"voice": 10, "pictures": 80}
LABELS = {"voice": "Voice requests", "pictures": "Pictures"}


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


def today(now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    out = []
    for service, limit in LIMITS.items():
        start = day_start(service, now)
        try:
            stamps = (FOLDER / f"{service}.txt").read_text(encoding="utf-8").split()
            used = sum(datetime.fromisoformat(s) >= start for s in stamps)
        except (OSError, ValueError):
            used = 0
        out.append({"label": LABELS[service], "used": used, "limit": limit, "resets": (start + timedelta(days=1)).isoformat()})
    return out
