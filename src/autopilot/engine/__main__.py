import os
import sys

import httpx

from autopilot.engine.api import Api, run_job
from autopilot.engine.learn import learn
from autopilot.llm import GeminiLLM

JOBS = ("learn",)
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
        if job == "learn":
            def work() -> str:
                notes = learn(api.state(), llm)
                api.set_notes(notes)
                return f"Learned notes updated ({len(notes.split())} words), AI calls: {llm.calls}"
            return run_job("learn", api, work)
    return 2


if __name__ == "__main__":
    sys.exit(main())
