-- Wrong password guesses (time only), for the optional password sign-in's lockout.
CREATE TABLE login_failures (at INTEGER NOT NULL);
CREATE INDEX login_failures_at ON login_failures (at);
