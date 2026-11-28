# Story mode: continue here

For anyone picking up story mode with their own keys. Written 26 November 2026.

## Where it stands

- Code and tests are done: `src/autopilot/story.py` (writer, series bible, shots, voice, captions, render), `src/autopilot/story_images.py` (Cloudflare FLUX client, Gemini vision check, re-roll), `profiles/lighthouse-tales/` (profile, playbook, series bible), `tests/test_story.py` (22 tests).
- A trial run with stand-in pictures worked: real writer and voice, a 74-second episode, about 5 minutes on a laptop.
- **No real episode exists yet.** Cloudflare's free daily image allowance was used up on 26 November, so the two character reference pictures were never made (`profiles/lighthouse-tales/refs/` is empty).
- The series: "Lighthouse Tales", two keepers (Elias and Tom) as carved, painted wooden figurines. Each episode is about 60 to 75 seconds: hook, twist, and a two-choice ending ("A or B? Comment below"). Part 2 follows the comments.

## Set up (once)

1. Get access to the GitHub repository from Raiyan, then: `git clone` it and `git switch feat/engine-refine` (the live branch; `main` is old).
2. Install `uv`, then `uv sync --extra voice`.
3. Copy `.env.example` to `.env` and fill in at least `GEMINI_API_KEY`, `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` (your own). `GROQ_API_KEY` is optional.
4. Check: `uv run pytest -q tests/test_story.py` should pass.

## Steps left, in order

1. **Make the two character pictures** (about 2 to 4 image calls):
   `uv run python -m autopilot.story --refs-only`
   They are saved in `profiles/lighthouse-tales/refs/`. Open them and check: one wooden figurine each, outfits as described in `series.toml`, no human skin, small painted dot eyes, no cartoon face. If one is wrong, delete it and run again.
   **Commit the two pictures** once they look right. Every later episode reuses them, so everyone must share the same pair.
2. **Make one episode:**
   `uv run python -m autopilot.story --premise "the lighthouse lamp lights itself at dusk though both keepers are downstairs"`
   The package lands in `out/story/ep1-.../`: `episode.mp4`, `contact.jpg` (one frame per shot), `script.json`, `metadata.json`.
3. **Check every shot** in `contact.jpg` and `metadata.json` (`checks`, `shots`): right number of figures, right outfits, human-sized (not tiny, not standing on a table), no stray figures. Write down how many failed and why. The owner's complaint about the hand-made pilot was "animation too basic and inconsistent" (the keeper shrank and stood on a table, stray mannequins appeared), so these are the things to look for.
4. **Fix the "ghost head"**: on the trial run the layered character motion (`src/autopilot/motion.py`) showed a faint second head. Reproduce it on a real episode, then fix it or fall back to a plain slow zoom for that shot.
5. **Log the episode** in the series bible: `uv run python -m autopilot.story --log out/story/<episode folder>/script.json` (or add `--update-bible` to step 2). Part 2: `--continue-with A` or `B`.
6. **Optional, cloud:** `PYTHONUTF8=1 uv run --with modal modal run --detach cloud/modal_app.py --profile lighthouse-tales --story --topic "<premise>"` with your own Modal account and its secret `autopilot-keys` (see `cloud/README.md`). The Modal image may lack `transformers` and `opencv` for layered motion; add them to `DEPS` in `cloud/modal_app.py` if it fails.

## Limits to know

- **Cloudflare free tier:** 10,000 "neurons" a day. One episode needs about 20 to 35 pictures; the code stops at 35 image calls per run (`--max-images` changes it). Cloudflare's pricing page says the allowance resets at 00:00 UTC; on 26 November it still refused after that, cause unknown.
- Pictures are cached in `cache/story/`, so a rerun of the same shot costs nothing.
- Models: pictures `@cf/black-forest-labs/flux-2-klein-4b`, picture check `gemini-flash-latest`, voice `gemini-3.8-flash-tts` (falls back to Kokoro).
- Whether Cloudflare moved the FLUX models to its paid plan (some Workers AI models moved on 28 July 2026) is not confirmed.

## When you're done

Push to your own branch, open a pull request into `feat/engine-refine`, add a row to the "Video ledger" in `HANDOVER.md`, and share `episode.mp4` with Raiyan (videos are not in git).
