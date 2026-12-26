-- What happened to an episode, show or explainer, step by step, with the notes people leave and the automatic answers.
CREATE TABLE activity (id INTEGER PRIMARY KEY, ref TEXT NOT NULL,  -- e:<episode>, s:<show>, t:<explainer topic>
  kind TEXT NOT NULL,                                              -- step|comment|reply
  author TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '', text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX activity_ref ON activity (ref, id);
-- Any number of YouTube channels, each connected on Google's own page. A show posts to one channel; shows may share one.
CREATE TABLE channels (id TEXT PRIMARY KEY,  -- YouTube's own channel id
  title TEXT NOT NULL, handle TEXT NOT NULL DEFAULT '', token TEXT NOT NULL,  -- the permission to post, encrypted (see src/channels.ts)
  problem TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
ALTER TABLE shows ADD COLUMN channel TEXT NOT NULL DEFAULT '';  -- channels.id, or empty
-- Whose Claude does the work: '' is the owner's engine, 'invite:<name>' that person's own. A teammate's own engine signs in
-- with its own key (only the key's hash is kept) and is given only that person's work.
ALTER TABLE episodes ADD COLUMN run_by TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN run_by TEXT NOT NULL DEFAULT '';
ALTER TABLE shows ADD COLUMN ideas_by TEXT NOT NULL DEFAULT '';
ALTER TABLE invites ADD COLUMN engine_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE invites ADD COLUMN engine_seen TEXT NOT NULL DEFAULT '';
