-- Posting: an approved episode (n = 0) or Short (n >= 1) holds one posting slot of its project; the PC uploads it to YouTube.
CREATE TABLE posts (id INTEGER PRIMARY KEY, show TEXT NOT NULL, episode TEXT NOT NULL, n INTEGER NOT NULL, type TEXT NOT NULL,  -- short|video
  slot_at TEXT NOT NULL,                          -- UTC, when it goes public
  status TEXT NOT NULL DEFAULT 'scheduled',       -- scheduled|uploading|uploaded|failed
  youtube_id TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '',
  views INTEGER, likes INTEGER, comments INTEGER, minutes REAL, avg_pct REAL, subs INTEGER, stats_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE (episode, n), UNIQUE (show, slot_at));
ALTER TABLE shows ADD COLUMN yt_channel TEXT NOT NULL DEFAULT '';  -- the connected channel's name, sent by the PC
ALTER TABLE shows ADD COLUMN yt_problem TEXT NOT NULL DEFAULT '';
ALTER TABLE engine_status ADD COLUMN usage TEXT NOT NULL DEFAULT '[]';
