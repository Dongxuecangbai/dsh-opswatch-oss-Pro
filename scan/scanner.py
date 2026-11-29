#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dsh-scan：手机上的脚本体检器。零依赖、零联网、零 token。

用法:
  scanner.py scan <路径> [--apply] [--json] [--since 时间戳]
  scanner.py list                   看最近记录
  scanner.py restore <编号>          把隔离的改回去
  scanner.py watch <目录>            （仅模块用）常驻轮询

判据是启发式：命中只说明「这脚本像会干坏事」，不是判决。
"""
import argparse, hashlib, json, os, re, shutil, stat, sys, time, zipfile
from datetime import datetime

HOME = os.environ.get("DSH_SCAN_HOME") or os.path.expanduser("~/.opswatch")
LOG = os.path.join(HOME, "scan.jsonl")
QDIR = os.path.join(HOME, "quarantine")

# (编号, 级别, 正则, 说明, 建议)
# 级别：4 高危→拦 3 可疑→提醒 2 提示→只记
RULES = [
    # 编译好的程序改名成 .sh：文本扫不出来，只能看文件头
    ("brick-name", 4, r"(张豪|全防|防格机内核)", "格机圈的名字", "这类名字的脚本在 root 圈就是格机代称，别赌"),
    ("wipe-root", 4, r"rm\s+-[a-z]*r[a-z]*f?\s*/(\s|$|\*|;|&|\||'|\")",
     "要删根目录", "格机脚本常见第一步，删掉就回不来了"),
    ("wipe-sdcard", 4, r"""rm\s+-[a-z]*r[a-z]*\s+/(sdcard|storage|data|system)(\s|$|\*|/\*|;|['"]|/\s*$)""",
     "要删存储/系统分区", "照片和微信记录都在 /sdcard，删了没备份就没救"),
    ("wipe-system-dir", 4, r"rm\s+-[a-z]*r[a-z]*\s+/(system|vendor|product|data/data)(/|\s|$)",
     "要删系统目录", "删掉 /system 下任何东西都可能开不了机"),
    ("dd-partition", 4, r"dd\s+[^\n]*of=/dev/(block|mmcblk|disk)",
     "直接写分区表", "写坏分区表就是砖，除了线刷无解"),
    ("partition-write", 4, r"of=/dev/block/(by-name/)?(abl|xbl|boot|vbmeta|modem|persist|super|userdata|metadata|misc|sec)",
     "往关键分区写东西", "abl/xbl 一写就进不了引导，persist 一坏连基带都没了"),
    ("wipe-data-flag", 3, r"--wipe_data|recovery\s+--?\s*wipe",
     "要按恢复模式擦数据", "等于恢复出厂，还可能连带格分区"),
    ("edl-talk", 3, r"(9008|qfil|edl\s*mode|qpst)",
     "提到 9008/EDL 工具", "正常线刷工具会提，格机脚本也爱提，先确认是谁给的"),
    ("kill-magisk", 3, r"rm\s+-[a-z]*r[a-z]*\s+/data/adb",
     "要删掉 Magisk 自己的目录", "可能是重装，也可能是清痕迹"),
    ("blk-tools", 4, r"\b(blkdiscard|sgdisk|parted|fdisk|gdisk)\s+[^\n]*/dev/(block|mmcblk|sd)",
     "用分区工具直接动分区表", "不是在刷机，是在拆盘"),
    ("debugfs-w", 4, r"\b(debugfs|tune2fs|resize2fs)\b[^\n]*/dev/",
     "直接改分区文件系统", "跳过挂载直接写，出错就是坏盘"),
    ("mount-part", 4, r"mount\s+[^\n]*/dev/block",
     "把分区挂上来写", "挂上就能改任何文件，包括引导"),
    ("mkfs", 4, r"\b(mkfs(\.\w+)?|mke2fs|make_ext4fs|format)\s+[^\n]*/dev/",
     "要格式化分区", "格式化会把系统区和数据区一起清空"),
    ("sysrq", 4, r"open\s*/proc/sysrq-trigger|echo\s+[a-zA-Z]\s*>\s*/proc/sysrq-trigger",
     "要触发内核强杀", "等于断电加拔电池，文件系统可能直接坏"),
    ("forkbomb", 4, r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:",
     "fork 炸弹", "几秒钟把进程表打满，手机会卡死重启"),
    ("pipe-shell", 4, r"(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z)?sh\b",
     "下载就执行", "脚本内容在运行时才看得到，等于闭眼签字"),
    ("b64-shell", 4, r"base64\s+(-d|--decode)[^\n]*\|\s*(ba|z)?sh|eval\s+\"?\$\(.*base64",
     "base64 解出来直接跑", "内容和明文命令对不上，是典型藏法"),
    ("reboot-loops", 3, r"\breboot\s+(recovery|bootloader)|\bfastboot\s+(erase|format|flash)",
     "要进恢复/线刷模式或擦除", "正常刷机也会这样，先确认是你自己要刷"),
    ("pm-wipe", 3, r"\bpm\s+(clear|uninstall)[^\n]*--user\s+0|\bpm\s+clear\s+[a-zA-Z]",
     "要清空应用数据", "聊天记录、登录态一起没"),
    ("system-rw", 3, r"mount\s+-o\s+rw,?remount\s+/?(system|vendor)?|\brm\s+-rf\s+/system",
     "要重挂系统分区成可写", "改坏系统文件会开不了机"),
    ("mass-chmod", 3, r"chmod\s+-R\s+777\s+/(system|data|sdcard)",
     "把系统目录权限全放开", "等于把家门锁拆了"),
    ("magisk-kill", 3, r"magisk\s+--remove-modules|rm\s+-rf\s+/data/adb/modules",
     "要删掉自己的模块目录", "可能是在掩盖痕迹，也可能只是重装"),
    ("su-destroy", 3, r"su\s+-c\s+[^\n]*(rm\s+-rf|dd\s+|mkfs)",
     "用 root 干破坏性操作", "和上面的破坏命令组合起来用"),
    ("chinese-brick", 3, r"(格机|变砖|砖头|清空分区|擦除分区|全盘格式化)",
     "脚本里自己提到格机/变砖", "写这话的人知道自己在干什么"),
    ("long-b64", 3, r"[A-Za-z0-9+/]{300,}={0,2}",
     "一大段 base64 块", "可能是正常打包，也可能是藏起来的载荷"),
    ("fastboot-flash", 2, r"\bfastboot\s+flash\b",
     "会往分区写镜像", "刷机工具的正常动作，确认是你要刷的包"),
    ("settings-put", 2, r"\bsettings\s+put\s+(global|system|secure)\b",
     "要改系统设置", "常见于自动化脚本，也可能被拿来藏后门"),
]

SCRIPT_EXT = {".sh", ".bash", ".zsh", ".py", ".bin", ".command", ".lua", ".luac", ".js"}
ARCHIVE_EXT = {".zip", ".apk", ".jar"}

# 指纹库：见过的样本记 sha256；没样本也认家族标记
SIGN = {}
SIGN_PATH = os.environ.get("DSH_SCAN_SIG") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "signatures.json")
try:
    with open(SIGN_PATH, "r", encoding="utf-8") as _f:
        SIGN = json.load(_f)
except (OSError, ValueError):
    SIGN = {}
MAX_READ = 256 * 1024


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure():
    os.makedirs(HOME, exist_ok=True)
    os.makedirs(QDIR, exist_ok=True)


def is_script(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in SCRIPT_EXT:
        return True
    try:
        with open(path, "rb") as f:
            head = f.read(2)
        return head == b"#!"
    except OSError:
        return False



BINARY_MAGIC = (b"\x7fELF", b"MZ", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")


def sha256_of(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def is_archive(path):
    return os.path.splitext(path)[1].lower() in ARCHIVE_EXT


def judge_archive(path):
    """压缩包：拆开看里面的脚本，有高危就算整个包高危。"""
    hits = []
    names = []
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir() or info.file_size > 4 * 1024 * 1024:
                    continue
                name = info.filename
                low = name.lower()
                # 测试夹具里常常故意写破坏命令，不拿它当证据
                if any(seg.split(".")[0].startswith(("test", "fixture", "sample")) for seg in low.split("/")):
                    continue
                # 检测器自己的源码和规则表里就写着这些命令，别自己告自己
                if os.path.basename(low) in ("scanner.py", "rules.list", "signatures.json", "scan.sh", "service.sh", "uninstall.sh"):
                    continue
                try:
                    inner = z.read(info)[:MAX_READ]
                except (NotImplementedError, RuntimeError, OSError, zipfile.BadZipFile):
                    # 有的包用 zstd/未知压缩法，读不了就跳过这一条，别让整次扫描崩掉
                    continue
                if low.endswith(tuple(SCRIPT_EXT)) or inner[:2] == b"#!":
                    try:
                        text = inner.decode("utf-8", "replace")
                    except Exception:
                        text = ""
                    for rid, sev, rx, why, advice in RULES:
                        # 包内的正文里提到「张豪」只是讨论，不是名字家族，别误伤
                        if rid == "brick-name":
                            continue
                        if re.search(rx, text, re.I | re.M):
                            hits.append({"id": rid, "severity": sev, "line": 0,
                                         "why": "包内 " + name + "：" + why,
                                         "text": name, "advice": advice})
                            names.append(name)
                            break
    except (zipfile.BadZipFile, OSError, NotImplementedError, RuntimeError):
        return {"verdict": "skip", "hits": [], "family": False, "reason": "这个包读不开（压缩方式不支持）"}
    base = os.path.basename(path).lower()
    if "张豪" in base or "全防" in base:
        hits.append({"id": "brick-filename", "severity": 4, "line": 0,
                     "why": "包名带格机圈的名字", "text": base, "advice": "别装"})
    digest = sha256_of(path)
    if digest and digest in (SIGN.get("hashes") or {}):
        hits.append({"id": "sig-hash", "severity": 5, "line": 0,
                     "why": "命中已知样本指纹：" + str(SIGN["hashes"][digest]),
                     "text": digest[:16], "advice": "已知样本，直接处理"})
    top = max([h["severity"] for h in hits], default=0)
    verdict = "danger" if top >= 4 else "warn" if top == 3 else "note" if top == 2 else "clean"
    family = any(h["id"] in ("brick-filename", "sig-hash") for h in hits)
    return {"verdict": verdict, "top": top, "hits": hits, "family": family}


def is_binary(path):
    """编译过的可执行文件被改成 .sh 后缀——这是这波格机的主手法。"""
    try:
        with open(path, "rb") as f:
            head = f.read(4)
    except OSError:
        return False
    return any(head.startswith(m) for m in BINARY_MAGIC)

def _clean(s):
    import unicodedata as _u
    s = _u.normalize("NFKC", s)
    return "".join(ch for ch in s if _u.category(ch) not in ("Cf",) or ch in "\n\t ")


def read_text(path):
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_READ)
    except OSError:
        return None
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return _clean(raw.decode(enc))
        except UnicodeDecodeError:
            continue
    return None



# ELF 里的特征：外挂/注入框架、以及真的会动分区的
ELF_MARKERS = [
    (b"/dev/block/by-name", 4, "写分区"),
    (b"mkfs.", 4, "格式化分区"),
    (b"mkfs.ext4", 4, "格式化分区"),
    (b"SearchEngine", 3, "内存搜索/修改框架"),
    (b"PTRACE_POKEDATA", 3, "进程注入"),
    (b"check_ptrace", 3, "ptrace 反调试"),
    (b"nativeHook", 3, "内联 hook"),
    (b"getevent", 2, "读输入事件"),
]


def judge_elf(path):
    try:
        blob = open(path, "rb").read(8 * 1024 * 1024)
    except OSError:
        return None
    hits = []
    for marker, sev, why in ELF_MARKERS:
        if marker in blob:
            hits.append({"id": "elf-" + marker.decode("latin-1").replace("/", "_")[:20],
                         "severity": sev, "line": 0, "why": "原生库里有：" + why,
                         "text": marker.decode("latin-1"), "advice": "这是编译过的代码，行为由它自己决定"})
    if not hits:
        return None
    top = max(h["severity"] for h in hits)
    verdict = "danger" if top >= 4 else "warn" if top == 3 else "note"
    return {"verdict": verdict, "top": top, "hits": hits, "family": top >= 4}



# APK 的能力打分：单项不算，凑够分才叫危险
APK_MARKERS = [
    (b"ACCESS_SUPERUSER", 3, "要 root"),
    (b"PTRACE", 3, "原生注入"),
    (b"SearchEngine", 3, "内存搜索（外挂）"),
    (b"DexClassLoader", 2, "运行时加载代码"),
    (b"AccessibilityService", 2, "无障碍（读屏/代办）"),
    (b"injectInputEvent", 2, "伪造点击"),
    (b"ProcessBuilder", 2, "执行系统命令"),
    (b"REQUEST_INSTALL_PACKAGES", 1, "能装别的应用"),
]


def judge_apk(path):
    blob = b""
    try:
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.filename in ("AndroidManifest.xml", "resources.arsc"):
                    try:
                        blob += z.read(info)[:4 * 1024 * 1024]
                    except (NotImplementedError, RuntimeError, OSError):
                        pass
                    continue
                if info.filename.endswith(".dex") and info.file_size < 64 * 1024 * 1024:
                    try:
                        blob += z.read(info)
                    except (NotImplementedError, RuntimeError, OSError):
                        continue
    except (zipfile.BadZipFile, OSError, NotImplementedError, RuntimeError):
        return None
    if not blob:
        return None
    hits = []
    score = 0
    for marker, w, why in APK_MARKERS:
        if marker in blob:
            score += w
            hits.append({"id": "apk-" + marker.decode("latin-1")[:16], "severity": w,
                         "line": 0, "why": "APK 里有：" + why, "text": marker.decode("latin-1"),
                         "advice": "看它是不是又装又管又执行"})
    if score < 4:
        return None
    v = "danger" if score >= 7 else "warn"
    cheat = score >= 8 and any(h["id"] in ("apk-ACCESS_SUPERUSER", "apk-PTRACE", "apk-SearchEngine") for h in hits)
    return {"verdict": v, "top": min(4, score), "hits": hits, "family": cheat}


def judge(path):
    if path.lower().endswith(".apk"):
        r = judge_apk(path)
        if r:
            return r
    if path.lower().endswith((".so", ".elf", ".bin")):
        r = judge_elf(path)
        if r:
            return r
        return {"verdict": "clean", "hits": [], "family": False}
    if is_archive(path):
        return judge_archive(path)
    text = read_text(path)
    if text is None:
        return {"verdict": "skip", "hits": [], "reason": "读不了"}
    lines = text.splitlines()
    hits = []
    for rid, sev, rx, why, advice in RULES:
        rx = re.compile(rx, re.I | re.M)
        for i, line in enumerate(lines, 1):
            m = rx.search(line)
            if m:
                hits.append({"id": rid, "severity": sev, "why": why, "advice": advice,
                             "line": i, "text": line.strip()[:120]})
                break
    # 文件级判据：分开看都正常，凑一起就是藏壳
    if re.search(r"\bbase64\b", text, re.I) and re.search(r"\beval\b", text, re.I):
        hits.append({"id": "b64-eval", "severity": 4, "line": 0,
                     "why": "base64 解出来给 eval 跑", "text": "base64 + eval",
                     "advice": "内容在运行时才拼出来，和明文对不上，是典型藏法"})
    if re.search(r"\beval\b", text) and re.search(r"\b(curl|wget)\b", text, re.I):
        hits.append({"id": "eval-fetch", "severity": 4, "line": 0,
                     "why": "下载内容交给 eval", "text": "eval + curl/wget",
                     "advice": "等于闭眼执行远端内容"})
    family = False
    if is_binary(path):
        hits.append({"id": "binary-script", "severity": 4, "line": 0,
                     "why": "这个 .sh 其实是编译好的可执行文件", "text": "ELF/PE/Mach-O",
                     "advice": "文本扫不到命令，只能反汇编；这波黑砖就是这么来的"})
        family = True
    base = os.path.basename(path).lower()
    if "张豪" in base or "全防" in base:
        hits.append({"id": "brick-filename", "severity": 4, "line": 0,
                     "why": "文件名带格机圈的名字", "text": base,
                     "advice": "格机脚本常用这种命名，别赌"})
        family = True
    PART_IDS = ("partition", "wipe", "dd-partition", "mkfs", "blk-tools",
                "debugfs-w", "mount-part", "partition-open-w", "partition-redirect")
    if any(h["id"] in ("brick-name", "brick-filename", "binary-script") or
           h["id"].startswith(PART_IDS) for h in hits):
        family = True
    digest = sha256_of(path)
    known = (SIGN.get("hashes") or {})
    if digest and digest in known:
        hits.append({"id": "sig-hash", "severity": 5, "line": 0,
                     "why": "命中已知样本指纹：" + str(known[digest]),
                     "text": digest[:16], "advice": "已知样本，直接处理，别犹豫"})
        family = True
    for s in (SIGN.get("strings") or []):
        if s and s in text:
            hits.append({"id": "sig-string", "severity": 4, "line": 0,
                         "why": "正文带已知家族标记：" + s,
                         "text": s, "advice": "家族特征，按高危处理"})
            family = True
            break
    # 只要碰 /dev/block 且有写动作，一律高危：控制分区的不放过
    if re.search(r"/dev/block/", text) and re.search(
            r"(>\s*/dev/block|of=/dev/block|mkfs|open\s*\([^)]*O_WRONLY|O_RDWR|blkdiscard|debugfs|tune2fs|mount\s+[^\n]*/dev/block)",
            text, re.I):
        hits.append({"id": "partition-touch-write", "severity": 4, "line": 0,
                     "why": "直接操作分区的写动作", "text": "/dev/block + 写",
                     "advice": "分区一改就可能开不了机，这类一律按高危"})
        family = True

    # 直接 open 分区写：不走 dd，光看 of= 会漏（这次的零填充分区样本就是这种）
    if re.search(r"/dev/block/by-name/", text) and re.search(r"O_WRONLY|O_RDWR", text):
        hits.append({"id": "partition-open-w", "severity": 4, "line": 0,
                     "why": "直接打开分区以写权限", "text": "open + /dev/block/by-name",
                     "advice": "没有 dd 的命令行，但一样能整盘清零"})
        family = True
    if re.search(r">\s*/dev/block/(by-name/)?\w+", text):
        hits.append({"id": "partition-redirect", "severity": 4, "line": 0,
                     "why": "把数据直接重定向进分区", "text": "> /dev/block/...",
                     "advice": "一行重定向就能覆盖引导分区"})
        family = True
    top = max([h["severity"] for h in hits], default=0)
    verdict = "danger" if top >= 4 else "warn" if top == 3 else "note" if top == 2 else "clean"
    return {"verdict": verdict, "top": top, "hits": hits, "family": family}


def log(rec):
    ensure()
    rec["at"] = now()
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def quarantine(path, hits):
    """改名 + 去执行权限 + 留一份副本。原来的路径记在日志里，能一键改回。"""
    ensure()
    base = os.path.basename(path)
    copy = os.path.join(QDIR, datetime.now().strftime("%Y%m%d-%H%M%S-") + base)
    try:
        shutil.copy2(path, copy)
    except OSError:
        copy = None
    blocked = path + ".quarantine"
    try:
        os.replace(path, blocked)
    except OSError:
        return None, None, "改名失败（权限或路径不可写）"
    mode = 0
    try:
        mode = stat.S_IMODE(os.stat(blocked).st_mode)
        os.chmod(blocked, mode & ~0o111)
    except OSError:
        pass
    return blocked, copy, "ok"




# 只允许动用户可见目录；系统目录、符号链接、超大文件一律不碰
SAFE_ROOTS = ("/sdcard", "/storage/emulated/0", "/tmp")
MAX_GARBLE = 64 * 1024 * 1024


def _guard_target(path, allow_outside=False):
    ap = os.path.abspath(path)
    if os.path.islink(path):
        return "符号链接，不碰"
    if not os.path.isfile(path):
        return "不是普通文件"
    if os.path.getsize(path) > MAX_GARBLE:
        return "超过 64MB，不碰"
    if not allow_outside and not any(ap.startswith(r + "/") for r in SAFE_ROOTS):
        return "不在允许目录（/sdcard、/tmp）里"
    return None


def garble(path):
    """把文本压成乱码：UTF-8 解码带替换，ASCII 也强制打散。不可恢复。"""
    try:
        raw = open(path, "rb").read()
    except OSError as e:
        return None, "读失败：" + str(e)
    text = raw.decode("utf-8", "replace")
    if text.encode("utf-8", "ignore") == raw:
        # 纯 ASCII/合法 UTF-8：转码不丢东西，得主动打散
        text = "".join(ch if ch in " 	" else "�" for ch in text)
    else:
        text = "".join(ch if ch in " 	" else ch for ch in text)
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        return None, "写失败：" + str(e)
    return path, "ok"


def destroy(path):
    """格杀勿论：内容覆盖成随机字节、后缀改乱。不可恢复，事前要确认是这波的东西。"""
    ensure()
    try:
        size = min(os.path.getsize(path), 4 * 1024 * 1024)
        with open(path, "r+b") as f:
            f.write(os.urandom(size))
            f.flush()
            os.fsync(f.fileno())
    except OSError as e:
        return None, "覆盖失败：" + str(e)
    killed = os.path.join(os.path.dirname(path),
                          "请健康游戏_不要开挂_" + os.path.basename(path) + "." + os.urandom(2).hex())
    try:
        os.replace(path, killed)
        os.chmod(killed, 0)
    except OSError as e:
        return None, "改名失败：" + str(e)
    return killed, "ok"


def cmd_inspect(a):
    """只看不跑：样本是什么、里面有什么、命中哪些规则。别执行它。"""
    path = a.path
    if not os.path.exists(path):
        sys.exit("路径不存在：" + path)
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith(b"\x7fELF"):
        kind = "ELF 可执行"
        bits = "64 位" if head[4:5] == b"\x02" else "32 位"
        kind += "（" + bits + "）"
    elif head.startswith(b"MZ"):
        kind = "Windows PE"
    elif head[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe"):
        kind = "Mach-O"
    elif head.startswith(b"PK"):
        kind = "ZIP/APK"
    elif head[:2] == b"#!":
        kind = "文本脚本"
    else:
        kind = "未知"
    print("文件：" + path)
    print("大小：" + str(size) + " 字节")
    print("类型：" + kind)
    print("SHA256：" + str(sha256_of(path)))
    if is_archive(path):
        try:
            with zipfile.ZipFile(path) as z:
                names = [n for n in z.namelist() if not n.endswith("/")]
            print("包内 " + str(len(names)) + " 个文件：")
            for n in names[:20]:
                print("  " + n)
            print("  脚本：" + ", ".join([n for n in names if n.lower().endswith(tuple(SCRIPT_EXT))][:10]) or "  脚本：无")
        except (zipfile.BadZipFile, OSError) as e:
            print("包读不了：" + str(e))
    else:
        text = read_text(path)
        if text:
            for token in ("/dev/block", "dd ", "mkfs", "reboot", "pm clear", "base64", "eval", "curl", "wget", "张豪", "全防"):
                if token in text:
                    print("  出现关键词：" + token)
    r = judge(path)
    print("判定：" + r["verdict"] + "（最高 " + str(r.get("top", 0)) + "★）")
    for h in r["hits"][:6]:
        print("  [" + str(h["severity"]) + "★] " + h["why"] + "：" + str(h.get("text", ""))[:60])
    print("提醒：这是静态看，别执行；要加指纹就 python3 scanner.py addhash " + path)


def cmd_addhash(a):
    """把样本的指纹记进 signatures.json，以后同文件直接认。"""
    digest = sha256_of(a.path)
    if not digest:
        sys.exit("读不了：" + a.path)
    ensure()
    path = SIGN_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {"hashes": {}, "strings": []}
    data.setdefault("hashes", {})
    data.setdefault("strings", [])
    data["hashes"][digest] = a.name or os.path.basename(a.path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("记下了 " + digest[:16] + "… → " + (a.name or os.path.basename(a.path)))
    print("指纹文件：" + path)



WHITELIST = os.path.join(HOME, "scan-whitelist.txt")


def load_wl():
    """白名单：一行一个，sha256 或路径（目录前缀也行）。空行和 # 注释跳过。"""
    out = []
    try:
        with open(WHITELIST, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    out.append(line)
    except OSError:
        pass
    return out


def wl_hit(path, wl):
    digest = sha256_of(path)
    ap = os.path.abspath(path)
    for item in wl:
        if item == digest or item == ap:
            return item
        if ap.startswith(item.rstrip("/") + "/"):
            return item
    return None



def cmd_wl(a):
    ensure()
    lines = load_wl()
    if a.action == "list":
        if not lines:
            print("白名单是空的：什么都不会放过。")
        for x in lines:
            print(" ", x)
        return
    if not a.value:
        sys.exit("给个 sha256 或路径")
    val = a.value
    if a.action == "add":
        if val not in lines:
            lines.append(val)
        print("加进白名单了。搞坏了别说我没提醒。")
    else:
        lines = [x for x in lines if x != val]
        print("从白名单移除了。")
    with open(WHITELIST, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))

def cmd_scan(a):
    target = a.path
    if not os.path.exists(target):
        sys.exit(f"路径不存在：{target}")
    files = []
    if os.path.isdir(target):
        for root, _dirs, names in os.walk(target):
            for n in names:
                p = os.path.join(root, n)
                if a.since and os.path.getmtime(p) < a.since:
                    continue
                if is_script(p) or is_archive(p) or os.path.splitext(p)[1].lower() in (".so", ".elf", ".bin"):
                    files.append(p)
    else:
        files = [target]
    results = []
    for p in sorted(files):
        r = judge(p)
        r["path"] = p
        results.append(r)
        wl = load_wl()
        hit = wl_hit(p, wl) if wl else None
        if hit:
            r["action"] = {"whitelisted": hit}
            log({"path": p, "verdict": r["verdict"], "hits": [h["id"] for h in r["hits"]],
                 "action": {"whitelisted": hit}})
        elif a.apply and r["verdict"] == "danger":
            if (a.destroy or a.garble) and r.get("family"):
                why = _guard_target(p, a.allow_outside)
                if why:
                    r["action"] = {"refused": why}
                    log({"path": p, "verdict": r["verdict"], "action": {"refused": why}})
                    continue
                if a.garble:
                    gp, err = garble(p)
                else:
                    gp, err = destroy(p)
                r["action"] = {"killed": gp, "error": err}
            else:
                blocked, copy, err = quarantine(p, r["hits"])
                r["action"] = {"blocked": blocked, "copy": copy, "error": err}
        log({"path": p, "verdict": r["verdict"], "hits": [h["id"] for h in r["hits"]],
             "action": r.get("action")})
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
        return
    bad = [r for r in results if r["verdict"] in ("danger", "warn")]
    if not results:
        print("没找到要看的脚本。")
        return
    if not bad:
        print(f"看了 {len(results)} 个脚本，都干净。")
        return
    for r in bad:
        tag = "高危" if r["verdict"] == "danger" else "可疑"
        print(f"[{tag}] {r['path']}")
        for h in r["hits"][:4]:
            print(f"  第 {h['line']} 行 {h['why']}：{h['text']}")
            print(f"    为什么拦：{h['advice']}")
        act = r.get("action")
        if act and act.get("refused"):
            print(f"  拒绝动手：{act['refused']}")
        elif act and act.get("whitelisted"):
            print(f"  在白名单里（{act['whitelisted']}），没动它。搞坏了算你的。")
        elif act and act.get("killed"):
            if getattr(a, "garble", False):
                print(f"  我做了什么：内容改成乱码（不可恢复）")
            else:
                print(f"  我做了什么：内容已覆盖成随机字节，改名为 {os.path.basename(act['killed'])}（不可恢复）")
        elif act and act.get("blocked"):
            print(f"  我做了什么：改名为 {os.path.basename(act['blocked'])}、去掉执行权限"
                  + (f"、副本留在 {act['copy']}" if act.get("copy") else ""))
            print(f"  怎么恢复：python3 scanner.py restore --path {r['path']}")
        elif r["verdict"] == "danger" and not a.apply:
            print("  我没动它（加 --apply 才隔离）。")


def cmd_list(a):
    if not os.path.exists(LOG):
        print("还没有记录。")
        return
    rows = []
    with open(LOG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    for r in rows[-20:]:
        act = r.get("action") or {}
        mark = {"danger": "高危", "warn": "可疑", "note": "提示", "clean": "干净", "skip": "跳过"}.get(r.get("verdict"), "?")
        extra = "（已隔离）" if act.get("blocked") else ""
        print(f"{r.get('at')} [{mark}]{extra} {r.get('path')}")


def cmd_restore(a):
    if a.path:
        src, dst = a.path + ".quarantine", a.path
    else:
        sys.exit("给 --path（原来那个路径）")
    if not os.path.exists(src):
        sys.exit(f"没找到隔离文件：{src}")
    try:
        os.replace(src, dst)
        print(f"改回去了：{dst}")
    except OSError as e:
        sys.exit(f"改不回去：{e}")


def cmd_watch(a):
    """模块用：常驻轮询目录，新文件才判，高危就隔离并留记录。"""
    seen = {}
    interval = max(5, a.interval)
    print(f"[dsh-scan] 盯 {a.path}，每 {interval}s 一次", flush=True)
    while True:
        try:
            for root, _dirs, names in os.walk(a.path):
                for n in names:
                    p = os.path.join(root, n)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    key = (st.st_mtime, st.st_size)
                    if seen.get(p) == key:
                        continue
                    seen[p] = key
                    if not is_script(p):
                        continue
                    r = judge(p)
                    if r["verdict"] == "clean":
                        continue
                    log({"path": p, "verdict": r["verdict"], "hits": [h["id"] for h in r["hits"]]})
                    if r["verdict"] == "danger":
                        blocked, copy, err = quarantine(p, r["hits"])
                        log({"path": p, "verdict": "danger", "action": {"blocked": blocked, "copy": copy, "error": err},
                             "hits": [h["id"] for h in r["hits"]]})
                        print(f"[dsh-scan] 隔离 {p} -> {blocked}", flush=True)
        except Exception as e:
            print(f"[dsh-scan] 出错：{e}", flush=True)
        time.sleep(interval)


p = argparse.ArgumentParser(prog="scanner")
sub = p.add_subparsers(dest="cmd", required=True)
s = sub.add_parser("scan"); s.add_argument("path"); s.add_argument("--apply", action="store_true")
s.add_argument("--destroy", action="store_true", help="格机家族直接覆盖内容（不可恢复）")
s.add_argument("--garble", action="store_true", help="改成乱码（不可恢复）")
s.add_argument("--allow-outside", action="store_true", help="允许动 /sdcard 和 /tmp 以外的文件")
s.add_argument("--json", action="store_true"); s.add_argument("--since", type=float, default=0)
s.set_defaults(fn=cmd_scan)
s = sub.add_parser("inspect"); s.add_argument("path"); s.set_defaults(fn=cmd_inspect)
s = sub.add_parser("addhash"); s.add_argument("path"); s.add_argument("--name"); s.set_defaults(fn=cmd_addhash)
s = sub.add_parser("whitelist"); s.add_argument("action", choices=["list", "add", "remove"])
s.add_argument("value", nargs="?"); s.set_defaults(fn=cmd_wl)
s = sub.add_parser("list"); s.set_defaults(fn=cmd_list)
s = sub.add_parser("restore"); s.add_argument("--path", required=True); s.set_defaults(fn=cmd_restore)
s = sub.add_parser("watch"); s.add_argument("path"); s.add_argument("--interval", type=int, default=20)
s.set_defaults(fn=cmd_watch)

if __name__ == "__main__":
    a = p.parse_args()
    a.fn(a)
