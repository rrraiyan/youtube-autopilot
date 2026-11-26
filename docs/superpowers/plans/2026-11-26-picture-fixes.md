# Picture Fixes Implementation Plan (HANDOVER next step 9)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Fewer wrong and reused pictures: reject pictures that are mostly text, look at more candidates before giving up, and stop a named thing matching a same-named thing somewhere else.

**Why:** The "Why Roman concrete outlasts modern concrete" run (HANDOVER.md video ledger, 26 November): 34 shots reused an earlier picture (the check rejected 1,023 of 2,080 candidates); wrong pictures included a London "Pantheon Theatre" engraving for Rome's Pantheon, a TV screen reading "Q&A … goodnight", and a modern bridge for ancient harbours.

**Spec:** `HANDOVER.md` "Next steps" item 9 and "Known limits" (26 November). Design background: `docs/2026-11-17-quality-plan.md`.

**Where things are today:**
- `src/autopilot/relevance.py` `gate(text, items, preview_of, cache_dir, client)` scores the previews of the first `TOP` (8) items against the shot's picture description with a CLIP model and drops items under `MIN_RELEVANCE` (0.20). `score(text, images)` returns one cosine similarity per image, or None when the model is unavailable.
- `src/autopilot/images.py` `pick_image` and `src/autopilot/footage.py` `pick_clip` call `gate`; `__main__.image_finder` tries photo sources in order, first fitting one wins.
- `src/autopilot/pipeline.py` `_Footage._fits` requires every capitalised name in a named description to be in the picture's tags (`names <= clip.tags`).
- Picture descriptions are written by the prompts in `src/autopilot/script.py` (writer, and the edit pass) and `src/autopilot/reels.py`.

## Global Constraints

- Tests never touch the network and never load the real CLIP model: fake `relevance.score` / `relevance._load` with `monkeypatch`, as `tests/test_relevance_gate.py` does. torch may be missing in the test environment.
- Everything in `relevance.py` must keep its promise: nothing raises; when the model is unavailable, behaviour is exactly as today.
- Keep `relevance.STATS` keys as they are (`scored`, `rejected`, `unjudged`); existing tests compare the whole dict.
- Minimal code: no new modules, options or config. A known limit gets a comment `# shortcut: <limit>, <when to upgrade>`.
- Full suite: `uv run --no-sync pytest -q -n auto` (about 14 minutes). While iterating run only the touched test files.
- Commit trailer lines:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
  `Claude-Session: https://claude.ai/code/session_01WKx4G9bUgCFFS6e4W8FaJF`

---

### Task 1: Reject pictures that are mostly text

**Files:** `src/autopilot/relevance.py`, `tests/test_relevance_gate.py`.

1. Add constants in `relevance.py`:
   - `TEXT_PROBE = "a picture of written words: a sign, a screen, a caption or a page of text"`
   - `TEXT_SUBJECTS = frozenset("map sign signs scroll scrolls manuscript manuscripts inscription inscriptions letter letters book books newspaper poster document documents papyrus tablet tablets page pages text writing screen".split())`
2. In `gate`, after the description scores are known: for the items that passed `MIN_RELEVANCE`, unless the description is itself about text (any lower-cased word of `text` in `TEXT_SUBJECTS`), score their previews once against `TEXT_PROBE` with `score(...)`. Drop an item whose probe score is **greater than** its description score: the picture looks more like writing than like what is described. Count each such drop in `STATS["rejected"]`.
3. If the probe call returns None (or raises inside `score`, which already returns None), keep all passing items: the text check is skipped, never blocking.
4. Add `# shortcut: the text check compares two CLIP scores and is not calibrated; calibrate with tools/calibrate_relevance.py once pictures with text are labelled.`
5. Tests (first, see them fail). Use a fake `score` that returns values keyed by both the text asked and the preview, e.g. a dict `{(text, path): value}` with the description's scores and the probe's scores:
   - a picture passing the description (0.25) whose probe score is 0.30 is rejected; another passing picture with probe 0.18 is chosen.
   - description "ancient scrolls in a library" skips the probe: the probe text is never asked, and the 0.30-probe picture is kept.
   - probe call returning None keeps the picture.
   - the probe is not asked when no item passed the description (existing `test_low_score_clip_rejected_even_when_words_match` still asserts `asked == ["the Nile at dawn"]`).
   Adjust any existing test whose `asked` list or picks change only because of the probe, and say which in the report.

### Task 2: Look at more candidates before giving up

**Files:** `src/autopilot/relevance.py`, `src/autopilot/images.py`, `tests/test_relevance_gate.py`, `tests/test_images.py`.

1. `relevance.py`: add `MAX_LOOK = 16`. `gate` looks at items in batches of `TOP` (8): the first batch as today; only if **no** item in it passed (after Task 1's text check), the next batch, up to `MAX_LOOK` items in total. Previews of a later batch are fetched only when that batch is needed. `STATS` counts every item looked at, as today. The return value keeps today's shape: passing items best score first, then unjudged items only when something passed.
2. `images.py` `search`: Commons `gsrlimit` 20 → 40 (more photos survive the licence and width filters). Update the docstring/test that names 20 if any.
3. Tests (first, see them fail):
   - 9 items where the first 8 all score under 0.20 and the 9th scores 0.25 → the 9th is returned; STATS scored 9.
   - first batch has a passing item → the 9th item's preview is never fetched (check the mock transport's requests).
   - 20 items all failing → only 16 looked at.
   - Commons request asks `gsrlimit=40`.

### Task 3: A named thing must come from the right place

**Files:** `src/autopilot/script.py`, `src/autopilot/reels.py`, `tests/test_script.py`, `tests/test_reels.py`.

Today a named description "Pantheon dome" has names {pantheon}; a London "Pantheon Theatre" engraving carries that word, so `_Footage._fits` accepts it. When the description also names the place ("Pantheon Rome dome"), the existing `names <= clip.tags` rule rejects the London picture. So the fix is in the prompts:

1. In the shots rule of the writer prompt in `script.py` (the paragraph starting `- "shots" has exactly one picture description per sentence`), after the sentence about starting with the proper name, add: `Add the city or country, capitalised, whenever the name alone could also mean something elsewhere (e.g. "Pantheon Rome dome", "Alexandria Egypt harbour"), so a photo of a same-named place elsewhere is not used.` Keep the existing examples.
2. The edit-pass prompt in `script.py` and the reels prompt in `reels.py` (line ~53, the same rule) get the same added sentence. If the edit pass only references the writer's rules rather than repeating them, leave it and say so in the report.
3. Tests: each prompt text contains `"Pantheon Rome dome"`. Plus one `tests/test_pipeline.py`-style test (find where `_Footage` is already tested, e.g. `tests/test_matching.py`) showing the mechanism: with description "Pantheon Rome dome", a photo whose tags are {pantheon, theatre, london} is not used and one with {pantheon, rome, dome} is. If an equivalent test already exists, point to it in the report instead of adding one.
