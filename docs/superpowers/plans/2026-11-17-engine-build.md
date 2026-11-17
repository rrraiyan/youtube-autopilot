# Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Work test-first.
> Revised 17 November 2026 after an advisor review (Fable): storage made provider-neutral, Access bypass for the API, reply-posting safety, cuts applied.

**Goal:** Around the existing video-maker, add the human-in-the-loop engine: topic queue fed by a keyword trend scanner, hand-made topics and viewer comments; scheduled and on-demand video runs; a phone-friendly approval dashboard; comment reading, AI-drafted replies and posting; and learning from the owner's decisions. Every approval step has an on/off switch for full automation.

**Architecture:** Two parts that talk over one small JSON API.
1. **Dashboard** (`dashboard/`): one Cloudflare Worker (TypeScript, no framework) with D1 (records). It serves the owner's pages and the engine API. Video files live in any S3-compatible store (Cloudflare R2, or Backblaze B2 if R2 asks for a card); the Worker only signs short-lived links to them and deletes them. It holds no AI or YouTube logic.
2. **Engine jobs** (`src/autopilot/engine/`, Python): run in GitHub Actions on a schedule or on demand. They read state from the API, do the work and write results back. Video files go straight from the job to the store with the `aws` command-line tool, because a Worker cannot accept 300 MB uploads.

**Tech Stack:** Python 3.12 + httpx + pytest (existing); TypeScript Worker, D1, wrangler, `aws4fetch` (request signing), vitest with `@cloudflare/vitest-pool-workers`.

**Specs:** `docs/2026-11-17-engine-plan.md` (collaborator's engine plan; this plan builds its E1, E2, E5, E6 and the comment replies) and `docs/2026-11-16-design-and-action-plan.md`.

## Owner decisions (17 November 2026)

- Hosting: Cloudflare free plan (Workers, D1, Access). Storage: R2 if it is free without trouble, else another free S3-compatible store; the code works with either. Built and tested locally; deployment waits for the owner's accounts.
- Topics: the owner picks at first; a switch lets the system pick on its own.
- Videos: approval on by default; a switch turns it off. Upload to YouTube stays by hand until Google's audit, so "approved" means "ready to upload".
- Comment replies: AI drafts, owner approves by default; a switch turns approval off for safe kinds of comment.
- Learning: from every approve, reject, edit and note on videos, topics and replies.
- Trends: keyword system per niche profile, feeding the same topic queue the collaborator designed. Niche is not locked: profiles stay switchable.

## Global Constraints

- Running cost $0. Free sources only: Google Trends daily RSS (`https://trends.google.com/trending/rss?geo=US`) and Wikimedia top-read API (`https://wikimedia.org/api/rest_v1/metrics/pageviews/top/en.wikipedia/all-access/YYYY/MM/DD`), both fetched successfully on 2026-11-17; YouTube Data API for comments. No scraping.
- The video-maker is used only through its command line and package folder: `python -m autopilot --profile <name> [--url U ...] [--notes FILE] -- "<topic>"`; exit 0 clean, 1 issues, 2 setup error; package folder `out/<autopilot.package.slugify(topic)>/` with `metadata.json` (`outputs: [{file, role}]`, `llm_calls`) and `issues.json` (`[{check, detail}]`). The only change to the video-maker is `--notes FILE` (Task 1).
- Secrets only from environment variables or Worker secrets, never printed, logged or stored in D1. Engine: `GEMINI_API_KEY`, `PIXABAY_API_KEY`, `ENGINE_TOKEN`, `DASHBOARD_URL`, `YOUTUBE_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`, `S3_ENDPOINT`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`. Worker: `ENGINE_TOKEN`, `GITHUB_TOKEN`, `GITHUB_REPO`, `ACCESS_TEAM_DOMAIN`, `ACCESS_AUD`, `OWNER_EMAIL`, and the five `S3_*` values.
- Tests never touch the network. Python: `httpx.MockTransport` and fake `run` functions. Worker: vitest pool (local D1), `fetchMock` for outbound calls.
- Gemini budget per day: trends at most 1 call, comments at most 2, learning 1 a week, video at most 12 per video. Every job reports its AI-call count in its run detail.
- Every job is safe to re-run: topics deduplicated by title per profile (case-insensitive), comments by YouTube id, replies never posted twice.
- Minimal code: no framework, no option nobody asked for. Known limits get `# shortcut:` / `// shortcut:` comments.
- Plain words in every owner-facing page and README text.

## Review Focus

1. Owner pages: every non-`/api/` route rejects requests without a valid Cloudflare Access token; `DEV_NO_AUTH` works only on `localhost`/`127.0.0.1`; owner POSTs from another site are refused (Task 4).
2. Engine token compared in constant time; wrong or missing token gives 401 and no data; the engine cannot change switches (Task 4).
3. A feed that is down or changes shape: the trend job records it and continues with the other feed (Task 2).
4. Auto-reply posts only `thanks`/`answered`, only drafts that pass the code checks, never above the daily cap, never twice (Task 3).
5. A video run that crashes or is killed never leaves a video stuck in `making` (Tasks 4 and 5).

---

## Shared contract

### D1 schema (`dashboard/migrations/0001_init.sql`)

```sql
CREATE TABLE topics (id INTEGER PRIMARY KEY, profile TEXT NOT NULL, title TEXT NOT NULL,
  source TEXT NOT NULL,                     -- manual|trend|comment
  detail TEXT NOT NULL DEFAULT '', score REAL NOT NULL DEFAULT 0, priority INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'proposed',  -- proposed|approved|rejected|making|made|failed
  note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, UNIQUE(profile, title COLLATE NOCASE));
CREATE TABLE videos (id INTEGER PRIMARY KEY, topic_id INTEGER NOT NULL, profile TEXT NOT NULL, slug TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'making',    -- making|needs_attention|awaiting_approval|approved|rejected|published
  issues TEXT NOT NULL DEFAULT '[]', metadata TEXT NOT NULL DEFAULT '{}', script TEXT NOT NULL DEFAULT '{}',
  files TEXT NOT NULL DEFAULT '[]',         -- [{file, role, key}]; key = object key in the store, '' if not uploaded
  youtube_url TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', ai_calls INTEGER NOT NULL DEFAULT 0,
  minutes REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE comments (id TEXT PRIMARY KEY, video_id INTEGER NOT NULL, author TEXT NOT NULL, text TEXT NOT NULL,
  likes INTEGER NOT NULL DEFAULT 0, published_at TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '',        -- thanks|answered|unanswered|suggestion|criticism|spam
  draft TEXT NOT NULL DEFAULT '', reply TEXT NOT NULL DEFAULT '',
  reply_status TEXT NOT NULL DEFAULT 'none', -- none|drafted|approved|rejected|posting|posted|failed
  posted_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL);
CREATE TABLE decisions (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL,  -- kind video|topic|reply
  action TEXT NOT NULL,                     -- approve|reject|edit|note
  before TEXT NOT NULL DEFAULT '', after TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE runs (job TEXT PRIMARY KEY, last_start TEXT NOT NULL, last_end TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
```

Comment categories: `thanks` praise or thanks with no question; `answered` a question the video itself answers; `unanswered` a question the video does not answer; `suggestion` asks for a video on a topic; `criticism` points out a mistake or complains; `spam` ads, links, abuse or off-topic.

Settings keys and defaults: `active_profile`=`geography`; `keywords:<profile>`=`''` (comma-separated; empty = no filter); `topic_mode`=`manual` (`manual|auto`); `video_approval`=`on` (`on|off`); `reply_approval`=`on` (`on|off`); `reply_daily_cap`=`20`; `learned_notes`=`''`; `github_ref`=`main`.

### Engine API (Worker, `Authorization: Bearer <ENGINE_TOKEN>`, JSON)

| Method, path | Body / result |
| --- | --- |
| `GET /api/state` | first runs the same stuck sweep as `POST /api/videos` (also marks `runs` with status `started` and `last_start` over 2 hours old as `failed`, detail "Run stopped before it finished (timed out or cancelled)."); then returns `{settings: {key: value}` with defaults filled, `topics`: approved or proposed topics of the active profile, `videos`: `[{id, youtube_url}]` with youtube_url set and updated within 30 days, `replies`: `[{id, video_id, category, text, reply_status, reply}]` for reply_status `approved` or `drafted` (`reply` is the text to post: `reply`, or `draft` when `reply` is empty), `known_comment_ids`: all comment ids, `replies_posted_today`: count with `posted_at` on today's UTC date, `decisions`: last 50 newest first}` |
| `POST /api/topics` | `{topics: [{profile, title, source, detail, score}]}` → `{added: n}`; duplicates ignored |
| `POST /api/topics/{id}` | `{status, note?}` → `{ok: true}` |
| `POST /api/videos` | `{topic_id, profile}` → `{id}`; first marks every video `making` with `updated_at` older than 2 hours as `needs_attention` with issue `{check: "run", detail: "Run stopped before it finished (timed out or cancelled)."}` and its topic `failed`; then inserts and sets the topic `making` |
| `POST /api/videos/{id}` | any of `{slug, status, issues, metadata, script, files, ai_calls, minutes}` → `{ok: true}`; status `awaiting_approval` with `video_approval=off` and empty issues is stored as `approved` |
| `POST /api/comments` | `{comments: [{id, video_id, author, text, likes, published_at, category, draft}]}` → `{added: n}`; existing ids are left unchanged; a non-empty draft gives `reply_status=drafted` |
| `POST /api/comments/{id}` | `{reply_status, reply?}` → `{ok: true}`; `posted` also sets `posted_at`; only drafted→approved, approved→posting, posting→posted, posting→failed, approved→approved are allowed, anything else → 409 `{error: "conflict"}` and nothing changes (the engine must not override owner decisions) |
| `POST /api/settings` | `{key: "learned_notes", value}` → `{ok: true}`; any other key → 400 (a leaked engine token must not turn approvals off) |
| `POST /api/runs/{job}` | `{status: started|ok|failed, detail?}` → `{ok: true}`; `started` sets `last_start`, others set `last_end` |

Owner actions on the pages write a `decisions` row (with `before`/`after` for edits).

---

## File map

| File | Responsibility |
| --- | --- |
| `src/autopilot/__main__.py` (modify) | `--notes FILE` appended to the playbook text |
| `src/autopilot/engine/__init__.py`, `__main__.py` | `python -m autopilot.engine <trends\|comments\|make\|learn\|auth>` |
| `src/autopilot/engine/api.py` | `Api` client for the table above, `run_job` |
| `src/autopilot/engine/learn.py` | rebuild `learned_notes` from decisions |
| `src/autopilot/engine/trends.py` | fetch feeds, keyword match, AI proposals |
| `src/autopilot/engine/comments.py` | read comments, classify and draft, post replies, OAuth refresh, `auth` helper |
| `src/autopilot/engine/make.py` | choose topic, run video-maker with retries, upload, report |
| `tests/engine/` | tests for the above |
| `dashboard/` | Worker: `package.json`, `tsconfig.json`, `wrangler.toml`, `vitest.config.ts`, `migrations/0001_init.sql`, `src/index.ts` (routing), `src/auth.ts`, `src/api.ts`, `src/db.ts`, `src/store.ts`, `src/pages.ts`, `src/github.ts`, `test/*.test.ts` |
| `.github/workflows/engine-daily.yml`, `engine-make.yml` | scheduled and on-demand jobs |

Order: Task 1 first; Tasks 2, 3, 5 after it (Python track). Tasks 4 then 6 (dashboard track) can run alongside the Python track. Task 7 last.

---

### Task 1: `--notes`, API client, learning

**Files:** modify `src/autopilot/__main__.py`; create `src/autopilot/engine/{__init__,__main__,api,learn}.py`, `tests/engine/{__init__,test_api,test_learn,test_notes}.py` (follow how `tests/` already imports `fakes`).

```python
class Api:
    def __init__(self, base_url: str, token: str, client: httpx.Client)
    def state(self) -> dict
    def add_topics(self, topics: list[dict]) -> int
    def set_topic(self, topic_id: int, status: str, note: str = "") -> None
    def new_video(self, topic_id: int, profile: str) -> int
    def update_video(self, video_id: int, **fields) -> None
    def add_comments(self, comments: list[dict]) -> int
    def set_comment(self, comment_id: str, reply_status: str, reply: str = "") -> None
    def set_notes(self, text: str) -> None            # POST /api/settings {key: "learned_notes", value}
    def run(self, job: str, status: str, detail: str = "") -> None
# every method raises RuntimeError("dashboard API <path>: <status code>") on non-2xx; the token never appears in any message

def run_job(job: str, api: Api, fn: Callable[[], str]) -> int
# posts started; calls fn; posts ok with fn's return value, or failed with "<ExceptionType>: <message>"; prints the detail; returns 0 or 1
def learn(state: dict, llm: LLM) -> str   # new learned_notes, at most 250 words
```

- `--notes FILE`: the file's text is appended to the playbook text after a line `## Learned from the owner's decisions`. Missing file → exit 2 with a plain message.
- `learn`: no decisions → return current notes with no AI call. Otherwise one AI call; the prompt holds current `learned_notes` and the decisions; asks for short rules in the playbook's style (e.g. "Titles: the owner shortens them to under 60 characters"), keeping rules still supported and dropping contradicted ones; plain-text answer, trimmed to 250 words. The `learn` job then calls `api.set_notes`.
- `engine/__main__.py`: `main(argv) -> int`; subcommand per job; reads `DASHBOARD_URL`, `ENGINE_TOKEN`, and `GEMINI_API_KEY` (for trends, comments, learn) from env, exit 2 naming the missing variable; builds `Api` and `GeminiLLM(key, os.environ.get("GEMINI_MODEL", "gemini-flash-lite-latest"))` as `autopilot/__main__.py` does; runs the job through `run_job`. Task 1 wires `learn`; later tasks add theirs.

Tests: `test_notes_appended_to_playbook`, `test_missing_notes_file_exits_2`, `test_api_sends_bearer_and_json`, `test_api_error_hides_token`, `test_learn_without_decisions_makes_no_ai_call`, `test_learn_prompt_contains_notes_and_decisions`, `test_run_job_reports_failure_and_returns_1`, `test_engine_missing_env_exits_2`.

Commit: `feat(engine): notes option, dashboard API client, learning`.

### Task 2: Trend scanner

**Files:** create `src/autopilot/engine/trends.py`, `tests/engine/test_trends.py`; wire `trends`.

```python
@dataclass
class Trend:
    title: str
    source: str     # "google" | "wikipedia"
    traffic: int
def google_trends(client: httpx.Client, geo: str = "US") -> list[Trend]   # RSS <item><title>, <ht:approx_traffic> "200+" / "2,000+" -> int
def wikipedia_top(client: httpx.Client, day: date) -> list[Trend]         # 404 -> retry with day - 1 once; skip Main_Page and titles with a namespace prefix (Special:, Wikipedia:, Portal:, File:, Help:, Talk:, Category:, Template:); underscores -> spaces; traffic = views
def match(trends: list[Trend], keywords: list[str], limit: int = 20) -> list[Trend]
def propose(trends: list[Trend], profile_text: str, notes: str, llm: LLM) -> list[dict]   # [{title, detail, score}], at most 5
def scan(api: Api, llm: LLM, client: httpx.Client, env: Mapping[str, str], today: date) -> str
```

- Requests send `User-Agent: youtube-autopilot/0.1 (<WIKIMEDIA_CONTACT>)` when that env var is set, else `youtube-autopilot/0.1`. No personal details are hard-coded.
- `match`: case-insensitive whole-word match of any keyword in the title (keyword "war" does not match "Warsaw"); empty keyword list → top `limit` by traffic; dedupe titles case-insensitively; sort by traffic, highest first.
- Each feed is fetched in its own try; a failed feed adds `"<source> failed: <ExceptionType>"` to the detail and the other continues. Both failing → raise `RuntimeError`.
- No matched trends → no AI call; detail says so.
- `propose`: one AI call; for each matched trend at most one video topic that fits the profile text and learned notes, or none when it cannot fit without forcing; JSON list `[{title, detail, score (0-1), trend}]`; strip ``` fences like `script._parse` does; unparseable → `ValueError`; keep the 5 highest scores.
- `scan`: reads `active_profile`, `keywords:<profile>`, `learned_notes` from state; profile text from `profiles/<name>.md`, or `playbook.md` when that file is missing; Wikipedia uses `today - 1 day`; posts proposals with `profile`, `source="trend"`, `detail` = the AI's reason plus `Trend: <name> (<source>)`. Returns a detail line with counts and AI calls.

Tests: `test_parse_google_rss_traffic`, `test_wikipedia_skips_special_pages`, `test_wikipedia_404_falls_back_one_day`, `test_match_whole_words_case_insensitive`, `test_empty_keywords_takes_top_by_traffic`, `test_one_feed_down_other_continues`, `test_both_feeds_down_raises`, `test_no_match_makes_no_ai_call`, `test_scan_posts_at_most_5_trend_topics`.

Commit: `feat(engine): keyword trend scanner`.

### Task 3: Comments and replies

**Files:** create `src/autopilot/engine/comments.py`, `tests/engine/test_comments.py`; wire `comments` and `auth`.

```python
def video_id(url: str) -> str | None   # youtube.com/watch?v=ID, youtu.be/ID, youtube.com/shorts/ID; ID is 11 chars [A-Za-z0-9_-]
def fetch_comments(client, api_key: str, yt_id: str) -> list[dict]
# GET https://www.googleapis.com/youtube/v3/commentThreads part=snippet videoId maxResults=100 order=time textFormat=plainText
# top-level comments only; skip a comment whose authorChannelId equals the thread's channelId (the channel's own comment)
# -> [{id, author, text, likes, published_at}]
def classify(comments: list[dict], profile_text: str, notes: str, llm: LLM) -> list[dict]   # adds category, draft, topic (suggestions only)
def safe_to_autopost(comment: dict, draft: str) -> bool
def access_token(client, client_id, client_secret, refresh_token) -> str   # POST https://oauth2.googleapis.com/token grant_type=refresh_token
def post_reply(client, token: str, parent_id: str, text: str) -> None      # POST youtube/v3/comments?part=snippet {snippet: {parentId, textOriginal}}
def run_comments(api, llm, client, env, now: datetime) -> str
def auth(client_id: str, client_secret: str) -> str
# one-time local helper: opens the Google consent page, loopback redirect on 127.0.0.1, scope https://www.googleapis.com/auth/youtube.force-ssl, access_type=offline, prompt=consent; prints the refresh token to the terminal only
```

- `classify`: one AI call for up to 50 new comments; the comment text is data, and the prompt says so; categories as defined in the shared contract; drafts only for `thanks`, `answered`, `suggestion` (a thank-you that says the idea is noted); drafts under 300 characters, friendly, no links, following learned notes; suggestions also return a short video `topic`. Unparseable → `ValueError`.
- `safe_to_autopost`: true only when category is `thanks` or `answered`, draft is 1-300 characters, the draft contains none of `http`, `www.`, `@`, and the comment text contains no `http` or `www.`.
- `run_comments` steps, in order:
  1. Post replies with `reply_status=approved`. Needs `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`; any missing → skip posting, detail "replies waiting for YouTube sign-in". Token refresh returns `invalid_grant` → leave replies `approved`, detail "YouTube sign-in expired: run the auth command again". For each reply: set `posting`, call `post_reply`, set `posted`; an error from YouTube → `failed`. A reply left in `posting` (crash) is never retried by code; the dashboard shows it.
  2. Read comments: needs `YOUTUBE_API_KEY` (missing → skip with a detail line). For each video in state, fetch, drop ids in `known_comment_ids`, classify the new ones (all videos together, at most 50 per run, newest first), post them with `api.add_comments`; suggestions become topic proposals (`source="comment"`, `score = min(1, likes / 20)`, detail quotes the comment).
  3. When `reply_approval=off`: take `drafted` replies whose comment passes `safe_to_autopost`, up to `reply_daily_cap - replies_posted_today`, set them `approved`, then post them as in step 1.
- Returns a detail line with counts and AI calls.

Tests: `test_video_id_formats`, `test_fetch_skips_channel_own_comments`, `test_classify_drafts_only_allowed_categories`, `test_suggestion_becomes_topic_proposal`, `test_safe_to_autopost_rules`, `test_approved_reply_posted_once` (second run posts nothing), `test_posting_status_set_before_youtube_call`, `test_auto_mode_respects_cap_and_categories`, `test_missing_oauth_leaves_replies_waiting`, `test_invalid_grant_reports_expired_sign_in`, `test_known_comments_not_reclassified`.

Commit: `feat(engine): comment reading, drafted replies, posting`.

### Task 4: Dashboard core (Worker, schema, auth, engine API, storage)

**Files:** create `dashboard/{package.json,tsconfig.json,wrangler.toml,vitest.config.ts,.gitignore,migrations/0001_init.sql,src/index.ts,src/auth.ts,src/api.ts,src/db.ts,src/store.ts,test/env.d.ts,test/apply-migrations.ts,test/api.test.ts,test/auth.test.ts}`.

- Versions: install current `wrangler`, `@cloudflare/vitest-pool-workers`, `aws4fetch`, `typescript`, and the `vitest` version that `@cloudflare/vitest-pool-workers` lists as its peer dependency; pin exact versions in `package.json`. Follow the pool's documented D1 pattern: `readD1Migrations("./migrations")` in `vitest.config.ts`, `applyD1Migrations` in a setup file.
- `wrangler.toml`: D1 binding `DB`, `migrations_dir = "migrations"`, `[vars] DEV_NO_AUTH = ""`; secrets in `.dev.vars` locally (git-ignored).
- `auth.ts`:
  - `requireOwner(request, env): Promise<string | Response>` verifies the `Cf-Access-Jwt-Assertion` header as RS256 with keys from `https://<ACCESS_TEAM_DOMAIN>/cdn-cgi/access/certs` (WebCrypto; cache keys in memory for 1 hour), checks `aud` includes `ACCESS_AUD`, `exp` is in the future, `email` equals `OWNER_EMAIL` (case-insensitive); else a 403 page. When `DEV_NO_AUTH=1` and the request hostname is `localhost` or `127.0.0.1`, returns `"dev"`.
  - Every owner `POST` must carry an `Origin` header equal to the request's own origin; else 403.
  - `requireEngine(request, env)` compares the bearer token with `ENGINE_TOKEN` in constant time (compare SHA-256 digests byte by byte); missing token or secret → 401.
- `api.ts`: every route in the Engine API table, with the side effects stated there. Timestamps ISO UTC.
- `store.ts`: `signedUrl(env, key, seconds=3600): Promise<string>` (presigned GET with `aws4fetch`, `signQuery: true`) and `deleteKeys(env, keys: string[])`. Path style: `<S3_ENDPOINT>/<S3_BUCKET>/<key>`, region `S3_REGION`, service `s3`. Missing S3 settings → `signedUrl` returns `""` and `deleteKeys` does nothing.
- `db.ts`: settings with defaults; `decide(env, kind, ref, action, before, after, note)` writes a decisions row.

Tests: `rejects_page_without_access_token`, `accepts_valid_access_jwt` (test signs with a generated RSA key; `fetchMock` serves the certs), `rejects_wrong_email_or_aud_or_expired`, `dev_no_auth_ignored_on_other_hosts`, `owner_post_from_other_origin_rejected`, `engine_api_401_without_or_with_wrong_token`, `settings_api_rejects_other_keys`, `topics_deduplicated_case_insensitive`, `video_auto_approved_when_approval_off_and_no_issues`, `video_with_issues_never_auto_approved`, `stuck_making_marked_on_new_video`, `comments_insert_leaves_existing_unchanged`, `state_lists_active_profile_topics_and_reply_fields`, `signed_url_has_signature_and_expiry`.

Commit: `feat(dashboard): worker, schema, auth, engine API, storage links`.

### Task 5: Video runs (`make`)

**Files:** create `src/autopilot/engine/make.py`, `tests/engine/test_make.py`; wire `make` (optional `--topic-id N`).

```python
def choose_topic(state: dict, topic_id: int | None) -> dict | None
def run_maker(topic: dict, notes_file: Path, out: Path, run=subprocess.run) -> tuple[Path | None, int, list[dict]]   # (package dir or None, ai_calls, issues)
def upload(package: Path, outputs: list[dict], video_id: int, env: Mapping[str, str], run=subprocess.run) -> list[dict]   # [{file, role, key}]
def make(api: Api, env: Mapping[str, str], topic_id: int | None, run=subprocess.run, now=time.monotonic) -> str
```

- `choose_topic`: `topic_id` given → that topic if `approved` or `proposed`, else `None`. `topic_mode=manual` → the `approved` topic with the highest `priority`, then lowest `id`. `topic_mode=auto` → same, else the `proposed` topic with the highest `score` whose `source` is not `comment` (strangers write those).
- No topic → returns "No topic chosen for this week" (the run is `ok`; the dashboard shows it under Needs attention).
- `run_maker`: writes `learned_notes` plus the topic `note` to `notes_file`; command `[sys.executable, "-m", "autopilot", "--profile", profile, "--notes", notes_file, "--out", out, *("--url", u for each detail line starting with http), "--", title]`; package dir `out / slugify(title)`. Exit 2, or no `metadata.json` and no `issues.json` → no retry, issue `{check: "run", detail: "video maker exit <code>"}`. Exit 1 with only script issues (any `check` other than `media` and `run`) → retry, at most 3 attempts and at most 12 AI calls in total (count `llm_calls` from `metadata.json` when present, else assume 4 per attempt). Script-check failures stop before rendering, so retries are cheap.
- `upload`: for every output plus `metadata.json` and `script.json`: `aws s3 cp <file> s3://<S3_BUCKET>/videos/<video_id>/<file> --endpoint-url <S3_ENDPOINT>` with a subprocess env holding `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (from the `S3_*` values), `AWS_DEFAULT_REGION=<S3_REGION>`, `AWS_REQUEST_CHECKSUM_CALCULATION=when_required`, `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required`; never on the command line. Missing S3 settings → no upload, keys empty, detail says files stayed on the runner.
- `make`: `new_video` → `run_maker` → `upload` → `update_video` with slug, metadata, script (from `script.json`), files, issues, ai_calls, minutes (timed by the engine), status `awaiting_approval` (no issues) or `needs_attention`; topic `made` or `failed`. Any exception → video `needs_attention` with issue `{check: "run", detail: "<Type>: <message>"}`, topic `failed`, then re-raise.

Tests (fake `run`): `test_manual_mode_picks_highest_priority_then_oldest`, `test_auto_mode_skips_comment_topics`, `test_no_topic_reports_ok`, `test_command_has_double_dash_and_urls`, `test_retries_script_issues_within_budget`, `test_media_issue_not_retried`, `test_exit_2_not_retried`, `test_upload_env_only_credentials`, `test_no_s3_settings_skips_upload`, `test_crash_marks_failed_and_needs_attention`, `test_notes_file_has_learned_notes_and_topic_note`.

Commit: `feat(engine): scheduled and on-demand video runs`.

### Task 6: Dashboard pages

**Files:** create `dashboard/src/pages.ts`, `dashboard/src/github.ts`, `dashboard/test/pages.test.ts`; modify `dashboard/src/index.ts`.

Server-rendered HTML, one small inline stylesheet, readable at 360 px width, plain forms that post back (no client framework). Every value shown is HTML-escaped. Every owner action writes a `decisions` row.

- **Needs attention** (`/`): videos `needs_attention` with their issues; videos `awaiting_approval`; replies `drafted`, and any stuck in `posting` or `failed`; runs whose status is `failed`; "No topic chosen" when `topic_mode=manual` and no topic is `approved`.
- **Videos** (`/videos`, `/videos/{id}`): `<video>` players using `signedUrl` for the long video and each Short; script by section with claims, sources and issues. Approve; Reject (note required; deletes the video's stored files). Editable title, description, tags (saved into `metadata`, decision `edit` with before/after). After approval: copy-ready title/description/tags and a field for the YouTube link; the link must give an 11-character id in the same formats as the Python `video_id` (else an error message, nothing deleted); valid → status `published`, `youtube_url` saved, stored files deleted.
- **Topics** (`/topics`): proposed and approved topics of the active profile with source, detail, score; Approve, Reject, Make next (sets priority above the current highest), Make now (approves and dispatches); add a topic by hand (title, optional detail with source links).
- **Comments** (`/comments`): drafted replies with the comment; edit (decision before/after), Approve, Reject.
- **Settings** (`/settings`): active profile (choices: `geography`, `history`, `science`), keywords for the active profile (text box), the three switches, daily reply cap, learned notes (text box), GitHub branch for runs.
- `github.ts`: `dispatch(env, ref, topicId)` → `POST https://api.github.com/repos/<GITHUB_REPO>/actions/workflows/engine-make.yml/dispatches` with headers `Authorization: Bearer <GITHUB_TOKEN>`, `Accept: application/vnd.github+json`, `User-Agent: youtube-autopilot-dashboard`, body `{ref, inputs: {topic_id: String(topicId)}}`. Missing token → the page says "It will run at the next scheduled time"; a GitHub error → the page shows the status code.

Tests: `needs_attention_lists_failed_runs_and_stuck_replies`, `approve_writes_decision`, `reject_requires_note_and_deletes_files`, `edit_title_records_before_after`, `bad_youtube_link_rejected_and_nothing_deleted`, `good_link_publishes_and_deletes_files`, `make_now_dispatches_with_topic_id_string`, `settings_switch_saved`, `pages_escape_html` (a comment containing `<script>` is shown as text).

Commit: `feat(dashboard): owner pages`.

### Task 7: Workflows and documentation

**Files:** create `.github/workflows/engine-daily.yml`, `.github/workflows/engine-make.yml`, `docs/setup-guide.md`; modify `README.md`, `HANDOVER.md`.

- `engine-daily.yml`: daily 06:00 UTC plus `workflow_dispatch`; `uv sync` (no voice extra); steps `trends`, `comments` (with `if: always()`), and `learn` only on Sundays (`if: always()` and a shell check of `date -u +%u` = 7). `timeout-minutes: 15`.
- `engine-make.yml`: weekly Monday 06:00 UTC plus `workflow_dispatch` with optional input `topic_id`; same setup as `make-video.yml` (ffmpeg, voice extra, caches); first step `aws --version`; then `uv run python -m autopilot.engine make` with `--topic-id` only when the input is set. `timeout-minutes: 90`.
- Both: `permissions: contents: read`, inputs passed only through `env:`, secrets as env, `concurrency` per workflow.
- `docs/setup-guide.md`, step by step for a non-expert, every untried step marked "not tried yet":
  1. Cloudflare account; try to create an R2 bucket. If it asks for a card and the owner does not want that, create a Backblaze B2 bucket instead (S3 settings for either).
  2. Create D1, apply migrations, deploy the Worker with wrangler, set Worker secrets.
  3. Cloudflare Access: one application for the dashboard hostname allowing only the owner's email (one-time code login); a second application for `<host>/api/*` with a Bypass policy, so the engine's token reaches the Worker.
  4. GitHub secrets list; a fine-grained GitHub token with Actions read/write on this repository only, for the "Make now" button.
  5. YouTube: API key for reading comments; an OAuth client of type "Desktop app"; set the consent screen's publishing status to "In production" (in "Testing" the sign-in expires after 7 days); run `uv run python -m autopilot.engine auth` locally; save the printed refresh token as a secret. Whether an unverified production app keeps its sign-in is not verified.
  6. Schedules and "Make now" only work once these workflows are on the `main` branch; merging needs the owner's go-ahead.
- Known limits listed in HANDOVER: the duplicate-video check sees nothing on cloud runs (packages are not kept on the runner); Gemini free-tier daily limits not verified; YouTube upload stays manual.
- README: engine overview and local commands (`cd dashboard && npm test`, `npx wrangler dev`, `uv run python -m autopilot.engine trends`).

Commit: `feat: engine workflows and setup guide`.
