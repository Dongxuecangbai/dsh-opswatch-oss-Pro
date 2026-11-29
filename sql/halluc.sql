-- 幻觉模式库：模型常见的"编造形态"，抽象成可复查的模式，不含任何具体案例内容
CREATE TABLE IF NOT EXISTS hallucination (
  id         INTEGER PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE,   -- 模式名（唯一，种子按它幂等）
  symptom    TEXT NOT NULL,          -- 现象：什么情况下容易触发
  detect     TEXT NOT NULL,          -- 怎么判：看什么信号
  fix        TEXT NOT NULL,          -- 怎么修：改成什么样
  severity   INTEGER NOT NULL DEFAULT 3,  -- 1 轻 .. 5 重
  tags       TEXT,
  builtin    INTEGER NOT NULL DEFAULT 1,  -- 1 内置种子，0 用户自建
  hits       INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_halluc_sev ON hallucination(severity DESC, id);
