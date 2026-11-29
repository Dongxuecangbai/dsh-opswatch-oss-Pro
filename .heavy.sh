#!/bin/bash
REPO=/root/workspace/opswatch-oss
M="python3 $REPO/cli/memo.py"
export HOME=$(mktemp -d); mkdir -p $HOME/.opswatch
export MEMO_DB=$HOME/.opswatch/facts.db OPS_DB=$HOME/.opswatch/ops.db
pass=0; fail=0
ok(){ echo "PASS $1"; pass=$((pass+1)); }
bad(){ echo "FAIL $1 — $2"; fail=$((fail+1)); }
t(){ s=$(date +%s%N); "$@" >/dev/null 2>&1; e=$(date +%s%N); echo $(( (e-s)/1000000 )); }

echo "=== 1. 灌 10 万条 ==="
python3 - "$MEMO_DB" "$REPO/sql/facts.sql" <<'PY'
import sqlite3, sys, random, re, unicodedata, time
db, schema = sys.argv[1], sys.argv[2]
c = sqlite3.connect(db); c.executescript(open(schema, encoding="utf-8").read())
t0 = time.time()
rows = []
topics = ["调试","部署","游戏","字幕","硬件","记忆","靶场","APP","网络","安全"]
for i in range(100000):
    b = f"第{i}条记录关于{random.choice(topics)}，细节{i*13%991}"
    norm = re.sub(r"\s+", "", unicodedata.normalize("NFKC", b).lower())
    rows.append((f"when:{random.choice(topics)}", random.choice(["fact","pref","event","lesson","quote"]),
                 b, random.randint(1,5), norm))
c.executemany("insert into memory(kind,body,weight,tags,body_norm,created_at) values(?,?,?,?,?,datetime('now','localtime'))", rows)
c.commit()
print(f"  灌入 {c.execute('select count(*) from memory').fetchone()[0]} 条，{time.time()-t0:.1f}s")
PY

echo
echo "=== 2. 混合负载 36 次（含冷启动） ==="
tot=0; n=0; mx=0
for i in $(seq 1 6); do
  for cmd in "search 调试 -n 10" "recall 安全 -n 8" "brief -n 15" "stats" "add 压测新增$i -k fact" "list -n 5"; do
    ms=$(t $M $cmd); tot=$((tot+ms)); n=$((n+1)); [ $ms -gt $mx ] && mx=$ms
  done
done
echo "  次数 $n，平均 $((tot/n)) ms，最慢 $mx ms"
[ $((tot/n)) -lt 2000 ] && ok "平均延迟 < 2s" || bad "平均延迟过高" "$((tot/n))ms"

echo
echo "=== 3. 200 并发写 ==="
errf=$HOME/err.log
for i in $(seq 1 200); do ($M add "并发$i" -k fact >/dev/null 2>>$errf) & done
wait
errs=$(wc -l < $errf 2>/dev/null || echo 0)
cnt=$(python3 -c "
import sqlite3;print(sqlite3.connect('$MEMO_DB').execute(\"select count(*) from memory where body like '并发%'\").fetchone()[0])")
echo "  错误 $errs，入库 $cnt/200"
[ "$errs" = "0" ] && [ "$cnt" = "200" ] && ok "200 并发零错全入库" || bad "并发有损" "err=$errs cnt=$cnt"

echo
echo "=== 4. 去重风暴：100 个进程写同一句 ==="
for i in $(seq 1 100); do ($M add "同一句话一百遍" -k fact >/dev/null 2>&1) & done
wait
dup=$(python3 -c "
import sqlite3;print(sqlite3.connect('$MEMO_DB').execute(\"select count(*) from memory where body='同一句话一百遍'\").fetchone()[0])")
echo "  库里 $dup 条"
[ "$dup" = "1" ] && ok "去重原子性" || bad "去重失效" "$dup 条"

echo
echo "=== 5. 写入中途 kill -9 ==="
for i in $(seq 1 60); do ($M add "断电$i" -k fact >/dev/null 2>&1) & done
sleep 0.4; pkill -9 -f "memo.py add" 2>/dev/null; wait 2>/dev/null
out=$($M stats 2>&1 | head -1)
echo "  $out"
echo "$out" | grep -q "记忆" && ok "断电后可读" || bad "断电后不可读" "$out"

echo
echo "=== 6. 库损坏 → 账本 → replay ==="
COR=$HOME/broken.db; head -c 6000 /dev/urandom > $COR
MEMO_DB=$COR $M add "坏库也要记" -k fact >/dev/null 2>&1; rc=$?
[ -f "$COR.journal.jsonl" ] && [ $rc -eq 0 ] && ok "坏库落账本" || bad "坏库丢条" "rc=$rc"
MEMO_DB=$COR $M list -n 2 2>/dev/null | grep -q "坏库也要记" && ok "坏库可读账本" || bad "账本读不出" ""
rm -f $COR
MEMO_DB=$COR $M replay 2>&1 | grep -q "收回来" && ok "replay 回收" || bad "replay 失败" ""

echo
echo "=== 7. 备份往返 ==="
$M backup >/dev/null 2>&1
B=$(ls -t $HOME/.opswatch/backup/*.db | head -1)
a=$(python3 -c "import sqlite3;print(sqlite3.connect('$MEMO_DB').execute('select count(*) from memory').fetchone()[0])")
b=$(python3 -c "import sqlite3;print(sqlite3.connect('$B').execute('select count(*) from memory').fetchone()[0])")
[ "$a" = "$b" ] && ok "备份条数一致 ($a)" || bad "备份不一致" "$a vs $b"

echo
echo "=== 8. 旧版库迁移 ==="
OLD=$HOME/old.db
python3 - "$OLD" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
c.execute("create table memory(id integer primary key, kind text, body text, weight int, tags text, source text, created_at text)")
for i in range(300):
    c.execute("insert into memory(kind,body,weight,tags) values('fact',?,3,?)", (f"老数据{i}", "when:旧"))
c.commit()
PY
MEMO_DB=$OLD $M stats >/dev/null 2>&1 && ok "旧库迁移可读" || bad "旧库迁移失败" ""
nv=$(python3 -c "import sqlite3;print(sqlite3.connect('$OLD').execute('pragma user_version').fetchone()[0])")
nc=$(python3 -c "import sqlite3;print(sqlite3.connect('$OLD').execute('select count(*) from memory').fetchone()[0])")
[ "$nv" = "3" ] && [ "$nc" = "300" ] && ok "版本升到 v3 且 300 条不丢" || bad "迁移有损" "v=$nv n=$nc"

echo
echo "=== 9. 归档边界 ==="
MEMO_DB=$OLD $M archive --days 180 >/dev/null 2>&1
nc2=$(python3 -c "import sqlite3;print(sqlite3.connect('$OLD').execute('select count(*) from memory').fetchone()[0])")
[ "$nc2" = "300" ] && ok "无时间戳不误删" || bad "归档误删" "$nc2"

echo
echo "RESULT pass=$pass fail=$fail"
