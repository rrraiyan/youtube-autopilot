# Overlap Reels With the Long Video (HANDOVER next step 11)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** A run with reels takes much less wall-clock time: the reels' chain (write reels, voice them, choose their pictures, render them) runs while the long video is voiced, pictured and rendered, instead of after it.

**Why:** The Roman concrete run took 1,175 s on Modal against 363 s before reels were added (HANDOVER.md "Known limits"). Today `make_video` (`src/autopilot/pipeline.py`) does, one after another: research, script, edit, checks, `write_reels`, then `render_package`: long voice → long pictures → long render → `_render_reels` (reel voice → reel pictures → reel render).

**Spec:** `HANDOVER.md` next step 11; decisions in `docs/2026-11-26-content-machine-plan.md` (one voice engine per video; reels fall back to Shorts cut from the long video; a run never ends without vertical videos).

**Shared things that are not safe to use from two threads, and the rule for each:**
- `VoiceSlot` (`voice.py`) keeps per-run state (`_spent`, `_listen`) and the aligner may not be thread-safe → every `narrate(...)` call goes through one `threading.Lock` (voicing stays one at a time).
- `render_jobs` → on Modal, `render_many` commits and reloads volumes; Modal's `Volume.reload()` can fail while files are open → every `render_jobs(...)` call goes through one `threading.Lock`, and `render_many` retries `out_vol.reload()` (3 tries, 2 s apart).
- Downloads write `<file>.part` then rename; two threads fetching the same file would share the `.part` name → part names get the thread id, as `relevance._preview` already does.
- `relevance._load` may load the model twice and `relevance.STATS` is updated with `+=` → a lock around the first load and around STATS updates.
- Each branch has its own `_Footage` (already true: `_render_reels` builds its own), its own AI-picture finder (already: `find_ai_reels`), its own work folder (already: `work/reels`).

## Global Constraints

- Behaviour other than timing stays the same: same outputs, same metadata keys, same fallbacks (reels writing fails → Shorts; reels voice/pictures/render fail → Shorts cut from the long video), same voice engine rules.
- Tests never touch the network; use the existing fakes (`tests/fakes.py`, fakes in `tests/test_reels.py` / `tests/test_pipeline.py`).
- No new dependencies. Standard library threading only (`threading`, `concurrent.futures`).
- Minimal code. Known limits get `# shortcut: <limit>, <when to upgrade>`.
- Full suite: `uv run --no-sync pytest -q -n auto` (about 16 minutes). While iterating run only the touched test files (note `tests/test_reels.py` takes about 10 minutes serially; use `-n auto` on it or `-k`).
- Commit trailer lines, verbatim:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
  `Claude-Session: https://claude.ai/code/session_01WKx4G9bUgCFFS6e4W8FaJF`

---

### Task 1: Make the shared pieces safe for two threads

**Files:** `src/autopilot/images.py`, `src/autopilot/footage.py`, `src/autopilot/aiimage.py`, `src/autopilot/maps.py`, `src/autopilot/relevance.py`, `tests/test_relevance.py` (or `tests/test_relevance_gate.py`).

1. Every `part = path.with_name(path.name + ".part")` in `images.py`, `footage.py` (3 places), `aiimage.py`, `maps.py` becomes `path.with_name(path.name + f".{threading.get_ident()}.part")` (import `threading`). Leave `story_images.py` as is (story mode is single-threaded).
2. `relevance.py`: a module lock `_LOCK = threading.Lock()`.
   - `_load`: the check-and-load runs under the lock, so concurrent first calls load once.
   - Every `STATS[...] += ...` runs under the lock (a tiny helper `_count(**deltas)` is fine).
3. Tests (first, see them fail where possible):
   - two threads calling `relevance._load()` at once with a fake `open_clip` that sleeps 0.2 s in `create_model_and_transforms` → it is called exactly once. (Inject the fake via `monkeypatch.setitem(sys.modules, "open_clip", fake)` and a fake `torch` the same way; reset `relevance._state` with monkeypatch.)
   - existing download tests still pass (they check the final file, not the part name); if any asserts the `.part` name, update it.

### Task 2: Run the reels' chain beside the long video

**Files:** `src/autopilot/pipeline.py`, `cloud/modal_app.py`, `tests/test_pipeline.py` or `tests/test_reels.py` (wherever `make_video` with `reels=True` is already tested).

1. `make_video`: when `reels` is on and the checks passed, start `write_reels(script, playbook, writer)` in a background thread (`concurrent.futures.ThreadPoolExecutor(max_workers=1)`) instead of waiting for it, and pass the future to `render_package` (new keyword `reels_future=None`). The failure message for `reels_failed` comes from the future's exception, exactly as today's `except` builds it.
2. `render_package`:
   - Module-level locks `_VOICE_LOCK` and `_RENDER_LOCK` (`threading.Lock`). The long video's `narrate(...)` and the reels' `narrate(...)` each run under `_VOICE_LOCK`; every `render_jobs(...)` call runs under `_RENDER_LOCK`.
   - Right after `work.mkdir`, if there is a `reels_future` or `script.reels` already set (the `--from-package` path), start the reels branch in a background thread: wait for the reels (from the future, setting `script.reels` and the failure message), then, if there are reels, run `_render_reels(...)` as today. The branch returns `made` (or None on exception, with the same printed message as today).
   - The long video's steps 1 to 3 run as today in the calling thread. Step 4 then joins the reels branch and uses its result exactly as today's code uses `made`. The Shorts fallback is unchanged.
   - `llm_calls`: the writer's reels call must be counted. Add keyword `count_calls: Callable[[], int] | None = None`; when given, `write_package` gets `count_calls()` (called after the reels branch has joined) instead of `llm_calls`. `make_video` passes its `calls` lambda.
   - Print how long each branch took, e.g. `Long video: 412 s; reels branch: 380 s (overlapped)`, so the next real run measures the gain.
3. `cloud/modal_app.py` `render_many`: retry `out_vol.reload()` up to 3 times, 2 s apart, when it raises; re-raise after the third failure. Add `# shortcut: renders are serialised by _RENDER_LOCK because Volume.reload fails while files are open; overlapping renders needs per-branch volumes.`
4. Tests (first, see them fail):
   - **overlap:** with fakes, reel writing starts before the long video's voicing finishes. E.g. the fake voice used for the long video blocks in its first `speak`/`voice_script` until an `Event` that the fake reels writer sets is set (timeout 5 s → the test fails instead of hanging if the code is still sequential).
   - **voicing never overlaps:** a fake voice that raises if `voice_script`/`speak` is entered while another call is in progress; a run with reels completes.
   - **fallbacks unchanged:** reels writer raises → package has Shorts and the same `reels.fallback` text as today; `_render_reels` raises (monkeypatch) → Shorts cut from the long video, as today.
   - **calls counted:** `metadata.json` AI-call count includes the reels writer call.
   Existing reels/pipeline tests must pass unchanged; if one needs a change, say exactly why in the report.
