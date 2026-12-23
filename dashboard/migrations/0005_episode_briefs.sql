-- New sitcom stories started from the dashboard: the owner's comments, and who started it.
ALTER TABLE episodes ADD COLUMN brief TEXT NOT NULL DEFAULT '';
ALTER TABLE episodes ADD COLUMN created_by TEXT NOT NULL DEFAULT '';
