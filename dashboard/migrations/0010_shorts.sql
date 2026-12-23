-- Shorts cut from an episode, each with its own texts, a small preview copy to watch here, and its own approval.
CREATE TABLE shorts (episode TEXT NOT NULL, n INTEGER NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '', headline TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', seconds REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'awaiting_approval',  -- awaiting_approval|approved|rejected
  stamp TEXT NOT NULL DEFAULT '', file TEXT NOT NULL DEFAULT '', cover TEXT NOT NULL DEFAULT '', preview BLOB,
  updated_at TEXT NOT NULL, PRIMARY KEY (episode, n));
ALTER TABLE episodes ADD COLUMN post_title TEXT NOT NULL DEFAULT '';
ALTER TABLE episodes ADD COLUMN post_description TEXT NOT NULL DEFAULT '';
ALTER TABLE episodes ADD COLUMN post_tags TEXT NOT NULL DEFAULT '';
