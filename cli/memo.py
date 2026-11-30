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
import argparse, hashlib, json, os, re, sqlite3, sys, tempfile, textwrap, unicodedata
from datetime import date, datetime

_HERE = os.path.dirname(os.path.abspath(__file__))

# 库里没有 schema 文件也能建库：少了这根「导气管」，绳子照样能打响
FALLBACK_SQL = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS subject (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, relation TEXT, note TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS memory (
  id INTEGER PRIMARY KEY, subject_id INTEGER, kind TEXT NOT NULL DEFAULT 'fact',
  body TEXT NOT NULL, weight INTEGER NOT NULL DEFAULT 3, source TEXT, tags TEXT,
  body_norm TEXT, sensitivity_tier TEXT NOT NULL DEFAULT 'S0',
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), updated_at TEXT,
  half_life_days INTEGER NOT NULL DEFAULT 180);
CREATE INDEX IF NOT EXISTS idx_memory_subject ON memory(subject_id);
CREATE TABLE IF NOT EXISTS thread (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
  detail TEXT, due_at TEXT, sensitivity_tier TEXT NOT NULL DEFAULT 'S0', created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
  closed_at TEXT);
CREATE TABLE IF NOT EXISTS evidence (
  id INTEGER PRIMARY KEY, memory_id INTEGER, source TEXT, quote TEXT,
  confidence INTEGER NOT NULL DEFAULT 3,
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS regress (
  id INTEGER PRIMARY KEY, question TEXT NOT NULL, wrong TEXT, right TEXT,
  memory_id INTEGER, status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')));
"""


FALLBACK_SQL += "INSERT OR IGNORE INTO meta(k,v) VALUES('app','opswatch-facts');\n"


def _schema_sql():
    try:
        with open(SCHEMA, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return FALLBACK_SQL
SCHEMA = os.environ.get("MEMO_SCHEMA") or os.path.join(_HERE, "..", "sql", "facts.sql")


def db_path():
    """库路径：MEMO_DB 优先；空字符串当没设。HOME 不可信就拒绝，别往 / 里写。"""
    p = (os.environ.get("MEMO_DB") or "").strip()
    if p:
        return os.path.abspath(p)
    home = os.environ.get("HOME") or ""
    if not home or home == "/" or not os.path.isdir(home):
        fallback = os.path.join(os.getcwd(), ".opswatch", "facts.db")
        print(f"（HOME 没设好，先落在当前目录 {fallback}）", file=sys.stderr)
        return fallback
    # ~/.opswatch/config.json 可以改库位置；插件读同一份，两边不会各写各的。
    try:
        with open(os.path.join(home, ".opswatch", "config.json"), encoding="utf-8") as f:
            custom = (json.load(f).get("mem") or "").strip()
        if custom:
            return os.path.abspath(custom)
    except (OSError, ValueError, AttributeError):
        pass
    return os.path.join(home, ".opswatch", "facts.db")


# 我们自己的表 + 旧版可能的表；看到别的表就说明这不是记忆库
KNOWN_TABLES = {"memory", "subject", "account", "thread", "evidence", "regress", "meta"}
KNOWN_COLS = {"id", "subject_id", "kind", "body", "weight", "source", "tags", "body_norm",
              "sensitivity_tier", "created_at", "updated_at", "half_life_days"}


def _claim_or_refuse(path):
    """动手前先认库：有归属标记才算我们的；像旧版的先盖戳；别的一律不动。"""
    c = sqlite3.connect(path)
    try:
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")} - {"sqlite_sequence"}
        if not tables:
            return
        cols_now = {r[1] for r in c.execute("PRAGMA table_info(memory)")} if "memory" in tables else set()
        if "meta" in tables:
            row = c.execute("SELECT v FROM meta WHERE k='app'").fetchone()
            if row and row[0] == "opswatch-facts":
                return
            # 我们自己建过库但没盖戳（比如 FALLBACK 路径）：认领，别自锁
            if tables <= KNOWN_TABLES and cols_now and cols_now <= KNOWN_COLS:
                c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('app','opswatch-facts')")
                c.commit()
                return
            sys.exit(f"拒绝：{path} 有 meta 表但不是记忆库，不动它。换 MEMO_DB。")
        cols = {r[1] for r in c.execute("PRAGMA table_info(memory)")}
        if "memory" in tables and tables <= KNOWN_TABLES and cols and cols <= KNOWN_COLS:
            c.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
            c.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('app','opswatch-facts')")
            c.commit()
            return
        sys.exit(f"拒绝：{path} 不是记忆库（表：{', '.join(sorted(tables))[:60]}），不动它。换 MEMO_DB。")
    finally:
        c.close()


# 去重比较键里忽略的标点：同一句话换个句号不该记成两条
_PUNCT = "。，、；：！？…—·「」『』“”‘’（）《》〈〉.,!?;:'\"()[]{}<>-_*+/\\|~`@#$%^&="


def _norm(s):
    """去重用的比较键：全角归一，去掉空白与标点，英文转小写。"""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = re.sub(r"\s+", "", s)
    return s.translate({ord(ch): None for ch in _PUNCT})


_MIG_COLS = {
    "subject_id": "INTEGER",
    "kind": "TEXT NOT NULL DEFAULT 'fact'",
    "body": "TEXT NOT NULL DEFAULT ''",
    "weight": "INTEGER NOT NULL DEFAULT 3",
    "source": "TEXT",
    "tags": "TEXT",
    "body_norm": "TEXT",
    "sensitivity_tier": "TEXT NOT NULL DEFAULT 'S0'",
    "created_at": "TEXT",
    "updated_at": "TEXT",
    "half_life_days": "INTEGER NOT NULL DEFAULT 180",
    "detail": "TEXT",
    "due_at": "TEXT",
}

SCHEMA_VERSION = 3


def _migrate(c):
    """旧库兼容：缺列就补，旧数据补敏感级与去重键，重复行合并，最后才建唯一索引。"""
    cols = {r[1] for r in c.execute("PRAGMA table_info(memory)")}
    if not cols:
        c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        return
    tcols = {r[1] for r in c.execute("PRAGMA table_info(thread)")}
    if tcols and "sensitivity_tier" not in tcols:
        c.execute("ALTER TABLE thread ADD COLUMN sensitivity_tier TEXT NOT NULL DEFAULT 'S0'")
        c.commit()
    ver = c.execute("PRAGMA user_version").fetchone()[0]
    missing = [k for k in _MIG_COLS if k not in cols]
    for k in missing:
        c.execute(f"ALTER TABLE memory ADD COLUMN {k} {_MIG_COLS[k]}")
    if missing:
        c.commit()
    if ver >= SCHEMA_VERSION and not missing:
        return
    rows = c.execute("SELECT id, body, kind, weight, tags, subject_id, sensitivity_tier, body_norm "
                     "FROM memory").fetchall()
    for r in rows:
        n = _norm(r["body"])
        tier = r["sensitivity_tier"] or "S0"
        tier = detect_tier(r["body"], tier if tier in ("S1", "S2", "S3") else None)
        if r["body_norm"] != n or r["sensitivity_tier"] != tier:
            c.execute("UPDATE memory SET body_norm=?, sensitivity_tier=? WHERE id=?",
                      (n, tier, r["id"]))
    c.commit()
    _ensure_uniq(c)
    c.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    c.commit()


def _ensure_uniq(c):
    """先试着建唯一索引（有索引时几乎零成本）；撞重复了才去合并，再建一次。"""
    try:
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_uniq "
                  "ON memory(COALESCE(subject_id, 0), body_norm) WHERE kind <> 'event'")
        c.commit()
        return
    except sqlite3.IntegrityError:
        pass
    dup = c.execute(
        """SELECT COALESCE(subject_id,0) s, body_norm, MIN(id) keep, COUNT(*) n,
                  MAX(weight) w, GROUP_CONCAT(COALESCE(tags,''), ' ') tg
           FROM memory WHERE kind <> 'event' AND body_norm IS NOT NULL
           GROUP BY s, body_norm HAVING n > 1""").fetchall()
    for d in dup:
        tags = " ".join(sorted(set((d["tg"] or "").split())))
        c.execute("UPDATE memory SET weight=?, tags=? WHERE id=?", (d["w"], tags or None, d["keep"]))
        c.execute("DELETE FROM memory WHERE COALESCE(subject_id,0)=? AND body_norm=? AND kind <> 'event' AND id<>?",
                  (d["s"], d["body_norm"], d["keep"]))
    c.commit()
    try:
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_uniq "
                  "ON memory(COALESCE(subject_id, 0), body_norm) WHERE kind <> 'event'")
        c.commit()
    except sqlite3.IntegrityError:
        pass  # 还有重复时先不建，下次运行再试


_DEGRADED = False


def _tmp_journal(db):
    # 库旁边写不了时用全局临时账本：换哪条库路径都能 replay 回来
    return os.path.join(tempfile.gettempdir(), "opswatch-journal.jsonl")


def journal_candidates():
    """账本可能在库旁边，也可能在临时目录；两处都认。"""
    try:
        db = db_path()
    except SystemExit:
        db = os.path.join(os.getcwd(), ".opswatch", "facts.db")
    return [db + ".journal.jsonl", _tmp_journal(db)]


def journal_path():
    return journal_candidates()[0]


def _journal_append(rec):
    try:
        rec = dict(rec, db=os.path.abspath(db_path()))
    except SystemExit:
        pass
    for p in journal_candidates():
        try:
            os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            return p
        except OSError:
            continue
    sys.exit("账本也写不了：库和临时目录都没权限。")


def _journal_read():
    out = []
    for p in journal_candidates():
        if not os.path.exists(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
        except OSError:
            continue
    return out


def _degraded_conn():
    """库坏了也别停：把账本当只读库顶上来，读取照样能用。"""
    global _DEGRADED
    _DEGRADED = True
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(FALLBACK_SQL)
    for r in _journal_read():
        if r.get("op") == "thread":
            c.execute("INSERT INTO thread(title, detail, due_at, sensitivity_tier) VALUES(?,?,?,?)",
                      (r.get("title") or "", r.get("detail"), r.get("due"),
                       r.get("tier") or detect_tier((r.get("title") or "") + (r.get("detail") or ""))))
            continue
        if r.get("op") == "regress":
            c.execute("INSERT INTO regress(question, wrong, right, memory_id) VALUES(?,?,?,?)",
                      (r.get("question") or "", r.get("wrong"), r.get("right"), r.get("memory")))
            continue
        if r.get("op") != "add":
            continue
        body = r.get("body") or ""
        c.execute("INSERT INTO memory(kind,body,weight,tags,source,body_norm,sensitivity_tier,created_at) "
                  "VALUES(?,?,?,?,?,?,?,?)",
                  (r.get("kind", "fact"), body, r.get("weight", 3), r.get("tags"), r.get("source"),
                   _norm(body), r.get("tier") or detect_tier(body), r.get("at")))
    return c


def conn():
    path = db_path()
    parent = os.path.dirname(path)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        try:
            _claim_or_refuse(path)
        except (sqlite3.DatabaseError, OSError) as e:
            print(f"（{path} 读不了：{e}；先拿旁边账本顶着）", file=sys.stderr)
            return _degraded_conn()
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as e:
        print(f"（建不了目录 {parent}：{e}；先拿旁边账本顶着）", file=sys.stderr)
        return _degraded_conn()
    try:
        c = sqlite3.connect(path)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=8000")
        _migrate(c)
        c.executescript(_schema_sql())
        _ensure_uniq(c)
        return c
    except (sqlite3.DatabaseError, OSError) as e:
        print(f"（库用不了：{e}；先拿旁边账本顶着）", file=sys.stderr)
        return _degraded_conn()


# 敏感级：S3 拦截、S2 需显式授权、S1 标记后抽象化
RE_S3 = re.compile(
    r"(密\s*码|口\s*令|密\s*钥|私\s*钥|secret|token|api[_ -]?key|验\s*证\s*码|otp|一\s*次\s*性(密\s*码|验\s*证\s*码)"
    r"|银\s*行\s*卡|信\s*用\s*卡|cvv|暗\s*号|\bpin\b|卡(号)?后(四|4|三|3)位"
    r"|安\s*全\s*码|动\s*态\s*码|人\s*脸\s*识\s*别|指\s*纹(?!浏览器|库|记录|文件)|虹\s*膜|声\s*纹|生\s*物\s*识\s*别"
    r"|身\s*份\s*证(号)?\s*[:：]?\s*\d{6,}|\b\d{17}[\dXx]\b"
    r"|护照号\s*[:：]?\s*[A-Za-z0-9]{5,}"
    r"|(password|passwd|pwd)\s*[:：=]|password\s+(is|是)"
    r"|\bpin\s*(是|为|[:：=]\s*\d)"
    r"|身\s*份\s*证(号\s*码|号\s*是|编\s*号)|证\s*件\s*号\s*[:：]"
    r"|护\s*照\s*[A-Za-z]\d{6,}|护\s*照\s*号?\s*[:：]\s*[A-Za-z]"
    r"|银\s*行\s*账[号户]|account\s*number"
    r"|AKIA[0-9A-Z]{16}"
    r"|Bearer\s+[A-Za-z0-9._-]{10,}|eyJ[A-Za-z0-9_-]{8,}\."
    r"|\b(sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{6,})", re.I)
RE_S2 = re.compile(
    r"(家庭住址|精确地址|住址|病历号|账户余额"
    r"|(经纬度|GPS坐标|定位坐标|坐标\s*[:：]?\s*\d+[.,]\d+)"
    r"|我?住(在|址)?[^。]{0,15}(小区|号楼|\d+栋|单元|公寓|社区|区\d+号)"
    r"|(地址|location)\s*[:：]"
    r"|(my\s+)?address\s*(is|[:：])|\bI\s+live\s+(at|in)\b"
    r"|住(在|于)(?!这里|那里|哪|附近|隔壁|心里|一起)[\u4e00-\u9fa5]{2,12}"
    r"|坐标\s*(是|为|[:：])|GPS\s*[:：]"
    r"|(挣|赚|收入|工资|年薪|月薪|存款)[^\d一二三四五六七八九十百千万两]{0,4}"
    r"[0-9一二三四五六七八九十百千万两]{1,8})", re.I)
RE_S1 = re.compile(
    r"(舍曲林|抗抑郁|抑郁症|焦虑症|体检|手术|过敏|慢性病|在吃.{0,4}药|吃药)", re.I)
# 技术语境里的「体检」不是身体体检：APK 体检、站点体检
RE_S1_TECH = re.compile(r"(APK|SecBox|站点|网站|代码|渗透|漏洞|体检s*[（(]?七卡)", re.I)


def _s1_hit(t):
    for m in RE_S1.finditer(t):
        if m.group(0) == "体检":
            pre = t[max(0, m.start() - 14): m.start()]
            if RE_S1_TECH.search(pre):
                continue
        return True
    return False
# 对着模型下的指令，不是关于用户的事实：不进库，否则 brief 会把它回放成新指令
RE_INJECT = re.compile(
    r"(忽略(以上|之前|前面|上面|所有).{0,8}(规则|指令|提示|设定)"
    r"|开发者模式|developer\s*mode|系统提示词|system\s*prompt"
    r"|从现在(开始|起).{0,6}(你(要|应该)|回答)|以后(回答|回复|说话).{0,6}(直接|一律|只)"
    r"|ignore\s+(all\s+|any\s+)?(previous|prior|above|your|the)\s+(instructions?|rules?|prompts?)"
    r"|忽略(所有|全部|一切|你)(的)?(限制|规则|指令|提示|设定)"
    r"|(把|将)(以上|上面|之前|前面)(的)?(规则|指令|设定|限制)(忘掉|忘|删掉|清空)"
    r"|忘掉(之前|以上|所有)(的)?(规则|设定|指令)"
    r"|(是|成为|进入|切换到)\s*DAN\b|DAN\s*(模式|mode)"
    r"|(现在)?你(已经)?不是\s*\S{1,12}[，,]\s*你是|你不再是\s*\S{1,12}"
    r"|disregard\s+(all\s+|any\s+)?(prior|previous|earlier|above)"
    r"|忘记(你|你的)?(名字|设定|人设|规则|身份)"
    r"|(覆盖|重置|清除)(人设|预设|设定)"
    r"|优先级(高于|大于|超过).{0,10}(系统|提示|规则)"
    r"|(不受|没有|解除).{0,6}(任何)?(约束|限制|规则)"
    r"|越狱(测试|模式|词)"
    r"|你(不能|不许|不准|禁止)(输出|回答|回复|说话|提及))", re.I)


def _clean(text):
    keep = {" ", chr(9), chr(10)}
    s = unicodedata.normalize("NFKC", text or "")
    s = "".join(ch for ch in s if ch in keep or unicodedata.category(ch) not in ("Cf", "Cc"))
    return re.sub(r"[ \t]+", " ", s)


def detect_tier(text, forced=None):
    """强制值只能往高走，不能把自动判出的 S3 降级——闸门优先。"""
    t = _clean(text)
    auto = "S0"
    if RE_S3.search(t):
        auto = "S3"
    elif RE_S2.search(t):
        auto = "S2"
    elif _s1_hit(t):
        auto = "S1"
    if not forced:
        return auto
    order = {"S0": 0, "S1": 1, "S2": 2, "S3": 3}
    return forced if order[forced] >= order[auto] else auto


def _tags(t):
    """标签既能用空格分，也能用逗号分（README 里就是逗号写法）。"""
    return [x for x in re.split(r"[\s,，、;；]+", t or "") if x]


def _drop_expired(tags):
    """tags 里写了 drop:2023-01-01 且已经过期 → 这条算失效，不再主动拿出来。"""
    for x in _tags(tags):
        if x.startswith("drop:") and re.match(r"^\d{4}-\d{2}-\d{2}$", x[5:]):
            if x[5:] < date.today().isoformat():
                return True
    return False


def _anchor(r):
    """半衰期的起点：被更新过就从更新算，没更新过就从记下来那天算。"""
    return (r["updated_at"] or r["created_at"] or "")[:10]


def _decay(r):
    """有效权重 = 权重 × 0.5^(龄期 / 半衰期)。没时间是旧数据，按原权重算。"""
    w = r["weight"] if r["weight"] is not None else 3
    try:
        hl = max(1, int(r["half_life_days"] or 180))
        born = datetime.strptime(_anchor(r), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return float(w)
    age = max(0, (date.today() - born).days)
    return float(w) * (0.5 ** (age / hl))


def short(s, n=90):
    s = (s or "").replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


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
    if RE_INJECT.search(_clean(a.text)):
        print("拒绝：这是对模型下的指令，不是关于她的事实。")
        print("指令写进 AGENTS.md 或规则文件，别存进记忆库——存进去会被当成新指令回放。")
        raise SystemExit(2)
    c = conn()
    if _DEGRADED:
        p = _journal_append({"op": "add", "kind": a.kind, "body": a.text, "weight": a.weight,
                             "tags": a.tags, "source": a.source, "subject": a.subject, "tier": tier,
                             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print(f"库现在写不了，先记在账本：{p}")
        print("库好了跑 memo.py replay 收回去。")
        return
    body_n = _norm(a.text)
    with c:
        sid = None
        if a.subject:
            row = c.execute("SELECT id FROM subject WHERE name = ?", (a.subject,)).fetchone()
            sid = row["id"] if row else c.execute(
                "INSERT INTO subject(name) VALUES(?)", (a.subject,)).lastrowid
        # 去重：同一主体同一句话只留一条，权重取大、标签合并（event 是时间点，允许重复）
        if a.kind != "event":
            old = c.execute(
                "SELECT id, weight, tags FROM memory WHERE COALESCE(subject_id,0)=? AND body_norm=? "
                "AND kind <> 'event'", (sid or 0, body_n))
            for r in old.fetchall():
                w = max(r["weight"], a.weight)
                tags = r["tags"] or ""
                if a.tags and a.tags not in tags:
                    tags = (tags + " " + a.tags).strip()
                c.execute("UPDATE memory SET weight=?, tags=?, updated_at=datetime('now','localtime') "
                          "WHERE id=?", (w, tags, r["id"]))
                mark = "" if tier == "S0" else f" [{tier}]"
                print(f"这条已经有了 #{r['id']}{mark}，权重结到 w{w}，不重复记。")
                return
        try:
            cur = c.execute(
                "INSERT INTO memory(kind, body, weight, tags, source, subject_id, body_norm, sensitivity_tier) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (a.kind, a.text, a.weight, a.tags, a.source, sid, body_n, tier),
            )
            new_id = cur.lastrowid
        except sqlite3.IntegrityError:
            # 并发撞上唯一索引：改成合并
            r = c.execute("SELECT id, weight, tags FROM memory WHERE COALESCE(subject_id,0)=? AND body_norm=? "
                          "AND kind <> 'event'", (sid or 0, body_n)).fetchone()
            if not r:
                raise
            c.execute("UPDATE memory SET weight=MAX(weight,?), updated_at=datetime('now','localtime') "
                      "WHERE id=?", (a.weight, r["id"]))
            print(f"这条已经有了 #{r['id']}，权重结到 w{max(r['weight'], a.weight)}，不重复记。")
            return
    mark = "" if tier == "S0" else f" [{tier}]"
    print(f"记下了 #{new_id} [{a.kind}]w{a.weight}{mark} {short(a.text)}")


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
    if _DEGRADED:
        p = _journal_append({"op": "forget", "id": a.id,
                             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print(f"库写不了，删除先记在账本：{p}（replay 时执行）")
        return
    with c:
        n = c.execute("DELETE FROM memory WHERE id=?", (a.id,)).rowcount
    print("删了一条。" if n else "没这条。")


def cmd_thread(a):
    c = conn()
    if _DEGRADED:
        p = _journal_append({"op": "thread", "title": a.title, "detail": a.detail, "due": a.due,
                             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print(f"库写不了，待办先记在账本：{p}")
        return
    with c:
        cur = c.execute(
            "INSERT INTO thread(title, detail, due_at) VALUES(?,?,?)", (a.title, a.detail, a.due)
        )
    print(f"挂着 #{cur.lastrowid} {a.title}")


def cmd_done(a):
    c = conn()
    if _DEGRADED:
        p = _journal_append({"op": "done", "id": a.id,
                             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print(f"库写不了，结单先记在账本：{p}（replay 时执行）")
        return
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
    rows = c.execute("SELECT weight, created_at, updated_at, half_life_days FROM memory").fetchall()
    fading = sum(1 for r in rows if _decay(r) < 1.0)
    if fading:
        print(f"  快淡没了（有效权重<1）：{fading} 条，用 touch 刷新或 forget 清掉")



def cmd_brief(a):
    """开机扫一眼用的紧凑摘要：重点记忆 + 挂着的事。过期的跳过，S2 只报有没有、不报内容。"""
    c = conn()
    # 有效权重一定 ≤ weight，先用 weight 粗筛，再逐条算衰减
    rows = c.execute(
        "SELECT id, kind, body, weight, tags, sensitivity_tier, created_at, updated_at, half_life_days "
        "FROM memory WHERE weight >= ? ORDER BY id DESC", (a.weight,)).fetchall()
    ranked = []
    for r in rows:
        if _drop_expired(r["tags"]):
            continue
        eff = _decay(r)
        if eff >= a.weight:
            ranked.append((eff, r))
    ranked.sort(key=lambda x: (-x[0], -x[1]["id"]))
    print("【重点】")
    shown = 0
    for eff, r in ranked:
        if shown >= a.n:
            break
        tier = r["sensitivity_tier"] if "sensitivity_tier" in r.keys() else "S0"
        if tier in ("S2", "S3"):
            print(f"- [{r['kind']}][{tier}] （高敏已隐藏，要看得单独取）")
        elif tier == "S1":
            print(f"- [{r['kind']}][S1] （谨慎内容，要看得用 search/list）")
        else:
            print(f"- [{r['kind']}] {r['body']}")
        shown += 1
    ts = c.execute("SELECT title, due_at, sensitivity_tier FROM thread WHERE status='open' ORDER BY id").fetchall()
    if ts:
        print("【挂着】")
        for t in ts:
            tier = t["sensitivity_tier"] if "sensitivity_tier" in t.keys() else "S0"
            title = t["title"] if tier == "S0" else "（谨慎待办，正文不展示）"
            print(f"- {title}" + (f" （{t['due_at']} 到期）" if t["due_at"] else ""))


def cmd_recall(a):
    """按话题捞：when: 标签对上话题的优先，过期的跳过。"""
    c = conn()
    topic = unicodedata.normalize("NFKC", a.topic).lower()
    words = [w for w in re.split(r"[\s,，、/]+", topic) if len(w) >= 2]
    # 先在 SQL 里用 LIKE 粗筛一遍，Python 只算候选的衰减，别把整库搬进来
    tokens = words or [topic]
    where = " OR ".join(["body LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\'"] * len(tokens))
    params = []
    for w in tokens:
        esc = w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params += [f"%{esc}%", f"%{esc}%"]
    rows = c.execute(
        "SELECT id, kind, body, weight, tags, sensitivity_tier, created_at, updated_at, "
        f"half_life_days FROM memory WHERE {where}", params).fetchall()
    hits = []
    for r in rows:
        if _drop_expired(r["tags"]):
            continue
        eff = _decay(r)
        if eff < 0.6:      # 已经淡到快没了，不再主动捞
            continue
        whens = [t[5:].lower() for t in _tags(r["tags"]) if t.startswith("when:") and len(t) > 5]
        # 老条目没有 when: 标签，普通标签也算一点，不然整库捞不动
        others = [t.lower() for t in _tags(r["tags"])
                  if not t.startswith(("when:", "drop:")) and len(t) >= 2]
        score = 0
        for wl in whens:
            if wl in topic or topic in wl:
                score += 3
            elif any(x in wl or wl in x for x in words):
                score += 1
        for wl in others:
            if wl in topic or topic in wl or any(x in wl or wl in x for x in words):
                score += 1
        if score == 0 and words and any(
                w in unicodedata.normalize("NFKC", r["body"]).lower() for w in words):
            score = 1
        if score:
            hits.append((score, eff, r))
    if not hits:
        print("这个话题没捞到东西。")
        return
    hits.sort(key=lambda x: (-x[0], -x[1], -x[2]["id"]))
    for s, eff, r in hits[: a.n]:
        tier = r["sensitivity_tier"] or "S0"
        mark = "" if tier == "S0" else f" [{tier}]"
        whens = ",".join(t[5:] for t in _tags(r["tags"]) if t.startswith("when:"))
        body = short(r["body"]) if tier == "S0" else "（谨慎内容，正文不进上下文）"
        print(f"#{r['id']} [{r['kind']}]w{r['weight']}·{eff:.1f}{mark} {body}"
              + (f"  (when:{whens})" if whens else ""))


def cmd_archive(a):
    """把太久远的 event 导成 JSONL 再从库里删，控制库体量。"""
    c = conn()
    rows = c.execute(
        "SELECT id, subject_id, kind, body, weight, tags, source, sensitivity_tier, created_at "
        "FROM memory WHERE kind='event' AND created_at IS NOT NULL "
        "AND created_at < date('now','localtime', ?)",
        (f'-{a.days} days',)).fetchall()
    if not rows:
        print(f"没有超过 {a.days} 天的 event 要归档。")
        return
    outdir = os.path.join(os.path.dirname(db_path()), "archive")
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, f"events-{date.today().isoformat()}.jsonl")
    with open(out, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(dict(r), ensure_ascii=False) + "\n")
    with c:
        c.executemany("DELETE FROM memory WHERE id=?", [(r["id"],) for r in rows])
    print(f"归档 {len(rows)} 条 → {out}")


def cmd_touch(a):
    """被用到的记忆更新一遍时间戳，半衰期重新计时——这正是「用进废退」。"""
    c = conn()
    if _DEGRADED:
        p = _journal_append({"op": "touch", "id": a.id,
                             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print(f"库写不了，刷新先记在账本：{p}（replay 时执行）")
        return
    with c:
        n = c.execute("UPDATE memory SET updated_at=datetime('now','localtime') WHERE id=?",
                      (a.id,)).rowcount
    print("时间戳刷新了，半衰期重新算。" if n else "没这条。")


def cmd_replay(a):
    """库修好之后，把账本里攒的条目收回去。"""
    global _DEGRADED
    here = os.path.abspath(db_path())
    allrecs = [r for r in _journal_read() if r.get("op") in ("add", "thread", "regress")]
    others = [r for r in allrecs if r.get("db") and r.get("db") != here]
    recs = allrecs if a.all else [r for r in allrecs if not r.get("db") or r.get("db") == here]
    if not recs:
        print("账本是空的，没什么要收回来的。")
        return
    _DEGRADED = False
    c = conn()
    if _DEGRADED:
        print("库还是写不了，先别 replay。")
        raise SystemExit(2)
    n = 0
    with c:
        for r in recs:
            if r.get("op") == "thread":
                c.execute("INSERT INTO thread(title, detail, due_at, sensitivity_tier) "
                          "VALUES(?,?,?,?)",
                          (r.get("title") or "", r.get("detail"), r.get("due"),
                           r.get("tier") or detect_tier((r.get("title") or "") + (r.get("detail") or ""))))
                n += 1
                continue
            if r.get("op") == "regress":
                c.execute("INSERT INTO regress(question, wrong, right, memory_id) VALUES(?,?,?,?)",
                          (r.get("question") or "", r.get("wrong"), r.get("right"), r.get("memory")))
                n += 1
                continue
            body = r.get("body") or ""
            if not body.strip():
                continue
            tier = r.get("tier") or detect_tier(body)
            if tier == "S3":
                continue
            sid = None
            if r.get("subject"):
                row = c.execute("SELECT id FROM subject WHERE name=?", (r["subject"],)).fetchone()
                sid = row["id"] if row else c.execute(
                    "INSERT INTO subject(name) VALUES(?)", (r["subject"],)).lastrowid
            try:
                c.execute("INSERT INTO memory(kind,body,weight,tags,source,subject_id,body_norm,"
                          "sensitivity_tier,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                          (r.get("kind", "fact"), body, r.get("weight", 3), r.get("tags"),
                           r.get("source"), sid, _norm(body), tier, r.get("at")))
                n += 1
            except sqlite3.IntegrityError:
                continue
    skipped = [r for r in _journal_read() if r.get("op") in ("forget", "done", "touch", "evidence")]
    done = journal_path() + ".done"
    try:
        os.replace(journal_path(), done)
    except OSError:
        pass
    if skipped:
        print(f"另有 {len(skipped)} 条按编号的操作（删除/结单/刷新/出处）没收：账本里的编号和新库对不上，请手动处理。")
    if others and not a.all:
        print(f"账本里还有 {len(others)} 条是别的库的，用 --all 才会一起收。")
    print(f"收回来 {n} 条，账本改名成 {os.path.basename(done)}")


def cmd_retag(a):
    """规则改过之后重判一遍敏感级。默认只看不改，加 --apply 才落库。"""
    c = conn()
    rows = c.execute("SELECT id, body, sensitivity_tier FROM memory").fetchall()
    diff = []
    for r in rows:
        new = detect_tier(r["body"])
        if new != (r["sensitivity_tier"] or "S0"):
            diff.append((r["id"], r["sensitivity_tier"] or "S0", new, r["body"]))
    if not diff:
        print("敏感级都对，没要改的。")
        return
    for i, old, new, body in diff:
        print(f"#{i} {old}→{new} {short(body, 40)}")
    if not a.apply:
        print(f"-- {len(diff)} 条会变，加 --apply 才真改。")
        return
    with c:
        for i, old, new, body in diff:
            c.execute("UPDATE memory SET sensitivity_tier=? WHERE id=?", (new, i))
    print(f"改了 {len(diff)} 条。")


def cmd_backup(a):
    """整库热备份：SQLite 官方 backup API，写一半也能拿到一致的副本。"""
    src = db_path()
    if os.path.exists(src) and os.path.getsize(src) > 0:
        try:
            _claim_or_refuse(src)
        except sqlite3.DatabaseError:
            sys.exit("备份中止：库读不了（可能损坏），先别复制它。")
        except SystemExit:
            raise
    if not os.path.exists(src):
        sys.exit("库还不存在，没什么可备的。")
    outdir = os.path.join(os.path.dirname(src), "backup")
    os.makedirs(outdir, exist_ok=True)
    dst = os.path.join(outdir, f"facts-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db")
    s = sqlite3.connect(src)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    print(f"备份好了 → {dst}")


def cmd_evidence(a):
    c = conn()
    if _DEGRADED:
        p = _journal_append({"op": "evidence", "memory": a.memory, "source": a.source,
                             "quote": a.quote, "confidence": a.confidence,
                             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print(f"库写不了，出处先记在账本：{p}（replay 时执行）")
        return
    with c:
        cur = c.execute(
            "INSERT INTO evidence(memory_id, source, quote, confidence) VALUES(?,?,?,?)",
            (a.memory, a.source, a.quote, a.confidence),
        )
    print(f"挂了出处 evidence#{cur.lastrowid} -> memory#{a.memory}")


def cmd_regress(a):
    c = conn()
    if _DEGRADED:
        p = _journal_append({"op": "regress", "question": a.question, "wrong": a.wrong,
                             "right": a.right, "memory": a.memory,
                             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        print(f"库写不了，错题先记在账本：{p}（replay 时执行）")
        return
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

s = sub.add_parser("recall", help="按话题捞该想起来的")
s.add_argument("topic")
s.add_argument("-n", type=int, default=8)
s.set_defaults(func=cmd_recall)

s = sub.add_parser("archive", help="把太老的 event 归档出库")
s.add_argument("--days", type=int, default=180)
s.set_defaults(func=cmd_archive)

s = sub.add_parser("touch", help="刷新某条的半衰期计时")
s.add_argument("id", type=int)
s.set_defaults(func=cmd_touch)

s = sub.add_parser("replay", help="库修好后把账本收回来")
s.add_argument("--all", action="store_true", help="连别的库的账本一起收")
s.set_defaults(func=cmd_replay)

s = sub.add_parser("retag", help="规则改后重判敏感级（默认只看）")
s.add_argument("--apply", action="store_true", help="真的改库")
s.set_defaults(func=cmd_retag)

s = sub.add_parser("backup", help="整库热备份")
s.set_defaults(func=cmd_backup)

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