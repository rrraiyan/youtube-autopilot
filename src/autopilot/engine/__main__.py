import os
import sys
from datetime import date

import httpx

from autopilot.engine.api import Api, run_job
from autopilot.engine.learn import learn
from autopilot.engine.trends import scan
from autopilot.llm import GeminiLLM

JOBS = ("trends", "learn")
NEEDS_AI = ("trends", "comments", "learn")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in JOBS:
        print(f"Usage: python -m autopilot.engine <{'|'.join(JOBS)}>", file=sys.stderr)
        return 2
    job = args[0]
    needed = ["DASHBOARD_URL", "ENGINE_TOKEN"] + (["GEMINI_API_KEY"] if job in NEEDS_AI else [])
    for name in needed:
        if not os.environ.get(name):
            print(f"Missing environment variable: {name}", file=sys.stderr)
            return 2
    env = os.environ
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        api = Api(env["DASHBOARD_URL"], env["ENGINE_TOKEN"], client)
        if job in NEEDS_AI:
            llm = GeminiLLM(env["GEMINI_API_KEY"], env.get("GEMINI_MODEL", "gemini-flash-lite-latest"))
        if job == "trends":
            return run_job(job, api, lambda: scan(api, llm, client, env, date.today()))

        def work() -> str:
            notes = learn(api.state(), llm)
            api.set_notes(notes)
            return f"Learned notes updated ({len(notes.split())} words), AI calls: {llm.calls}"
        return run_job("learn", api, work)


if __name__ == "__main__":
    sys.exit(main())
