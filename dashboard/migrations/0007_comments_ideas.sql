-- Comments on episodes from anyone signed in, and next-episode ideas suggested for each show.
CREATE TABLE episode_comments (id INTEGER PRIMARY KEY, episode TEXT NOT NULL, author TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX episode_comments_episode ON episode_comments (episode);
CREATE TABLE show_ideas (id INTEGER PRIMARY KEY, show TEXT NOT NULL, title TEXT NOT NULL, pitch TEXT NOT NULL, why TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'new',  -- new|used|dismissed
  created_at TEXT NOT NULL);
ALTER TABLE shows ADD COLUMN ideas_wanted INTEGER NOT NULL DEFAULT 0;
ALTER TABLE shows ADD COLUMN ideas_at TEXT NOT NULL DEFAULT '';
