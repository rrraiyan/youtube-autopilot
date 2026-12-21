# Handover

This is the one shared status file for the project. Raiyan and Prangon both work from it. It merges the earlier `HANDOVER.md` and Prangon's `docs/2026-11-17-handover-for-raiyan.md` (the old file is in git history at commit `be033cb`).

How to keep it current:
- Change "Current status" whenever something lands, and put the date on it.
- Add a row to the "Video ledger" for every video either of us makes or watches.
- Add to "Decisions" when the owner decides something, with the date.
- Move finished items out of "Next steps" and "Known limits"; don't leave stale ones.

## Who does what

Steps in "Next steps" are tagged so nobody waits on the wrong person:
- **🔴 RAIYAN ONLY:** needs Raiyan's PC, accounts, keys or judgment as owner (watching and scoring videos, settings pages, Modal runs from the PC, merging to `main`). No Claude chat or collaborator can do these.
- **🟡 Raiyan or Prangon:** a person must do it, either of you.
- **🟢 Any Claude chat:** code, tests and docs a cloud chat can do on its own.

## Start here (next cloud chat)

Updated 26 November 2026 (late night); see "Current status" for 28 November. When the owner says "continue", do this:
1. **Start from the right branch.** The live work is on `feat/engine-refine` (it holds everything from `feat/engine`). `main` is the stale 17 November version. A new cloud chat may be checked out on a fresh branch made from `main`: if `git log -1` shows `db7aa4a`, run `git fetch origin feat/engine-refine` and start your branch from it before changing anything. (On 26 November one chat skipped this and rebuilt clip matching on `main`, which Step 1 had already done better; that work was dropped.)
2. Check that the chat runs on the **Autopilot** environment: `env | grep -o '^MODAL_TOKEN_[A-Z]*'` must list `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET`. If they are missing, the chat is on Default: tell the owner to start a new chat and pick Autopilot in the environment menu. Running chats can't be moved onto Autopilot, because it allows a wildcard host.
3. Check Modal: `uvx modal app list`. Use `uvx modal ...` (or `uv run --no-project --with modal modal ...`). `uv run --with modal` first syncs the whole project, and that pulls torch. **On 26 November (night) this failed in a cloud chat with "Could not connect to the Modal server"**: Modal's client talks gRPC, which the cloud chat's network proxy does not carry. Until that is fixed, Modal runs start from Raiyan's PC (🔴), and a cloud chat can only write code and run tests.
4. Install: `uv sync`. This works in the Autopilot environment since 26 November (late night): `download-r2.pytorch.org` and Hugging Face's download hosts (`huggingface.co`, `us.aws.cdn.hf.co`, `cas-server.xethub.hf.co`, `cas-bridge.xethub.hf.co`, `cdn-lfs.hf.co`, `cdn-lfs-us-1.hf.co`) are allowed, and torchvision now comes from the CPU index too (commit `aa0e54a`). Check the picture model with `uv run --no-sync python -c "from autopilot import relevance as r; print(r.status())"`: it should print `{'available': True}` (the first load downloads about 600 MB of weights into `cache/models`). Wikimedia, Openverse and the other picture sites are **not** allowed in the cloud chat, so it can't search real pictures; real runs still go through Modal.
5. Then follow "Next steps" below.

Rules for every cloud chat:
- The chat runs on a cloud machine, so the owner can close the laptop and follow along on the phone. Once Modal is reachable from the chat (see step 3), launch Modal runs with `modal run --detach`, fetch outputs from the volume with `modal volume get`, and look at an ffmpeg frame contact sheet before reporting.
- Never print, commit or paste keys. Pipeline keys live in the Modal secret `autopilot-keys`. The owner pasted the Modal token in chat once, so suggest rotating it once things work.
- Reports: plain, short, result first. Ask before pushing to `main`, merging, or anything else that persists.

## Cloud session, 17 December 2026 (branch `claude/project-thread-v8ww86`)

A cloud Claude Code session works on the repo from GitHub, on `claude/...` branches only, merged up to `wip/v2d-fixes` at `60afe79` (18 Dec 01:28). `main` is still the 17 November version. While the laptop session is changing `wip/v2d-fixes`, the cloud session changes no code there, so the two never edit the same files at once.

Plan to a finished product, updated 18 Dec:
1. Done on the laptop (17-18 Dec): fixes (a)-(d), the first Gemini render (`out/v2d/`), the fact-review repair, the picture judge trying every vision model, and the no-silent-skips round.
2. 🔴 Owner watches and scores `out/v2d/` (or the next render) with `docs/niche-test.md`.
3. 🟢 Fix what the score finds, plus the small open items (two weak tests in step 5, failed picture downloads not counted, step 6 items); repeat 2-3 until the owner calls a video launchable.
4. 🔴 Owner decides: merge the live branch into `main` and delete the stale branches.
5. 🔴 then 🟢: account steps (YouTube channel and sign-in, Cloudflare dashboard, GitHub secrets), then the weekly schedule, dashboard approval and comments (design doc phases 3-5).

21 Dec (cloud cleanup, owner asked): the owner says the full render on his PC came out pretty good and paused refinement. Fixed the one failing test (the counter scene's big number now measures its real width, so it stays inside the vertical frame), the "Make video" workflow (passes `GROQ_API_KEY`, new `profile` input defaulting to `history`, timeout 120 min), and the README (Nov text brought up to date: keys, run files, stops, secrets). The owner says his secrets are in GitHub; the names the workflows read are listed in the README. Next: 🔴 owner decides on merging into `main`, then step 5.

## TAKE OVER HERE: v2d fixes in progress (16 December 2026, night)

Branch `wip/v2d-fixes` (pushed from Raiyan's PC; built on `feat/engine-refine` at `a9510d3`, which has unpushed local commits 213b9ea..a9510d3 too). Everything below is uncommitted work until this branch. Nothing here is merged to `main`.

**Owner's feedback on v2c (the render in `out/v2c/`, local only), and what each fix is:**
1. *Long video looks worse than the reels.* Cause: the landscape-shape preference ranked shape over relevance, and long-video photos were cropped. Fix (done, `pipeline.py`): only reels ask for portrait (`_find`, `_reuse`); long-video photos get no crop (`_crop`).
2. *Stills look broken when the camera moves.* Cause: depth parallax (`motion.py`) warps the picture. Fix (done): `motion.depth_on()` is off by default (`AUTOPILOT_DEPTH=1` brings it back); a still gets a flat, eased zoom/pan; no depth model loads. Checked on a real picture: uniform shift under 0.22 px/frame.
3. *Prefer moving pictures.* Fix (done): `_Footage.shot` tries stock video first, also for named things; an AI picture of the phrase comes before the topic-bank fallback.
4. *Pictures lag behind the narration.* Cause: one picture per sentence, chosen by sentence index. Fix (done): `timeline.phrases` cuts sentences at commas / joining words (4-12 words), `plan_phrase_shots` cuts LEAD=0.12 s before each phrase's first word (word times from the aligner); the director (`judge.direct_pictures`, prompt rewritten) writes one description per phrase (`pipeline._phrase_shots`, `_direct_sections`). Charts start at the sentence that mentions them (`_beat_time`, `_timed_slots`). Reels still use sentence-level shots (2-3 s already).
5. *Irrelevant pictures remain.* Fix (done): the judge scores 1-5 (`judge.CHECK_PROMPT`, `GOOD=4`, `WEAK=3`); below 3 is replaced; a 3 is replaced only when a candidate is chosen over it (current picture is candidate 1); `MAX_CALLS=160`; the judge goes on after a failed call and stops after 3 (`MAX_FAILURES`).
6. *Narration speeds up and slows down.* Measured: one 882-word Gemini take drifted 177 -> 141 wpm. Fix (Sonnet worker, `voice.py`): `CHUNK_WORDS` 450 and per-section pace evening with ffmpeg `atempo` (0.88-1.12), word times scaled. **Check its tests passed.**
7. *Charts cut off / covered.* Fix (Sonnet worker, `scenes.py`, `captions.py`, `script.py` prompt): text fitting without dropping words, caption-safe band, bar labels inside the frame, bars must share one unit, captions low during data scenes in reels (`karaoke_ass(low=...)`; the pipeline already passes it for reels). **Check its PNGs in the scratchpad and tests.**
8. *Peaks near 0 dBTP.* Cause: each section's own AAC encode; joined, the overshoots add up. Fix (done, `render.concat(audio=)`, `pipeline.LEVEL_CHAIN` limiter 0.56): the long video's sound is encoded once from the whole narration at 192k.
9. *Logging must not be a black box.* Done: `calllog.py` (every model call: role, model, seconds, outcome; live lines for failures, retries, slow calls, model switches; end table; `model_calls.json`), preflight of each model (`providers.check_models`), per-role timeouts (writer 180 s, checks/judge 60 s, no retry on timeout), `calllog.step(...)` lines with clock and minutes at every stage, `run_log.txt` (everything printed) and `pictures.json` (per shot: said, searched, found_by, judge score/reason, replaced) in each package.

**What lives only on Raiyan's PC (not in git), and what a new chat does without it:**
- `.env` (gitignored): `GEMINI_API_KEY`, `PIXABAY_API_KEY`, `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN`, `GROQ_API_KEY`, `COVERR_API_KEY`, `YOUTUBE_API_KEY`, `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET`. No `NVIDIA_API_KEY` yet. `OPENROUTER_API_KEY` added 16 Dec (free tier: 20 calls a minute, 50 a day until 10 credits are ever bought, then 1000): Nemotron 3 Ultra (`nvidia/nemotron-3-ultra-550b-a55b:free`) writes when no Gemini writer answers, before Groq; `nvidia/nemotron-3.5-super-vl:free` judges pictures only when no Gemini model answers (at most 30 calls). Tested live 16 Dec: both answer through `providers.py`; `meta/muse-ember-1.1:free` is not on OpenRouter; `z-ai/glm-5.3:free` was rate-limited upstream. `LLM_WRITER=openrouter` puts Nemotron before the Gemini writers: used for the v2d render on the night of 16 Dec, when Gemini 3.8/3.7 answered 503 and 3.6 / 3-flash-preview each ran past 300 s on the script, and Groq refused the script request with 413 (too large for its free tier). For GitHub Actions the owner adds the repository secret `OPENROUTER_API_KEY` (make-video.yml and engine-make.yml pass it; engine-daily.yml deliberately does not, so commenters' text never goes to an NVIDIA model); for Modal add it to `autopilot-keys`. Without them a run stops at "Missing environment variable". A cloud chat uses the Modal secret `autopilot-keys` instead; never ask for keys in chat.
- `cache/` (gitignored, about 9 GB): downloaded pictures and clips, `cache/voice/` (TTS takes, keyed by model+voice+style+text: `CHUNK_WORDS` 450 changed the text of every take, so the next run voices everything anew, about 4-8 TTS calls), `cache/models/` (CLIP picture-check weights, ~600 MB, downloaded on first use), `cache/depth/` (only used with `AUTOPILOT_DEPTH=1`), `cache/natural_earth_50m_countries.geojson` (map outlines; `maps.py` downloads it from GitHub when missing). Everything here rebuilds itself; it only costs time and API quota.
- `music/history/` (gitignored): four Kevin MacLeod CC BY 4.0 tracks (placeholders; the owner or Prangon will replace them). Without the folder a video is made with no music.
- `out/` (gitignored): every render. The ones that matter: `out/v2c/why-roman-concrete-outlasts-modern-concrete/` (last render before these fixes, the owner's feedback above is about it) and `out/v2c/render.log`. The next one goes to `out/v2d/`. A cloud chat cannot see these: ask the owner, or use the Modal volume.
- Tools: ffmpeg comes from PATH or the `imageio-ffmpeg` package (`checks.ffmpeg_exe`). Use `uv run --no-sync` on the PC (a `uv sync` there pulls torch again). Windows: `PYTHONUTF8=1`, and in PowerShell pass multi-line git messages with `git commit -F file` (inline quotes break).
- Scratch files from this session (contact sheets, scene check PNGs, the Opus review's test WAVs) are in the local Claude scratchpad and will disappear; nothing there is needed.
- The Claude chat that did this work kept memory files under `C:\Users\Raiyan\.claude\projects\D--Claude-Projects-YouTube-Autopilot\memory\` (rules: ask before any render, before pushing or adding files; stop when a source is unreadable). They are summarised here so a new chat follows them: **never start a render without the owner's go-ahead for that render; never push to `main` or merge without asking.**

**Run log (new; read this first when something is slow or wrong):** every package now has `run_log.txt` (each printed line with its time; `== HH:MM:SS (+N min) <step>` marks each stage), `model_calls.json` (every AI call: role, provider, model, seconds, outcome), `pictures.json` (each shot: what was said, what was searched, how the picture was found, the judge's 1-5 score and reason, what replaced it) and in `metadata.json`: `models`, `picture_judge`, `voice.pace`.

**Next steps, in order:**
0. **Update (second checkpoint):** the failing tests are fixed (one was a real bug: pipeline's own `WEAK` word set shadowed judge's `WEAK` score, so the judge raised a TypeError and silently did nothing; now `WEAK as WEAK_SCORE`). Two Opus reviews done; their fixes are in: pace evening stores the measured WAV length (captions stayed in sync only by estimate), one director call per section, map phrases merged and a map may continue after itself, judge stops on a used-up daily quota / 3 failures in a row / over 5 rate-limit waits, no crop in the long video at all, phrase words counted like the aligner. The render was started from this checkpoint; see the video ledger.
   Earlier status: points 6 and 7 are done and their own tests pass (scene check PNGs looked at). The last full run had **about 20 failing tests**, all in picture/judge code (`test_picture_judge.py`, `test_pictures.py`, `test_shape_green.py`, `test_footage_sources.py`, `test_images.py`): old expectations that points 1, 3 and 5 changed on purpose (judge scores instead of fits, `weak` in stats, video before photo, no shape preference or crop in the long video, MAX_CALLS 160). Update each test to the new behaviour, or fix the code where the test is right. One judge failure in the log was a real Gemini 429 in a test that should be offline: check it.
1. 🟢 Run the full suite: `PYTHONUTF8=1 uv run --no-sync pytest -q -p no:cacheprovider -n 8` (never `uv sync` on the PC). ffmpeg-heavy tests can fail "Conversion failed" under load; rerun those alone. Fix real failures (old tests may expect judge `fits` booleans, `stats` without `weak`, the old shot order, depth motion, crops in the long video).
2. 🟢 An Opus review of the whole diff against the 9 points above; fix what it finds.
3. 🔴 Render (the owner approved this one round): `uv run --no-sync python -m autopilot "Why Roman concrete outlasts modern concrete" --profile history --out out/v2d` (options are in `__main__.py`: topic, `--url`, `--out`, `--cache`, `--profile`, `--notes`; `.env` must hold the keys). Watch `run_log.txt` / the `==` step lines.
4. 🟢 Check the result: frame contact sheets of the video and reels, `pictures.json` low scores, chart frames, `measure_loudness` (target -14 LUFS, peak under -1.5 dBTP), pace per section. Then send it to the owner.
4b. **17 Dec 00:40, preview render done:** `out/v2d-kokoro/` (local), 7.3 min video and 3 reels, -14.3 LUFS, peak -2.0 dBTP, pace even (within 4%). Nemotron 3 Ultra wrote the script, because every Gemini writer's daily quota was used up. Kokoro voiced it: gemini-3.8-flash-tts was out of quota, and gemini-3.1-flash-tts-preview returns finishReason SAFETY on plain narration even with BLOCK_NONE, so it can't be the voice backup. The picture judge ran on the OpenRouter vision model, because a DNS failure at the start failed both Gemini picture checks. It hit OpenRouter's 50-a-day limit after 26 calls: 123 checked, 31 rejected, 31 weak, only 9 replaced. 37 shots came from the topic bank. Fixes before the next run:
   (a) save script.json before voicing;
   (b) retry a model check on a network error;
   (c) in reels, the "Part 1/3" badge covers a chart's title;
   (d) treat SAFETY as a known failure of 3.1 TTS.
   Then the Gemini/Charon render after the 14:00 quota reset (owner approved).
4c. **18 Dec 00:55, first Gemini render done:** `out/v2d/` (local): 7:40 video and 3 reels, Gemini 3.8/3.7/3.6 wrote, Charon voiced, -15.1 LUFS, peak -1.6 dB. Judge: 195 checked, 46 replaced. Long-video shots: 51 stock clips, 37 reused clips/shots, 22 photos, 32 AI pictures, 6 shown again; 11 topic-bank fallbacks (issue). 8 shots at 6:10-6:33 went unjudged (503s and a DNS failure) and 45 weak/rejected stayed. That led to the **no-silent-skips round** (Opus audit of 13 gaps, Sonnet fixes, Opus review, own fixes):
   - `calllog.degrade(kind, detail)` collects every fallback; `metadata.json` has `"degraded"`, the end summary prints a "Degraded:" block.
   - Judge: `TryEach` raises `AllModelsFailed(.daily)`; stops only when every model is out for the day; unjudged pictures are asked again at the end; rejected shots are replaced even after the judge stops; the reels have their own call budget (`judge.scoped("reels")`).
   - `build_kit` (in `__main__.py`) is shared by a new run and `--from-package`: the same models, judge, director, reels, run log and failure handling; `avoid.json` is saved.
   - The run stops (`RunStopped`) when no judge model answers, CLIP cannot load, or the voice would fall to Kokoro (`AUTOPILOT_ALLOW_KOKORO=1` allows it, logged as degraded). Reels start with the long video's voice.
   - `Fallback` is per call: a failure moves only that call to the backup; a daily quota or 2 timeouts in a row leave the primary out for the run.
   - Retries: fact and policy reviews once, the edit pass once, the director once, Groq alignment once (an aligner failure is `AlignerError`, not blamed on the voice), a failed voice chunk once after 30 s (not for SAFETY). The AI picture finder rests 60 s after two failures instead of turning off.
   - Not done: failed picture downloads in `pick_clip`/`pick_image` are not counted.
4d. **18 Dec 02:15, fixed render done:** `out/v2e/` (local): 7:10 video and 3 reels, Gemini 3.6 wrote (3.8 failed its model check, logged), Charon voiced. Every picture judged (211 checked, 51 replaced, 0 unjudged); 102 of 141 long shots are moving clips. In `pictures.json` a row's `judge_score`/`judge_reason` are for the FIRST picture; `replaced` + `first_picture` say it was swapped (17 rows look "rejected" but were all replaced). A rejudge of the final pictures left 5 weak fits (score 2). Problems found by the run's own logging, fixed after it:
   - Cloudflare's daily free allocation (10,000 neurons, resets 00:00 UTC = 06:00 Dhaka) was used up: `aiimage.USED_UP` now stops asking for the rest of the run (cached pictures still work) and logs it once.
   - Openverse throttled this machine for ~21 h (anonymous limit; 216 failed searches): `archives.OPENVERSE_OFF` turns it off for the run when the wait is over 10 min; saved answers are still used. A free Openverse API key (owner) would lift this.
   - A stock clip opened with 3.5 s of black: `pipeline._lead_black` starts a video shot after a clip's opening black.
   - Loudness ended at -15.1 LUFS (limiter took back each raise): `normalize_loudness` now corrects by the measured slope (test: -14.2) and logs a miss.
   **Morning render (owner runs it after 06:00 Dhaka):** `uv run --no-sync --env-file .env python -m autopilot "Why Roman concrete outlasts modern concrete" --profile history --out out/v2f` (PowerShell: `$env:PYTHONUTF8="1"; $env:PYTHONUNBUFFERED="1"` first). It takes ~45-60 min; the end summary lists every "Degraded" item. It stops on purpose if no picture judge answers, CLIP cannot load, or the voice would fall to Kokoro.
4e. **18 Dec afternoon:** Openverse sign-in added (`archives._openverse_auth`: `OPENVERSE_CLIENT_ID`/`OPENVERSE_CLIENT_SECRET`, a 12 h client-credentials token, anonymous with one degrade line if sign-in fails); Raiyan's key is registered and verified (in his `.env` only; GitHub secrets of the same names are for the owner to add). **Each person uses their own keys:** no key or account is in the code or git history (checked); the pipeline uses whatever is in the running machine's `.env`, the repo's GitHub secrets, or the Modal secret. Cloudflare's free 10,000 neurons/day (reset 00:00 UTC) belong to the ACCOUNT. The account dashboard showed the v2d and v2e renders used 13.31k neurons on 17-18 Dec (one render can use the whole day's allowance, mostly on the judge's replacement pictures); nothing else used it. The Cloudflare token was replaced on 18 Dec. Everyone puts their own keys in their own `.env`. The full render (`out/v2g`) waits for AI pictures to answer.
5. Two tests are weaker than they should be (second Opus review, not render-blocking): in `test_pictures.py` the reel-repeat crop check passes even when nothing repeats; `test_phrases_sharing_one_map_stay_one_shot` uses a map finder that returns a new file each call, so it cannot catch a map following itself. Tighten both.
6. Still open from v2c: 42 km vs 43 km (check sources), avoid terms not saved for `_rerender`, double-counted AI calls in metadata. Owner items: real music, rotate the Modal token, NVIDIA key, Gemini limits in AI Studio, decide on `main`.

## Latest: v2 renders, picture judge, AI providers (16 December 2026, evening)

- **v2 rendered twice** (`out/v2`, `out/v2b`, local only). The owner's verdict on v2b: pace, narration and script much better; **not launchable** because about 25 of 147 long-video shots showed unrelated pictures (lime fruit for "quicklime", wedding hands, game-like animations, Stonehenge from the fallback bank). Fixes since then, below; the next render (v2c) is the test.
- **On-screen text (owner rule):** nothing written over pictures except subtitles, charts and diagrams; the reels' small "Part N/M" badge stays. `[visuals] text_overlays = false` in `profiles/history/profile.toml` (other profiles keep their text).
- **Pictures:** the long video prefers landscape pictures and the reels portrait (`tall=` through the finders); raw green-screen stock clips are rejected (`footage.is_green_screen`); a "picture director" AI call rewrites every sentence's picture description to something a camera can photograph, with the topic's context words, plus an avoid list (`judge.direct_pictures`); the CLIP check drops a picture that looks more like an avoid term (`relevance.gate(avoid=)`); fallback bank pictures must pass CLIP; after picking, **`judge.PictureJudge`** shows the chosen pictures to the cheap Gemini model in batches of 8 with the sentence being said, re-picks the ones it rejects (best of 4, else an AI picture), at most 60 calls a video, and is skipped (never fatal) on any failure. Counts go to `metadata.json` → `picture_judge`.
- **Sound:** loudness is now compressor + gain + limiter, measured and corrected until within 0.3 LU of -14 LUFS. On v2b the narration landed right but the finished files still peaked at -0.4 to -1.2 dBTP: something after this step (encode or section joins) raises peaks. **Not fixed yet.**
- **Description:** when credits push it over 5,000 characters they are grouped by creator and licence, and `credits.txt` in the package holds every link for a pinned comment.
- **AI models (owner: "stronger LLMs within the free tier"):**
  - Script writer is now **`gemini-3.6-flash`** (backup `gemini-3-flash-preview`; `GEMINI_WRITER_MODEL` / `GEMINI_WRITER_BACKUP` in `.env` change them). On 16 Dec the free key listed 3.7 and 3.8 Flash too, but both timed out on a one-line test; try them again later.
  - **Every model call is logged and bounded** (`src/autopilot/calllog.py`): each attempt records role, provider, model, seconds, outcome (ok, timeout, 429 per-minute, 429 daily quota, 5xx, http, bad reply, network) and attempt number. Failures, retry waits, calls over 30 s and model switches print live; a table prints at the end; the package gets `model_calls.json` and a `models` summary in `metadata.json`. (The director's call is logged under "checks", the cheap chain's role.)
  - **Timeouts:** writer 180 s, checks 60 s, picture judge 60 s (connect 10 s). A timeout is never retried on the same model: the chain moves to the next one. 429 per-minute and 5xx retry at most twice (waits 5 s, 15 s); a daily-quota 429 still stops at once.
  - **Preflight at run start:** each model gets one tiny call (20 s), in parallel, and the judge model gets a tiny picture (about 8-10 calls a run). Models that fail are left out of the chains (never all of them); if no judge model answers, pictures use the normal check only. Model lists, best first: `GEMINI_WRITER_MODELS` (default `gemini-3.8-flash,gemini-3.7-flash,gemini-3.6-flash,gemini-3-flash-preview`) and `GEMINI_CHEAP_MODELS` (default `gemini-3.5-flash-lite,gemini-flash-lite-latest`); the old `GEMINI_WRITER_MODEL` / `GEMINI_WRITER_BACKUP` / `GEMINI_MODEL` still work when the lists are unset.
  - **`src/autopilot/providers.py`: one client for any OpenAI-style API** (NVIDIA Nemotron, Groq, OpenRouter, a paid key or a local server). A provider is used only when its key is in `.env`; with no new keys a run is Gemini only. Cheap calls (research plan, fact and policy checks, picture director) go to Nemotron first when `NVIDIA_API_KEY` is set (a different model family checking Gemini's script), then Gemini, then the others; the writer is Gemini first, then the others. `LLM_CHECKER=gemini` turns Nemotron-first off.
  - Settings: `NVIDIA_API_KEY` (free at build.nvidia.com; `NVIDIA_MODEL` default `nvidia/nemotron-3-ultra-550b-a55b`, switch to Nemotron 4 Super here when it ships, expected early 2027), `GROQ_API_KEY` (already set for word timing; `GROQ_MODEL` default `openai/gpt-oss-120b`, tested live 16 Dec), `OPENROUTER_API_KEY` + `OPENROUTER_MODEL`, or `ALT_LLM_BASE_URL` + `ALT_LLM_API_KEY` + `ALT_LLM_MODEL` for anything else. Add the same names to the Modal secret for cloud runs.
  - ⚠️ **NVIDIA's free API is under "API Trial" terms: testing and evaluation, not production, and inputs may be recorded to improve NVIDIA's models** (secondhand; read the terms on build.nvidia.com before using it for the channel). Never send commenters' text there; the comment-reply job stays on Gemini.
  - Text only: voices, the picture judge and the Bangla sitcom stay on Gemini (Nemotron 3 Ultra's model card lists no Bengali; Groq's picture models are previews).
  - Free-tier limits: Gemini's per-model limits are only on the owner's AI Studio page (aistudio.google.com/rate-limit); NVIDIA about 40 requests a minute (forum posts); Groq not confirmed. A run uses about 10 text calls plus about 30-60 picture-judge calls.
- **For Prangon:** the sitcom can use the same chain: build its models with `providers.build_models(os.environ, gemini_cheap, gemini_writer)` and keep the writers' room writer on Gemini; Nemotron makes a more independent judge than Gemini grading its own jokes, but test Bangla quality first.

## Current status (17 December 2026)

- **Merged into `feat/engine-refine` (local, 16 Dec):** the Step 0 shared interfaces (`step0/shared-interfaces`) and Prangon's Bangla sitcom (PR #5, `feat/bangla-comedy`). No conflicts. `feat/animate-3d` (Prangon's 3D story work) was merged on 21 Dec; only this file conflicted.
- **Lane B done** (motion, sound, old bugs; plan `docs/2026-11-28-v2-stage-plan.md`): the Modal image now installs opencv and transformers, so depth motion can run in the cloud; depth-motion failures are logged, not hidden; the Modal smoke test renders and times one depth-motion shot. Pans are capped at 3% of the frame width per second with ease-in-out; shots under 2.5 s only push in or pull out (alternating); no orbit under 4 s; depth strength scales with shot length; maps never get depth motion; the fast punch-in is off. Reels crop from `Shot.crop` (centre by default). Music ducks under the voice; loudness is two-pass to -14 LUFS / -1.5 dBTP at 48 kHz; every 4th cut in the long video cross-fades (0.4 s). A 429 that means the daily quota is used up is no longer retried; an empty cached source is refetched.
- **Lane D done** (story and data scenes): `scenes.py` draws five animated data scenes (bars, counter, timeline, process steps, map route) over a darkened moving photo with the source line; each renders in about 7-9 s at 1080p on Raiyan's PC (measured under load). `script.plan_concept` fixes the hook, the open question, three reveals and at least four data beats before the script is written; every number in a beat needs a word-for-word source quote or the beat is dropped; a malformed beat is dropped, never the script. It runs when a profile sets `[script] concept = true` (history does; one extra AI call). The history playbook is rewritten story-first, fast and lively.
- **Music (placeholder, 16 Dec):** four CC BY 4.0 tracks by Kevin MacLeod (incompetech.com) are in Raiyan's local `music/history/` (not in git): The Descent, Rising Tide (faster), River of Io, Hiding Your Reality. The file name is the credit line that goes into the video description. ⏰ **REMINDER (Raiyan or Prangon): replace these with the owner's chosen tracks**, then copy them to the Modal volume for cloud runs (command under "Run it in the cloud"). CC BY needs the credit kept in every description.
- **Narrator (16 Dec):** history uses Charon with `[energetic, curious, brisk pace, warm]` (sample 2 in Raiyan's local `out/voice-samples/`); the owner approved sample 2 or 5 (Sadachbia, `[lively, confident, brisk, warm]`) and 2 was kept as the faster one. Switch in `profiles/history/profile.toml` if 5 sounds better in a full video.
- **Renders wait for the owner's go-ahead** (owner, 16 Dec): no video render or re-render starts without it.
- **Lane C done (17 Dec):** a topic picture bank (6-10 broad searches, picture-checked once, cached a week, keyed by the picture sources) that fallbacks draw from; one picture at most 4.5 s on screen (3 s in reels), a still at most twice and never back to back, with a new crop on the repeat; crops from the picture check; data scenes placed in the shot loop (never in a section's first slot, never stretched more than 1 s past their length, swapped for a picture in Shorts cut from the long video); Internet Archive and Commons video with commercial licences only, credited; more than 5 fallbacks is an issue. With very few fitting pictures the rules give plain cards rather than repeats. Opus-reviewed; its 7 findings fixed.
- **Lane A done (17 Dec):** every package gets `shots.json` (each shot's times, picture, move, kind, crop), and each render saves its camera moves beside the video. `python -m autopilot.qa <package> [--no-write]` checks holds over the cap, repeated pictures, pan speed of depth moves, black and frozen frames, loudness, and narration numbers no source has; it runs after every run and re-render and prints `QA:` lines without blocking or writing to `issues.json` (the engine treats any issue there as needs-attention). On the 28 Nov v1b package (made before shots.json) it estimated about 85 holds over the cap and 11 loudness problems, and could not check repeats or pans; estimates are marked as hints. Cloud music reads `AUTOPILOT_MUSIC` (`/vol/cache/music` on Modal). `.github/workflows/modal-run.yml` starts a Modal run by hand, but GitHub only offers it once it is on `main`. v1's saved script, metadata and sources are in `docs/ledger/roman-concrete-v1/package/` for re-renders from the repo. Opus-reviewed; its findings fixed.
- **All four lanes are in.** Next (owner's go-ahead needed for each, since renders take long): 1. re-render v1 from its saved script and compare the QA report; 2. write and render v2 with three reels; 3. a frame-sheet check; 4. the owner watches and scores.
- **Not verified:** nothing has been rendered end to end with these changes; no Modal run; no real AI call has produced a concept or beats yet; Commons video thumbnails were tested only against a fake response.
- **Known test flakiness:** with 16 parallel test workers a few ffmpeg-heavy tests (`test_music`, `test_reels`) can fail with "Conversion failed"; they pass alone and with `-n 8`.
- Tests: 17 Dec, full suite **544 passed**, 0 failed (`-n 8`), before the last Lane A review fixes; the pipeline, reels, music, qa, render and still-zoom tests were rerun after them: **88 passed**, 0 failed.

## Earlier status (28 November 2026)

- The plan for this stage is `docs/2026-11-28-v2-stage-plan.md`. It lists what has to be fixed before Roman concrete v2 and splits the work into four lanes. It replaces `docs/2026-11-27-roman-concrete-v2-plan.md`. On 28 November the owner re-rendered v1 from its saved script on Raiyan's PC (v1b) as a reference: it shows whether the PR #1 picture fixes work and what depth motion looks like when it runs. The fixes themselves go in through the lanes.
- The owner watched Roman concrete v1 on 27 November: "the motion was not that good. some shots were shown for way too long, and was irrelevant for some time … the left to right motion on a still picture … was very fast and weird and it looked cheap". It's in the ledger.
- Depth motion has never run in the cloud (found 28 November). The Modal image (`DEPS` in `cloud/modal_app.py`) doesn't install `opencv-python-headless`, which `motion.py` imports, and `render._moving_still` hides the error. Every still used the fast edge-to-edge pan instead. Lane B of the plan fixes it.
- PR [#1](https://github.com/rrraiyan/youtube-autopilot/pull/1) (`ca1f411`) and PR [#3](https://github.com/rrraiyan/youtube-autopilot/pull/3) (`330c04b`) are merged into `feat/engine-refine`. Together they hold the picture fixes, the torchvision fix, the reels speed-up and its thread-safety fixes.
- The 26 November audit (`docs/2026-11-26-independent-assessment.md`) and its research notes (`docs/research/2026-11-26/`) are in the repo. The audit ran on old code; its status box says what still applies.
- Working branch: `feat/engine-refine`. `main` is still the 17 November version.
- On 28 November the live branch was renamed from `feat/engine-v6emyl` to `feat/engine-refine`, and the old branches were deleted from GitHub (`feat/engine`, `improve-quality-and-engine`, the cloud chats' `ccr-…` branches); everything in them is in `feat/engine-refine`. If you cloned before that, run once: `git fetch origin --prune`, then `git branch -m feat/engine-v6emyl feat/engine-refine`, then `git branch -u origin/feat/engine-refine`.
- Deleting `feat/engine` closed Prangon's PR #2, which pointed at it. His work on `feat/animate-3d` is untouched. To merge it, open a new pull request from `feat/animate-3d` into `feat/engine-refine`; only `HANDOVER.md` conflicts.
- Reels speed-up (26 November, late night), not yet tried on a real run: the reels' chain now runs beside the long video. The reels are written while the long video is voiced, then voiced, pictured and rendered while the long video is pictured and rendered. Voicing and render batches still go one at a time (the voice slot keeps per-run state; Modal can't refresh its storage while files are open), so the gain is the reel writing and the picture searches. The long video is always voiced first, so if the Gemini voice quota runs out it is the reels that fall back. If the long video fails, the reels branch stops before voicing or saving anything. Each run prints `Long video: N s; reels branch: M s; waited for reels: W s`; W is the time the reels still add after the long video is done.
- Picture fixes (26 November, late night), not yet tried on a real video:
  - Pictures that look more like writing than like the description (signs, screens, captions) are rejected: the picture model scores each candidate against "a picture of written words…" as well, and drops it when that scores higher. Skipped when the description is itself about text (map, scroll, book, sign, treaty and similar). Not calibrated; on two drawn test pictures the real model gave a text screen 0.224 and a sunset 0.073 on that check.
  - When none of the first 8 candidates passes, the next 8 are looked at (16 at most); Commons is asked for 40 results instead of 20.
  - The writer and reels prompts now ask named descriptions to include the city or country ("Pantheon Rome dome"), so the existing rule that every name must be in a picture's tags keeps out a same-named place elsewhere.
- The project grew from one YouTube explainer channel into a "content machine": explainers with standalone reels, animated story episodes, and (later) brand content, all driven by profiles. Plan and every owner decision: `docs/2026-11-26-content-machine-plan.md`.
- Videos are now made in the cloud on Modal (CPU only), not on a laptop. See "Run it in the cloud".
- Tests: **410 passed, 2 skipped** on the latest full run, after the reels speed-up and its review fixes (commit `fc3f416`, cloud chat, venv without torch). Before that, **400 passed, 2 skipped** on a full run with torch installed, in a cloud chat on 26 November (late night), at commit `aa0e54a` (`uv run --no-sync pytest -q -n auto`, 16 minutes). The two skips are the Kokoro voice tests, which need the optional `voice` extra. The final-review fixes after that (prompt wording, more text subjects, a comment) passed their focused tests (`test_relevance_gate`, `test_script`, `test_matching`: 61 passed; the reels prompt test passed).
- Latest video: "Why Roman concrete outlasts modern concrete" (history), made on Modal with 5 reels. See the ledger. Nobody has watched it in full yet.
- Story mode is built and tested with stand-in pictures, but no real episode exists yet: Cloudflare's free daily image allowance was used up.
- Nothing is deployed or posted. The dashboard, GitHub cloud jobs and YouTube sign-in have never run for real.

## 3D character animation (branch `feat/animate-3d`, Prangon, updated 27 November 2026)

Branched from `feat/engine` at `214256e`. Replaces "carved wooden figurines, layered 2.5D animation" for story mode (proposed decision, Raiyan to agree): soft clay-like 3D characters animated in Blender 5.3 (free), driven by the story writer.

**Owner's goal (27 November):** fully automatic. The engine makes its own characters, story, sets and objects into a finished video for viewers or ad makers. Every automatic step gets an automatic check and repair.

**What exists (all in `blender/`, `src/autopilot/`, tests in `tests/`):**
- `blender/anim3d/`: sets (lamp room, kitchen, stairs), characters, actions (walk, turn, look, point, sit, pick up, moods, reactions), camera grammar, `spec.py` (the shot format and its checks), `catalogue.json`.
- **Character recipes** (`anim3d/recipes.py`, `anim3d/cast/*.json`): a plain description (age, build, height, skin, hair, beard, eyes, coat, trousers, boots) becomes a 3D character. `src/autopilot/cast.py`: when a series character has no 3D version, one AI call designs a recipe from the series description, it is checked and saved. Tested live: "Nadia" and "Ollie" designed from two sentences and rendered.
- **Story props** (`anim3d/props.py`): lantern, logbook, letter, key, bolt, bottle, rope coil, toolbox, placed at marks (`"props": [{"kind": "logbook", "at": "table"}]`). The planner is told to show objects the narration mentions. Characters cannot carry props yet.
- **Ink outlines:** optional, `render_shot.py --outline 1.5`; off by default (owner's choice). About 70% slower per frame.
- **Shot planner rules + check** (`src/autopilot/shotcheck.py`): every shot needs a body action and a camera move, open wide, few close-ups, walks, both characters together. A plan that fails gets one retry with the problems listed.
- **Fixer agents** (`src/autopilot/fixer.py`, `story3d --fix`): after rendering, review (plan check, frame check for dark/frozen/jumping frames, and a Gemini look at 3 frames per shot), repair (re-plan only the weak shots, re-render only those), re-check, up to 2 rounds. Problems that need animation code go to `review.json` for a person.
- **Rendering:** `story3d --jobs N` renders shots in parallel on the PC; `--cloud` renders on Modal; resume after a crash with the same command.

**Run it:** `uv run python -m autopilot.story3d --premise "..." --engine cycles --samples 16 --scale 40 --step 2 --jobs 2 --fix`. Re-render a written episode with `--script <folder>/script.json`.

**Speed and cost (measured 27 November, owner's PC, Intel i5-11400, no graphics card):**
- Cycles, 40% size, 16 samples: about 8 s a frame with nothing else running. An episode (about 360 rendered frames, animation on twos) takes roughly 50 to 90 minutes.
- Modal: a 7-second shot rendered in 156 s across 14 machines, then the free spend limit was reached ("workspace has exceeded its spend limit"). No real money for now (owner).
- GitHub Actions (scratch private repo `prans-code/render-lab`, workflow file `cloud/github/render-frames.yml`, starts at most 2 machines unless raised): 6 frames took about 5 minutes on one free 2-core machine, about 44 s a frame, so about 6 episodes a month on the free $12 credit. GitHub's terms on non-software use are a grey area.

**Results:**
- Episode 1, "The Silent Climber" (63 s, `out/story3d/ep1-the-silent-climber/`): owner watched it. "Much better", but bodies seemed to morph, only characters showed (no objects), almost no walking, basic look. Causes found: the planner chose mostly standing actions (1 walk in 12 shots), no props existed, the head swung round at the start of shots. All three addressed above.
- Version 2 (same story, new plan and head fix, `out/story3d-v2/`): rendering at the time of writing, then reviewed by the fixer agents.

**Known issues:** stocky recipe characters show grey slivers at the waist; characters cannot carry props; Freestyle outlines still trace some wall seams; walking on the stairs set is not judged yet; sound effects and shot-to-shot continuity are not built.

**Next steps:** owner watches version 2; carry props; warm light and blue shadows; sound effects; continuity between shots; merge into `feat/engine` after Raiyan's review.

**Untouched on purpose:** `story.py`, `cloud/modal_app.py` and the other files Raiyan is changing. The connection point is the shot list.

## What this project is

A YouTube channel that runs mostly by itself: it finds trending topics, researches and writes a script, makes a long video and 2 to 3 Shorts, and later replies to comments. The owner approves every video and uploads it by hand until Google's API audit allows automatic upload. Running cost target: $0. The owner is in Bangladesh and has little time each week.

The channel started on shipping and sea trade. It now has three niche profiles (Geography, History mysteries, Science "what if") in `profiles/`. One channel launches first; the test videos decide which niche.

## Decisions

Decided on 16 December 2026 (owner):
- Style: fast and lively, with plenty of graphics, maps, diagrams and drawings (not the plan's slow documentary). History shots last 3 to 4 s (`[pacing]` in `profiles/history/profile.toml`).
- Reels stay a "Part N/M" series with a cliffhanger to the next part (not standalone).
- Step 0 and PR #5 are merged into `feat/engine-refine` before the lanes; Lane B, then Lane D, were done first.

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
9. Pictures, per shot: a map for `map: <country>`; then Commons, Openverse, Pixabay, The Met (and NASA for science). Up to 8 candidates per shot are scored by an image model (open_clip) against the description, and 8 more when none of the first 8 passes; anything under 0.20 is rejected, and so is a picture that looks more like writing than like the description. If nothing passes: an AI picture (Cloudflare FLUX), then the best earlier picture again, then any earlier picture. A plain card only if the whole video has no picture at all.
10. Motion: stills get depth parallax (Depth-Anything-V2-Small) or layered motion; otherwise a slow zoom.
11. Render (FFmpeg): sections and reels render in parallel containers on Modal. The reels' whole chain (writing, voice, pictures, render) runs in a second thread beside the long video's; voicing and render batches take turns.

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

Story mode, for anyone continuing it with their own keys: start with `docs/story-mode.md`. Key names to fill in: `.env.example`.

Story episode on a laptop: `uv run --env-file .env python -m autopilot.story --premise "<idea>"`; `--refs-only` makes the character pictures once; `--continue-with A|B` writes the next part; `--update-bible` logs the episode in `profiles/lighthouse-tales/series.toml`.

### Run it in the cloud (Modal)

Set-up (once per Modal account): export `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET`, then store the pipeline keys (not the Modal tokens) as the Modal secret `autopilot-keys`: `modal secret create autopilot-keys --force GEMINI_API_KEY=... PIXABAY_API_KEY=... CLOUDFLARE_ACCOUNT_ID=... CLOUDFLARE_AI_TOKEN=... GROQ_API_KEY=... YOUTUBE_API_KEY=...`. Details: `cloud/README.md`.

- Explainer with reels: `PYTHONUTF8=1 uv run --with modal modal run cloud/modal_app.py --profile history --topic "<topic>"`. Without `--detach` the run stops if the computer that started it disconnects; with `--detach` it keeps going and the package stays on the Modal volume `/vol/out` (fetch it later with `modal volume get`).
- Music: cloud runs read tracks from `/vol/cache/music/<profile>/` on the cache volume (`AUTOPILOT_MUSIC`). Copy a profile's folder once with `modal volume put autopilot-cache music/history /music/history` (run from the repo root; not run yet).
- Quality checks: every run prints a `QA:` list at the end; `python -m autopilot.qa <package-folder>` runs them on any package and writes them into its `issues.json` (`--no-write` only prints). `shots.json` in the package is what the hold and repeat checks read.
- Start a cloud run from GitHub: Actions, "Modal run" (`.github/workflows/modal-run.yml`), needs the repository secrets `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET`.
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
- Cloud chats can't drive Modal: `modal app list` fails with "Could not connect to the Modal server" because the chat's network proxy does not carry gRPC. Torch and the picture model work there since 26 November (late night), but the picture sites are not allowed. So a cloud chat can write code and run tests (including the real picture model on local pictures), but videos are made by starting Modal from Raiyan's PC.
- Roman concrete video: 34 of its shots reused an earlier picture (the check rejected 1,023 of 2,080 candidates and the free AI allowance ran out). Wrong pictures seen: a London "Pantheon Theatre" engraving as the opening and closing shot, a TV screen reading "Q&A … goodnight", a modern bridge for "ancient harbours". Fixes for all three landed on 26 November (late night; see "Current status"); not yet checked on a real run.
- The cloud run took 1,175 s, against 363 s before reels were added. The reels now run beside the long video (26 November, late night); the gain is not measured yet. Voicing and render batches are still one at a time; overlapping them needs a voice slot and a Modal volume per branch (marked `# shortcut:` in `pipeline.py` and `cloud/modal_app.py`).
- Cloudflare's free allowance (10,000 neurons a day) ran out on 26 November; after 00:00 UTC it still answered "daily limit used". Story episodes need about 20 to 35 pictures, so one episode a day at most on the free tier. Cloudflare's pricing page says the free allowance resets daily at 00:00 UTC (6:00 in Bangladesh); why it still refused after that on 26 November is not known (an older Cloudflare post describes a rolling 24-hour window instead). Some Workers AI models moved to the paid plan on 28 July 2026; whether the FLUX models we use are among them is not confirmed.
- Story runs on Modal stopped after 60 minutes (2 hours since 21 Dec) (`make_story` had `timeout=3600`; raised to 7200 on 21 Dec), and a `modal run` started without `--detach` stops when the laptop that started it sleeps or shuts down. Raiyan reports a story task on 26 November that ran past 60 minutes and stopped when the laptop shut down (not known whether it was a Modal run or local work); its chat log is only readable in the Claude app on Raiyan's own device.
- Story mode: no real episode yet; the Modal image may lack `transformers`/`opencv` for layered motion in the cloud; layered motion showed a "ghost head" artefact on stand-in stills.
- Reels review fixes (missing-sentence issues reported, hook retry keeps one whole set, spelled-out numbers, stricter hook check, reel voice in metadata) are in and their tests pass, but no real video has been made with them yet.
- Gemini TTS: time per 900-word call not re-measured (the code assumes about 40 s; timeout 180 s). Daily free limit unknown.
- A named description with a place ("Pantheon Rome dome") now needs that place word in the picture's title or description. Local spellings ("Pantheon (Roma)") and Commons categories don't count, so a right photo can be missed and the shot falls back to stock, AI or a reused picture. Watch `picture_fallbacks` on the next run; the upgrade is adding Commons categories or place aliases to the record words (marked `# shortcut:` above `_fits` in `pipeline.py`).
- The text-in-picture check is not calibrated. It may also drop a good picture that happens to show a lot of writing (a street full of shop signs, an engraving with a caption) when the description doesn't say so. Calibrate with `tools/calibrate_relevance.py` once pictures with text are labelled.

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

28 November: the work for this stage is listed by lane in `docs/2026-11-28-v2-stage-plan.md`. The list below is older. Steps 1, 3 and 4 are done or dropped: the owner watched Roman concrete v1 (no row scores yet), PR #1 and #3 are merged, and the owner skipped the v1b re-render.

Tags are explained in "Who does what" at the top. Updated 26 November 2026 (night).

### 🔴 RAIYAN ONLY (nobody else can do these)

1. **Watch one video in full and score it.** No explainer in the ledger has been watched in full yet (only the hand-made story pilot was); this is the quality gate the whole plan waits on. Start with "Why Roman concrete outlasts modern concrete" and its 5 reels (on the Modal volume: `modal volume get` from your PC, or your local `out/cloud/`). Score it with the five rows in `docs/niche-test.md` and add the human score to the ledger. Share the file if Prangon should watch it too.
2. **Start Modal runs from your PC.** Torch and the picture model now work in the cloud chat (done 26 November), but Modal's client can't get through the cloud chat's proxy (gRPC): `PYTHONUTF8=1 uv run --with modal modal run --detach cloud/modal_app.py --profile history --topic "<topic>"`.
3. **Review and merge pull request [#1](https://github.com/rrraiyan/youtube-autopilot/pull/1)** (handover update, picture fixes and the torchvision fix, into `feat/engine-refine`) with "Squash and merge".
4. **Check the picture fixes on a real video.** Remake the Roman concrete video from its saved script (no AI calls) from your PC, after merging PR #1 (step 3): `PYTHONUTF8=1 uv run --with modal modal run --detach cloud/modal_app.py --profile history --from-package out/cloud/why-roman-concrete-outlasts-modern-concrete --topic "Why Roman concrete outlasts modern concrete v2"`. Then compare: fewer reused pictures (`picture_fallbacks` in `metadata.json`), no London Pantheon, no text screens. The run also prints how long the long video and the reels took; compare the total with the 1,175 s of the first run (this run skips the script writing, so the reels part is the fair comparison). Add a ledger row. A Claude chat can check a frame sheet if you share the frames.
5. **Rotate the Modal token** (it was pasted in a chat once): make a new token on modal.com, put it in your PC's environment and the Autopilot environment's settings, and delete the old one.
6. **Story episode, when Cloudflare's daily image allowance answers again:** run `python -m autopilot.story --refs-only` from your PC, look at the two figurines and say whether they look right, then one episode on Modal. A Claude chat can check the frames afterwards.
7. **Decide when `feat/engine-refine` goes into `main`.** `main` is nine days and about 30 commits behind. A Claude chat can open that pull request once you say so.
8. **Later, needs your accounts:** add a GPU card to Modal (for hero shots), YouTube sign-in (`auth`), Cloudflare dashboard deploy and its secrets, GitHub repository secrets for cloud jobs, the Google API audit, uploads.

### 🟡 Raiyan or Prangon

9. Watch and score the three 19 November test videos (Egypt, Library of Alexandria, black hole) so the niche choice rests on human scores, not the AI scorecard (which gave all three 25/25). The files are in Raiyan's local `test-videos/`; share them if Prangon watches.

### 🟢 Any Claude chat (code and tests)

10. Calibrate the text-in-picture check once Raiyan has labelled pictures with text (🔴 the labelled pictures and `cache/` are on Raiyan's PC).
11. Listening (YouTube mostPopular, Google Trends RSS, Wikipedia pageviews) for topic picks.
12. Later: brand mode on profiles; the dashboard and automatic upload once Raiyan has done the account steps in 8.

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

| 2026-11-27 | Raiyan (watched) | same package | history | Why Roman concrete outlasts modern concrete | `out/cloud/why-roman-concrete-outlasts-modern-concrete` | 8:22 + 5 reels | not run | watched, not scored on the rows | Owner: the motion wasn't good, some shots stayed on far too long and were off topic, and the fast side-to-side slide on stills (the dome in reel 1) looked cheap. Wants more video, pictures and motion, and narration that tells a story. Claude's frame sheets (28 Nov, `docs/ledger/roman-concrete-v1/`) show the same: blurred side bands from the plain pan, and pictures held or repeated. `issues.json` was empty. The pan comes from depth motion never running on Modal (opencv missing). | `docs/2026-11-28-v2-stage-plan.md` |
| 2026-11-28 | Raiyan + Claude | `f237e5a` | history | Same script re-rendered on Raiyan's PC (v1b), no script-writing calls | `out/why-roman-concrete-outlasts-modern-concrete-v1b` (not in git) | 8:16 + 5 reels | not run | not watched | 34 minutes on the PC; voice re-recorded with Gemini. Reused pictures down from 34 to 10 (9 reused, 1 any earlier); 1,066 of 1,938 candidates rejected. Depth motion ran (opencv is installed on the PC): no fast slide in reel 1, but one warped top edge (reel 1, 0:15). Still wrong: the London "Pantheon Theatre" engraving opens the video (the old script says "Pantheon interior" without "Rome", so the place-name fix can't apply); many gaps filled by cartoon AI pictures that clash with the photos (a cream bowl for "the binder", a DNA helix twice); the last shot is an AI picture of garbled text, because AI pictures skip the text check; holds of 8 s or more (a cauldron, a brick wall); reels still show a wide photo between blurred bands, not a subject crop. `issues.json` empty again. | Lane C: text check on AI pictures, AI picture style, hold cap. Lane B: reel crop, warped edges. The v2 script fixes the place names. |

The notes for the 2026-11-26 Roman concrete row come from a 16-frame sheet and a reel frame sheet Claude checked. The notes for the 2026-11-19 rows come from frame sheets Claude checked (one frame every 8 seconds, no sound). The 2026-11-17 rows come from the two earlier handover notes.
