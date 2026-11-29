#!/bin/bash
REPO=/root/workspace/opswatch-oss
M="python3 $REPO/cli/memo.py"
export HOME=$(mktemp -d); mkdir -p $HOME/.opswatch
export MEMO_DB=$HOME/.opswatch/facts.db
python3 - "$MEMO_DB" "$REPO/sql/facts.sql" <<'PY'
import sqlite3, sys, random, re, unicodedata
db, schema = sys.argv[1], sys.argv[2]
c = sqlite3.connect(db); c.executescript(open(schema, encoding="utf-8").read())
topics = ["调试","部署","游戏","字幕","硬件","记忆","靶场","APP","网络","安全"]
rows=[]
for i in range(100000):
    b=f"第{i}条记录关于{random.choice(topics)}"
    rows.append((f"when:{random.choice(topics)}", random.choice(["fact","pref","event"]), b, random.randint(1,5), re.sub(r"\s+","",unicodedata.normalize("NFKC",b).lower())))
c.executemany("insert into memory(kind,body,weight,tags,body_norm,created_at) values(?,?,?,?,?,datetime('now','localtime'))", rows)
c.commit()
PY
t(){ s=$(date +%s%N); "$@" >/dev/null 2>&1; e=$(date +%s%N); echo $(( (e-s)/1000000 )); }
echo "10 万条，第二次运行（已建索引）："
for cmd in "search 调试 -n 10" "recall 安全 -n 8" "brief -n 15" "stats" "add 增量 -k fact" "list -n 5" "retag"; do
  echo "  $cmd -> $(t $M $cmd) ms"
done
