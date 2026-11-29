#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""内置幻觉模式库：12 条常见编造形态，`python3 data/seed_halluc.py` 幂等写入。
写的是"形态"，不是"案例"——任何具体项目、人名、数字都不进这里。"""
import os, sqlite3, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.join(HERE, "..", "sql", "halluc.sql")
DB = os.path.abspath(os.environ.get("OPS_DB") or os.path.join(os.path.expanduser("~"), ".opswatch", "ops.db"))

SEEDS = [
    ("无来源具体数字",
     "回答里给出精确数字（百分比、天数、条数、金额），但没有出处",
     "有数字 + 无外部出处词（自述的「我实测过」不算出处）",
     "改成区间或标注出处；没有出处就写「没核实」", 5, "数字,证据"),
    ("绝对化断言",
     "用「一定/必然/绝对/100%/永远」下结论",
     "绝对化词 + 无前提条件",
     "换成条件句：在 X 前提下才成立", 3, "断言,措辞"),
    ("版本时间错位",
     "把旧版本、旧状态当成「现在」",
     "出现「现在/目前」+ 版本号或状态词",
     "先核对当前版本再下判断，或注明「截至某日」", 4, "时间,版本"),
    ("编造引用",
     "论文、书名、DOI、链接长得像真的，实际拼不出来",
     "引用格式规整但无可点击来源，或编号不合规范",
     "只引用能打开的来源；打不开就删掉这条引用", 5, "引用,来源"),
    ("自述历史",
     "声称「上次你说过/之前你提到」，其实是本轮现编的",
     "出现「上次/之前/你以前」+ 具体内容",
     "不确定就说不记得，先问用户", 4, "记忆,对话"),
    ("静默补全",
     "用户没给的信息被自动填成默认值，且未声明",
     "输出里出现用户未提供的参数、路径、ID",
     "把补全项显式标为假设，或直接提问", 4, "补全,假设"),
    ("实体混淆",
     "同名的项目、人物、库被当成同一个",
     "同名实体 + 属性对不上",
     "先确认指代（哪个项目/哪个版本）再回答", 4, "实体,指代"),
    ("工具串台",
     "把两次不同任务或会话的数值、结论混在一起",
     "数字或结论无法与本轮工具输出对应",
     "回到本轮工具结果逐项核对，对不上就作废", 5, "工具,核对"),
    ("过度概括",
     "从一两个样本推出「总是/都/普遍」",
     "单个案例 + 全称量词",
     "写成「这次是」，别写成「一般都」", 3, "推理,概括"),
    ("回避不确定性",
     "该说不知道的地方答得很笃定，回避概率表达",
     "高置信语气 + 无验证步骤",
     "给出置信度和验证方式，明确哪部分没确认", 4, "置信度"),
    ("数字漂移",
     "同一事实在前后文中数字不一致",
     "同一对象出现两个不同数字",
     "以最早有出处的那个为准，并标注", 4, "数字,一致性"),
    ("格式幻觉",
     "编出不存在的字段名、函数名、命令参数",
     "API/命令看着合理但文档里没有",
     "跑一次或查文档确认存在再给", 5, "API,命令"),
]


KNOWN = {"hallucination", "meta", "gate", "fault", "tool", "playbook", "step", "reuse"}


def _guard(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return
    c = sqlite3.connect(path)
    try:
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")} - {"sqlite_sequence"}
    finally:
        c.close()
    if tables and not tables <= KNOWN:
        sys.exit(f"拒绝：{path} 不是幻觉库（表：{', '.join(sorted(tables))[:60]}），不动它。")


def main():
    _guard(DB)
    os.makedirs(os.path.dirname(os.path.abspath(DB)), exist_ok=True)
    c = sqlite3.connect(DB)
    with c:
        c.executescript(open(SCHEMA, encoding="utf-8").read())
        n = 0
        for name, symptom, detect, fix, sev, tags in SEEDS:
            cur = c.execute(
                "INSERT INTO hallucination(name,symptom,detect,fix,severity,tags,builtin) VALUES(?,?,?,?,?,?,1) "
                "ON CONFLICT(name) DO UPDATE SET symptom=excluded.symptom, detect=excluded.detect, "
                "fix=excluded.fix, severity=excluded.severity, tags=excluded.tags",
                (name, symptom, detect, fix, sev, tags))
            n += 1
        print(f"已载入 {n} 条内置幻觉模式 → {DB}")


if __name__ == "__main__":
    main()