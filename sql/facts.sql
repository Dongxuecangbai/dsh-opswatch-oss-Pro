PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS subject (
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE,
  relation   TEXT,
  note       TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS memory (
  id         INTEGER PRIMARY KEY,
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL,
  kind       TEXT NOT NULL DEFAULT 'fact',   -- fact | pref | event | quote | lesson
  body       TEXT NOT NULL,
  weight     INTEGER NOT NULL DEFAULT 3,     -- 1 轻 .. 5 重
  source     TEXT,
  tags       TEXT,
  sensitivity_tier TEXT NOT NULL DEFAULT 'S0',  -- S0 普通 / S1 谨慎 / S2 高敏 / S3 凭证（S3 不入库）
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_memory_subject ON memory(subject_id);
CREATE INDEX IF NOT EXISTS idx_memory_kind    ON memory(kind, weight DESC);

CREATE TABLE IF NOT EXISTS account (
  id         INTEGER PRIMARY KEY,
  platform   TEXT NOT NULL,
  handle     TEXT,
  name       TEXT,
  note       TEXT,
  subject_id INTEGER REFERENCES subject(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS thread (
  id         INTEGER PRIMARY KEY,
  title      TEXT NOT NULL,
  status     TEXT NOT NULL DEFAULT 'open',   -- open | done | dropped
  detail     TEXT,
  due_at     TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  closed_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_thread_status ON thread(status, due_at);
