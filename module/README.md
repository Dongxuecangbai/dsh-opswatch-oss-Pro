# DSH 脚本体检（Magisk 模块）

盯着 `/sdcard/Download`，发现像格机/砖头脚本的 `.sh` 就地改名隔离，并在通知里说清楚「我做了什么」。

## 它做什么

- 开机后常驻，每 20 秒扫一遍 Download（最多两层子目录）
- 只看脚本：`.sh .bash .zsh .command .bin` 或带 `#!` 开头的文件
- 判到**高危**（删根目录/分区、写分区表、格式化、下载就执行、base64 套壳、fork 炸弹、sysrq）：
  改名为 `xxx.sh.quarantine`、去掉执行权限、副本存 `/data/adb/dsh-scan/quarantine/`
- 判到**可疑**（进 recovery、清应用数据、重挂系统分区、自称格机）：只提醒，不动文件
- 每次动作写一行日志到 `/data/adb/dsh-scan/scan.log`

## 安装

1. `bash build-module.sh` 生成 `dist/dsh-scan-v1.0.0.zip`
2. Magisk → 模块 → 从本地安装 → 选这个 zip
3. 重启

## 卸载

Magisk 里卸载模块即可，`uninstall.sh` 会把 Download 里所有 `.quarantine` 改回原名。

## 边界

- 它只拦「照着命令行就能看出来的坏」，混淆到一定程度的脚本它看不出来
- 改名不是安全边界：人能手动改回来，它只是防手滑
- 没有 root 的设备别装；用 dsh 里的 `scanner.py` 手动扫
