#!/usr/bin/env python3
"""facts 记忆库 - SQLite 小工具
用法:
  memo.py add "内容" [-k fact|pref|event|quote|lesson] [-w 1-5] [-t 标签] [-s 来源]
  memo.py search 关键词
  memo.py list [-n 20] [-k kind]
  memo.py forget ID
  memo.py thread "待办" [-d 细节] [--due 2026-12-01]
  memo.py done ID
  memo.py threads
  memo.py subjects
  memo.py stats
"""
import argparse, os, sqlite3, sys, textwrap

os.makedirs(os.path.join(os.path.expanduser('~'), '.opswatch'), exist_ok=True)

_HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("MEMO_DB", os.path.join(os.path.expanduser("~"), ".opswatch", "facts.db"))
SCHEMA = os.environ.get("MEMO_SCHEMA", os.path.join(_HERE, "..", "sql", "facts.sql"))


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    with open(SCHEMA, "r", encoding="utf-8") as f:
        c.executescript(f.read())
    return c


def short(s, n=90):
    s = (s or "").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def cmd_add(a):
    c = conn()
    with c:
        cur = c.execute(
            "INSERT INTO memory(kind, body, weight, tags, source) VALUES(?,?,?,?,?)",
            (a.kind, a.text, a.weight, a.tags, a.source),
        )
        print(f"记下了 #{cur.lastrowid} [{a.kind}] {short(a.text)}")


def cmd_search(a):
    c = conn()
    like = f"%{a.keyword}%"
    rows = c.execute(
        "SELECT * FROM memory WHERE body LIKE ? OR tags LIKE ? ORDER BY weight DESC, id DESC LIMIT ?",
        (like, like, a.n),
    ).fetchall()
    if not rows:
        print("没找到。")
        return
    for r in rows:
        print(f"#{r['id']} [{r['kind']}]w{r['weight']} {short(r['body'])}")


def cmd_list(a):
    c = conn()
    if a.kind:
        rows = c.execute(
            "SELECT * FROM memory WHERE kind=? ORDER BY weight DESC, id DESC LIMIT ?", (a.kind, a.n)
        ).fetchall()
    else:
        rows = c.execute("SELECT * FROM memory ORDER BY id DESC LIMIT ?", (a.n,)).fetchall()
    for r in rows:
        tags = f" ({r['tags']})" if r["tags"] else ""
        print(f"#{r['id']} [{r['kind']}]w{r['weight']}{tags} {short(r['body'], 70)}")


def cmd_forget(a):
    c = conn()
    with c:
        n = c.execute("DELETE FROM memory WHERE id=?", (a.id,)).rowcount
    print("删了一条。" if n else "没这条。")


def cmd_thread(a):
    c = conn()
    with c:
        cur = c.execute(
            "INSERT INTO thread(title, detail, due_at) VALUES(?,?,?)", (a.title, a.detail, a.due)
        )
    print(f"挂着 #{cur.lastrowid} {a.title}")


def cmd_done(a):
    c = conn()
    with c:
        n = c.execute(
            "UPDATE thread SET status='done', closed_at=datetime('now','localtime') WHERE id=? AND status='open'",
            (a.id,),
        ).rowcount
    print("这条结了。" if n else "没有这个号的待办。")


def cmd_threads(a):
    c = conn()
    rows = c.execute(
        "SELECT * FROM thread WHERE status='open' ORDER BY COALESCE(due_at,'9999'), id"
    ).fetchall()
    if not rows:
        print("手上没挂着事。")
        return
    for r in rows:
        due = f" 到期 {r['due_at']}" if r["due_at"] else ""
        print(f"#{r['id']} {r['title']}{due}")
        if r["detail"]:
            print("   " + short(r["detail"], 80))


def cmd_subjects(a):
    c = conn()
    rows = c.execute(
        """SELECT s.id, s.name, s.relation, COUNT(m.id) n FROM subject s
           LEFT JOIN memory m ON m.subject_id = s.id GROUP BY s.id ORDER BY s.id"""
    ).fetchall()
    for r in rows:
        rel = f" ({r['relation']})" if r["relation"] else ""
        print(f"#{r['id']} {r['name']}{rel} - {r['n']} 条")


def cmd_stats(a):
    c = conn()
    kinds = c.execute("SELECT kind, COUNT(*) n FROM memory GROUP BY kind ORDER BY n DESC").fetchall()
    total = c.execute("SELECT COUNT(*) n FROM memory").fetchone()["n"]
    open_t = c.execute("SELECT COUNT(*) n FROM thread WHERE status='open'").fetchone()["n"]
    print(f"记忆 {total} 条 / 待办 {open_t} 条")
    for r in kinds:
        print(f"  {r['kind']}: {r['n']}")



def cmd_brief(a):
    """开机扫一眼用的紧凑摘要：重点记忆 + 挂着的事"""
    c = conn()
    rows = c.execute(
        "SELECT kind, body, weight FROM memory WHERE weight >= ? ORDER BY weight DESC, id DESC LIMIT ?",
        (a.weight, a.n),
    ).fetchall()
    print("【重点】")
    for r in rows:
        print(f"- [{r['kind']}] {r['body']}")
    ts = c.execute("SELECT title, due_at FROM thread WHERE status='open' ORDER BY id").fetchall()
    if ts:
        print("【挂着】")
        for t in ts:
            print(f"- {t['title']}" + (f" （{t['due_at']} 到期）" if t["due_at"] else ""))


def cmd_evidence(a):
    c = conn()
    with c:
        cur = c.execute(
            "INSERT INTO evidence(memory_id, source, quote, confidence) VALUES(?,?,?,?)",
            (a.memory, a.source, a.quote, a.confidence),
        )
    print(f"挂了出处 evidence#{cur.lastrowid} -> memory#{a.memory}")


def cmd_regress(a):
    c = conn()
    with c:
        cur = c.execute(
            "INSERT INTO regress(question, wrong, right, memory_id) VALUES(?,?,?,?)",
            (a.question, a.wrong, a.right, a.memory),
        )
    print(f"错题 #{cur.lastrowid} 记下了")


def cmd_fixed(a):
    c = conn()
    with c:
        n = c.execute("UPDATE regress SET status='fixed' WHERE id=?", (a.id,)).rowcount
    print("这条算稳了。" if n else "没这个号。")


def cmd_audit(a):
    c = conn()
    bare = c.execute(
        """SELECT m.id, m.kind, m.weight, m.body FROM memory m
           LEFT JOIN evidence e ON e.memory_id = m.id
           WHERE e.id IS NULL AND m.weight >= ?
           ORDER BY m.weight DESC, m.id""",
        (a.weight,),
    ).fetchall()
    low = c.execute(
        """SELECT m.id, MIN(e.confidence) cf FROM memory m JOIN evidence e ON e.memory_id = m.id
           GROUP BY m.id HAVING cf < ?""",
        (a.minconf,),
    ).fetchall()
    ot = c.execute("SELECT id, question FROM regress WHERE status='open'").fetchall()
    print(f"没出处的重点事实：{len(bare)} 条")
    for r in bare:
        print(f"  #{r['id']} [{r['kind']}]w{r['weight']} {r['body'][:38]}")
    if low:
        print("出处底气不足的：", ", ".join(f"#{x['id']}" for x in low))
    if ot:
        print("还没修的错题：")
        for x in ot:
            print(f"  #{x['id']} {x['question'][:40]}")

p = argparse.ArgumentParser(prog="memo")
sub = p.add_subparsers(dest="cmd", required=True)

s = sub.add_parser("add", help="记一条")
s.add_argument("text")
s.add_argument("-k", "--kind", default="fact", choices=["fact", "pref", "event", "quote", "lesson"])
s.add_argument("-w", "--weight", type=int, default=3, choices=range(1, 6))
s.add_argument("-t", "--tags")
s.add_argument("-s", "--source")
s.set_defaults(func=cmd_add)

s = sub.add_parser("search", help="搜")
s.add_argument("keyword")
s.add_argument("-n", type=int, default=10)
s.set_defaults(func=cmd_search)

s = sub.add_parser("list", help="列最近的")
s.add_argument("-n", type=int, default=20)
s.add_argument("-k", "--kind")
s.set_defaults(func=cmd_list)

s = sub.add_parser("forget", help="删一条")
s.add_argument("id", type=int)
s.set_defaults(func=cmd_forget)

s = sub.add_parser("thread", help="挂个待办")
s.add_argument("title")
s.add_argument("-d", "--detail")
s.add_argument("--due")
s.set_defaults(func=cmd_thread)

s = sub.add_parser("done", help="结掉待办")
s.add_argument("id", type=int)
s.set_defaults(func=cmd_done)

s = sub.add_parser("threads", help="看挂着的事")
s.set_defaults(func=cmd_threads)

s = sub.add_parser("subjects", help="看人都记了谁")
s.set_defaults(func=cmd_subjects)

s = sub.add_parser("stats", help="看有多少")
s.set_defaults(func=cmd_stats)

sub_b = sub.add_parser("brief", help="生成开机摘要")
sub_b.add_argument("-w", "--weight", type=int, default=4)
sub_b.add_argument("-n", type=int, default=15)
sub_b.set_defaults(func=cmd_brief)

s = sub.add_parser("evidence", help="给某条记忆挂出处")
s.add_argument("memory", type=int)
s.add_argument("source")
s.add_argument("-q", "--quote")
s.add_argument("-c", "--confidence", type=int, default=3, choices=range(1, 6))
s.set_defaults(func=cmd_evidence)

s = sub.add_parser("regress", help="记一道错题")
s.add_argument("question")
s.add_argument("-w", "--wrong")
s.add_argument("-r", "--right")
s.add_argument("-m", "--memory", type=int)
s.set_defaults(func=cmd_regress)

s = sub.add_parser("fixed", help="错题修了")
s.add_argument("id", type=int)
s.set_defaults(func=cmd_fixed)

s = sub.add_parser("audit", help="查没出处的事实和没修的错题")
s.add_argument("-w", "--weight", type=int, default=4)
s.add_argument("--minconf", type=int, default=3)
s.set_defaults(func=cmd_audit)

a = p.parse_args()
a.func(a)