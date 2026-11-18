# Niche test: one video per niche

Goal: see which of the three niches (geography, history, science) makes the video you would most like to watch.

## Make the three videos

Use the same models for all three (the defaults, or set the same `GEMINI_WRITER_MODEL` and `GEMINI_MODEL` each time). Pick one topic per niche, for example:

```
uv run --env-file .env python -m autopilot "Why Egypt lives along one river" --profile geography
uv run --env-file .env python -m autopilot "Why the Roman Empire built straight roads" --profile history
uv run --env-file .env python -m autopilot "What if the Moon disappeared" --profile science
```

Each prints its package folder, the AI calls used and the minutes taken. Put tracks in `music/<profile>/` first if you want music, and set the two Cloudflare variables if you want AI illustrations.

## Get the AI's second opinion (optional)

```
uv run --env-file .env python -m autopilot.score out/<folder>
```

It writes `scorecard.json` in the package: 1 to 5 for each row below, one sentence each, and a total. It reads the script, the picture descriptions and the credits only; it cannot see or hear the video, so it never replaces your own score.

## What to watch for

- The first 30 seconds: would you keep watching?
- Do the pictures show what is being said, or do they sit unrelated? Does anything stay frozen?
- Maps (geography) and NASA photos (science): right place, right moment?
- Is the music under the voice, never over it? Is the voice pleasant for 6 minutes?
- Anything you doubt is true. Check it against the sources in `sources/`.

## Your scorecard

Score each row from 1 (poor) to 5 (excellent) after watching.

| Row | Geography | History | Science |
| --- | --- | --- | --- |
| Hook in the first 30 seconds | | | |
| Pictures match the words | | | |
| I learned something new | | | |
| I would watch the next one | | | |
| No factual doubts | | | |
| **Total (out of 25)** | | | |

## Caution

One video per niche measures the topic as much as the niche. A high score for a good topic does not prove the niche is better. If two niches are close, make a second video in each with a different topic before choosing.
