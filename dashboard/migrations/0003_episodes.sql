-- Sitcom episodes (added alongside the explainer tables; none of those change).
CREATE TABLE episodes (id TEXT PRIMARY KEY,       -- the run's folder name, e.g. ep01-v4
  series TEXT NOT NULL DEFAULT '', title TEXT NOT NULL DEFAULT '', episode_file TEXT NOT NULL DEFAULT '',
  stage TEXT NOT NULL DEFAULT 'script',           -- script|logic|voices|render|done
  status TEXT NOT NULL DEFAULT 'running',         -- running|waiting|stopped|failed|awaiting_approval|approved|rejected
  detail TEXT NOT NULL DEFAULT '', log TEXT NOT NULL DEFAULT '', logic_report TEXT NOT NULL DEFAULT '',
  video_url TEXT NOT NULL DEFAULT '', rerun INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
