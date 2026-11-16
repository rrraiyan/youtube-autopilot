import json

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
- 850 to 1,600 words of narration across 6 to 10 sections.
- Each claim's "quote" must be copied word for word from the text of the source at its "source_url".
- Use only the sources given.
- Every section needs at least one claim.
- "visual_query" is 2 to 4 plain words for a stock-video search.
- "shorts" lists 2 or 3 section indexes that stand alone; each of those sections must be at most 130 words.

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
            "narration": "...",
            "visual_query": "...",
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
    try:
        script = _parse(llm.complete(prompt))
    except ValueError as e:  # json.JSONDecodeError is a ValueError
        script = _parse(llm.complete(f"{prompt}\nYour previous answer was invalid: {e}\nFix it and answer again."))
    script.topic = topic
    return script
