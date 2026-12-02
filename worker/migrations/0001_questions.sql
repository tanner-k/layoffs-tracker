-- Logged visitor questions. No IP address, no contact details; rows older than 365 days are
-- deleted daily by the Worker's scheduled handler.
CREATE TABLE questions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  asked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  question TEXT NOT NULL CHECK (length(question) BETWEEN 1 AND 300),
  top_report TEXT,
  score REAL,
  shown INTEGER NOT NULL CHECK (shown IN (0, 1))
);
CREATE INDEX questions_asked_at ON questions (asked_at);
