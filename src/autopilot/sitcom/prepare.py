"""Gets a script ready to voice, with no one in the loop: the logic editor fixes story holes, then the director writes
how every line is played. Both are Claude unless the dashboard says otherwise. Runs before every voice recording.

    python -m autopilot.sitcom.prepare --episode series/bangla-comedy/episodes/ep01.json --out out/ep01

Writes, in --out:  ready.json (what the voices and the animator use), logic-report.md (holes found and lines changed),
direction.json (the director's answer). A script that has not changed since the last run is not checked again.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from autopilot.sitcom import director, logic
from autopilot.writers_room import ask_json

SERIES = Path("series/bangla-comedy")


class LogicHoles(Exception):
    pass


def fingerprint(*texts: str) -> str:
    return hashlib.sha1("\x00".join(texts).encode("utf-8")).hexdigest()[:12]


def prepare(llm, ep: dict, bible: str, cast: dict, out: Path, rounds: int = 3, log=print, show=None, director_llm=None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    ready = out / "ready.json"
    stamp = fingerprint(json.dumps(ep, ensure_ascii=False, sort_keys=True), bible, logic.prompt_text(show), director.prompt_text(show))
    if ready.exists():
        old = json.loads(ready.read_text(encoding="utf-8"))
        if old.get("prepared_from") == stamp:
            log("prepare: script unchanged since the last check; using ready.json")
            return old
    log("prepare: logic check")
    fixed, passes = logic.fix(llm, ep, bible, rounds, show)
    (out / "logic-report.md").write_text(logic.report(ep, fixed, passes), encoding="utf-8")
    left = logic.majors(passes[-1])
    log(f"prepare: {sum(len(p.get('holes', [])) for p in passes)} holes found in {len(passes)} pass(es); "
        f"{left} major left" + (" (see logic-report.md)" if left else ""))
    if left:  # voicing a script with a major hole wastes the day's voice allowance on an episode no one wants
        raise LogicHoles(f"{left} major hole(s) left after {len(passes)} passes; see {out / 'logic-report.md'}")
    log("prepare: director")
    answer = ask_json(director_llm or llm, director.prompt(fixed, bible, cast, show), lambda a: director.check(fixed, cast, a))
    (out / "direction.json").write_text(json.dumps(answer, ensure_ascii=False, indent=1), encoding="utf-8")
    result = director.apply(fixed, answer)
    result["prepared_from"] = stamp
    ready.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"prepare: ready.json written ({len(director.all_lines(result))} lines)")
    return result


def main(argv=None) -> int:
    from autopilot import choices
    from autopilot.claude_cli import ClaudeCLI
    from autopilot.shows.show import load as load_show

    ap = argparse.ArgumentParser(prog="autopilot.sitcom.prepare")
    ap.add_argument("--episode", type=Path, required=True)
    ap.add_argument("--bible", type=Path, default=SERIES / "bible.md")
    ap.add_argument("--cast", type=Path, default=SERIES / "cast.json")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", help="a Claude model for the logic editor and the director (default: as chosen on the dashboard, else Claude Opus)")
    ap.add_argument("--rounds", type=int, default=3)
    a = ap.parse_args(argv)
    try:
        llm = ClaudeCLI(a.model) if a.model else choices.chain("show.check")
        prepare(llm, json.loads(a.episode.read_text(encoding="utf-8")), a.bible.read_text(encoding="utf-8"),
                json.loads(a.cast.read_text(encoding="utf-8")), a.out, a.rounds, log=lambda m: print(m, flush=True),
                show=load_show(a.bible), director_llm=llm if a.model else choices.chain("show.direct"))
    except LogicHoles as e:
        print(f"prepare: STOPPED, {e}", flush=True)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
