-- Shows (one per series folder on the engine side) and small preview pictures of their characters and places.
CREATE TABLE shows (slug TEXT PRIMARY KEY, name TEXT NOT NULL, genre TEXT NOT NULL, language TEXT NOT NULL DEFAULT 'bangla',
  premise TEXT NOT NULL DEFAULT '', characters TEXT NOT NULL DEFAULT '', look TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued',          -- queued|building|painting|ready|failed
  detail TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE show_media (show TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL, data TEXT NOT NULL,
  updated_at TEXT NOT NULL, PRIMARY KEY (show, kind, name));  -- kind character|place; data: data:image/jpeg;base64,...
