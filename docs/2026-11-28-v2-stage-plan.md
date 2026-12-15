# v2 stage plan: from Roman concrete v1 to a video worth publishing

Date: 28 Nov 2026. Start from `origin/feat/engine-refine` at `330c04b`, which has PR #1 and PR #3 merged. Branch from the remote copy, because some local copies of `feat/engine-refine` are older. This plan replaces `docs/2026-11-27-roman-concrete-v2-plan.md` and keeps its workstreams.

## Goal

One explainer, "Why Roman concrete outlasts modern concrete", with three reels, that the owner scores at least 4 out of 5 on every row. The rows are the five in `docs/niche-test.md` plus motion, data scenes and narration. Until then the dashboard, scheduler, comment bots, 3D story work, brand mode, news, Bangla and GPU video stay frozen.

## What is wrong with v1

This comes from the owner's verdict on 27 Nov and a frame-by-frame look at the package (`out/cloud/why-roman-concrete-outlasts-modern-concrete`; frame sheets in `docs/ledger/roman-concrete-v1/`).

| What the owner saw | Cause |
| --- | --- |
| A fast, cheap-looking side-to-side slide on stills (the dome in reel 1) | Depth motion never ran in the cloud. `motion.py` imports `cv2`, which the Modal image doesn't install (`DEPS` in `cloud/modal_app.py`). `render._moving_still` catches the error and falls back to `render._still`, which pans from edge to edge however short the shot is. On a 2-3 s reel shot that comes to about 1,000 px a second. |
| Shots held too long, some off topic | When no new picture fits, `pipeline._Footage.shot` lets the last clip run on, and `_again` brings back an earlier one. v1 reused pictures 34 times. Shots can also run to 8 s (`MAX_SHOT` in `timeline.py`). |
| Not enough video, pictures or motion | Stock video has almost nothing ancient, so history falls back to stills and repeats. |
| Narration not captivating | The history playbook asks for "calm, never sensational", and nothing plans the reveals. |
| Wants graphs and charts | Only text number call-outs exist. |

The package reported no issues (`issues.json` is empty), so the checks have to learn to catch all of this.

## What needs to be done

1. Motion. Install opencv in the Modal image. Keep drawn maps out of depth warping: `Shot.description` is never filled in, so the map exemption in `_moving_still` never fires. Cap pans at about 3% of the frame width per second. Give shots under 3.5 s a slow push-in only. Scale depth movement by shot length, and drop the orbit move under 4 s. Crop reels on the subject.
2. Pictures. Build a topic picture bank before shots are assigned. One picture stays on screen for at most 6 s in the long video and 3 s in a reel. A picture is used at most twice, never back to back, and gets a new crop the second time. Add Internet Archive and Commons video with commercial licences and credits. Count fallbacks as issues.
3. Data scenes. Bar comparisons, counters, timelines, process steps and map routes, drawn with Pillow and FFmpeg over a darkened topic photo. Every number comes from a source. Add one or two "pause and guess" moments before a reveal.
4. Story. Rewrite the history playbook so the narration tells a story: open on a person in a scene, keep one question open through the video, reveal something every 45-60 s, show why it matters today, and pay it off at the end. Add a concept step that fixes the hook, the question, three reveals and the data beats before the script is written. Try warmer voice tags on one paragraph first.
5. Sound. Duck the music under the voice. Normalise loudness in two passes to -14 LUFS and -1.5 dBTP at 48 kHz. Use soft cross-fades on about one cut in four in the long video. Put the music tracks on the Modal volume. Section pauses already exist (`GAP_SECTION = 0.6` in `timeline.py`).
6. Checks. Save a shot list with each package so holds and repeats can be measured. Flag the longest hold, repeats, fast pans, black or frozen frames, text outside the safe area, loudness, and narration numbers that no source has. Re-renders run the free checks and report them without blocking. The AI checks stay off, so a re-render still makes no AI calls.
7. Cloud start. A GitHub Actions workflow that starts a Modal run and keeps the results.
8. Old bugs. Stop retrying when a 429 means the daily quota is used up (`llm.py:38`). Ignore an empty cached source (`research.py:113`). Recheck the Shorts edge cases. Add one test for each. The audit's fixed-cache-key bug is already fixed.

## Who does what

The work splits into four lanes of about the same size. Each lane works on its own branch off `origin/feat/engine-refine` and opens a pull request into it. The lanes are named by area, and the owner puts a person on each.

### Step 0: one shared pull request (all four lanes, half a day)

Every lane touches `Shot`, so the shared pieces land first, in one small pull request that all four people review:
- `Shot` in `src/autopilot/render.py` gets `crop` (a box inside the picture) and `kind` (`photo`, `video`, `data` or `map`). The pipeline sets `kind`, and maps stay out of depth motion through `kind == "map"`. Explainer shots leave `description` empty, because filling it would switch on layered character motion for any photo described with words like "man" or "standing"; whether to allow that is Lane B's call. `_window` and `_tile` in `pipeline.py` copy shots with `dataclasses.replace`, so the new fields survive.
- `Section.beats` and `Reel.beats` in `src/autopilot/models.py` hold data beats. Each beat has a type (`compare_bars`, `counter`, `timeline`, `process` or `map_route`), its values, and the source quote for each value. `from_dict` reads them, and they default to empty so old scripts still load.
- `Script.concept` holds the hook, the central question and the three reveals.
- A stub `scenes.render(beat, background, size, out)` returns a plain clip, so Lane C can wire it in before Lane D finishes it.

### Lane A: cloud and checks

Files: `.github/workflows/`, `cloud/modal_app.py` (outside `DEPS`), `src/autopilot/__main__.py`, `src/autopilot/checks.py`, a new `src/autopilot/qa.py`, and the package writer in `src/autopilot/package.py`.

- Write a GitHub Actions workflow that starts a Modal run from a topic and profile, or from a saved script. A workflow started by hand has to be on the default branch, and today `main` has no `cloud/` folder, so until the owner decides about `main` it runs with `ref: feat/engine-refine`. Saved scripts have to come from the repo: commit v1's `script.json`, `sources/` and `metadata.json` (no video) under `docs/ledger/roman-concrete-v1/package/`. The runner's disk is thrown away after the run, so keep the results as a workflow artifact or on the Modal volume.
- Copy the owner's music tracks to the Modal volume and point cloud runs at them.
- Save `shots.json` (start, end, picture, move, kind) in every package.
- In `qa.py`, check the longest hold, repeats, back-to-back repeats, pan speed, black or frozen frames, text outside the safe area, and loudness. Results go in `issues.json`.
- Add the narration number check. Reuse `reels._numbers` for it.
- Make `_rerender` run the free checks and report them without blocking.
- Done when the checks, run on the v1 package, flag at least the 34 reused pictures, every hold over 6 s and the fast reel pans, and the narration number check prints what it found.

### Lane B: motion, sound and old bugs

Files: `src/autopilot/motion.py`, `src/autopilot/render.py`, the audio parts of `src/autopilot/pipeline.py`, `DEPS` and the smoke test in `cloud/modal_app.py`, `src/autopilot/llm.py`, `src/autopilot/research.py`, and `profiles/history/profile.toml`.

- Copy the exact versions from `pyproject.toml` into `DEPS`, which is missing opencv. Log a warning when depth motion fails. Extend the smoke test to run one depth-motion shot on Modal and time it.
- Add the pan cap, the push-in for short shots, depth movement scaled by length, no orbit under 4 s, and ease-in-out. Maps never get depth motion.
- Crop reels from `Shot.crop`, with the picture centre as the default.
- Set shots to at most 6 s in the history profile (`shot_max` under `[pacing]` in `profile.toml`).
- Add music ducking, two-pass loudness at 48 kHz and soft cross-fades.
- Render one paragraph with two or three sets of warmer voice tags for the owner to pick by ear.
- Fix the old bugs from item 8, with a test each.
- Done when no frame of a 2 s, 4 s or 8 s test shot moves faster than about 3% of the frame width per second, the Modal smoke test shows depth motion running, and the final mix measures -14 LUFS (±1) with peaks no higher than -1.5 dBTP.

### Lane C: pictures

Files: `src/autopilot/pipeline.py` (the `_Footage` class and the shot loop), `src/autopilot/archives.py` and `src/autopilot/footage.py`.

- Build the topic picture bank: 6-10 broad searches per topic across the existing sources, picture-checked once, keeping 30-60. Fallbacks draw from the bank, no longer from "any earlier picture".
- Add the hold cap (6 s in the long video, 3 s in reels) and the repeat cap (twice, never back to back, a new crop on the repeat).
- Set `Shot.crop` from the picture check, or the centre if nothing better is found.
- Wire data beats into the shot loop: a beat's shot calls `scenes.render` with a background picture from the bank.
- Add an Internet Archive and Commons video search, commercial licences only, with each clip in the credits.
- Report more than 5 fallbacks as an issue.
- Done when a re-render of the v1 script has no hold over 6 s (3 s in reels), no picture shown more than twice, at most 5 fallbacks, and a few archive video clips with credits.

### Lane D: story and data scenes

Files: a new `src/autopilot/scenes.py`, `profiles/history/playbook.md`, `src/autopilot/script.py` and `src/autopilot/reels.py`.

- In `scenes.py`, build the five scene types. Each renders to a short mp4 over a darkened, slowly moving background picture, with the source line on screen.
- Have the writer add "pause and guess" beats before a reveal.
- Rewrite the history playbook, and add the concept step. The writer fills in `Script.concept` and the beats.
- Change the reel format once the owner decides (see below).
- Done when each scene type renders in under 10 s on CPU and looks right on a frame sheet, and a test script made with the new prompts has `concept` filled in, three reveals, and at least four data beats with source quotes.

## After the lanes merge

1. Re-render v1 from the committed v1 script, started from the new workflow. Check a frame sheet and the check results: the holds, repeats and motion should be fixed. The number check will still flag the old v1 narration; v2 fixes that.
2. Write the v2 script in a Claude Code session with the new playbook and concept step, from the same sources, and commit it as `script.json`. Re-renders don't write reels, so the script has to carry the three reels and the shorts itself, and keep to 6-10 sections (`checks.py`).
3. Render v2 with three reels from that script.
4. Claude reviews a frame sheet before the owner watches.
5. The owner scores v2 on the eight rows and adds a ledger row in `HANDOVER.md`. A score of 4 or more on every row means it can be published.

## What the owner decides or provides

Lane A and the re-renders wait on the first four:
- When `feat/engine-refine` becomes `main`. Until then the workflow runs with `ref: feat/engine-refine`.
- A new Modal token, since the old one was pasted in a chat. It goes in the GitHub secrets, and the old one gets deleted.
- Two or three music tracks for the history profile. There's no `music/` folder in the repo or on the PC yet.
- The v1 package for Lanes A and C, from the PC or the Modal volume, and the pipeline keys for their own `.env` files.
- A reference look: two or three videos, or a direction (slow cinematic, fast punchy, or heavy on graphics and maps). Without one, the default is slow documentary storytelling, a data scene about every 90 s, and a warm narrator.
- The reel format. The 26 Nov plan says reels stand alone, but the code labels them "Part N/M" and the cliffhanger points to the next part.
- Whether to take up the Team collaboration chat's proposals. A light version would be one GitHub issue per task in this plan, labelled by lane.
- Merging each lane's pull request, and scoring v2.

Not checked yet: whether depth motion on Modal's 4 CPUs fits inside the render job's 30-minute limit (`timeout=1800` in `cloud/modal_app.py`). Lane B's smoke test will time it.
