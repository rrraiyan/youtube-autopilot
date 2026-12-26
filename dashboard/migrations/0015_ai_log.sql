-- The full log of a video: every AI call, every switch to another AI, every step done by ordinary code.
CREATE TABLE ai_log (id INTEGER PRIMARY KEY AUTOINCREMENT,
  uid TEXT NOT NULL UNIQUE,        -- given by the engine, so an entry sent twice is kept once
  ref TEXT NOT NULL,               -- e:<episode>, s:<show>, t:<explainer topic>
  at TEXT NOT NULL,
  kind TEXT NOT NULL,              -- ai, switch, note, work, step
  step TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '',
  provider TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', was TEXT NOT NULL DEFAULT '',
  seconds REAL, ok INTEGER,        -- ok: 1 worked, 0 failed, empty while the AI is still at work
  note TEXT NOT NULL DEFAULT '', kept INTEGER NOT NULL DEFAULT 1,  -- kept: 0 once the long texts were cleared
  error TEXT NOT NULL DEFAULT '', asked TEXT NOT NULL DEFAULT '', answered TEXT NOT NULL DEFAULT '');
CREATE INDEX ai_log_ref ON ai_log (ref, at);
CREATE INDEX ai_log_at ON ai_log (at);
CREATE INDEX ai_log_kept ON ai_log (kept, at);

-- Which AI does which step, for the work of one person. No row: today's setup (ais.ts).
CREATE TABLE ai_choices (person TEXT NOT NULL,  -- '' is the owner, 'invite:<name>' a teammate
  job TEXT NOT NULL, ai TEXT NOT NULL, changed_at TEXT NOT NULL, PRIMARY KEY (person, job));

-- Who asked for an explainer: '' the owner, 'invite:<name>' a teammate, empty when unknown. The owner's Claude is only used for the owner's.
ALTER TABLE topics ADD COLUMN asked_by TEXT;
