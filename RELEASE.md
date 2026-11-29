# v0.3.0（2026-11-30）

第一个完整版：记忆库 + 插件 + 脚本体检（含 Magisk 模块）。

## 新增

- scan/scanner.py：脚本体检器。支持 .sh/.lua/.js/.so/ELF/.apk/.zip
  - 高危：删分区、dd 写分区、格式化、下载就执行、base64+eval、fork 炸弹、ELF 伪装 .sh、写 abl/xbl/init_boot
  - 作弊家族（root + 注入/内存搜索，分数 ≥8）：内容覆盖 + 改名「请健康游戏_不要开挂_…」
  - 其余高危：改名 .quarantine，可恢复
  - 压缩包：拆开看内部脚本；zip 用了不支持的压缩法也不崩
- module/：Magisk 模块，开机常驻盯 Download，命中就隔离并在通知里说明做了什么
- 指纹库：13 个已知样本哈希 + 家族特征串

## 测试

- 冒烟 36 项全过
- 扫描器：python 自测 + busybox ash 自测全过；300 个脏样本不崩；8 路并发正常
- 5 万条记忆：add 208ms / brief 609ms / recall 2.7s
- 坏库降级、replay 回收、真实目录误报各验一遍

## 已知边界

- recall 是词面匹配，5 万条时 2.7 秒
- 语义型谎言抓不到
- 检测器自己也是启发式，会漏
