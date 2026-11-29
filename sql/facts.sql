PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
  k TEXT PRIMARY KEY,
  v TEXT
);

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
  body_norm  TEXT,                          -- 去重键：全角归一 + 去空白 + 小写
  sensitivity_tier TEXT NOT NULL DEFAULT 'S0',  -- S0 普通 / S1 谨慎 / S2 高敏 / S3 凭证（S3 不入库）
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  updated_at TEXT,
  half_life_days INTEGER NOT NULL DEFAULT 180   -- 半衰期（天）：有效权重 = weight × 0.5^(龄期/半衰期)
);
CREATE INDEX IF NOT EXISTS idx_memory_subject ON memory(subject_id);
CREATE INDEX IF NOT EXISTS idx_memory_kind    ON memory(kind, weight DESC);

-- 去重唯一索引由 cli/memo.py 在合并完历史重复后建立（表达式索引避开 NULL 不相等）

CREATE TABLE IF NOT EXISTS evidence (
  id         INTEGER PRIMARY KEY,
  memory_id  INTEGER REFERENCES memory(id) ON DELETE CASCADE,
  source     TEXT,
  quote      TEXT,
  confidence INTEGER NOT NULL DEFAULT 3,     -- 1 虚 .. 5 硬
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_evidence_memory ON evidence(memory_id);

CREATE TABLE IF NOT EXISTS regress (
  id         INTEGER PRIMARY KEY,
  question   TEXT NOT NULL,
  wrong      TEXT,
  right      TEXT,
  memory_id  INTEGER REFERENCES memory(id) ON DELETE SET NULL,
  status     TEXT NOT NULL DEFAULT 'open',   -- open | fixed
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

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
  sensitivity_tier TEXT NOT NULL DEFAULT 'S0',
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  closed_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_thread_status ON thread(status, due_at);

INSERT OR IGNORE INTO meta(k,v) VALUES('app','opswatch-facts');
