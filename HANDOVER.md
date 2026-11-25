# Handover

This is the one shared status file for the project. Raiyan and Prangon both work from it. It merges the earlier `HANDOVER.md` and Prangon's `docs/2026-11-17-handover-for-raiyan.md` (the old file is in git history at commit `be033cb`).

How to keep it current:
- Change "Current status" whenever something lands, and put the date on it.
- Add a row to the "Video ledger" for every video either of us makes or watches.
- Add to "Decisions" when the owner decides something, with the date.
- Move finished items out of "Next steps" and "Known limits"; don't leave stale ones.

## Current status (26 November 2026)

- Working branch: `feat/engine`. It holds everything: the engine, Prangon's Quality Step 1 (from `improve-quality-and-engine`) and Quality Steps 2 to 5.
- `main` still has the original shipping-niche version. Merging `feat/engine` into `main` needs the owner's go-ahead; scheduled runs and "Make now" only work after that merge.
- 233 tests pass (`uv run pytest -q`, about 5 minutes; most of that is video rendering).
- Three test videos (geography, history, science) have been made and scored by the AI scorecard. Nobody has watched them in full yet. See the "Video ledger".
- Nothing is deployed. The dashboard, cloud jobs and YouTube sign-in have never run for real.

## What this project is

A YouTube channel that runs mostly by itself: it finds trending topics, researches and writes a script, makes a long video and 2 to 3 Shorts, and later replies to comments. The owner approves every video and uploads it by hand until Google's API audit allows automatic upload. Running cost target: $0. The owner is in Bangladesh and has little time each week.

The channel started on shipping and sea trade. It now has three niche profiles (Geography, History mysteries, Science "what if") in `profiles/`. One channel launches first; the test videos decide which niche.

## Decisions

Agreed on 17 November (Prangon's session):
- Format: interactive explainers. Viewers' comments will later suggest the next topic, with the owner's approval.
- Niches are profiles; more can be added as files. Three channels eventually, one for now.
- Shorts: 2 to 3 per video, cut from the long video, 30 to 60 seconds, with a hook card and an end card.
- Budget $0 for now. The owner approves every video. Upload stays by hand.
- The engine runs in the cloud (GitHub Actions plus Cloudflare R2, Workers and D1), with a web dashboard behind Cloudflare Access email-code login, one long video a week. Comment replies come later, drafted by AI, each approved by the owner.

Agreed on 17 to 19 November (Raiyan's session):
- Cloudflare's free tier is used for the dashboard and for AI illustrations.
- The owner picks topics, with a switch to let the engine pick them.
- Approval is on by default, with a switch to turn it off.
- The engine learns from approvals, edits and comments.
- Topic ideas come from a keyword trend system.
- CC BY-SA photos are allowed, with a warning in the README.
- Music: the owner drops tracks into `music/<profile>/`.
- Maps are drawn by code.

## How a video is made

`python -m autopilot --profile <niche> "<topic>"` writes a package folder with `video.mp4`, the Shorts, `script.json`, `metadata.json` (title, description, tags, credits), `issues.json` and the sources.

1. Research plan: the cheap AI model writes the questions the video must answer.
2. Sources: up to 8 Wikipedia articles, cut to the passages that answer those questions.
3. Script: the writer model writes 8 or 9 sections with a quoted source for each claim, a heading, and one picture description per sentence.
4. Edit pass: the writer grades the script, rewrites the two weakest sections and repairs quotes that are not word for word.
5. Checks: free checks first (quotes, similarity, limits), then AI fact and policy reviews.
6. Voice (Kokoro, sentence by sentence), then pictures for every shot of 4 to 8 seconds, in this order: a map for `map: <country>`; a real photo for named things (Wikimedia Commons, NASA first for science); a stock clip (Pixabay) or an AI illustration for general scenes; a plain card when nothing fits.
7. Music under the voice if `music/<profile>/` has tracks, then the long video and Shorts (FFmpeg).

A picture must contain every proper name in its description and share two of the description's subject words (one if there is only one). Common words like "aerial", "view", "green", "water" and "landscape" don't count toward a match.

## Run it

1. Install `uv`, then `uv sync --extra voice` (several hundred MB for the voice engine). On Windows, if `uv sync` fails with "Missing expected target directory for Python minor version link", run `uv sync --extra voice --python <path to uv's own python.exe>`. `uv` installed with winget may not be on PATH in tool shells.
2. Create `.env` in the project folder (git ignores it). Never commit or share keys.
   ```
   GEMINI_API_KEY=...          # required, free from Google AI Studio
   PIXABAY_API_KEY=...         # stock clips, free from pixabay.com/api/docs
   CLOUDFLARE_ACCOUNT_ID=...   # optional, AI illustrations
   CLOUDFLARE_AI_TOKEN=...     # optional, AI illustrations
   WIKIMEDIA_CONTACT=...       # optional, an email or web address Wikimedia asks for
   ```
3. Make a video: `uv run --env-file .env python -m autopilot --profile geography "<topic>"`.
4. Make the same script again without AI calls (after a visual fix): `uv run --env-file .env python -m autopilot --profile geography --from-package <folder> "<new name>"`.
5. AI second opinion: `uv run --env-file .env python -m autopilot.score <folder>`.
6. Exit code 0 means a clean package; 1 means issues (listed in `issues.json`); 2 means a setup problem such as a missing key.

Models: the writer is `gemini-3-flash-preview` (`GEMINI_WRITER_MODEL`); the cheap model for planning and reviews is `gemini-flash-lite-latest` (`GEMINI_MODEL`). On this key, Gemini 2.5 models are not available to new users, Pro models have no free quota, and `gemini-flash-latest` timed out. A clean video uses 5 AI calls.

## What is built

Files are in `src/autopilot/` unless a path is given.

| Area | Where | What it does |
| --- | --- | --- |
| Research | `research.py` | Research plan, Wikipedia fetch with retry on rate limits, relevant passages |
| Script | `script.py`, `llm.py` | Writer and edit pass; falls back to the cheap model if the writer fails |
| Checks | `checks.py` | Quotes word for word, similarity to earlier videos, length limits, AI fact and policy reviews |
| Timing | `timeline.py` | Sentence timing, shots of 4 to 8 seconds cut where sentences begin, captions, number call-outs, Short spans |
| Pictures | `pipeline.py`, `footage.py`, `images.py`, `nasa.py`, `maps.py`, `aiimage.py` | Picture choice per shot; Pixabay or Pexels clips; Commons photos; NASA images; maps from Natural Earth; FLUX schnell illustrations on Cloudflare |
| Video | `render.py`, `voice.py` | Many shots in one FFmpeg graph, slow zoom on stills, on-screen text, music mix; Kokoro voice |
| Package | `package.py` | `metadata.json` with an `outputs` list, description with cited sources only and credits |
| Scorecard | `score.py` | AI second opinion out of 25 |
| Engine | `engine/`, and at the top level `dashboard/` and `.github/workflows/engine-*.yml` | Trends, comments, make, learn, YouTube sign-in; Cloudflare Worker dashboard |
| Niches | `profiles/*.md`, `profiles/*.toml` | Rules per niche; voice and speed per niche |

Setup steps for the cloud are in `docs/setup-guide.md`. Plans: `docs/2026-11-17-quality-plan.md`, `docs/2026-11-17-engine-plan.md`, `docs/superpowers/plans/`.

## Known limits and things not verified

Pictures and quality:
- Matching still lets through wrong-place pictures that share the right words (a Nile crocodile for the Nile Delta, Bali rice terraces for Egyptian farmers). History suffers most, because stock clips rarely fit ancient scenes.
- AI illustrations sometimes paint a fake watermark along the bottom; the bottom 7% of every AI picture is cut off. A watermark elsewhere would still show.
- The AI scorecard is too generous: it gave all three test videos 25 out of 25. Only a human score tells good from bad.
- Monetization risk: stock clips plus AI voice plus AI script is the pattern YouTube's "inauthentic content" rule targets. Quality and a distinct angle matter more than volume.

Engine and cloud:
- The duplicate-video check sees nothing on cloud runs (packages are not kept on the runner).
- With the engine's cap of 12 AI calls, a cloud run gets at most one retry.
- Never run for real: the YouTube sign-in (`auth`), the dashboard, the cloud workflows.
- Cloudflare R2 may ask for a payment card; the Cloudflare Access bypass for `/api/*` is untested.
- Cloud runs make AI illustrations only after `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` are added as GitHub repository secrets. The README still says cloud runs get none; that sentence predates the workflow change.
- `music/` is not in git, so cloud runs have no music.

Cost and limits:
- A first render took 15 to 22 minutes on Raiyan's PC; Prangon's Step 1 render downloaded about 1.3 GB of clips. Both matter for the cloud job (GitHub cache limit 10 GB).
- Free Cloudflare allowance: 10,000 neurons a day, roughly 170 AI pictures by estimate (not measured). The three test videos used 51.
- Not verified: Gemini free-tier daily limits, Google audit timing, AdSense payout currency for Bangladesh.
- Code comments starting `# shortcut:` mark known limits and when to upgrade them.

## Next steps (in order)

1. Watch the three test videos, fill in the human scores in the ledger, and pick the launch niche.
2. Add the two Cloudflare values as GitHub repository secrets.
3. Put music tracks in `music/<profile>/`.
4. Improve pictures where the ledger shows problems (history first).
5. With the owner's go-ahead, merge `feat/engine` into `main`, then follow `docs/setup-guide.md` to deploy the dashboard.
6. Cut render cost for the cloud: smaller clip renditions, fewer new clips per section.
7. Later: Google API audit and automatic upload, then approval off, then monetization.

## Local-only files

Not in git, so each of us has our own copy:
- `.env` (keys), `cache/` (clips, photos, searches, voice recordings, maps, AI pictures), `out/` and `test-videos/` (packages), `music/`.
- On Prangon's side: `baseline/` (the Step 1 "before" package) and `MY-NOTES-project-explained.md`, listed in `.git/info/exclude`.

## Video ledger

One row per video made or watched, newest at the bottom. Add a new row rather than rewriting someone else's.

To add a row:
1. Make the video and note the commit it was made at (`git log -1 --format=%h`).
2. Run the AI scorecard. It reads only the script, picture descriptions and credits, never the video itself.
3. Watch it in full and score it with the five rows in `docs/niche-test.md` (hook, pictures, learned something, would watch the next one, no factual doubts; 1 to 5 each, out of 25). The human score is the one that counts.
4. Write what was wrong in Notes and what to try next in Next.

Videos are not in git. Whoever made one shares the file another way if the other person should watch it.

| Date | Made by | Commit | Niche | Topic | Package folder | Length | AI score | Human score | Notes | Next |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-17 | Raiyan + Claude | not recorded | shipping | How a container ship is loaded | `out/how-a-container-ship-is-loaded` | 6:47 | no scorecard yet | not watched | Original engine. 195 MB, two Shorts (55 s, 46 s), 3.2 minutes to make, 2 AI calls, 0 issues. 8 sections used only 4 clips; a section about cranes showed a sunset canal. | Pick clips by tags, no repeats (done in Step 1). |
| 2026-11-17 | Prangon + Claude | before Step 1 | shipping | A Panama script (topic name not recorded) | `baseline/` | 9:10 | no scorecard yet | not watched | "Before" run on the unchanged engine. 245 MB, 12.7 minutes, about 4 clips looped, 0 Shorts. The script was a general summary of Panama the country. | Compare with Step 1 on the same script. |
| 2026-11-17 | Prangon + Claude | Step 1, uncommitted then (later `be033cb`) | shipping | Same Panama script | not recorded | 9:55 | no scorecard yet | not watched | 316 MB, 28.3 minutes, 78 clips changing every 4 to 8 seconds, two Shorts (58 s, 48 s), about 1.3 GB of downloads. Much livelier, but many clips unrelated (a Mexican flag for "North America", snow for the 1977 treaty). | Real photos for named things; better research (Step 2). |
| 2026-11-19 | Raiyan + Claude | before `99d78c0` | geography | Why almost all Egyptians live on 5 percent of the land | `test-videos/why-almost-all-egyptians-live-on-5-percent-of-the-land` | 6:09 | not run | not watched | First render, 5 AI calls, 0 issues. Strong hook. 64 shots: 9 maps, 21 photos, 34 clips, 0 cards. Many pictures off topic (London for the Nile, geese for the Blue Nile, the Amazon for the desert). Description 5,932 characters, over YouTube's 5,000. Map label cut off at the bottom. | Fixed in `99d78c0`. |
| 2026-11-19 | Raiyan + Claude | `99d78c0` | geography | Same script, made again | `…-land-v2` | 6:09 | not run | not watched | No AI pictures. 64 shots: 9 maps, 24 photos, 21 clips, 10 plain cards. The worst mismatches are gone; about 6 wrong-place pictures remain (Okavango zebras, Bali rice terraces, a Nile crocodile). Description 4,415 characters. | Add AI pictures for general scenes. |
| 2026-11-19 | Raiyan + Claude | `34ac12c` | geography | Same script, made again | `…-land-ai` | 6:09 | 25/25 | not watched | With AI pictures (dam, canals). Description 1,281 characters, 0 issues. Still off: crocodile, Anubis statue, Bali rice terraces, a "Cairo Apartment" building that is in Washington. Several plain cards in "The Future Frontier". | Watch and score. |
| 2026-11-19 | Raiyan + Claude | `34ac12c` | history | What really happened to the Library of Alexandria | `test-videos/what-really-happened-to-the-library-of-alexandria-ai` | 9:11 | 25/25 | not watched | The first run (5 AI calls) had a 7,394-character description, fixed in `34ac12c`. Made again: 0 issues, description 2,885 characters. Good statues, scrolls and old maps; also a container port, sheep, a Gothic courtyard and a stock clip showing a company logo ("GANTEK"). | Watch and score. Pictures for history need work. |
| 2026-11-19 | Raiyan + Claude | `34ac12c` | science | What would happen if you fell into a black hole | `test-videos/what-would-happen-if-you-fell-into-a-black-hole-ai` | 8:40 | 25/25 | not watched | First run: 5 AI calls, 0 issues. Made again: 0 issues, description 1,595 characters. The most consistent pictures of the three (NASA and AI space images); one off picture (green leaves). | Watch and score. Best niche so far, judged from frames only. |

The notes for the 2026-11-19 rows come from frame sheets Claude checked (one frame every 8 seconds, no sound). The 2026-11-17 rows come from the two earlier handover notes.
