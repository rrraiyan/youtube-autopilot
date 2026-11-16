# Video Pipeline (Phase 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One command turns a topic into a ready-to-upload package: a long video, its Shorts, title, description, tags, sources and a list of quality problems.

**Architecture:** A small Python package, `autopilot`, where each stage is one module with one public function. Stages that touch the outside world (AI, voice, stock clips) are passed in as arguments, so tests use fakes and providers can be swapped. `pipeline.make_video` wires the stages; a GitHub Actions workflow runs it on demand.

**Tech Stack:** Python 3.12, uv, pytest, httpx, FFmpeg (system binary, `imageio-ffmpeg` as local fallback), Kokoro voice (optional extra `voice`), Gemini REST API, Pexels API, Wikipedia API.

**Spec:** `docs/2026-11-16-design-and-action-plan.md` (parts 3 to 6 and Phase 2 of section 8).

**This is plan 1 of several.** Later plans, each its own document: dashboard and approval (Phase 3), schedule, trends and alerts (Phase 4), comments (Phase 5), automatic upload (Phase 6).

**Not in this plan (named so nobody builds them):** charts and text-card graphics beyond a plain fallback card, background music, thumbnail images, the owner's-voice option, any database, any upload.

## Global Constraints

- Running cost $0. No paid service, no dependency that needs a paid key.
- Free, official sources only. No scraping of sites that forbid it.
- Secrets come from environment variables only: `GEMINI_API_KEY`, `PEXELS_API_KEY`. Never written to disk or logs.
- `GEMINI_MODEL` environment variable picks the model; default `gemini-flash-lite-latest`.
- Long video narration: 850 to 1,600 words (6 to 10 minutes). Output 1920x1080, 30 fps, H.264 + AAC.
- Shorts: 1080x1920, at most 59 seconds.
- YouTube limits: title at most 100 characters, description at most 5,000, tags at most 500 characters in total.
- Every factual claim carries a quote that appears in stored source text.
- Every job is safe to re-run: downloads are cached by ID, outputs are overwritten.
- Tests never touch the network. Everything external is faked.
- Minimal code: no abstraction, option or config nobody asked for. A known limit gets a comment `# shortcut: <limit>, <when to upgrade>`.

## Review Focus

1. The AI returns JSON wrapped in ``` fences, or malformed JSON: `write_script` strips fences, retries once, then raises `ValueError`. (Task 4)
2. A quote differs from the source only in whitespace, case or curly quotes: it still counts as found. (Task 5)
3. No stock clip is found for a section: the section renders on a plain text card, the run does not fail. (Tasks 7, 8)
4. Narration contains apostrophes, colons, percent signs or line breaks: captions and FFmpeg still work. (Task 8)
5. The topic contains characters illegal in file names (`? : / "`): the output folder name is a safe slug. (Task 9)

---

## File map

| File | Responsibility |
| --- | --- |
| `pyproject.toml` | Project, dependencies, `voice` extra, pytest config |
| `src/autopilot/models.py` | Dataclasses shared by all stages |
| `src/autopilot/llm.py` | `LLM` protocol, `GeminiLLM` |
| `src/autopilot/research.py` | Fetch and store source pages |
| `src/autopilot/script.py` | Turn topic + sources + playbook into a `Script` |
| `src/autopilot/checks.py` | Quality checks returning `Issue`s |
| `src/autopilot/voice.py` | `Voice` protocol, `KokoroVoice` |
| `src/autopilot/footage.py` | Find and cache a stock clip |
| `src/autopilot/render.py` | FFmpeg: section videos, long video, Shorts |
| `src/autopilot/package.py` | Write the upload package folder |
| `src/autopilot/pipeline.py`, `__main__.py` | Wire stages, command line |
| `playbook.md` | Channel angle and style rules fed into every script |
| `.github/workflows/ci.yml`, `make-video.yml` | Tests on push; make a video on demand |
| `README.md` | Setup, run, recover |

---

### Task 1: Skeleton and shared models

**Files:** Create `pyproject.toml`, `.gitignore`, `src/autopilot/__init__.py`, `src/autopilot/models.py`, `playbook.md`, `tests/test_models.py`, `.github/workflows/ci.yml`

**Interfaces — Produces:**

```python
@dataclass
class Source:  url: str; title: str; text: str
@dataclass
class Claim:   text: str; source_url: str; quote: str
@dataclass
class Section: narration: str; visual_query: str; claims: list[Claim]
@dataclass
class Script:
    topic: str; title: str; description: str; tags: list[str]
    thumbnail_text: str; sections: list[Section]; shorts: list[int]  # section indexes
    def narration(self) -> str            # all sections joined by "\n\n"
    def to_dict(self) -> dict
    @classmethod
    def from_dict(cls, d: dict) -> "Script"   # raises ValueError on missing/wrong-typed fields
@dataclass
class Issue:   check: str; detail: str
@dataclass
class Clip:    path: Path; page_url: str; author: str
```

- [ ] Step 1: `pyproject.toml`: `requires-python = ">=3.12,<3.13"`, dependencies `httpx`, `imageio-ffmpeg`; optional `voice = ["kokoro", "soundfile"]`; dev group `pytest`; `src` layout; `pythonpath = ["src"]`. `.gitignore`: `.venv/`, `out/`, `cache/`, `__pycache__/`, `.env`.
- [ ] Step 2: Failing tests in `tests/test_models.py`: `test_script_round_trip` (`Script.from_dict(s.to_dict()) == s`), `test_from_dict_missing_field_raises_valueerror`, `test_narration_joins_sections`.
- [ ] Step 3: Run `uv run pytest -q`; expect failures for missing module.
- [ ] Step 4: Implement `models.py`.
- [ ] Step 5: `playbook.md` with headings `## Niche and angle`, `## Voice and style`, `## Never do`, each with a one-line placeholder "(set in Phase 1)".
- [ ] Step 6: `ci.yml`: on push and pull_request; `ubuntu-latest`; `astral-sh/setup-uv`; `uv sync`; `uv run pytest -q`.
- [ ] Step 7: `uv run pytest -q` passes. Commit `feat: project skeleton and shared models`.

### Task 2: AI provider

**Files:** Create `src/autopilot/llm.py`, `tests/test_llm.py`

**Interfaces — Produces:**

```python
class LLM(Protocol):
    calls: int
    def complete(self, prompt: str) -> str: ...
class GeminiLLM:
    def __init__(self, api_key: str, model: str, client: httpx.Client | None = None, sleep=time.sleep)
```

`GeminiLLM.complete` POSTs to `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` with header `x-goog-api-key`, body `{"contents":[{"parts":[{"text": prompt}]}], "generationConfig":{"responseMimeType":"application/json"}}`, returns `candidates[0].content.parts[0].text`. On HTTP 429 or 5xx: wait 5, 20, 60 seconds and retry; after the third retry raise `RuntimeError` naming the status. `calls` counts every HTTP attempt.

- [ ] Step 1: Failing tests using `httpx.MockTransport`: `test_returns_text`, `test_sends_key_in_header_not_url`, `test_retries_429_then_succeeds` (sleep faked, asserts waits `[5, 20]`), `test_gives_up_after_three_retries`, `test_counts_calls`.
- [ ] Step 2: Run, see fail. Step 3: Implement. Step 4: Pass. Step 5: Commit `feat: Gemini provider with retry`.

### Task 3: Research

**Files:** Create `src/autopilot/research.py`, `tests/test_research.py`

**Interfaces — Produces:**

```python
def fetch_sources(topic: str, urls: list[str], cache_dir: Path, client: httpx.Client) -> list[Source]
```

If `urls` is empty, search English Wikipedia (`https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=<topic>&srlimit=3&format=json`) and fetch each hit's plain text (`action=query&prop=extracts&explaintext=1&titles=<title>`). If `urls` is given, GET each and strip HTML tags with the standard library `html.parser`. Send header `User-Agent: autopilot-research/0.1`. Save each text to `cache_dir/<sha1 of url>.txt` and reuse it on the next run. A URL that fails is skipped; if no source at all is fetched raise `RuntimeError("no sources found for <topic>")`.

Add comment: `# shortcut: Wikipedia-only search is narrow, upgrade to search-grounded lookup once a free one is confirmed`.

- [ ] Step 1: Failing tests with `MockTransport`: `test_wikipedia_search_returns_sources`, `test_given_urls_are_fetched_and_tags_stripped` (script and style content removed), `test_cache_hit_makes_no_request`, `test_failed_url_is_skipped`, `test_no_sources_raises`.
- [ ] Steps 2–5: fail, implement, pass, commit `feat: source fetching with cache`.

### Task 4: Script writer

**Files:** Create `src/autopilot/script.py`, `tests/test_script.py`

**Interfaces — Consumes:** `LLM`, `Source`, `Script`. **Produces:**

```python
def write_script(topic: str, sources: list[Source], playbook: str, llm: LLM) -> Script
```

One prompt containing: the playbook, the topic, each source as `URL` + text (each source cut to 6,000 characters), and the required JSON shape (the `Script.to_dict()` shape). The prompt must state: 850 to 1,600 words of narration across 6 to 10 sections; each claim's `quote` copied word for word from the source text under that `source_url`; use only the sources given; `visual_query` is 2 to 4 plain words for stock-video search; `shorts` lists 2 or 3 section indexes that stand alone; take the channel's angle from the playbook rather than summarising. Strip a leading/trailing ``` fence before parsing. On `json.JSONDecodeError` or `ValueError` from `Script.from_dict`, call the AI once more with the error appended; a second failure raises `ValueError`. Set `script.topic = topic` regardless of what the AI returned.

- [ ] Step 1: Failing tests with a `FakeLLM(responses: list[str])`: `test_parses_valid_json`, `test_strips_code_fence`, `test_retries_once_on_bad_json`, `test_two_bad_answers_raise_valueerror`, `test_prompt_contains_playbook_and_source_text`, `test_source_text_cut_to_6000_chars`.
- [ ] Steps 2–5: fail, implement, pass, commit `feat: script writer`.

### Task 5: Quality checks

**Files:** Create `src/autopilot/checks.py`, `tests/test_checks.py`

**Interfaces — Produces:**

```python
def check_claims(script: Script, sources: list[Source]) -> list[Issue]
def check_similarity(script: Script, earlier_narrations: list[str], threshold: float = 0.5) -> list[Issue]
def check_limits(script: Script) -> list[Issue]
def check_policy(script: Script, llm: LLM) -> list[Issue]
def check_media(path: Path) -> list[Issue]
def ffmpeg_exe() -> str     # shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
```

- `check_claims`: normalise both sides (lowercase, collapse whitespace, curly quotes and dashes to plain). Issue when a claim's `source_url` is not among the sources, when its quote is under 20 characters, or when the quote is not a substring of that source's text. Issue when the whole script has fewer than 3 claims.
- `check_similarity`: Jaccard overlap of 5-word shingles against each earlier narration; issue when above `threshold`.
- `check_limits`: the word, title, description and tag limits from Global Constraints; `shorts` indexes in range; 6 to 10 sections.
- `check_policy`: one AI call asking for a JSON list of `{"detail": ...}` covering medical, legal or financial advice, misleading title, hate or harassment, and content unsafe for advertisers. Unparseable answer becomes one issue `policy check unreadable` (fail closed).
- `check_media`: run `ffmpeg -v error -i <path> -f null -`; issue when the file is missing, the exit code is non-zero or stderr is non-empty.

- [ ] Step 1: Failing tests: `test_exact_quote_passes`, `test_quote_differing_in_case_whitespace_curly_quotes_passes`, `test_invented_quote_fails`, `test_unknown_source_url_fails`, `test_short_quote_fails`, `test_fewer_than_three_claims_fails`, `test_identical_narration_is_too_similar`, `test_different_narration_passes`, `test_title_over_100_chars_fails`, `test_word_count_outside_850_1600_fails`, `test_short_index_out_of_range_fails`, `test_policy_issues_returned`, `test_policy_unreadable_answer_fails_closed`, `test_missing_media_file_fails`.
- [ ] Steps 2–5: fail, implement, pass, commit `feat: quality checks`.

### Task 6: Voice

**Files:** Create `src/autopilot/voice.py`, `tests/test_voice.py`

**Interfaces — Produces:**

```python
class Voice(Protocol):
    def speak(self, text: str, out_path: Path) -> float: ...   # writes a WAV, returns seconds
class KokoroVoice:
    def __init__(self, voice: str = "af_heart", lang_code: str = "a")
def wav_seconds(path: Path) -> float      # standard library `wave`
```

`KokoroVoice` imports `kokoro` and `soundfile` inside `__init__` (so the package works without the extra), builds `KPipeline(lang_code=...)`, concatenates the audio chunks it yields and writes 24 kHz mono 16-bit PCM WAV. Empty or whitespace-only text raises `ValueError`.

- [ ] Step 1: Failing tests: `test_wav_seconds_reads_duration` (write a 2-second silent WAV with `wave`), `test_kokoro_missing_gives_clear_error` (when `kokoro` is not importable, constructing raises `RuntimeError` mentioning `uv sync --extra voice`), `test_empty_text_raises` (skipped with `pytest.importorskip("kokoro")`).
- [ ] Steps 2–5: fail, implement, pass, commit `feat: voice stage`.

### Task 7: Stock clips

**Files:** Create `src/autopilot/footage.py`, `tests/test_footage.py`

**Interfaces — Produces:**

```python
def find_clip(query: str, min_seconds: float, cache_dir: Path, api_key: str, client: httpx.Client) -> Clip | None
```

GET `https://api.pexels.com/videos/search?query=<query>&orientation=landscape&per_page=5` with header `Authorization: <api_key>`. Take the first video whose `duration >= min(min_seconds, 5)`; from its `video_files` pick the widest with `width <= 1920` and `file_type == "video/mp4"`. Download to `cache_dir/pexels_<id>.mp4` unless it exists. Return `Clip(path, page_url=video["url"], author=video["user"]["name"])`. No match, or any HTTP error, returns `None`.

- [ ] Step 1: Failing tests with `MockTransport`: `test_picks_widest_file_up_to_1920`, `test_cached_clip_not_downloaded_again`, `test_no_results_returns_none`, `test_http_error_returns_none`, `test_key_sent_in_authorization_header`.
- [ ] Steps 2–5: fail, implement, pass, commit `feat: stock clip finder`.

### Task 8: Rendering

**Files:** Create `src/autopilot/render.py`, `tests/test_render.py`

**Interfaces — Consumes:** `ffmpeg_exe`, `wav_seconds`. **Produces:**

```python
def captions_srt(narration: str, seconds: float) -> str
def render_section(audio: Path, clip: Path | None, narration: str, title: str, out_path: Path) -> None
def concat(parts: list[Path], out_path: Path) -> None
def render_short(section_video: Path, out_path: Path) -> None
```

- `captions_srt`: split narration into sentences; any sentence over 12 words is split into chunks of at most 12 words; each chunk gets time in proportion to its character count; standard SRT with `HH:MM:SS,mmm`.
- `render_section`: write the SRT next to `out_path`; run FFmpeg with `cwd=out_path.parent` and relative file names so Windows paths need no filter escaping. With a clip: `-stream_loop -1` on the clip, scale and crop to 1920x1080, 30 fps, burn captions with the `subtitles` filter, cut to the audio length. With `clip=None`: a `color=c=0x1a1a2e:s=1920x1080` background and the same captions. Output H.264 `yuv420p` + AAC. A non-zero FFmpeg exit raises `RuntimeError` carrying the last 500 characters of stderr.
- `concat`: FFmpeg concat demuxer with stream copy.
- `render_short`: centre-crop to 9:16, scale to 1080x1920, `-t 59`.

- [ ] Step 1: Failing tests: `test_srt_times_cover_whole_duration` (last cue ends at `seconds`), `test_srt_splits_long_sentence_to_12_words`, `test_srt_keeps_apostrophes_colons_percent`, and real-FFmpeg tests using a 2-second silent WAV and FFmpeg's `testsrc` as the clip: `test_render_section_with_clip_matches_audio_length` (within 0.2 s), `test_render_section_without_clip_makes_card`, `test_narration_with_special_characters_renders` (text `It's 50%: "done"\nnext`), `test_concat_adds_durations`, `test_short_is_1080x1920_and_under_60s`. Read duration and size by parsing `ffmpeg -i` stderr in a test helper.
- [ ] Steps 2–5: fail, implement, pass, commit `feat: FFmpeg rendering`.

### Task 9: Package, pipeline and command line

**Files:** Create `src/autopilot/package.py`, `src/autopilot/pipeline.py`, `src/autopilot/__main__.py`, `tests/test_pipeline.py`

**Interfaces — Consumes:** everything above. **Produces:**

```python
def slugify(topic: str) -> str     # lowercase a-z 0-9 and hyphens, at most 60 chars, never empty ("video")
def write_package(out_dir: Path, script: Script, sources: list[Source], clips: list[Clip | None], issues: list[Issue]) -> None
def make_video(topic: str, urls: list[str], out_root: Path, cache_dir: Path, playbook: str,
               llm: LLM, voice: Voice, find: Callable[[str, float], Clip | None],
               client: httpx.Client) -> tuple[Path, list[Issue]]
```

`make_video` order: sources, script, script checks (claims, similarity against every `out_root/*/script.json` already present, limits, policy). If any script issue exists, write the package without media and return, so no render time is spent on a script that will be rejected. Otherwise per section: voice, clip, render; then concat to `video.mp4`, Shorts to `short_<n>.mp4`, `check_media` on each, write package. Work files go in `out_dir/work/` and are deleted on success.

`write_package` writes `script.json`, `issues.json`, `sources/<n>.txt`, and `metadata.json` with `title`, `description` (script description, then "Sources:" with URLs, then "Footage:" with each clip's author and page URL), `tags`, `thumbnail_text`, `altered_or_synthetic: true`, `llm_calls`.

`__main__`: `python -m autopilot "<topic>" [--url URL ...] [--out out] [--cache cache]`. Reads keys from the environment and exits 2 with a plain message naming the missing variable. Prints the package path, the AI call count, elapsed minutes and each issue. Exit code 1 when issues exist, 0 otherwise.

- [ ] Step 1: Failing tests with fakes for every external stage (fake voice writes a 1-second silent WAV; fake finder returns `None`): `test_slugify_removes_illegal_characters` (`'What? A:B/C "x"'` → `what-a-b-c-x`), `test_slugify_empty_gives_video`, `test_happy_path_writes_video_shorts_and_metadata`, `test_script_issue_skips_rendering` (fake voice never called), `test_metadata_lists_sources_and_footage_credits`, `test_rerun_overwrites_cleanly`, `test_missing_key_exits_2_and_names_variable`.
- [ ] Steps 2–5: fail, implement, pass, commit `feat: pipeline and command line`.

### Task 10: On-demand workflow and runbook

**Files:** Create `.github/workflows/make-video.yml`, `README.md`

- [ ] Step 1: `make-video.yml`: `workflow_dispatch` with inputs `topic` (required) and `urls` (optional, space separated); `ubuntu-latest`; `timeout-minutes: 60`; install FFmpeg with apt; `uv sync --extra voice`; cache `~/.cache/huggingface` and `cache/`; run `uv run python -m autopilot "$TOPIC"` with the topic passed through `env:` (never interpolated into the script, to prevent command injection) and the two keys from repository secrets; `if: always()` upload `out/` as an artifact kept 14 days.
- [ ] Step 2: `README.md`: what it does in three lines; local setup (`uv sync`, set the two keys); run command; what each file in the package is; how to add the two repository secrets; what to do when a run fails (read `issues.json`, re-run is safe); the list under "Not in this plan".
- [ ] Step 3: `uv run pytest -q` passes in full. Commit `feat: on-demand workflow and runbook`.

---

## Done when

- `uv run pytest -q` passes locally and in CI.
- With real keys, `python -m autopilot "<topic>"` produces a package the owner can watch. This needs the owner's Gemini and Pexels keys and is the Phase 2 quality gate in the spec.
- The run prints AI calls and minutes, to compare against the free limits.
