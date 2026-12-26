-- What each person has used today of the free services. Shows report the day's total; every explainer run reports its own.
CREATE TABLE allowance (person TEXT NOT NULL,  -- '' is the owner, 'invite:<name>' a teammate
  source TEXT NOT NULL,                        -- shows, or run:<video number>
  usage TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (person, source));
