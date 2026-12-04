-- SQLite schema of the tutor. Only storage/db.py runs SQL.
-- Privacy: no recording and no transcript of the child is stored, only results; the one exception is the sentence
-- that raised an alert (kept 30 days, see the alerts table).

CREATE TABLE IF NOT EXISTS questions (
    id          INTEGER PRIMARY KEY,
    subject     TEXT    NOT NULL CHECK (subject IN ('math', 'reading', 'science')),
    level       INTEGER NOT NULL CHECK (level BETWEEN 1 AND 5),
    kind        TEXT    NOT NULL CHECK (kind IN ('number', 'word')),
    text        TEXT    NOT NULL UNIQUE,
    answers     TEXT    NOT NULL,  -- JSON list of accepted answers
    hint        TEXT    NOT NULL,
    explanation TEXT    NOT NULL   -- spoken when the answer is revealed
);

CREATE TABLE IF NOT EXISTS children (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

-- The child's level (Elo rating) in each subject.
CREATE TABLE IF NOT EXISTS ratings (
    child_id INTEGER NOT NULL REFERENCES children (id),
    subject  TEXT    NOT NULL,
    rating   REAL    NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (child_id, subject)
);

-- One row per finished question. score: 1 = right first time, 0.5 = right with a hint, 0 = wrong.
CREATE TABLE IF NOT EXISTS attempts (
    id           INTEGER PRIMARY KEY,
    child_id     INTEGER NOT NULL REFERENCES children (id),
    question_id  INTEGER NOT NULL REFERENCES questions (id),
    asked_at     TEXT    NOT NULL,
    score        REAL    NOT NULL,
    tries        INTEGER NOT NULL,
    rating_after REAL    NOT NULL
);

-- Things a parent should know about (a worrying sentence was said): the category, the time, the child's sentence and
-- the doll's answer. Deleted after 30 days (storage/db.py), or sooner by the parent. Ordinary talk is never stored.
CREATE TABLE IF NOT EXISTS alerts (
    id       INTEGER PRIMARY KEY,
    child_id INTEGER NOT NULL REFERENCES children (id),
    at       TEXT    NOT NULL,
    kind     TEXT    NOT NULL,
    said     TEXT    NOT NULL DEFAULT '',
    reply    TEXT    NOT NULL DEFAULT ''
);

-- What the parent chose (subjects, weights, daily limit), as JSON, one row per child.
CREATE TABLE IF NOT EXISTS settings (
    child_id INTEGER PRIMARY KEY REFERENCES children (id),
    json     TEXT    NOT NULL
);

-- One row per time the doll was woken up. Time spent = last_seen_at - started_at (no audio, no words).
CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY,
    child_id     INTEGER NOT NULL REFERENCES children (id),
    started_at   TEXT    NOT NULL,
    last_seen_at TEXT    NOT NULL,
    questions    INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS attempts_by_child ON attempts (child_id, id);

-- Phones paired with the server. Only a hash of each phone's token is kept, so a copy of the database does not give access.
CREATE TABLE IF NOT EXISTS parent_devices (
    id           INTEGER PRIMARY KEY,
    name         TEXT    NOT NULL,
    token_hash   TEXT    NOT NULL UNIQUE,
    created_at   TEXT    NOT NULL,
    last_seen_at TEXT    NOT NULL
);
