# YouTube Autopilot

Give it a topic. It reads sources, writes a script, speaks it, picks and checks pictures and stock footage, draws charts and maps, adds captions, and saves a video package.
The package holds one long video, 3 to 5 vertical reels (a "Part N/M" series, each with a hook, one open question, a payoff and a cliffhanger to the next part; if the reels cannot be made, 2 or 3 Shorts cut from the long video instead), and the title, description and tags to paste into YouTube.

The current status, every decision and the next steps are in `HANDOVER.md`.
It never uploads anything. You watch the video and upload it yourself.

## Set up on your computer

1. Install [uv](https://docs.astral.sh/uv/) (a Python tool manager).
2. In this folder run `uv sync --extra voice`. This installs everything, including the speech voice.
3. Get a free Gemini key (the AI that writes the script). This one is required.
4. Optional but recommended: a free Pixabay key for stock video clips. Sign up at pixabay.com, then open pixabay.com/api/docs while logged in and the key is shown there.
   - Pexels no longer issues API keys, so this project does not use Pexels and there is no `PEXELS_API_KEY` to set. An empty Pexels key in a run's log is expected, not a missing step. (A key issued before Pexels stopped still works if you have one.)
   - With neither key, the video still works: sections use plain title cards instead of clips.
5. Recommended for a good video (all have free tiers):
   - `GROQ_API_KEY`: word timing for captions and picture cuts (otherwise a slower local model does it) and a backup writer.
   - `OPENROUTER_API_KEY`: backup writer and picture judge when Gemini's free limits run out.
   - `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN`: AI illustrations (see "Pictures and optional settings").
   - `OPENVERSE_CLIENT_ID` and `OPENVERSE_CLIENT_SECRET`: Openverse photo search without the anonymous limit.
6. Give the keys to the program as environment variables (settings your computer keeps for programs), for example `GEMINI_API_KEY`, `PIXABAY_API_KEY`. Each person uses their own keys.

   In PowerShell: `$env:GEMINI_API_KEY = "your-key"`.

### Keeping keys in a file

Create a file named `.env` in the project folder (git already ignores it) with lines like:

```
GEMINI_API_KEY=your-key
PIXABAY_API_KEY=your-key
```

Then run: `uv run --env-file .env python -m autopilot "<topic>"`

On Windows, run `$env:PYTHONUTF8="1"` in PowerShell first. After the first install use `uv run --no-sync ...`, so uv does not download torch again.

Never paste keys into chats and never commit them.

## Make a video

```
uv run --env-file .env python -m autopilot "Why Roman concrete outlasts modern concrete" --profile history
```

A full video takes about 45 to 60 minutes.

Optional: `--url https://example.com/page` (use that page as a source; repeat for more pages), `--out out` (where packages go), `--cache cache` (where downloads are kept).

To follow a niche's rules instead of the default `playbook.md`: `--profile geography` (or `history`, `science`). Each profile (a channel or a brand) is a folder in `profiles/` holding `profile.toml`, `playbook.md`, and optionally `lessons.md` and `examples/`; copy `profiles/_template/` to add one. Teach a profile with `uv run python -m autopilot.teach --profile geography "lesson text"`; the writer sees the lesson from the next video.

To compare the niches, make one video in each and score them: see `docs/niche-test.md`. `uv run python -m autopilot.score out/<folder>` adds an AI second opinion (`scorecard.json`).

To make a package's video again from its saved script, with no research and no AI calls (for example after improving the visuals): `uv run python -m autopilot --from-package out/<folder> "<new name>"`.

When it finishes it prints the package folder, how many AI calls it used, how many minutes it took, any problems, and a "Degraded:" list of every fallback it had to take. It exits with code 1 if there are problems, 0 if not.

It stops on purpose rather than make a weak video when no model can check the pictures, the picture-relevance model (CLIP) cannot load, or the voice would fall back to Kokoro (set `AUTOPILOT_ALLOW_KOKORO=1` to allow that).

## What is in a package

The folder is `out/<topic-as-words-and-hyphens>/`.

| File | What it is |
| --- | --- |
| `video.mp4` | The long video |
| `short_<n>.mp4` | A vertical Short of 30 to 60 seconds: whole sentences starting at section n (it may run into the next sections), a hook card first and a "Full story on the channel" card last |
| `reel_<n>.mp4` | A standalone vertical reel (part n of N) of about 40 to 60 seconds, written as its own mini-story from the checked script and voiced in one TTS call together with the other reels. `metadata.json` lists each reel's hook, two hook variants (for manual A/B tests) and cliffhanger |
| `metadata.json` | Title, description (with source and footage credits), tags, thumbnail text, a note that the video uses AI voice, `outputs` (every video file made and its role), and the models used, picture-judge counts, voice pace and anything degraded |
| `credits.txt` | Every footage credit with its link, for a pinned comment when the description runs out of room |
| `run_log.txt` | Everything the run printed, with times; `==` lines mark each stage. Read this first when a run is slow or wrong |
| `model_calls.json` | Every AI call: role, provider, model, seconds and outcome |
| `pictures.json` | Each shot: what was said, what was searched, where the picture came from, the judge's 1 to 5 score and what replaced it |
| `shots.json` | Each shot's times, picture, camera move and crop |
| `script.json` | The full script and the quotes backing each claim |
| `issues.json` | Problems found by the checks. An empty list `[]` means none |
| `sources/` | The text of every source used |

## Run it on GitHub

1. In your GitHub repository open Settings, then Secrets and variables, then Actions.
2. Choose "New repository secret" and add `GEMINI_API_KEY`. The names must match exactly. The "Make video" workflow also reads, when set: `PIXABAY_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN`, `OPENVERSE_CLIENT_ID`, `OPENVERSE_CLIENT_SECRET`. There is no Pexels secret: Pexels no longer issues API keys, so Pexels is off and its empty variable in the log is normal.
   The "Modal run" workflow needs `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET` (its pipeline keys live in the Modal secret `autopilot-keys`, see `cloud/README.md`). The engine workflows need more; see `docs/setup-guide.md`.
3. Open the Actions tab, choose "Make video", press "Run workflow", type the topic (and optional source URLs separated by spaces), pick the profile (default `history`) and run it. A run is allowed up to 5 hours (GitHub runners have 4 cores, so it is slower than a PC).
4. When it finishes, open the run and download the `video-package` artifact (a zip of the output, kept for 3 days).

## When a run fails

1. Open `issues.json` in the package (or read the lines the run printed). Each entry says which check failed and why.
2. If the script was rejected, no video is made, so no time is wasted. Running again writes a new script.
3. Running again is always safe: it overwrites the old package for that topic.
4. If you see a message about a missing variable, add that key (see above).
5. If the program crashes, it prints one line starting "Run failed:" and writes the same text to `issues.json`.

## The engine (dashboard and scheduled jobs)

Around the video maker sits an engine that runs on free cloud services. A small Cloudflare Worker in `dashboard/` is the phone-friendly dashboard: a queue of topics, videos waiting for your approval, and viewers' comments with drafted replies. Python jobs (`python -m autopilot.engine trends|comments|make|learn|auth`) run in GitHub Actions: they scan trends for topic ideas, read comments and draft replies, make a video each week, and learn from what you approve or reject. Nothing is uploaded to YouTube for you.

To put it online, follow `docs/setup-guide.md`.

Commands on your computer:

- Dashboard tests: `cd dashboard && npm test`
- Dashboard on your computer: `cd dashboard && npx wrangler dev`
- Try the trend scanner: `uv run python -m autopilot.engine trends` (needs `DASHBOARD_URL`, `ENGINE_TOKEN` and `GEMINI_API_KEY` set)

## Licences

- Photos under CC BY-SA (a Wikimedia Commons licence) are used and credited in the description. Share-alike may oblige the video to carry the same licence. This is not legal advice. To turn it off, edit `allowed_licence` in `src/autopilot/images.py`.
- Hook examples: `YOUTUBE_API_KEY=... uv run python -m autopilot.hooks --profile history` saves the 40 most viewed recent titles (3 searches, 300 quota units) to `profiles/<name>/examples/top_titles.txt`; the writer sees them as tone and hook examples. The search terms are `[listen] queries` in `profile.toml`; picture length is `[pacing]` and the AI picture budgets are `[visuals] max_ai_images` (long video, default 30) and `max_ai_reel_images` (all reels, default 20).
- Each profile can set its voice in `profiles/<name>/profile.toml` under `[voice]` (`kokoro_voice` is a Kokoro voice name, `speed` is 1.0 for normal).

## Pictures and optional settings

- Photos come from Wikimedia Commons; the science niche tries NASA's image library first (credited as NASA; NASA asks that images not imply endorsement). A shot written `map: <country>` is drawn by code from Natural Earth data (public domain) and downloaded once into `cache/`.
- AI illustrations are optional: set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` (free Cloudflare Workers AI). They are used only for general scenes the script describes in lower case, never for people or named places, at most 30 new pictures per video. Without both variables none are made.
- Background music, first match wins (`src/autopilot/music.py`): your own tracks in `music/<profile>/` (not stored in git); then the team's shared library in the project's Cloudflare R2 bucket, `library/music/<profile>/` (only when the five `S3_*` settings are there); then a CC0 or CC BY track from Openverse (Jamendo, ccMixter, Freesound), searched with the profile's `[music] mood`, with the artist credited in the description; else no music. One track per video (the same one when you make that video again), looped, faded and mixed under the voice.
- Example scripts: `profiles/<name>/examples/` first; when a profile has fewer than two, `library/examples/<profile>/` in the same R2 bucket fills in (text or Markdown files).
- Every category starts from `profiles/_shared.toml` (planning step, three reels, picture limits, pacing, photo style, caption look, music mood); a profile's own `profile.toml` overrides any key. The playbook's `## Pictures` section is given to the picture director and judge.
- Captions: `[captions] look` is `marker` (the channel look), `signature` or `classic`. The fonts (Archivo Black, Anton; SIL Open Font Licence) are in `assets/fonts/`, so cloud runs look the same as runs on a PC.
- `GEMINI_WRITER_MODEL` picks the model that writes and edits the script (default `gemini-3-flash-preview`); if it fails, the cheap model (`GEMINI_MODEL`) does it.
- `WIKIMEDIA_CONTACT` (an email or web address) is added to the User-Agent of research and photo requests, as Wikimedia asks of automated programs.
- On GitHub the workflows pass only the keys listed above in "Run it on GitHub", so cloud runs make AI illustrations only when the two Cloudflare secrets are set. Cloudflare's free allowance (10,000 neurons a day, reset at 00:00 UTC) belongs to the account, and one render can use all of it. Cloud runs get music from the R2 library or the free-licence search (see above). The cache key is fixed, so the map data downloads on every cloud run until the key changes.

## Known limits

- The check for a script too similar to an earlier video only looks at packages still in `out/`, which is empty on every GitHub run. A real history comes later with stored packages.

## Not in this plan

These are left out on purpose: thumbnail images, using your own voice, and any upload.
