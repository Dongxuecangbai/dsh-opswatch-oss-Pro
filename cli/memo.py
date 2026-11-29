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
import argparse, os, re, sqlite3, sys, textwrap, unicodedata

os.makedirs(os.path.join(os.path.expanduser('~'), '.opswatch'), exist_ok=True)

_HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("MEMO_DB", os.path.join(os.path.expanduser("~"), ".opswatch", "facts.db"))
SCHEMA = os.environ.get("MEMO_SCHEMA", os.path.join(_HERE, "..", "sql", "facts.sql"))


def _migrate(c):
    cols = {r[1] for r in c.execute("PRAGMA table_info(memory)")}
    if "sensitivity_tier" not in cols:
        c.execute("ALTER TABLE memory ADD COLUMN sensitivity_tier TEXT NOT NULL DEFAULT 'S0'")
        c.commit()


def conn():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    with open(SCHEMA, "r", encoding="utf-8") as f:
        c.executescript(f.read())
    _migrate(c)
    return c


# 敏感级：S3 拦截、S2 需显式授权、S1 标记后抽象化
RE_S3 = re.compile(r"(密码|口令|密钥|私钥|token|api[_ -]?key|验证码|银行卡|信用卡|cvv"
                     r"|暗号|\bpin\b|卡(号)?后(四|4|三|3)位|安全码|动态码"
                     r"|身份证(号)?\s*[:：]?\s*\d{6,}|\b\d{17}[\dXx]\b"
                     r"|护照号\s*[:：]?\s*[A-Za-z0-9]{5,})")
RE_S2 = re.compile(r"(家庭住址|精确地址|住址|定位坐标|住在[^。]{0,10}(小区|路|街|号|公寓)|工资|年薪|月薪|病历号|账户余额)")
RE_S1 = re.compile(r"(舍曲林|抗抑郁|抑郁症|焦虑症|手术|体检|过敏|慢性病|在吃.{0,4}药|吃药)")


def detect_tier(text, forced=None):
    """强制值只能往高走，不能把自动判出的 S3 降级——闸门优先。"""
    auto = "S0"
    if RE_S3.search(text):
        auto = "S3"
    elif RE_S2.search(text):
        auto = "S2"
    elif RE_S1.search(text):
        auto = "S1"
    if not forced:
        return auto
    order = {"S0": 0, "S1": 1, "S2": 2, "S3": 3}
    return forced if order[forced] >= order[auto] else auto


def short(s, n=90):
    s = (s or "").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def _norm(s):
    """去重用的比较键：全角归一，去掉所有空白，英文转小写。"""
    s = unicodedata.normalize("NFKC", s or "").lower()
    return re.sub(r"\s+", "", s)


def cmd_add(a):
    if not a.text or not a.text.strip():
        print("拒绝：内容是空的。")
        raise SystemExit(2)
    if len(a.text) > 2000:
        print(f"拒绝：这条 {len(a.text)} 字，太长了。记忆条目压在 2000 字内，长文另存 diary/。")
        raise SystemExit(2)
    tier = detect_tier(a.text, a.sensitivity)
    if tier == "S3":
        print("拒绝：这条含凭证类内容（密码/密钥/验证码/证件号），按规则 S3 一律不写记忆。")
        print("如果确实需要保存，另找密码管理器，别放这里。")
        raise SystemExit(2)
    if tier == "S2" and not a.allow_sensitive:
        print("拒绝：这条可能是高敏感个人信息（住址/收入/账户等），默认不写。")
        print("确认要记就加 --allow-sensitive，并想好怎么抽象化。")
        raise SystemExit(3)
    c = conn()
    body_n = _norm(a.text)
    # 去重：同一件事说过就提权重、补标签，不再堆一条（event 是时间点，允许重复）
    if a.kind != "event":
        old = c.execute(
            "SELECT id, body, weight, tags FROM memory WHERE kind=? AND sensitivity_tier=?",
            (a.kind, tier),
        ).fetchall()
        for r in old:
            if _norm(r["body"]) == body_n:
                w = max(r["weight"], a.weight)
                tags = r["tags"] or ""
                if a.tags and a.tags not in tags:
                    tags = (tags + " " + a.tags).strip()
                with c:
                    c.execute(
                        "UPDATE memory SET weight=?, tags=?, updated_at=datetime('now','localtime') WHERE id=?",
                        (w, tags, r["id"]),
                    )
                mark = "" if tier == "S0" else f" [{tier}]"
                print(f"这条已经有了 #{r['id']}{mark}，权重结到 w{w}，不重复记。")
                return
    with c:
        sid = None
        if a.subject:
            row = c.execute("SELECT id FROM subject WHERE name = ?", (a.subject,)).fetchone()
            sid = row["id"] if row else c.execute(
                "INSERT INTO subject(name) VALUES(?)", (a.subject,)).lastrowid
        cur = c.execute(
            "INSERT INTO memory(kind, body, weight, tags, source, subject_id, sensitivity_tier) "
            "VALUES(?,?,?,?,?,?,?)",
            (a.kind, a.text, a.weight, a.tags, a.source, sid, tier),
        )
        mark = "" if tier == "S0" else f" [{tier}]"
        print(f"记下了 #{cur.lastrowid} [{a.kind}]w{a.weight}{mark} {short(a.text)}")


def cmd_search(a):
    c = conn()
    kw = a.keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    like = f"%{kw}%"
    rows = c.execute(
        "SELECT * FROM memory WHERE body LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\' "
        "ORDER BY weight DESC, id DESC LIMIT ?",
        (like, like, a.n),
    ).fetchall()
    if not rows:
        print("没找到。")
        return
    for r in rows:
        tier = r["sensitivity_tier"] if "sensitivity_tier" in r.keys() else "S0"
        mark = "" if tier == "S0" else f" [{tier}]"
        print(f"#{r['id']} [{r['kind']}]w{r['weight']}{mark} {short(r['body'])}")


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
        tier = r["sensitivity_tier"] if "sensitivity_tier" in r.keys() else "S0"
        mark = "" if tier == "S0" else f" [{tier}]"
        print(f"#{r['id']} [{r['kind']}]w{r['weight']}{mark}{tags} {short(r['body'], 70)}")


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
        "SELECT kind, body, weight, sensitivity_tier FROM memory WHERE weight >= ? ORDER BY weight DESC, id DESC LIMIT ?",
        (a.weight, a.n),
    ).fetchall()
    print("【重点】")
    for r in rows:
        tier = r["sensitivity_tier"] if "sensitivity_tier" in r.keys() else "S0"
        mark = "" if tier == "S0" else f" [{tier}]"
        print(f"- [{r['kind']}]{mark} {r['body']}")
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
s.add_argument("--subject", help="挂到某个主体（不存在会自动建）")
s.add_argument("--sensitivity", choices=["S0", "S1", "S2"], help="强制指定敏感级，默认自动判")
s.add_argument("--allow-sensitive", action="store_true", help="确认写入 S2 高敏内容")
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

if __name__ == "__main__":
    a = p.parse_args()
    a.func(a)