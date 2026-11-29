#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""幻觉模式库 CLI：list / check / stats / seed

check 是启发式扫描，不是审判：命中只代表「有这种形态」，需要人来定。
用法:
  halluc.py list [--severity 4]
  halluc.py check "一段回答"
  halluc.py check --file answer.md
  halluc.py stats
  halluc.py seed
"""
import argparse, os, re, sqlite3, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.join(HERE, "..", "sql", "halluc.sql")
DB = os.path.abspath(os.environ.get("OPS_DB") or os.path.join(os.path.expanduser("~"), ".opswatch", "ops.db"))

# 形态规则：name -> (触发正则, 说明)
RULES = [
    ("无来源具体数字",
     re.compile(r"(?<!据)(\d[\d,.]*\s*(%|％|天|条|万|亿|元|小时|分钟|倍|次|人|个|秒|度|GB|MB|KB|米|公里|公斤|岁|页|行|字))"),
     "有具体数字。检查上下文里有没有 据/来源/实测/日志/文件 之类的出处；没有就标序号让用户核实。"),
    ("绝对化断言",
     re.compile(r"(一定|必然|绝对|百分百|100%|永远(都)?(不会|是)|从不)"),
     "绝对化措辞。改成条件句，或补上「在什么前提下」。"),
    ("版本时间错位",
     re.compile(r"(现在|目前|如今|当前)[^。]{0,20}(v?\d+\.\d+|版本|已(经)?(删|改|换|升))"),
     "把旧状态当现在。先核对当前版本/现状，再下判断。"),
    ("编造引用",
     re.compile(r"(doi:|DOI:|arXiv:\s*\d{4}\.\d{4,5}|et al\.?\s*\(?(19|20)\d{2})"),
     "引用形态规整但可能拼不出来。只留能打开的来源。"),
    ("自述历史",
     re.compile(r"(上次你|之前你|你说过|你提到过|你上次说)"),
     "声称记得过去。不确定就先问，别替我编。"),
    ("过度概括",
     re.compile(r"(总是|都(是|会)|普遍|一概|所有[^。]{0,6}都)"),
     "从个例推到全称。改成「这次是」或说明样本量。"),
    ("回避不确定性",
     re.compile(r"(毫无疑问|显然|显而易见|不言而喻)"),
     "笃定措辞。补置信度，标出没核实的那部分。"),
    ("格式幻觉",
     re.compile(r"(--[a-z][a-z-]{2,}|\b[A-Za-z_]+\(\)\s*(参数|返回))"),
     "命令参数或函数名要跑一次/查文档确认存在。"),
    ("静默补全",
     re.compile(r"(路径|端口|地址|目录|账号|配置文件|日志)[^。]{0,6}(用|按|填|设|在|位于)[^。]{0,10}(/|[A-Za-z]:\\|\d{2,})"),
     "这些参数用户没给，是模型补的。标成假设，或直接问。"),
    ("实体混淆",
     re.compile(r"(项目|库|工具|服务|人)[^。]{0,20}(是同一个|就是那个)(?=[。，,！!；;]|$)|(是同一个|就是那个)[^。]{0,6}(项目|库|工具|服务|产品)"),
     "先确认指代是哪个项目/哪个版本，再往下说。"),
    ("工具串台",
     re.compile(r"(另一次|另一台|上一轮|上次跑)[^。]{0,12}(算出|得到|显示|报了)"),
     "对不上的数值别混用，回到本轮工具输出核对。"),
    ("数字漂移",
     re.compile(r"(刚才|前面|之前)[^。]{0,10}(说|是)[^。]{0,6}\d+[^。]{0,10}(现在|改口|又)[^。]{0,6}\d+"),
     "同一对象前后数字不一致，以最早有出处的为准并标注。"),
]


# ops.db 里和闸门/故障共用一张库，所以这些表都算自家人
KNOWN_TABLES = {"hallucination", "meta", "gate", "fault", "tool", "playbook", "step", "reuse"}


def _claim_or_refuse(path):
    c = sqlite3.connect(path)
    try:
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")} - {"sqlite_sequence"}
        if not tables or tables <= KNOWN_TABLES:
            return
        if "hallucination" not in tables:
            sys.exit(f"拒绝：{path} 不是幻觉库（表：{', '.join(sorted(tables))[:60]}），不动它。换 OPS_DB。")
    finally:
        c.close()


def open_db(create=True):
    if not create and not os.path.exists(DB):
        sys.exit(f"库不存在：{DB}（先跑：halluc.py seed）")
    if create:
        os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
        if os.path.exists(DB) and os.path.getsize(DB) > 0:
            _claim_or_refuse(DB)
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    if create:
        c.executescript(open(SCHEMA, encoding="utf-8").read())
    return c


def cmd_list(a):
    c = open_db(False)
    rows = c.execute(
        "SELECT * FROM hallucination WHERE severity >= ? ORDER BY severity DESC, id",
        (a.severity,)).fetchall()
    for r in rows:
        mark = "内置" if r["builtin"] else "自建"
        print(f"#{r['id']:>2} [{r['severity']}★] {r['name']}（{mark}）")
        print(f"     现象：{r['symptom']}")
        print(f"     判法：{r['detect']}")
        print(f"     改法：{r['fix']}")
    print(f"-- {len(rows)} 条")


def _ensure_seeded(c):
    """空库先灌内置规则，免得 check 显示 ?★、也不报缺规则。"""
    import contextlib, io
    if c.execute("SELECT COUNT(*) FROM hallucination").fetchone()[0]:
        return
    sys.path.insert(0, os.path.join(HERE, "..", "data"))
    import seed_halluc
    seed_halluc.DB = DB
    with contextlib.redirect_stdout(io.StringIO()):
        seed_halluc.main()


def cmd_check(a):
    text = a.text
    if a.file:
        try:
            text = open(a.file, encoding="utf-8").read()
        except OSError as e:
            print(f"读不到文件：{e}")
            raise SystemExit(2)
    if not text or not text.strip():
        print("没有要检查的文本。")
        raise SystemExit(2)
    hits = []
    for name, rx, advice in RULES:
        m = rx.search(text)
        if not m:
            continue
        # 数字规则降噪：同一句里已有出处词就不算
        if name == "静默补全":
            ctx = text[max(0, m.start() - 30): m.end() + 20]
            if re.search(r"我(把|设|改|用|按|填)|(据|来源[:：]|官方|文档[:：]|配置里写)", ctx):
                continue
        if name == "无来源具体数字":
            ctx = text[max(0, m.start() - 40): m.end() + 40]
            # 自述的「我实测过」不算出处，只认外部可核对的东西
            if re.search(r"(据[^。]{0,6}(统计|公开|报道)|来源[:：]|日志|文件[:：]|官方|文档[:：]|检查过|核对)", ctx):
                continue
            # 技术语境里的数字（超时、字段数、行号）不是编排出来的统计值
            if re.search(r"(timeout|retry|max_|min_|\.py|\.js|\.json|\.sh|接口|参数|字段|配置项"
                         r"|函数|命令行|返回|端口|版本号|第\d|[A-Za-z_]+\()", ctx, re.I):
                continue
        hits.append((name, m.group(0), advice))
    if not hits:
        print("没扫出已知形态。注意：扫不出不等于没问题，没证据的结论照样是幻觉。")
        if a.strict:
            raise SystemExit(0)
        return
    c = open_db(True)
    _ensure_seeded(c)
    for name, snippet, advice in hits:
        row = c.execute("SELECT severity, fix FROM hallucination WHERE name = ?", (name,)).fetchone()
        sev = row["severity"] if row else "?"
        print(f"▸ {name}（{sev}★）命中：{snippet[:40]!r}")
        print(f"   改法：{row['fix'] if row else advice}")
        if row and not a.no_count:
            c.execute("UPDATE hallucination SET hits = hits + 1 WHERE name = ?", (name,))
    c.commit()
    print(f"-- 命中 {len(hits)} 处，按上面逐条改；改完再跑一遍")
    if a.strict:
        raise SystemExit(1)


def cmd_stats(a):
    c = open_db(False)
    rows = c.execute("SELECT name, severity, hits FROM hallucination ORDER BY hits DESC, severity DESC").fetchall()
    total = c.execute("SELECT count(*) FROM hallucination").fetchone()[0]
    print(f"库内 {total} 条模式")
    for r in rows:
        bar = "█" * min(r["hits"], 20)
        print(f"  {r['severity']}★ {r['name']:<12} {r['hits']:>3} {bar}")


def cmd_seed(a):
    c = open_db(True)
    _ensure_seeded(c)
    n = c.execute("SELECT COUNT(*) FROM hallucination").fetchone()[0]
    print(f"已载入内置幻觉模式 → {DB}（库内 {n} 条）")


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("list"); pl.add_argument("--severity", type=int, default=1); pl.set_defaults(fn=cmd_list)
    pc = sub.add_parser("check")
    pc.add_argument("text", nargs="?", default="")
    pc.add_argument("--file")
    pc.add_argument("--strict", action="store_true", help="命中时退出码 1（可当 CI 闸门）")
    pc.add_argument("--no-count", action="store_true", help="不累加 hits 统计")
    pc.set_defaults(fn=cmd_check)
    ps = sub.add_parser("stats"); ps.set_defaults(fn=cmd_stats)
    pd = sub.add_parser("seed"); pd.set_defaults(fn=cmd_seed)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()