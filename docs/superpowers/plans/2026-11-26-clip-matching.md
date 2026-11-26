# Clip Matching Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Stock clips fit their section better, and one video stops reusing the same few clips.

**Why:** First real video (HANDOVER.md, "Known quality gaps"): a section about cranes showed a sunset canal, and 8 sections used only 4 different clips. The first search hit was taken as is.

**Spec:** `docs/2026-11-16-design-and-action-plan.md` part 6 (video maker) and the Phase 2 quality gate. `HANDOVER.md` "Known quality gaps".

**Approach:** Ask each stock API for more results, rank them by how many of the query's words appear in the hit's own words (Pixabay `tags`; Pexels has no tags, so the words in its page URL slug), and skip clips already used earlier in the same video unless nothing else fits.

## Global Constraints

- Tests never touch the network. Everything external is faked with `httpx.MockTransport`.
- Pixabay sends the key in the URL: nothing may raise, print or log the URL or error text (existing rule in `find_clip_pixabay`).
- Minimal code: no new modules, options or config. A known limit gets a comment `# shortcut: <limit>, <when to upgrade>`.
- Keep the existing behaviour: duration filter (`min(min_seconds, 5)`), widest file up to 1920, `.part` download then rename, cached clip not downloaded again, Pixabay search cache for 24 hours, any error returns `None`.
- Run the full suite with `uv run pytest -q`; all existing tests must keep passing (update call sites whose signature changes).

---

### Task 1: Rank hits and avoid repeats in `footage.py`

**Files:** `src/autopilot/footage.py`, `tests/test_footage.py`.

1. Add a helper `_words(text: str) -> set[str]`:
   - lowercase, take `re.findall(r"[a-z]+", ...)`;
   - drop words shorter than 3 letters and these stopwords: `the and with for from into onto over under of off out its this that`;
   - strip one trailing `s` from words longer than 3 letters (`ships` → `ship`, `cranes` → `crane`). Apply the same helper to both query and hit so stemming is consistent.
2. Both `find_clip` and `find_clip_pixabay` get a new last parameter `avoid: Collection[Path] = ()` (paths of clips already used in this video).
3. Request more results: Pexels `per_page` 15, Pixabay `per_page` 20. Update the existing Pixabay test that asserts `per_page == "5"`.
4. Order hits by score, highest first, where score = `len(_words(query) & _words(hit_text))`. Ties keep the API's order (use a stable sort). `hit_text` is:
   - Pixabay: `hit.get("tags", "")` (a comma-separated string such as `"container ship, port, crane"`).
   - Pexels: `video["url"]` (slug like `https://www.pexels.com/video/aerial-view-of-a-container-ship-1234/`; scheme/host words such as `https`, `www`, `pexels`, `com`, `video` don't match normal queries, so no special handling).
5. Walk the ranked hits applying the existing filters (duration, usable file). The first acceptable hit whose cache path (`pexels_<id>.mp4` / `pixabay_<id>.mp4`) is not in `avoid` wins. If every acceptable hit is in `avoid`, use the best-ranked acceptable hit anyway (a repeat is better than a plain title card). Only the chosen clip is downloaded.
6. Tests to add (write them first, see them fail):
   - Pixabay: three hits where the second has tags matching the query best → the second is chosen.
   - Pixabay: tie on score keeps API order.
   - Pixabay: best hit's path in `avoid` → the next acceptable hit is chosen.
   - Pixabay: all acceptable hits in `avoid` → best-ranked one returned anyway, not `None`.
   - Pixabay: hit without a `tags` key still works.
   - Pexels: URL slug words rank a later video above an earlier one.
   - Pexels: `avoid` skips a used clip.
   - `_words`: `"Port cranes, loading the ships!"` → `{"port", "crane", "loading", "ship"}`. (Note: `loading` keeps its letters; only a trailing `s` is stripped.)

### Task 2: Wire `avoid` through the pipeline and CLI

**Files:** `src/autopilot/pipeline.py`, `src/autopilot/__main__.py`, `tests/test_pipeline.py`, `HANDOVER.md`.

1. The finder callable passed to `make_video` becomes `find(query: str, seconds: float, avoid: set[Path]) -> Clip | None`. Update the type hint to `Callable[[str, float, set[Path]], Clip | None]`.
2. In `make_video`, keep a `used: set[Path] = set()` for the long video. Call `find(section.visual_query, seconds, used)` and add `clip.path` to `used` when a clip is returned. Shorts keep reusing their section's clip (no change).
3. In `choose_finder`, each returned lambda takes `(query, seconds, avoid)` and passes `avoid` through to `find_clip_pixabay` / `find_clip`; the no-key lambda accepts and ignores it.
4. Update tests in `tests/test_pipeline.py` that pass or call a finder with two arguments. Add one test: a fake finder records the `avoid` set it receives for each call; with two sections and a finder returning a different clip per call, the second call's `avoid` contains the first clip's path.
5. In `HANDOVER.md` "Known quality gaps", replace the "Clips match loosely" bullet with one saying clips are now ranked by tag/slug word overlap with the section's `visual_query` and not repeated within a video unless nothing else fits, and that this is untested on a real run. Update the test count in "What works today" to the new number from `uv run pytest -q`.
