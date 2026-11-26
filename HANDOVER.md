# Handover

Status on 2026-11-17. Read this first, then `README.md` (how to run) and `docs/2026-11-16-design-and-action-plan.md` (the full design and phases).

## What this project is

An automated YouTube channel on **shipping and sea trade** (see `playbook.md`). Target running cost: $0. Owner is in Bangladesh, has little time each week, and approves every video until trust is built.

## What works today

`python -m autopilot "<topic>"` turns a topic into an upload package in `out/<topic>/`:
sources (Wikipedia or `--url`) → AI script with a quoted source per section (Gemini) → quality checks → voiceover (Kokoro) → stock clips (Pixabay) → long video + vertical Shorts (FFmpeg) → `metadata.json` with title, description, tags.

- 98 tests pass: `uv run pytest -q`.
- Verified with real keys: research, script writing, fact-check.
- Verified end to end on Windows on 2026-11-17: "How a container ship is loaded" produced a 6 min 47 s 1080p video (195 MB) and two vertical Shorts (55 s and 46 s) in 3.2 minutes with 2 AI calls and no issues. Nobody has watched it in full yet for quality; that is the Phase 2 gate in the design doc.
- Never run: the GitHub Actions job `.github/workflows/make-video.yml`.

## Run it

1. Install `uv`. Then `uv sync --extra voice` (downloads the voice engine, several hundred MB).
2. Create `.env` in the project folder (git ignores it):
   ```
   GEMINI_API_KEY=...
   PIXABAY_API_KEY=...
   ```
   Keys are free: Google AI Studio, and pixabay.com/api/docs when logged in. Never commit or share them.
3. `uv run --extra voice --env-file .env python -m autopilot "How a container ship is loaded"`
4. Exit code 0 means a clean package. Exit code 1 prints the issues and writes them to `issues.json`. Re-running is safe.

## Not built yet (in order)

Each is a separate plan, described in the design doc, section 8.

1. **Phase 3:** dashboard, approve/edit/reject, saved feedback ("channel playbook" learning).
2. **Phase 4:** schedule (one long video a week), trend watch, channel stats, alerts.
3. **Phase 5:** comment replies with approval.
4. **Phase 6:** Google API audit, then automatic upload. Until then the owner uploads by hand in YouTube Studio.
5. **Phase 7:** switch approval off, affiliate links, monetization.

Also skipped on purpose: background music, charts, thumbnail images, the owner's-voice option.

## Things to know

- **Monetization risk:** stock clips + AI voice + AI script is the pattern YouTube's "inauthentic content" rule targets. Quality and a distinct angle matter more than volume.
- **Free Gemini tier is small** (reported about 20 requests a day on main models). One video uses 3 to 4 requests. Model is set by `GEMINI_MODEL`, default `gemini-flash-lite-latest`.
- **Shorts** are chosen after the voice is made: sections with 59 seconds of audio or less.
- **Fact-check** compares quotes on words only (punctuation ignored). A changed word fails.
- **Similarity check** only sees packages still in `out/`, so it does nothing on GitHub until Phase 3 adds storage.
- **Unverified:** Google audit timing, whether Cloudflare R2 needs a payment card, AdSense payout currency for Bangladesh, the cloud job's run time and storage use.
- Code comments starting `# shortcut:` mark known limits and when to upgrade them.

## Layout

`src/autopilot/` one module per stage · `tests/` · `playbook.md` channel rules fed into every script · `docs/` design and build plan · `.github/workflows/` tests on push, video on demand.

## Known quality gaps from the first real video

- **Clip matching is untested on a real run.** Clips are now ranked by tag/slug word overlap with the section's `visual_query` and are not repeated within a video, unless the only unused ones match none of the query's words (a matching repeat beats an unrelated clip). This has only been tested with fakes. On the next real run, check `metadata.json` credits for variety and watch whether clips fit. Possible follow-ups: better stemming (only a trailing "s" is stripped), and ignoring camera words like "aerial" or "view" in Pexels page names.
- **File size:** about 30 MB a minute. Fine for hand upload, large for the cloud job's free storage.
