-- Continue (resume a stopped run where it stopped) and the PC's heartbeat, so the dashboard can tell when the PC is off.
ALTER TABLE episodes ADD COLUMN resume INTEGER NOT NULL DEFAULT 0;
CREATE TABLE engine_status (id INTEGER PRIMARY KEY CHECK (id = 1), seen_at TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
