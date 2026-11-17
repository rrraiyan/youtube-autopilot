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
