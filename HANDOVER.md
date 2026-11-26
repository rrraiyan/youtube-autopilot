# Handover

This is the one shared status file for the project. Raiyan and Prangon both work from it. It merges the earlier `HANDOVER.md` and Prangon's `docs/2026-11-17-handover-for-raiyan.md` (the old file is in git history at commit `be033cb`).

How to keep it current:
- Change "Current status" whenever something lands, and put the date on it.
- Add a row to the "Video ledger" for every video either of us makes or watches.
- Add to "Decisions" when the owner decides something, with the date.
- Move finished items out of "Next steps" and "Known limits"; don't leave stale ones.

## Current status (26 November 2026, evening checkpoint)

- Working branch: `feat/engine`. `main` still has the original shipping-niche version; merging needs the owner's go-ahead.
- The project grew from one YouTube explainer channel into a "content machine": explainers with standalone reels, animated story episodes, and (later) brand content, all driven by profiles. Plan and every owner decision: `docs/2026-11-26-content-machine-plan.md`.
- Videos are now made in the cloud on Modal (CPU only), not on a laptop. See "Run it in the cloud".
- Tests: 383 passed on the last full run (`uv run pytest -q -n auto`, about 10 minutes). The five reels review fixes landed after that run; their tests pass (`test_reels` 27, `test_pipeline` + `test_voice_slot` 45). A new full run is still due.
- Latest video: "Why Roman concrete outlasts modern concrete" (history), made on Modal with 5 reels. See the ledger. Nobody has watched it in full yet.
- Story mode is built and tested with stand-in pictures, but no real episode exists yet: Cloudflare's free daily image allowance was used up.
- Nothing is deployed or posted. The dashboard, GitHub cloud jobs and YouTube sign-in have never run for real.

## 3D character animation (branch `feat/animate-3d`, Prangon, 26 November 2026)

Branched from `feat/engine` at `214256e`. Adds only the `blender/` folder; no existing file changed except this handover.

**Why:** the owner watched the story pilot and wants characters that really walk and act, with a softer, more lifelike look than wooden figurines. This replaces "carved wooden figurines, layered 2.5D animation" for story mode (proposed decision, Raiyan to agree).

**What exists:**
- `blender/soft_character_test.py`: one 10-second test shot built entirely from code in Blender 5.3 (free).
  - **Elias:** a skeleton with soft body shapes grown around it (Skin modifier plus Subdivision), so bending never stretches or tears. Wool coat, cap, beard, and a face with eyes that look around and blink, eyelids, and eyebrows for mood. No lip-sync, by the owner's choice.
  - **The lamp room:** walls, windows, the great lamp and the desk.
  - **Motion:** a heel-to-toe walk with feet kept on the floor, hip sway, a chest that turns against the hips, arms that swing a beat late, a head that leads the turn, a look up at the lamp, and a startled reaction to lightning. There are also soft contact shadows under the feet and a slow camera push-in.
  - Options: `--probe` prints foot heights per frame; `--still N` renders one frame.
- `blender/lamp_room_test.py`: the first, wooden version, kept for comparison.

**Run it:**
```
blender -b --factory-startup --python blender/soft_character_test.py -- --out out/soft-test --scale 50 --samples 16
ffmpeg -framerate 24 -i out/soft-test/frame_%04d.png -vf scale=1080:1920 -c:v libx264 -pix_fmt yuv420p out/soft-test/shot.mp4
```
On Prangon's laptop (Intel Iris Xe, no separate graphics card) the fast renderer, EEVEE, took about 1 to 2 seconds a frame at half size.

**Known issues:**
- **Random dark frames (27 November 2026, fixed in `dd64228`).** On this laptop's Intel graphics, EEVEE sometimes renders a frame with the lights missing. It happened to about a third of the frames, at random, even when each frame was rendered as its own still.
  - The script now checks each frame's brightness and renders it again, up to 4 tries.
  - `--redo 3,4,10` re-renders chosen frames.
  - The finished 10-second video has no dark frames left.
  - The cause is likely the graphics driver: Blender reports "No Vulkan device found" and falls back to OpenGL. Unverified.
- The room lights barely shade the floor, so soft shadow patches follow the feet instead.

- **Blender can crash** (exit 3221225477, an access violation) on the Intel graphics driver. `story3d` runs one Blender per shot with `--skip-existing`, so a crash loses only the frame in progress and is retried.
- **Slow on this laptop:** about 20 seconds a frame at 40% size, mostly dark-frame retries. A 60-second episode would take about 4 hours. Neither the laptop nor the PC has a separate graphics card. Fast delivery needs the cloud (Modal, Cycles on CPUs, frames split across machines); that is untested.

**Built (27 November 2026, all committed on `feat/animate-3d`):**
- `blender/anim3d/`:
  - `spec.py`: the shot list and its checks;
  - `core.py`: shared helpers;
  - `CONTRACT.md`: how the parts fit;
  - `sets.py`: lamp room, kitchen and stairs, with storm, rain, lightning, flicker, door and wind;
  - `characters.py`: Elias and Tom, soft look, eyes, eyelids, brows, mouth and moods;
  - `actions.py`: walk with planted feet, turn, look, point, sit, pick up, moods and reactions;
  - `camera.py`: moves, framings, angles;
  - `catalogue.json`: the sets, marks and characters, for code outside Blender.
- `blender/render_shot.py`: a shot list or an episode in, PNG frames out. Options: `--step 2` (animation on twos), `--skip-existing` (resume), dark-frame retries.
- `src/autopilot/story3d.py`, the episode command:
  1. It uses story mode's writer, voice and captions.
  2. One cheap AI call plans the 3D shots per beat. Each shot is checked; one that fails gets a safe stand-in.
  3. It renders each shot in Blender and assembles `episode.mp4` with captions, the hook line and "A or B? Comment below".
  - Run: `uv run python -m autopilot.story3d --premise "..." --scale 40 --step 2`. To re-render a written episode with its saved plan: `--script <folder>/script.json`.
- `tests/test_story3d.py`: the planner and its stand-ins (3 tests pass).
- `cloud/blender_app.py`: a Modal renderer draft, **never run** (no Modal sign-in yet).

**Results so far:**
- The single shot `blender/shots/lamp_room_window.json` rendered well: walk, surprised face, rain and lens glow. One mid-walk frame cut off the head.
- First automatic episode, "The Invisible Climber":
  - The writer and voice worked, and the planner made all 12 shots with **0 stand-ins**.
  - Only shots 1 and 2 rendered before the owner stopped the run to move the work to the PC. The output is in `out/story3d/` on the laptop (not in git).

**Next steps:**
1. Set up on the owner's PC (`C:\Claude\Projects\youtube-autopilot`), which stays on and is reachable remotely. Copy `.env` by hand.
2. Measure Cycles on the CPU against EEVEE on the PC, then try the Modal cloud renderer for speed.
3. Continuity between shots (positions and props carried over), sound effects, and an automatic quality check (character in frame, no dark or frozen frames).
4. Finish and review the first full episode.

**Untouched on purpose:** `story.py`, `cloud/modal_app.py` and the other files Raiyan is changing. The connection point will be the shot list.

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

Agreed on 26 November (Raiyan's session; details in `docs/2026-11-26-content-machine-plan.md`):
- Three products: explainers (one 16:9 video plus 3 to 5 standalone 9:16 reels, each with its own hook and a cliffhanger), animated story series (recurring characters, hook, twist, two-choice cliffhanger, part 2 follows the comments), and brand content later.
- No paid AI for now. Never a plain text card when a picture search fails.
- Profiles are the base: every output belongs to a profile folder (a channel, a series or a brand). New channel or brand = new folder, not new code, so the structure can later serve many customers.
- Audience: English, global mix (US, GB, IN, BD).
- Voice: `gemini-3.8-flash-tts` with inline style tags such as `[low, tense, unhurried]`, then `gemini-3.1-flash-tts-preview`, then Kokoro. One engine per video.
- "Slots": writer, voice, pictures and video each have a free default; a paid key added to `.env` takes over later, with automatic fallback.
- Story look: detailed carved and painted wooden figurines; layered 2.5D animation. GPU video (Wan 2.2) is skipped until a card is added to Modal.
- Cloud: the engine runs on Modal ($30/month free credit), CPU only; sections and reels render in parallel containers.
- Pexels is off (it no longer issues keys). CC BY-SA pictures stay, with full credits.

## How a video is made

`python -m autopilot --profile <niche> "<topic>"` writes a package folder with `video.mp4`, the Shorts, `script.json`, `metadata.json` (title, description, tags, credits), `issues.json` and the sources.

1. Research plan: the cheap AI model writes the questions the video must answer.
2. Sources: up to 8 Wikipedia articles, cut to the passages that answer those questions.
3. Script: the writer model writes 8 or 9 sections with a quoted source for each claim, a heading, and one picture description per sentence.
4. Edit pass: the writer grades the script, rewrites the two weakest sections and repairs quotes that are not word for word.
5. Checks: free checks first (quotes, similarity, limits), then AI fact and policy reviews.
6. Reels: one writer call turns the script into 3 to 5 standalone reels (hook, open question, payoff, cliffhanger). A free hook check flags weak hooks; reels may only use numbers the script uses.
7. Voice: Gemini TTS in chunks of whole sections (up to about 900 words), with the profile's style tags; all reels in one extra call. Each chunk is checked word by word against the script (Groq Whisper or faster-whisper); a missing sentence re-voices the chunk, and any failure re-voices the whole video on the next engine. Loudness is normalised.
8. Word times from that check drive shot cuts and karaoke captions (2 to 4 words, the spoken word in yellow).
9. Pictures, per shot: a map for `map: <country>`; then Commons, Openverse, Pixabay, The Met (and NASA for science). Up to 8 candidates per shot are scored by an image model (open_clip) against the description; anything under 0.20 is rejected. If nothing passes: an AI picture (Cloudflare FLUX), then the best earlier picture again, then any earlier picture. A plain card only if the whole video has no picture at all.
10. Motion: stills get depth parallax (Depth-Anything-V2-Small) or layered motion; otherwise a slow zoom.
11. Render (FFmpeg): sections and reels render in parallel containers on Modal.

Story episodes (`autopilot.story`, profile `lighthouse-tales`) use a series bible, one Gemini call for the episode, character reference pictures, FLUX scene pictures that reuse those references, a Gemini vision check per picture (figure count, outfits, size, no human skin) with one re-roll, one TTS call, layered motion and captions ending with "A or B? Comment below".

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

Keys now used in `.env` (names only; values never go in git or chat): `GEMINI_API_KEY`, `PIXABAY_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN`, `GROQ_API_KEY` (word timing), `COVERR_API_KEY` (stock video, not wired in yet), `YOUTUBE_API_KEY` (hook mining), `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`.

Story episode on a laptop: `uv run --env-file .env python -m autopilot.story --premise "<idea>"`; `--refs-only` makes the character pictures once; `--continue-with A|B` writes the next part; `--update-bible` logs the episode in `profiles/lighthouse-tales/series.toml`.

### Run it in the cloud (Modal)

Set-up (once per Modal account): export `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET`, then store the pipeline keys (not the Modal tokens) as the Modal secret `autopilot-keys`: `modal secret create autopilot-keys --force GEMINI_API_KEY=... PIXABAY_API_KEY=... CLOUDFLARE_ACCOUNT_ID=... CLOUDFLARE_AI_TOKEN=... GROQ_API_KEY=... YOUTUBE_API_KEY=...`. Details: `cloud/README.md`.

- Explainer with reels: `PYTHONUTF8=1 uv run --with modal modal run cloud/modal_app.py --profile history --topic "<topic>"`. Without `--detach` the run stops if the computer that started it disconnects; with `--detach` it keeps going and the package stays on the Modal volume `/vol/out` (fetch it later with `modal volume get`).
- Story episode: add `--story --topic "<premise>"` (`--story-args "--continue-with A"` for part 2). Not run for real yet.
- Image check: `modal run cloud/modal_app.py::smoke`.
- Cost so far: about $0.10 per explainer; the Roman concrete run took 1,175 s in the cloud.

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
| Profiles | `profiles/<name>/` (`profile.toml`, `playbook.md`, `lessons.md`, `examples/`), `src/autopilot/profile.py` | One folder per channel or brand: rules, voice, picture sources, lessons taught with `autopilot.teach`; `profiles/_template/` shows how to add one |
| Picture sources | `archives.py` | Openverse (commercial licences only), Pixabay photos, The Met; Pexels stays off |
| Picture check | `relevance.py`, `tools/calibrate_relevance.py` | open_clip score per candidate, threshold 0.20 (calibrated on 233 hand-labelled pictures) |
| Voice and timing | `voice.py`, `align.py`, `captions.py` | Gemini TTS slot with fallbacks, word-by-word check, karaoke captions |
| Motion | `motion.py` | Depth parallax and layered character motion |
| Reels and hooks | `reels.py`, `hooks.py` | Standalone reel writer, hook check, YouTube title mining (`profiles/history/examples/top_titles.txt`) |
| Story mode | `story.py`, `story_images.py`, `profiles/lighthouse-tales/` | Series bible, episode writer, character references, FLUX shots, vision check and re-roll |
| Cloud | `cloud/modal_app.py`, `cloud/README.md` | Whole run on Modal; sections and reels in parallel containers |

Setup steps for the cloud are in `docs/setup-guide.md`. Plans: `docs/2026-11-17-quality-plan.md`, `docs/2026-11-17-engine-plan.md`, `docs/superpowers/plans/`.

## Known limits and things not verified

From the 26 November work (newest first):
- Roman concrete video: 34 of its shots reused an earlier picture (the check rejected 1,023 of 2,080 candidates and the free AI allowance ran out). Wrong pictures seen: a London "Pantheon Theatre" engraving as the opening and closing shot, a TV screen reading "Q&A … goodnight", a modern bridge for "ancient harbours". Needs more sources per shot and a check for pictures that contain text.
- The cloud run took 1,175 s, against 363 s before reels were added. Reel writing, voicing and the picture search run one after another; they should overlap.
- Cloudflare's free allowance (10,000 neurons a day) ran out on 26 November; after 00:00 UTC it still answered "daily limit used". Story episodes need about 20 to 35 pictures, so one episode a day at most on the free tier. Reset time not confirmed.
- Story mode: no real episode yet; the Modal image may lack `transformers`/`opencv` for layered motion in the cloud; layered motion showed a "ghost head" artefact on stand-in stills.
- Reels review fixes (missing-sentence issues reported, hook retry keeps one whole set, spelled-out numbers, stricter hook check, reel voice in metadata) are in and their tests pass, but no real video has been made with them yet.
- Gemini TTS: time per 900-word call not re-measured (the code assumes about 40 s; timeout 180 s). Daily free limit unknown.
- Pictures that contain text (signs, screens, captions) are not filtered yet.

Pictures and quality (19 November):
- Matching still lets through wrong-place pictures that share the right words (a Nile crocodile for the Nile Delta, Bali rice terraces for Egyptian farmers). History suffers most, because stock clips rarely fit ancient scenes.
- AI illustrations sometimes paint a fake watermark along the bottom; the bottom 7% of every AI picture is cut off. A watermark elsewhere would still show.
- The AI scorecard is too generous: it gave all three test videos 25 out of 25. Only a human score tells good from bad.
- Monetization risk: stock clips plus AI voice plus AI script is the pattern YouTube's "inauthentic content" rule targets. Quality and a distinct angle matter more than volume.

Engine and cloud:
- The duplicate-video check sees nothing on cloud runs (packages are not kept on the runner).
- With the engine's cap of 12 AI calls, a cloud run gets at most one retry.
- Never run for real: the YouTube sign-in (`auth`), the dashboard, the cloud workflows.
- Cloudflare R2 may ask for a payment card; the Cloudflare Access bypass for `/api/*` is untested.
- Cloud runs make AI illustrations only after `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` are added as GitHub repository secrets.
- `music/` is not in git, so cloud runs have no music.

Cost and limits:
- A first render took 15 to 22 minutes on Raiyan's PC; Prangon's Step 1 render downloaded about 1.3 GB of clips. Both matter for the cloud job (GitHub cache limit 10 GB).
- Free Cloudflare allowance: 10,000 neurons a day, roughly 170 AI pictures by estimate (not measured). The three test videos used 51.
- Not verified: Gemini free-tier daily limits, Google audit timing, AdSense payout currency for Bangladesh.
- Code comments starting `# shortcut:` mark known limits and when to upgrade them.

## Next steps (in order)

1. Run the full suite once (`uv run pytest -q -n auto`) to confirm nothing else broke.
2. Make the first real story episode once Cloudflare answers again: `--refs-only` first, look at the two figurines, then one episode on Modal; check every shot.
3. Watch the Roman concrete video and its reels; score them in the ledger.
4. Pictures: more candidates per shot, reject pictures with text, stop the wrong-Pantheon kind of match (proper names must match the place, not just the word).
5. Speed: overlap reel writing, voicing and picture search; run with `--detach` so no laptop is needed.
6. Listening (YouTube mostPopular, Google Trends RSS, Wikipedia pageviews) for topic picks.
7. Later: brand mode on profiles, GPU hero shots once a card is on Modal, merge `feat/engine` into `main` with the owner's go-ahead, then the dashboard and automatic upload.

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
| 2026-11-26 | Raiyan + Claude | checkpoint commit on `feat/engine` (before the reels review fixes) | history | Why Roman concrete outlasts modern concrete | `out/cloud/why-roman-concrete-outlasts-modern-concrete` | 8:22 + 5 reels (~1 min each) | not run | not watched | First Modal run with reels: 1,175 s, 7 AI calls, Gemini 3.8 voice (Charon), 0 cards. Mostly on-topic real photos (Roman ruins, Appian Way, Pantheon dome in reel 1), karaoke captions. 34 reused pictures; wrong ones: London Pantheon Theatre engraving, TV "Q&A goodnight" screen, modern bridge for ancient harbours. | Better picture variety; text-in-picture filter; faster run. |
| 2026-11-26 | Raiyan + Claude | before the checkpoint | story | Lighthouse keeper pilot (hand-made) | `test-videos/story-pilot/episode1.mp4` | 0:59 | not run | owner watched | Owner: story, background and narration good; animation too basic and inconsistent (keeper shrank and stood on a table, stray mannequins). | Story mode with references, checks and layered motion (built, not run for real). |

The notes for the 2026-11-26 Roman concrete row come from a 16-frame sheet and a reel frame sheet Claude checked. The notes for the 2026-11-19 rows come from frame sheets Claude checked (one frame every 8 seconds, no sound). The 2026-11-17 rows come from the two earlier handover notes.
