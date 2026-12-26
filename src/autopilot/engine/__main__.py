import argparse
import os
import sys
from datetime import date, datetime, timezone

import httpx

from autopilot.engine.api import Api, run_job
from autopilot.engine.comments import auth, run_comments
from autopilot.engine.learn import learn
from autopilot.engine.make import make
from autopilot.engine.trends import scan
from autopilot.llm import DEFAULT_CHEAP, GeminiLLM, TryEach, _names

JOBS = ("trends", "comments", "make", "learn", "auth")
NEEDS_AI = ("trends", "comments", "learn")


def missing(*names: str) -> str | None:
    for name in names:
        if not os.environ.get(name):
            print(f"Missing environment variable: {name}", file=sys.stderr)
            return name
    return None


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in JOBS:
        print(f"Usage: python -m autopilot.engine <{'|'.join(JOBS)}>", file=sys.stderr)
        return 2
    job = args[0]
    env = os.environ
    if job == "auth":
        if missing("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET"):
            return 2
        print("Refresh token (keep it secret; save it as the YOUTUBE_REFRESH_TOKEN secret):")
        print(auth(env["YOUTUBE_CLIENT_ID"], env["YOUTUBE_CLIENT_SECRET"]))
        return 0
    topic_id = None
    if job == "make":
        parser = argparse.ArgumentParser(prog="autopilot.engine make")
        parser.add_argument("--topic-id", type=int)
        topic_id = parser.parse_args(args[1:]).topic_id
    if missing("DASHBOARD_URL", "ENGINE_TOKEN", *(["GEMINI_API_KEY"] if job in NEEDS_AI else [])):
        return 2
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        api = Api(env["DASHBOARD_URL"], env["ENGINE_TOKEN"], client, env.get("DASHBOARD_PERSON", ""))
        if job == "make":  # the video maker is a separate process and reads GEMINI_API_KEY itself
            return run_job(job, api, lambda: make(api, env, topic_id))
        # one busy model must not cost the day's trends and comments: the next one answers instead
        llm = TryEach([GeminiLLM(env["GEMINI_API_KEY"], m) for m in _names(env, "GEMINI_CHEAP_MODELS", DEFAULT_CHEAP, "GEMINI_MODEL")])
        if job == "trends":
            return run_job(job, api, lambda: scan(api, llm, client, env, date.today()))
        if job == "comments":
            return run_job(job, api, lambda: run_comments(api, llm, client, env, datetime.now(timezone.utc)))

        def work() -> str:
            notes = learn(api.state(), llm)
            api.set_notes(notes)
            return f"Learned notes updated ({len(notes.split())} words), AI calls: {llm.calls}"
        return run_job(job, api, work)


if __name__ == "__main__":
    sys.exit(main())
