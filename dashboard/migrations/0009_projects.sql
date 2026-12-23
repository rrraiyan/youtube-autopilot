-- Projects: every show becomes a project with its own YouTube channel and posting slots; Raiyan's explainers join as a
-- project of their own (his tables are unchanged; the project only links to his pages and holds channel and slots).
ALTER TABLE shows ADD COLUMN kind TEXT NOT NULL DEFAULT 'series';   -- series|explainers (campaign later)
ALTER TABLE shows ADD COLUMN youtube TEXT NOT NULL DEFAULT '';      -- the channel's name or @handle (connected in phase 4)
ALTER TABLE shows ADD COLUMN slots TEXT NOT NULL DEFAULT '[]';      -- [{"days":"daily","time":"13:00","type":"short"}], Dhaka time
ALTER TABLE shows ADD COLUMN settings_dirty INTEGER NOT NULL DEFAULT 0;
UPDATE shows SET slots = '[{"days":"daily","time":"13:00","type":"short"},{"days":"daily","time":"21:00","type":"short"},{"days":"fri","time":"20:00","type":"video"}]';
INSERT OR IGNORE INTO shows (slug, name, genre, language, premise, status, detail, created_by, created_at, updated_at, kind, slots)
VALUES ('explainers', 'Explainers', 'explainer', 'english', 'Raiyan''s explainer channel: research, script, pictures, video.', 'ready', '', 'migration',
  strftime('%Y-%m-%dT%H:%M:%fZ','now'), strftime('%Y-%m-%dT%H:%M:%fZ','now'), 'explainers', '[{"days":"daily","time":"18:00","type":"video"}]');
