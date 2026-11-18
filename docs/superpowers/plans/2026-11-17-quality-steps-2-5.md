# Quality Steps 2–5 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Work test-first. Keep code minimal (ponytail): no option, file or dependency the plan does not list.

**Goal:** Make the videos captivating at $0. Specifically: deeper research and a better-told story (Step 2); real visuals for each niche (Step 3); a voice per niche and background music (Step 4); then one test video per niche for the owner to score (Step 5). The spec is `docs/2026-11-17-quality-plan.md` (collaborator's plan), changed by the owner's decisions below.

**Architecture:** Same pipeline and modules. A profile gains a small settings file. Research picks passages per question; the script gets an edit pass and a fact review. The picture chooser gains three new sources: maps, NASA and AI images. Stills always move. Music is mixed under the voice before rendering.

## Owner decisions (17 November 2026)

- Voice: keep Kokoro (best-rated commercially usable open voice); pick one Kokoro voice and speed per profile. No new voice model.
- Script: written and edited by a stronger free Gemini model; small checks stay on the cheap model.
- Photos: CC BY-SA allowed, with a warning in the README.
- Maps: drawn by code (geography).
- Music: the owner drops tracks into `music/<profile>/`; no folder means no music.
- AI images: free Cloudflare Workers AI (FLUX.1 schnell), illustration style, only for general scenes, never for named people or places; skipped when no Cloudflare keys are set.
- Not now: AI video clips, other voice models, backup AI provider, Chinese providers, a per-profile site allow-list (no free search API to use it with).

## Global constraints

- Without `--profile`, behaviour and limits stay as today (the `playbook.md` path).
- The command-line contract used by the engine does not change: arguments, exit codes, `metadata.json` (`outputs`, `llm_calls`), `issues.json`.
- Tests never touch the network or real models: `httpx.MockTransport`, `tests/fakes.py` `FakeLLM`, existing fake voices/finders. Existing tests stay green; a test whose expectation must change gets a one-line `# changed with Step N:` comment, as the collaborator did.
- The fact check is never weakened: every quote must still appear word-for-word in the full source text.
- AI calls per video: at most 6 on a clean run (plan 1, script 1 plus at most 1 retry, edit 1, fact review 1, policy 1). `llm_calls` counts all of them.
- Every new picture source records its credit and licence in the footage credits (`Clip.author`, `Clip.page_url`).
- New dependency allowed: `pillow` (core, for drawing maps). Nothing else.
- Secrets only from environment: `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN` (new), existing keys. Never printed or put in errors.

## Changes after advisor review (these override the task text below)

- **R1 (Task 1, cut):** settings files hold only `voice` and `speed`. No limits in settings; `check_limits`, `write_script` and `make_video` keep today's constants and signatures. Drop `test_limits_from_settings`.
- **R2 (Task 1):** Kokoro voice names and the `speed` argument must be checked in the installed `kokoro` package (look at `KPipeline.__call__` and the voice list in the `hexgrad/Kokoro-82M` repo) before writing the settings files; report the names used.
- **R3 (Task 2, paragraphs):** cached Wikipedia text uses single newlines and `--url` pages may have none. Split on any newline, drop lines that look like `== Heading ==`, then cut pieces longer than about 1,200 characters at sentence ends.
- **R4 (Task 2, gaps):** in the passages text, put a line `[...]` between non-adjacent passages; the script prompt says a quote must never cross a `[...]` line.
- **R5 (Task 2, search):** `research_plan` returns `[{"question": str, "search": str}]`, where `search` is a 2–4 word Wikipedia search phrase; `fetch_sources` searches with `search`, scoring uses `question`.
- **R6 (Tasks 2–3, test fakes):** `FakeLLM` answers in call order. A full `make_video` run calls: plan, script, edit, then (only when the free checks pass) facts, policy. Update every `test_pipeline.py` use in Task 2 (plan added) and again in Task 3 (edit, facts added), each with a `# changed with Step N:` note.
- **R7 (Task 3, edit safety):** after `edit_script`, run `check_claims` and `check_limits` on the edited script; if either reports anything, or the edit call raises or is unreadable, keep the original script.
- **R8 (Task 3, fact review):** the prompt flags only plain contradictions between a claim and its quote, and theories or guesses stated as fact. Nothing else.
- **R9 (`make_video` order):** run `check_claims`, `check_similarity`, `check_limits` first; call `check_facts` and `check_policy` only when those found nothing.
- **R10 (Task 3, `Fallback`):** after the primary's first exception, `Fallback` uses only the backup for the rest of the run. Build the primary `GeminiLLM` with `WAITS=()` behaviour (no retries) so an exhausted writer quota costs one counted call, not four; add a constructor argument `waits` defaulting to today's `WAITS`.
- **R11 (engine):** in `src/autopilot/engine/make.py` set the per-attempt fallback AI-call estimate to 6 (from 4); cap stays 12. Update its test.
- **R12 (Task 3, Shorts):** drop the `opening` rule from `check_limits` (only the 2–3 count stays; an out-of-range old int becomes a limits issue, never a crash). In `short_spans`, `opening` matches as a normalised word prefix of any `tl.split_sentences` sentence, or as a normalised substring of it (the split may merge fragments). Fall back to today's behaviour for that Short when nothing matches, the span is under SHORT_MIN, or it overlaps a chosen one.
- **R13 (Task 4, zoom):** zoom with `scale=w='2*trunc(iw*(1+0.08*t/L)/2)':h=-2:eval=frame` (or equivalent with the frame's own size) on the foreground before the existing overlay, where `L` is the shot length; `zoompan` is not allowed (it jitters). Check the result is exactly `length` seconds.
- **R14 (Task 4, maps):** fit the view to the largest polygon's bounding box (minimum span about 8 degrees, then the 60% margin), not the whole country (France, USA, Norway have far-away parts). For a view that crosses the date line, draw every country a second time shifted by +360 degrees.
- **R15 (Task 4, AI images):** use AI images only for model-written shot descriptions that are entirely lower case, never for keyword fallbacks (`_keywords`) or `visual_query` fallbacks, and never when the description contains a person word (small list: man, woman, men, women, person, people, boy, girl, child, children, king, queen, soldier, sailor, worker, crowd, face, portrait, scientist, explorer). Crop the returned image to 16:9 and resize to 1920x1080 with Pillow.
- **R16 (Task 4, NASA):** take the `~large.jpg` asset (fall back to `~medium.jpg`), not the original.
- **R17 (Task 5, simpler mix, cut ducking):** no `sidechaincompress`. Measure the track's `mean_volume` with `volumedetect`, set its gain so it sits 20 dB under the narration's measured `mean_volume`, loop it, fade in 2 s and out 3 s, and mix with `amix=inputs=2:duration=first:normalize=0` so the voice level is unchanged. Test: voice level unchanged within 1 dB; music at least 15 dB below the voice.
- **R18 (re-render and signatures):** `_rerender` (`--from-package`) uses `load_settings(args.profile)`, the new finders and music like a normal run. `render_package` and `make_video` gain explicit keyword parameters `find_map=None, find_ai=None, music=None, writer=None`; old callers keep working.
- **R19 (cloud limits, for README/HANDOVER):** the GitHub workflows pass only today's keys, `music/` is git-ignored, and the cache key is fixed, so cloud runs get no AI images, no music, and download the map data once per cache key. Say so in the README; do not change workflows.
- **R20 (checkpoint):** after Task 3, the main session makes one real script (not a full render) and checks that the fact review and edit pass behave before Tasks 4–6 start.
- Known limit, not in scope: every sentence is voiced on its own, which may flatten delivery; note it as `# shortcut:` in `pipeline.render_package`.

## Changes after second advisor review (Opus, 18 November 2026; override R-items and task text)

- **O1 (NASA files):** pick from the search result's `links` (each has `width` and `size`): `~large.jpg` if width ≥ 1000, else `~orig.jpg` (JPEG only) if width ≥ 1000 and size ≤ about 15 MB, else skip the item. Credit `secondary_creator or photographer or center` (e.g. "NASA/JPL").
- **O2 (stills never repeat):** NASA, map and AI clips set `seconds=images.STILL_SECONDS` and `tags=` the words of their description.
- **O3 (date line, replaces R14's shift rule):** draw every country at longitude offsets -360, 0 and +360; fixture for the test is two shapes, 170..180 and -180..-170, as Natural Earth stores them. After the cos(latitude) scaling, widen the view to 16:9 instead of stretching; clamp latitude to -85..85.
- **O4 (AI gate input):** in `render_package` compute `ai_ok = bool(section.shots) and described == described.lower() and not any person word (plurals included)` and pass it to `_Footage.shot`; `find_ai` is called only when `ai_ok`.
- **O5 (`map:` handling):** detect the `map:` prefix before the named/general logic; unknown country → strip the prefix and search photos with the name. The "about one shot in five" instruction goes only in `profiles/geography.md`, not the shared script prompt; `EDIT_PROMPT` says to keep `map:` descriptions.
- **O6 (AI prompt):** send only `prompt` (append ", digital illustration, painterly, no text"); no "faces" wording, no `steps` (default 4). Cut R15's crop/resize: `_still` already shows non-16:9 pictures over a blurred copy.
- **O7 (maps details):** label font from `render.BOLD_FONTS`, else `ImageFont.load_default(size=...)`; load the GeoJSON once per run; the map finder ignores `used` (a country's map may appear again). Natural Earth v5.1.2 URL confirmed (about 3 MB).
- **O8 (zoom both ways):** `direction=-1` uses `1.08-0.08*t/L` (zoom out); `+1` zooms in.
- **O9 (README):** the cloud cache key is fixed, so the map data downloads on every cloud run until the key changes.
- **O10:** ignore "ducked" in Review focus 4 and the Task 5 commit message; use commit `feat: background music under the voice`. `render_package` needs no `writer`.
- **O11 (NASA picking):** NASA search returns records in the same shape `images.pick_image` uses (reuse its word-matching); add a `site` field so the credit says "NASA" instead of the hard-coded "Wikimedia Commons".
- **O12 (built code fixes):** `timeline.short_spans`: a Short that falls back to another section gets hook `""`. `images.py` docstring: say CC BY-SA photos are now allowed.

## Review focus

1. Fact rule: the edit pass cannot introduce a quote that is not in the sources (the existing claim check runs after it); the fact review flags claims their quote does not support and theories stated as fact.
2. AI images are never used for a shot that names something (`named` is true) and never for people.
3. Map drawing works for countries whose shapes cross the date line (Russia, Fiji, USA with Alaska) without smearing across the map.
4. Music never drowns the voice: it is ducked under speech and stays at least 15 dB below it.
5. A missing writer model, NASA outage, Cloudflare error or missing music folder never fails a run; each falls back to what works today.

---

### Task 1: Profile settings, voice per profile, CC BY-SA

**Files:** create `profiles/geography.toml`, `profiles/history.toml`, `profiles/science.toml`; modify `src/autopilot/__main__.py`, `src/autopilot/voice.py`, `src/autopilot/checks.py`, `src/autopilot/script.py`, `src/autopilot/pipeline.py` (pass limits through), `src/autopilot/images.py`, `README.md`; tests in the matching `tests/` files.

- Settings file (stdlib `tomllib`), all keys optional; defaults are today's constants:
  ```toml
  voice = "bm_george"      # Kokoro voice name; first letter a = American, b = British English
  speed = 1.0
  min_words = 850
  max_words = 1600
  min_sections = 6
  max_sections = 10
  ```
  Choose: geography `af_heart`, history `bm_george`, science `am_michael`, all speed 1.0. Check these names exist among the installed Kokoro voices (the `hexgrad/Kokoro-82M` repo `voices/` folder); if one does not, pick the closest that does and say so.
- `__main__.load_settings(profile: str | None) -> dict` merges the file over the defaults; missing file means defaults.
- `KokoroVoice(voice="af_heart", speed=1.0)`: `lang_code` from the voice's first letter; passes `speed` to the pipeline call; exposes `name = f"{voice}@{speed}"` so the voice cache (`pipeline._speak`) never mixes voices.
- `check_limits(script, limits: dict | None = None)` uses the settings' word and section ranges; `write_script(..., limits=None)` puts the same ranges in the prompt. `make_video(..., limits=None)` passes them through. The MIN_WORDS retry in `write_script` uses the limit.
- `images.allowed_licence` also accepts CC BY-SA (any version). README gets a short "Licences" note: CC BY-SA photos are used and credited in the description; share-alike may oblige the video to carry the same licence; not legal advice; to turn it off, edit `allowed_licence`.

Tests: `test_settings_defaults_without_file`, `test_settings_file_overrides`, `test_limits_from_settings` (a 700-word script passes with min_words 600, fails with defaults), `test_voice_name_includes_speed` (no model load: test the name/lang logic without importing kokoro), `test_cc_by_sa_allowed`.

Commit: `feat: profile settings, voice per profile, CC BY-SA photos`.

### Task 2: Research plan and passages

**Files:** modify `src/autopilot/research.py`, `src/autopilot/script.py`, `src/autopilot/pipeline.py`; tests `tests/test_research.py`, `tests/test_script.py`.

```python
def research_plan(topic: str, playbook: str, llm: LLM) -> list[str]   # 6-10 questions a curious viewer would ask; JSON list of strings
def fetch_sources(topic, urls, cache_dir, client, questions: list[str] = ()) -> list[Source]
def passages(sources: list[Source], questions: list[str], budget: int = 24000) -> str
```

- `research_plan`: one AI call (cheap model). Unparseable answer → `[]` (research continues as today; no failure).
- `fetch_sources` with questions and no `--url`: Wikipedia search for the topic (3 titles, as today) plus each question (1 title each), deduplicated, at most 8 articles. With `--url`: unchanged. Whole article texts are cached and kept in `Source.text` (the fact check reads them).
- `passages`: split each source into paragraphs (blank lines; long paragraphs cut at about 1,200 characters on sentence ends); score each paragraph against each question by shared content words (reuse the existing word logic in `pipeline._words`, moved to a small shared helper if needed, not duplicated); take the best paragraphs per question in turn until `budget` characters; print them grouped under their source URL, original order kept within a source. When `questions` is empty, fall back to today's first-6,000-characters-per-source text.
- `write_script` gets the passages text instead of the cut-off sources, plus the questions ("make sure the script answers these"). Claims' `source_url` must still be one of the given URLs.
- Pipeline order in `make_video`: `research_plan` → `fetch_sources` → `write_script`.

Tests: `test_plan_parses_questions`, `test_plan_unreadable_gives_empty`, `test_questions_add_wikipedia_titles_capped`, `test_passages_pick_relevant_paragraphs` (a relevant paragraph deep in a long source is chosen over the first paragraph), `test_passages_respect_budget`, `test_no_questions_falls_back_to_cutoff`. Update `test_pipeline.py` fakes for the extra AI call (FakeLLM gets the plan answer first) with `# changed with Step 2:` notes.

Commit: `feat: research plan and relevant passages`.

### Task 3: Writer model, edit pass, fact review, AI-picked Shorts

**Files:** modify `src/autopilot/llm.py`, `src/autopilot/__main__.py`, `src/autopilot/script.py`, `src/autopilot/checks.py`, `src/autopilot/models.py`, `src/autopilot/timeline.py`, `src/autopilot/pipeline.py`; tests in the matching files.

- `llm.Fallback(primary: LLM, backup: LLM)`: `complete` tries `primary`; on any exception uses `backup`; `calls` is the sum of both. `__main__` builds the writer as `Fallback(GeminiLLM(key, os.environ.get("GEMINI_WRITER_MODEL", "gemini-flash-latest")), cheap)` where `cheap` is today's model. `make_video(..., writer: LLM | None = None)`; `None` means use `llm` (tests and old callers unchanged). Total `llm_calls` = writer calls + cheap calls without double counting.
- Script prompt: follow the profile's "Story shape" section; keep every current rule. Shorts become objects:
  ```json
  "shorts": [{"opening": "first six or more words of the sentence the Short starts on", "hook": "2 to 6 words for the opening card"}]
  ```
  2 or 3 of them, each starting on the most surprising moment and running 30–60 seconds of speech.
- `models.Script.shorts` holds a list of `Short(opening: str, hook: str)`; `from_dict` still accepts a list of section ints (old packages) and turns each into `Short(opening=<first words of that section>, hook="")`. `check_limits` checks 2 or 3 Shorts and that each `opening` matches a sentence of the narration (same word normalisation as the claim check).
- `edit_script(script, passages, playbook, writer) -> Script`: one writer call. The prompt gives the script JSON and asks the model to grade it (hook in the first 15 seconds, a surprise, clarity, one idea per section, a specific ending question), then return the full improved script in the same JSON shape. Claims and quotes may only be kept or replaced with other word-for-word quotes from the passages. Unparseable answer → keep the original script and record nothing (the checks still run).
- `check_facts(script, llm) -> list[Issue]`: one cheap call. For each claim: does the quote support the claim text? Also: which sentences state a theory, guess or "what if" as fact without labelling it? Returns `Issue("facts", ...)` per problem; unreadable answer → one `Issue("facts", "fact review unreadable")`. Runs with the other checks in `make_video`, after `edit_script`.
- `timeline.short_spans(sentences, bounds, shorts: list[Short])`: each Short starts at the sentence whose text matches `opening` (normalised words; first match), then extends over whole sentences to at most SHORT_MAX including the end card, at least SHORT_MIN; non-overlapping. When an opening matches nothing, fall back to today's behaviour for that Short (start of the next unused section). Span gains `hook`. File name stays `short_<section>.mp4` where section is the section of the first sentence; if two Shorts start in one section, the second gets `short_<section>_b.mp4`.
- Pipeline: the hook card shows `span.hook` or, when empty, today's `thumbnail_text or title`.

Tests: `test_fallback_uses_backup_on_error_and_sums_calls`, `test_shorts_from_old_int_list`, `test_short_opening_must_match_narration`, `test_edit_keeps_original_when_unreadable`, `test_edit_output_still_fact_checked` (an edit that invents a quote fails `check_claims`), `test_check_facts_issues_and_unreadable`, `test_short_spans_start_at_opening_sentence`, `test_short_spans_fallback_when_no_match`, `test_hook_card_uses_short_hook` (pipeline: overlay text), `test_writer_used_for_script_and_edit` (FakeLLM pair: writer gets 2 calls, cheap gets plan, facts, policy).

Commit: `feat: writer model, edit pass, fact review, AI-picked Shorts`.

### Task 4: Moving stills, maps, NASA, AI images

**Files:** modify `src/autopilot/render.py`, `src/autopilot/pipeline.py`, `src/autopilot/__main__.py`, `src/autopilot/script.py`, `profiles/geography.md`, `profiles/science.md`, `pyproject.toml`; create `src/autopilot/maps.py`, `src/autopilot/nasa.py`, `src/autopilot/aiimage.py`; tests `tests/test_render.py` (or existing), `tests/test_maps.py`, `tests/test_nasa.py`, `tests/test_aiimage.py`, `tests/test_footage_pick.py`.

- **Stills move:** in `render._still`, every photo also zooms slowly (about 100% → 108% over the shot; alternate in and out by `direction`) on top of today's pan, smooth (no jitter), output still exactly `length` seconds at 30 fps. Test: a 3-second still renders to the right duration (ffmpeg, as existing render tests do) and the filter contains a time-based zoom.
- **Maps (`maps.py`):**
  ```python
  def country_names(cache_dir, client) -> dict[str, dict]      # lower-case NAME / NAME_LONG / ADMIN -> feature
  def draw_map(name: str, cache_dir, client) -> Path | None      # PNG 1920x1080 in cache_dir/maps/, None if name unknown
  ```
  Data: Natural Earth 1:50m Admin 0 countries GeoJSON from a pinned URL in the `nvkelso/natural-earth-vector` GitHub repository (a tagged version, `geojson/ne_50m_admin_0_countries.geojson`), downloaded once into the cache. Before using it, confirm the file exists at that URL and that naturalearthdata.com states the data is public domain; put the URL and the licence page in a comment. Drawing with Pillow: ocean background, all countries in a muted colour with thin borders, the named country highlighted, its name as a label, view fitted to the country's bounding box plus 60% margin, equirectangular with longitude scaled by cos(mid-latitude). Shapes crossing the date line: shift negative longitudes by 360 when the country's longitudes span more than 180 degrees, so the polygon draws whole. Credit: `Clip(path, "https://www.naturalearthdata.com/", "Map: Natural Earth (public domain)", seconds=STILL_SECONDS, tags=words of the name)`.
  Trigger: a shot description starting `map:` (case-insensitive), e.g. `map: Egypt`. The geography profile's Pictures section and the script prompt tell the AI to use `map: <country>` for about one shot in five when a country matters. Unknown name → the shot is handled as a normal named description (photo search with the name).
- **NASA (`nasa.py`):** `search(query, cache_dir, client) -> list[dict]` from `https://images-api.nasa.gov/search?q=<query>&media_type=image` (no key; cache 7 days like `images.search`), `pick` → download the largest available JPEG (from the asset manifest or `links`), at least 1000 px wide when the size is known. Credit `Clip(path, "https://images.nasa.gov/details/<nasa_id>", "NASA", ...)`. Confirm on NASA's media usage page that the images may be used and credited this way; note the URL in a comment. Used only for the `science` profile: the photo finder tries NASA first, then Commons.
- **AI images (`aiimage.py`):** `generate(prompt, cache_dir, client, account_id, token) -> Path | None` calls `POST https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/run/@cf/black-forest-labs/flux-1-schnell` with `{"prompt": prompt + ", digital illustration, painterly, no text, no people's faces", "steps": 4}` and the bearer token; saves the returned base64 image under `cache_dir/ai/<sha1 of prompt>.jpg`, reused when present. Check the response shape against Cloudflare's model page before coding; note the URL. Any error → `None`. At most 30 new images per video. Credit `Clip(path, "https://developers.cloudflare.com/workers-ai/models/flux-1-schnell/", "AI illustration (FLUX.1 schnell)", ...)`.
- **Picture order** (`_Footage.shot`): `map:` → map. Named description → photo (NASA for science, then Commons) → stock clip → current fallbacks. General description → stock clip → AI image (only when keys are set and the description names no person or place: `named` is false) → photo → current fallbacks. AI images are never chosen for named shots.
- `__main__` wires the finders: `map_finder`, `image_finder(profile)` (NASA + Commons for science), `ai_finder(env)` (None without both Cloudflare variables, with a one-line note printed).
- `pyproject.toml`: add `pillow` to core dependencies; `uv lock`.

Tests: `test_still_zooms_and_keeps_length`, `test_map_draws_known_country` (tiny GeoJSON fixture with two square countries; output PNG exists, size 1920x1080, highlighted pixel colour present), `test_map_unknown_name_none`, `test_map_dateline_shift` (fixture polygon from 170 to -170 longitude draws as one narrow shape), `test_nasa_picks_large_jpeg`, `test_ai_image_saved_and_cached`, `test_ai_image_error_gives_none`, `test_ai_never_used_for_named_shot`, `test_map_prefix_triggers_map`, `test_science_tries_nasa_first`.

Commit: `feat: moving stills, code-drawn maps, NASA images, AI illustrations`.

### Task 5: Background music

**Files:** modify `src/autopilot/pipeline.py`, `src/autopilot/__main__.py`, `src/autopilot/package.py` (credit), `.gitignore`; tests `tests/test_music.py` or in `test_pipeline.py`.

- `music_track(folder: Path, seed: str) -> Path | None`: files `*.mp3`, `*.wav`, `*.m4a`, `*.ogg` in `music/<profile>/`, sorted, one chosen by `int(sha1(seed), 16) % count` (seed = slug), so a re-render keeps the same track. No folder or no files → `None`.
- `mix_music(narration: Path, track: Path, out: Path) -> None`: one ffmpeg run. The track loops to the narration's length, is lowered (`volume` so it sits about 20 dB under the voice), and is ducked under speech with `sidechaincompress` keyed on the narration; fades in over 2 s and out over 3 s; output WAV 24 kHz mono like the narration. `render_package` uses the mixed file wherever it used `narration.wav` (long video and Shorts) when a track is chosen.
- `render_package(..., music: Path | None = None)`; `__main__` passes `music_track(Path("music") / profile, slug)` when a profile is given.
- Metadata: `music` entry with the file name, and the description gets a "Music: <file name>" line (the owner adds the real credit if the track's licence requires it; README says so).
- `.gitignore`: `music/`.
- README: where to put tracks, that YouTube Audio Library tracks marked "attribution required" need the credit in the description, and that nothing is mixed when the folder is empty.

Tests: `test_music_track_deterministic_and_none_when_empty`, `test_mix_keeps_length_and_voice_louder` (render 3 s of tone as "voice" and a quieter tone as music; mixed file has the voice's length; measure with ffmpeg `volumedetect` or `astats` that the music-only second is at least 15 dB below the voice second), `test_render_without_music_unchanged`.

Commit: `feat: background music ducked under the voice`.

### Task 6: Scorecard and niche-test guide

**Files:** create `src/autopilot/score.py`, `tests/test_score.py`, `docs/niche-test.md`; modify `README.md`.

- `python -m autopilot.score out/<slug>` reads `script.json` and `metadata.json`, makes one cheap AI call, writes `scorecard.json` and prints it: scores 1–5 for hook in the first 30 seconds, pictures match the words (judged from the shot descriptions and footage credits), learned something new, would watch the next one, no factual doubts; one sentence each; plus a total. It is the AI's second opinion; it cannot see the video and says so in the file.
- `docs/niche-test.md`: the three commands (one topic per niche, same models), what to watch for, the owner's blank scorecard table with the same five rows, and the caution that one video per niche measures the topic as much as the niche.

Tests: `test_score_writes_scorecard`, `test_score_unreadable_answer_reports_error` (exit 1, plain message).

Commit: `feat: niche test scorecard and guide`.

### After the build (main session, not agents)

Make the three test videos locally with real keys, one per niche, run the scorecard on each, record AI calls, minutes, file sizes and any issues, and give the owner the files to watch and score.
