#!/bin/bash
set -e
cd /root/workspace/memory
cp /root/workspace/opswatch-oss/cli/memo.py memo.py
python3 - <<'PY'
p = "/root/workspace/memory/memo.py"
s = open(p, encoding="utf-8").read()
s = s.replace('SCHEMA = os.environ.get("MEMO_SCHEMA") or os.path.join(_HERE, "..", "sql", "facts.sql")',
              'SCHEMA = os.environ.get("MEMO_SCHEMA") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")')
s = s.replace('return os.path.join(home, ".opswatch", "facts.db")',
              'return os.path.join(os.path.dirname(os.path.abspath(__file__)), "memory.db")')
open(p, "w", encoding="utf-8").write(s)
PY
cp /root/workspace/opswatch-oss/sql/facts.sql schema.sql
chmod +x memo.py
python3 memo.py brief -n 3 | head -4
python3 - <<'PY'
import sqlite3
c = sqlite3.connect("/root/workspace/memory/memory.db")
print("thread 列", [r[1] for r in c.execute("pragma table_info(thread)")])
print("条数", c.execute("select count(*) from memory").fetchone()[0])
PY
cd /root/workspace/opswatch-oss
git add -A && git commit -q -m 'fix: 账本按库隔离、thread 补 tier 列；v0.2.2'
git checkout -q release-0.2
git checkout main -- cli/memo.py sql/facts.sql RELEASE.md README.md docs
git commit -q -m 'release: v0.2.2'
git tag -f -a v0.2.2 -m "v0.2.2：账本隔离、thread 迁移"
rm -rf dist && mkdir -p dist
git archive --format=zip --prefix=opswatch-oss-v0.2.2/ v0.2.2 -o dist/opswatch-oss-v0.2.2.zip
T=$(mktemp -d); cd $T && unzip -q /root/workspace/opswatch-oss/dist/opswatch-oss-v0.2.2.zip && cd opswatch-oss-v0.2.2
node test/smoke.mjs 2>&1 | tail -2
cd /root/workspace/opswatch-oss && git checkout -q main
cp dist/opswatch-oss-v0.2.2.zip /sdcard/Download/DSH-Go/源码/
git log --oneline -1
