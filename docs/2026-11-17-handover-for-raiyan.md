# Handover for Raiyan — 17 November 2026

Written by Claude (Claude Code) after a working session with the project owner. Read this first, then `docs/2026-11-17-quality-plan.md` and `docs/2026-11-17-engine-plan.md`.

## 1. In one paragraph

The owner found the videos bland ("screensaver": one stock clip looped per 60–170 s section, research = first 6,000 characters of 3 Wikipedia pages). We agreed a two-track plan: **quality first** (visuals, research, story), then the **engine** (topic queue, weekly cloud job, dashboard, comment loop). The shipping niche is replaced by three niche **profiles** (Geography, History mysteries, Science "what if"); one channel first. This session built **Quality Step 1** (shots, no repeated clips, on-screen text, proper Shorts), **niche profiles**, **per-sentence picture matching**, and **real photos from Wikimedia Commons**. Everything is on the local branch `improve-quality-and-engine`, **not pushed**; your `main` is untouched. You are asked to run and judge the test video (section 6).

## 2. Decisions made by the owner (details in the two plan docs)

- Format: interactive explainers; viewers' comments will later suggest the next topic, for owner approval.
- Niches: Geography, History mysteries, Science "what if", as profiles; more can be added as files. Three channels eventually, one for now; one test video per niche decides which launches.
- Shorts: 2–3 per video, cut down from the long video, 30–60 s, hook card + end card.
- Budget: $0 for now. Owner approves every video before upload. Upload stays by hand.
- Engine: runs in the cloud as you designed (GitHub Actions + Cloudflare R2/Workers/D1), web dashboard with Cloudflare Access email-code login, 1 long video a week. It will run from **your private repo** (owner's GitHub account has write access) on a separate branch; the owner said they would tell you before any push. Comment replies: later, AI-drafted, owner approves each.

## 3. What changed in the code

The engine you built is kept; changes were made only where needed. `make_video`'s research → script → checks half is unchanged; rendering moved into `render_package`.

| File | Change | Why |
| --- | --- | --- |
| `timeline.py` (new) | Sentence splitting, real per-sentence timing, shot planning (4–8 s, cut where sentences begin), captions, number call-outs, Short spans | Cuts, captions and Shorts must never land mid-word |
| `pipeline.py` | `render_package` (voice per sentence → one narration WAV → shots → sections → Shorts); `_Footage` picks a picture per shot; `load_package`; voice recording cache | Pictures follow the words; re-render without new AI calls |
| `render.py` | `render_window`: many shots in one filter graph, frame-exact, freezes last frame if a clip is short; on-screen text (title, numbers, cards); photos with slow pan or on a blurred copy of themselves | End the looped-clip look |
| `footage.py` | `pixabay_candidates` / `pexels_candidates` (20 hits, cached separately from your 5-hit cache, skips AI-generated and low-quality Pixabay clips), `pick_clip` (best tag match, never reuses a file, `min_overlap`) | Better matching, no repeats |
| `images.py` (new) | Wikimedia Commons search + `pick_image`. Only public domain, CC0 and CC BY files (no SA/NC/ND); ranks by title words first; credit "author (licence, Wikimedia Commons)" | Real photos of named places, things and people |
| `voice.py` | `join_wavs`; `KokoroVoice.name` (part of the voice-cache key) | Sentence-by-sentence recording |
| `models.py` | Optional `Section.heading`, `Section.shots` (one picture description per sentence); `Clip.seconds`, `Clip.tags` | Old `script.json` files still load |
| `script.py` | Prompt asks for `heading` and `shots`; proper names capitalised for things a photo should show | Per-sentence pictures at no extra AI cost |
| `package.py` | `metadata.json` gains `outputs` (every file and its role) | The engine reads this instead of guessing Short names |
| `__main__.py` | `--profile <name>`, `--from-package <folder>`, image finder, new finder contract `find(query, words, used)` | |
| `profiles/*.md` (new) | Geography, History mysteries, Science rules | Replace the shipping rules (your `playbook.md` stays the default) |
| `README.md` | Profiles, re-render option, new Short naming, `outputs` | |

**Your tests whose expectations changed on purpose** (comments in `tests/test_pipeline.py` say so):
1. Short names: a Short now starts at a section and may run into the next ones, so the second Short is no longer necessarily `short_1`.
2. "Pick longer than 59 s is replaced": replaced by "Shorts are still made when every section is over a minute" (the real "before" video made **0** Shorts for this reason).
3. Finder call arguments: the finder now searches once and picks an unused, best-matching clip.

New tests: `test_timeline.py`, `test_footage_pick.py`, `test_matching.py`, `test_images.py`. New tests never load the voice engine.

## 4. Results measured on the owner's PC (Windows)

Same script, unchanged engine ("before") vs Step 1 with key-word matching ("after"). The "after" used the old script, which has no per-sentence picture descriptions and no photos.

| | Before | After |
| --- | --- | --- |
| Length | 9 min 10 s | 9 min 55 s (pauses between sentences) |
| File | 245 MB | 316 MB |
| Time to make | 12.7 min | 28.3 min (most sentences' voice already cached) |
| Different clips | about 4, looped | 78, changing every 4–8 s |
| Shorts | 0 | 2 (58 s, 48 s) |
| Clip downloads | — | about 1.3 GB |

Findings from frame sheets: much livelier, numbers and titles show; **but many clips were unrelated** (Mexican flag for "North America", snow for the 1977 treaty). Cause: key-word matching from an old script, and stock sites have little footage of specific places. Real photos were added to fix this; spot checks found the right Commons photos for "Gatun Lake", "Miraflores Locks", "flag of Panama", "Omar Torrijos".

Also, the script itself was mostly a general summary of Panama the country: research took Wikipedia's "Panama" article. That is Quality Step 2 (research and story), not done yet.

## 5. Not verified yet (be careful)

- **No full video has been made with photos or with AI per-sentence descriptions.** Photo shots were rendered only as a single test shot (landscape and vertical); the Gemini prompt for `heading`/`shots` has never run live.
- The Geography, History and Science profiles have never run live.
- A test run with `--profile geography` was **stopped part-way at the owner's request**; `out/why-the-panama-canal-needs-lakes/` may be half-written. The real "before" package is safe in `baseline/` (excluded from git).
- Full test suite: see section 8 for the last result.
- The Wikimedia requests use the generic User-Agent `autopilot-research/0.1`; Wikimedia asks for contact details in the User-Agent. Add a project contact you are happy to publish.

## 6. Next steps (in order)

1. **Make the test video** (you were asked to oversee this):
   ```
   uv run --extra voice --env-file .env python -m autopilot --profile geography --url https://en.wikipedia.org/wiki/Panama_Canal --url https://en.wikipedia.org/wiki/Gatun_Lake "Why the Panama Canal needs lakes"
   ```
   Check: does the script contain `heading` and `shots` per section; how many shots got a Commons photo vs a clip vs a card (look at the Footage credits in `metadata.json`); do pictures match the words; are both Shorts 30–60 s with hook and end card. A quick frame sheet:
   ```
   ffmpeg -i out/why-the-panama-canal-needs-lakes/video.mp4 -vf "fps=1/12,scale=480:-1,tile=5x4" -frames:v 1 sheet.jpg
   ```
2. **Tune matching** if needed: `pipeline._Footage.shot` (photo-first for named things, stock for general scenes, card when nothing shares a word), `images.pick_image`, `footage.pick_clip(min_overlap=1)`.
3. **Licence choice for the owner:** most good Commons photos of places are CC BY-SA and are skipped. Allowing them may oblige the video to carry the same licence; that is a decision for the owner, not legal advice.
4. **Cut cost:** ~1.3 GB of clip downloads and 28 min per video matter for the cloud job (GitHub cache 10 GB). Options: smaller renditions (Pixabay "tiny" 1280 px), fewer new clips per section, higher `x264` preset quality per MB.
5. **Quality Step 2:** research plan (questions → passages from more sources, not the first 6,000 characters), per-profile story templates, critique-and-rewrite pass, AI-chosen Short spans and hook text.
6. Quality Steps 3–5 and the engine: see the two plan docs.

## 7. Local-only things on the owner's PC

- `.env` (keys; git-ignored), `cache/` (clips, photos, searches, `cache/voice/` recordings), `out/`.
- `baseline/` (the "before" package) and `MY-NOTES-project-explained.md` are listed in `.git/info/exclude`.
- `uv` was installed with winget and is not on PATH in tool shells. `uv sync` failed on Windows with "Missing expected target directory for Python minor version link"; the fix was `uv sync --extra voice --python <path to uv's own python.exe>`.

## 8. Test status at handover

**119 tests pass** (`uv run pytest -q`, 7.5 minutes on the owner's PC, mostly video rendering in the pipeline tests). This was run with all changes in this handover, while a stopped test-video run was still in progress. Nothing is committed or pushed yet; whether to commit is the owner's call.
