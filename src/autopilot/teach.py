"""python -m autopilot.teach --profile <name> "lesson text": add a dated lesson the writer will see from now on."""
import argparse
from datetime import date

from autopilot.profile import load_profile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopilot.teach", description="Teach a profile a lesson.")
    parser.add_argument("--profile", required=True)
    parser.add_argument("lesson")
    args = parser.parse_args(argv)
    path = load_profile(args.profile).folder / "lessons.md"  # exits on an unknown name
    with path.open("a", encoding="utf-8") as f:
        f.write(f"- {date.today().isoformat()}: {args.lesson.strip()}\n")
    print(f"Added to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
