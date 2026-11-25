# Handover

> **Update, 26 November 2026 (branch `feat/engine`):** Quality Steps 2 to 5 are built on top of Step 1: a research plan, a stronger writer model with an edit pass, fact and policy reviews, maps drawn by code, NASA photos, AI illustrations (Cloudflare Workers AI, free tier), background music from `music/<profile>/`, stricter picture matching and shorter credits. 233 tests pass. Three test videos were made and scored: see **Video ledger** at the end of this file, and add a row there for every video either of us makes or watches.

> **Update, 17 November 2026 (branch `feat/engine`):** the engine is built: a Cloudflare Worker dashboard in `dashboard/` and Python jobs `python -m autopilot.engine <trends|comments|make|learn|auth>`, run by `.github/workflows/engine-daily.yml` and `engine-make.yml`. Setup steps for the owner are in `docs/setup-guide.md`; nothing is deployed yet and the cloud steps are untried. Known limits:
> - The duplicate-video check sees nothing on cloud runs (packages are not kept on the runner).
> - Gemini free-tier daily limits are not verified.
> - A clean attempt now uses 5-7 AI calls, so with the engine's 12-call cap a cloud run gets at most one retry.
- YouTube upload stays manual until Google's audit.
> - The `auth` command (YouTube sign-in) is untested against Google.
> - R2 may ask for a card, and the Cloudflare Access bypass for `/api/*` is not tested (both in the guide).
> - Schedules and "Make now" work only after the workflows are on `main`; merging needs the owner's go-ahead.

> **Update, 17 November 2026 (branch `improve-quality-and-engine`):** the niche moved from shipping to three profiles, and Quality Step 1 plus real photos are built. Read `docs/2026-11-17-handover-for-raiyan.md` first. The text below is the earlier status and still describes the original engine.

Status on 2026-11-17. Read this first, then `README.md` (how to run) and `docs/2026-11-16-design-and-action-plan.md` (the full design and phases).

## What this project is

An automated YouTube channel on **shipping and sea trade** (see `playbook.md`). Target running cost: $0. Owner is in Bangladesh, has little time each week, and approves every video until trust is built.

## What works today

`python -m autopilot "<topic>"` turns a topic into an upload package in `out/<topic>/`:
sources (Wikipedia or `--url`) → AI script with a quoted source per section (Gemini) → quality checks → voiceover (Kokoro) → stock clips (Pixabay) → long video + vertical Shorts (FFmpeg) → `metadata.json` with title, description, tags.

- 88 tests pass: `uv run pytest -q`.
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

- **Clips match loosely.** A section about cranes and carriages showed a sunset canal over a town, and 8 sections used only 4 different clips. The first search hit is taken as is; picking by tags and avoiding repeats is the next improvement to `footage.py`.
- **File size:** about 30 MB a minute. Fine for hand upload, large for the cloud job's free storage.

## Video ledger

One row per video made or watched, newest at the bottom. Both of us add to it; never rewrite someone else's row, add a new one instead.

**How to add a row**
1. Make the video (`docs/niche-test.md` has the commands) and note the commit it was made at (`git log -1 --format=%h`).
2. Run the AI scorecard: `uv run --env-file .env python -m autopilot.score <package folder>`. It reads only the script, picture descriptions and credits, never the video itself.
3. Watch it in full and give your own score with the five rows in `docs/niche-test.md` (hook, pictures, learned, would watch next, no factual doubts; 1 to 5 each, out of 25). Your score is the one that counts.
4. Write what was wrong in **Notes** and what to try next in **Next**.

Videos are not in git (`test-videos/` and `out/` are ignored). Whoever made one shares the file another way if the other person should watch it.

**Caution about the AI score:** it gave all three videos 25 out of 25 while the frames show clear picture problems, so it does not tell good from bad yet. Use the human score to decide.

| Date | Made by | Commit | Niche | Topic | Package folder | Length | AI score | Human score | Notes | Next |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-19 | Raiyan + Claude | before `99d78c0` | geography | Why almost all Egyptians live on 5 percent of the land | `test-videos/why-almost-all-egyptians-live-on-5-percent-of-the-land` | 6:09 | not run | not watched | First render, 5 AI calls, 0 issues. Strong hook. 64 shots: 9 maps, 21 photos, 34 clips, 0 cards. Many pictures off topic (London for the Nile, geese for the Blue Nile, the Amazon for the desert). Description 5,932 characters, over YouTube's 5,000. Map label cut off at the bottom. | Fixed in `99d78c0`. |
| 2026-11-19 | Raiyan + Claude | `99d78c0` | geography | same script, re-rendered | `…-land-v2` | 6:09 | not run | not watched | No AI pictures. 64 shots: 9 maps, 24 photos, 21 clips, 10 plain cards. The worst mismatches are gone; about 6 wrong-place pictures remain (Okavango zebras, Bali rice terraces, a Nile crocodile). Description 4,415 characters. | Add AI pictures for general scenes. |
| 2026-11-19 | Raiyan + Claude | `34ac12c` | geography | same script, re-rendered | `…-land-ai` | 6:09 | 25/25 | not watched | With AI pictures (dam, canals). Description 1,281 characters, 0 issues. Still off: crocodile, Anubis statue, Bali rice terraces, a Washington "Cairo Apartment" building. Several plain cards in "The Future Frontier". | Watch and score. |
| 2026-11-19 | Raiyan + Claude | `34ac12c` | history | What really happened to the Library of Alexandria | `test-videos/what-really-happened-to-the-library-of-alexandria-ai` | 9:11 | 25/25 | not watched | Script from a first run with 5 AI calls, whose description was 7,394 characters (fixed in `34ac12c`). Re-render: 0 issues, description 2,885 characters. Good statues, scrolls and old maps; also a container port, sheep, a Gothic courtyard and a stock clip showing a company logo ("GANTEK"). | Watch and score. Pictures for history need work: stock clips rarely fit ancient scenes. |
| 2026-11-19 | Raiyan + Claude | `34ac12c` | science | What would happen if you fell into a black hole | `test-videos/what-would-happen-if-you-fell-into-a-black-hole-ai` | 8:40 | 25/25 | not watched | Script from a first run with 5 AI calls and 0 issues. Re-render: 0 issues, description 1,595 characters. The most consistent pictures of the three (NASA and AI space images); one off picture (green leaves). | Watch and score. Best candidate niche so far, from frames only. |

Notes in the rows above dated 2026-11-19 come from frame sheets checked by Claude (one frame every 8 seconds, no sound); nobody has watched these videos in full yet.
