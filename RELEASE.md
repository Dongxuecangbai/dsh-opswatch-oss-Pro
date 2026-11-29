# v0.2.1（2026-11-30）

修的是第三方验收（5.0 那轮）挑出来的洞。

## 修了什么

**降级（原来只做了 add）**
- add / thread / regress / evidence / forget / done / touch 写不进去时，全部落账本并说清楚
- `replay` 收 add / thread / regress；按编号的操作（删除/结单/刷新/出处）明确告知「编号对不上，请手动处理」，不假装收了
- 临时账本改成全局路径，任何一条库路径下都能 `replay` 回来

**自锁**
- 缺 `sql/facts.sql` 时用内嵌 DDL 建库，现在会盖归属章，下一条命令不会再把自己当外人

**归属守卫**
- `seed_halluc.py`、`memo.py backup` 现在也认库，不再往别人的库写/复制
- `backup` / `ops.py` / `halluc.py` 遇到损坏库给一句话拒绝，不裸 traceback

**面板与隐私**
- 最近几条改成按时间倒序；先过滤过期再取 6 条（原来先 LIMIT 24 再过滤，可能空）
- `drop:` 过期比较用本地日期（原来用 UTC，+08 凌晨会多显示一天）
- 待办标题按敏感级遮罩（面板和 `brief` 都改了）

**发布包**
- 不再包含 `scan/`、`module/`（脚本体检还没验证完）
- README 重写成 v0.2 的实际状态；补 `docs/AGENTS.example.md`

## 测试

`node test/smoke.mjs` → 36 项全过。
另外手工验证：坏库下六种写命令全部落账本、修好后 replay 收回、只读路径的账本能收回、外来库拒写、损坏库三个 CLI 都不裸崩。

## 仍然不能

- 不防格机、不自动注入上下文、不认语义
