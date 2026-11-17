import json

from autopilot.checks import MIN_WORDS
from autopilot.llm import LLM
from autopilot.models import Script, Source

SOURCE_CHARS = 6000

PROMPT = """You write scripts for a YouTube channel. Follow the channel playbook.

PLAYBOOK:
{playbook}

TOPIC: {topic}

SOURCES (use only these):
{sources}

Rules:
- Take the channel's angle from the playbook; do not just summarise the sources.
- 8 or 9 sections, each 120 to 170 words of narration, 950 to 1,500 words in total. Count the words of each section before answering; short sections are rejected.
- Each claim's "quote" must be copied word for word from the text of the source at its "source_url".
- Use only the sources given.
- Every section needs at least one claim.
- "visual_query" is 2 to 4 plain words for a stock-video search.
- "heading" is 2 to 5 words naming the section's idea; it is shown on screen when the section starts.
- "shots" has exactly one picture description per sentence of that section's narration, in order: 2 to 5 plain words
  naming what could be shown while that sentence is spoken. When the sentence is about a specific named place,
  object, event or person, start with its proper name, capitalised (e.g. "Gatun Lake from above", "Miraflores Locks",
  "Omar Torrijos"): a real photo is searched for it. Otherwise use plain lower-case words for a stock video
  (e.g. "ship rising in canal lock").
- "shorts" lists 2 or 3 section indexes that stand alone without the rest of the video; make those the shortest sections.

Answer with JSON only, in this shape:
{shape}
"""

SHAPE = {
    "topic": "...",
    "title": "...",
    "description": "...",
    "tags": ["..."],
    "thumbnail_text": "...",
    "sections": [
        {
            "heading": "...",
            "narration": "...",
            "visual_query": "...",
            "shots": ["..."],
            "claims": [{"text": "...", "source_url": "...", "quote": "..."}],
        }
    ],
    "shorts": [0],
}


def _parse(answer: str) -> Script:
    text = answer.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text.removeprefix("```").removeprefix("json")
    if text.endswith("```"):
        text = text[:-3]
    return Script.from_dict(json.loads(text))


def write_script(topic: str, sources: list[Source], playbook: str, llm: LLM) -> Script:
    prompt = PROMPT.format(
        playbook=playbook,
        topic=topic,
        sources="\n\n".join(f"URL: {s.url}\n{s.text[:SOURCE_CHARS]}" for s in sources),
        shape=json.dumps(SHAPE, indent=2),
    )
    problem = None
    try:
        script = _parse(llm.complete(prompt))
        words = len(script.narration().split())
        if words < MIN_WORDS:  # small models write short; one chance to expand
            problem = f"it had only {words} words of narration; every section must be 120 to 170 words"
    except ValueError as e:  # json.JSONDecodeError is a ValueError
        problem = f"it was invalid: {e}"
    if problem:
        retry = f"{prompt}\nYour previous answer was rejected because {problem}.\nWrite the full answer again."
        script = _parse(llm.complete(retry))
    script.topic = topic
    return script
