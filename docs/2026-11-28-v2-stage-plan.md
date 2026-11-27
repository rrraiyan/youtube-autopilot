# v2 stage plan: from Roman concrete v1 to a video worth publishing

Date: 28 Nov 2026. Base: `origin/feat/engine-v6emyl` at `330c04b` (PR #1 and PR #3 are merged). Branch from the remote: some local copies of `feat/engine-v6emyl` are older. This plan replaces `docs/2026-11-27-roman-concrete-v2-plan.md` and keeps its workstreams.

## Goal

One explainer, "Why Roman concrete outlasts modern concrete", with three reels. The owner has to score it at least 4 out of 5 on every row: the five rows in `docs/niche-test.md`, plus motion, data scenes and narration. Everything else stays frozen until then: dashboard, scheduler, comment bots, 3D story work, brand mode, news, Bangla and GPU video.

## What is wrong with v1

From the owner's verdict on 27 Nov and a frame-by-frame look at the package (`out/cloud/why-roman-concrete-outlasts-modern-concrete`; sheets in `docs/ledger/roman-concrete-v1/`):

| What the owner saw | Cause |
| --- | --- |
| Fast, cheap-looking side-to-side slide on stills (the dome in reel 1) | Depth motion never ran in the cloud. `motion.py` imports `cv2`, which the Modal image doesn't install (`DEPS` in `cloud/modal_app.py`). `render._moving_still` catches the error and falls back to `render._still`, which pans from edge to edge however short the shot. On a 2-3 s reel shot that's about 1,000 px a second. |
| Shots held too long, some off topic | When no new picture fits, `pipeline._Footage.shot` lets the last clip run on and `_again` brings back an earlier one. v1 reused pictures 34 times. Shots can also run to 8 s (`MAX_SHOT` in `timeline.py`). |
| Not enough video, pictures or motion | Stock video has almost nothing ancient, so history falls back to stills and repeats. |
| Narration not captivating | The history playbook asks for "calm, never sensational", and nothing plans the reveals. |
| Wants graphs and charts | Only text number call-outs exist. |

The package reported no issues (`issues.json` is empty), so the checks also have to catch all of this.

## What needs to be done

1. **Motion.** Install opencv in the Modal image. Stop drawn maps from getting depth warping: `Shot.description` is never filled in, so the map exemption in `_moving_still` never fires. Cap pans at about 3% of the frame width per second. Give shots under 3.5 s a slow push-in only. Scale depth movement by shot length and drop the orbit move under 4 s. Crop reels on the subject.
2. **Pictures.** Build a topic picture bank before shots are assigned. One picture stays on screen for at most 6 s in the long video and 3 s in a reel. Any picture is used at most twice, never back to back, and gets a new crop the second time. Add Internet Archive and Commons video with commercial licences and credits. Count fallbacks as issues.
3. **Data scenes.** Bar comparisons, counters, timelines, process steps and map routes, drawn with Pillow and FFmpeg over a darkened topic photo. Every number comes from a source. Add one or two "pause and guess" moments before a reveal.
4. **Story.** Rewrite the history playbook for storytelling: open on a person in a scene, one open question all the way through, a reveal every 45-60 s, stakes for today, a payoff. Add a concept step that fixes the hook, the question, three reveals and the data beats before the script is written. Try warmer voice tags on one paragraph first.
5. **Sound.** Duck the music under the voice. Two-pass loudness to -14 LUFS and -1.5 dBTP at 48 kHz. Soft cross-fades on about one cut in four in the long video. The music tracks go on the Modal volume. (Section pauses already exist: `GAP_SECTION = 0.6` in `timeline.py`.)
6. **Checks.** Save a shot list with each package, so holds and repeats can be measured. Flag the longest hold, repeats, fast pans, black or frozen frames, text outside the safe area, loudness, and narration numbers that no source has. Re-renders run the free checks and report them without blocking; the AI checks stay off, so re-renders still make no AI calls.
7. **Cloud start.** A GitHub Actions workflow that starts a Modal run and keeps the results.
8. **Old bugs.** Stop retrying when a 429 means the daily quota is used up (`llm.py:38`). Ignore an empty cached source (`research.py:113`). Recheck the Shorts edge cases. One test for each. (The fixed CI cache key from the audit is already fixed.)

## Who does what

Four lanes of about the same size. Each lane works on its own branch off `origin/feat/engine-v6emyl` and opens a pull request into it. Lanes are named by area; the owner puts a name on each.

### Step 0: one shared pull request first (all four lanes, half a day)

Every lane touches `Shot`, so the shared pieces land first as one small pull request, reviewed by all four:
- `Shot` in `src/autopilot/render.py` gets `description` (filled in from the shot's picture description), `crop` (a box inside the picture) and `kind` (`photo`, `video`, `data`, `map`). `_window` and `_tile` in `pipeline.py` copy shots with `dataclasses.replace`, so new fields survive.
- `Section.beats` and `Reel.beats` in `src/autopilot/models.py`: data beats with a type (`compare_bars`, `counter`, `timeline`, `process`, `map_route`), values, and the source quote for each value. `from_dict` reads them, with empty defaults so old scripts load.
- `Script.concept`: hook, central question, three reveals.
- A stub `scenes.render(beat, background, size, out)` that returns a plain clip, so Lane C can wire it in before Lane D finishes it.

### Lane A: cloud and checks

Files: `.github/workflows/`, `cloud/modal_app.py` (outside `DEPS`), `src/autopilot/__main__.py`, `src/autopilot/checks.py`, a new `src/autopilot/qa.py`, the package writer in `src/autopilot/package.py`.

- A GitHub Actions workflow that starts a Modal run (topic and profile, or a saved script). It needs the live branch to be `main` (owner decision below); until then, start it with `ref: feat/engine-v6emyl`. Saved scripts come from the repo, so commit v1's `script.json`, `sources/` and `metadata.json` (no video) under `docs/ledger/roman-concrete-v1/package/`. Keep the results as a workflow artifact or on the Modal volume, since the runner's disk is thrown away.
- Music: copy the owner's tracks to the Modal volume and point cloud runs at them.
- Save `shots.json` (start, end, picture, move, kind) in every package.
- `qa.py`: longest hold, repeats, back-to-back repeats, pan speed, black or frozen frames, text outside the safe area, loudness. Results go in `issues.json`.
- The narration number check, reusing `reels._numbers` rather than a second parser.
- `_rerender` runs the free checks and reports them without blocking.
- Done when: run on the v1 package, the checks flag at least the 34 reused pictures, every hold over 6 s and the fast reel pans, and the narration number check prints its findings.

### Lane B: motion, sound and old bugs

Files: `src/autopilot/motion.py`, `src/autopilot/render.py`, the audio parts of `src/autopilot/pipeline.py`, `DEPS` and the smoke test in `cloud/modal_app.py`, `src/autopilot/llm.py`, `src/autopilot/research.py`, `profiles/history/profile.toml`.

- Copy the exact versions from `pyproject.toml` into `DEPS` (opencv is missing). Log a warning when depth motion fails instead of falling back silently. Extend the smoke test to run one depth-motion shot on Modal.
- Pan cap, push-in for short shots, depth movement scaled by length, no orbit under 4 s, ease-in-out. Maps never get depth motion.
- Reel crop from `Shot.crop`, with the picture centre as the default.
- Shot length at most 6 s in the history profile (`[pacing]` in `profile.toml`).
- Music ducking, two-pass loudness at 48 kHz, soft cross-fades.
- Warmer voice tags: two or three tag sets on one paragraph; the owner picks by ear.
- Item 8 bugs, with a test each.
- Done when: on 2 s, 4 s and 8 s test shots, no frame moves more than about 3% of the frame width per second; the Modal smoke test shows depth motion running; the final mix measures -14 LUFS ±1 and at most -1.5 dBTP.

### Lane C: pictures

Files: `src/autopilot/pipeline.py` (the `_Footage` class and the shot loop), `src/autopilot/archives.py`, `src/autopilot/footage.py`.

- Topic picture bank: 6-10 broad searches per topic across the existing sources, picture-checked once, 30-60 kept. Fallbacks draw from the bank instead of "any earlier picture".
- Hold cap (6 s long video, 3 s reels) and repeat cap (twice, never back to back, new crop on repeat).
- Set `Shot.crop` from the picture check, or the centre if there's nothing better.
- Wire data beats into the shot loop: a beat's shot calls `scenes.render` with a background picture from the bank.
- Internet Archive and Commons video search, commercial licences only, each one in the credits.
- More than 5 fallbacks becomes an issue.
- Done when: a re-render of the v1 script has no hold over 6 s (3 s in reels), no picture shown more than twice, at most 5 fallbacks, and at least a few archive video clips with credits.

### Lane D: story and data scenes

Files: a new `src/autopilot/scenes.py`, `profiles/history/playbook.md`, `src/autopilot/script.py`, `src/autopilot/reels.py`.

- `scenes.py`: the five scene types, each rendered to a short mp4 over a darkened, slowly moving background picture, with the source line on screen.
- "Pause and guess" beats before a reveal, supplied by the writer.
- Rewrite the history playbook. Add the concept step; the writer fills `Script.concept` and the beats.
- Reel format, once the owner decides (below).
- Done when: each scene type renders in under 10 s on CPU and passes a look on a frame sheet, and a test script made with the new prompts has `concept` filled in, three reveals and at least four data beats with source quotes.

## After the lanes merge

1. **v1 regression re-render** from the committed v1 script, started from the new workflow. Look at a contact sheet and the checks: holds, repeats and motion should be fixed. Number-check findings on the old v1 narration are expected and are fixed in v2.
2. **v2 script.** Written in a Claude Code session with the new playbook and concept step, from the same sources, and committed as `script.json`. Re-renders don't write reels, so the script carries the three reels and the shorts itself, and keeps to 6-10 sections (`checks.py`).
3. **v2 render** with three reels, from that script.
4. **Contact-sheet review** by Claude before the owner watches.
5. **The owner scores** v2 on the eight rows and adds a ledger row in `HANDOVER.md`. 4 out of 5 or better on every row means publishable.

## Decisions and inputs from the owner

These come first, because Lane A and the re-renders wait on them:
- **Live branch.** Make `feat/engine-v6emyl` the new `main` before Lane A finishes. Today `main` has no `cloud/` folder, so a hand-started workflow can't run the pipeline from there.
- **Modal token.** Make a new one (the old one was pasted in a chat), add it to GitHub secrets, delete the old one.
- **Music.** Two or three tracks for the history profile. There's no `music/` folder in the repo or on the PC yet.
- **v1 package.** Lanes A and C need it from the PC or the Modal volume, plus the pipeline keys in their own `.env`.
- **Reference look.** Two or three videos, or a direction (slow cinematic, fast punchy, or graphics- and map-heavy). Without one, the default is slow documentary storytelling, a data scene about every 90 s and a warm narrator.
- **Reels format.** The 26 Nov plan says reels stand alone; the code labels them "Part N/M" and the cliffhanger points to the next part. Pick one.
- **Team tooling.** Whether to take up the Team collaboration chat's proposals. A light version: one GitHub issue per task in this plan, labelled by lane.
- Merge each lane's pull request, and score v2.

Not verified yet: whether depth motion on Modal's 4 CPUs fits inside the render job's 30-minute limit (`timeout=1800` in `cloud/modal_app.py`). Lane B's smoke test should time it.
