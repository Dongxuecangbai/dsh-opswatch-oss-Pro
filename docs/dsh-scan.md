# dsh-scan 样本处理流程

## 样本放哪

`/sdcard/Download/DSH-Go/样本/`。**不要**放仓库里，`.gitignore` 已经排掉。

## 我怎么碰样本

1. **只读，不执行**。分析靠文件头、字符串、包结构，不跑它。
2. 先跑 `python3 scan/scanner.py inspect <样本>`：类型、大小、SHA256、包内脚本、命中规则。
3. 取指纹：`python3 scan/scanner.py addhash <样本> --name "张豪全防-v1"` → 写进 `scan/signatures.json`
4. 模块那条线：把哈希补进 `module/common/hashes.txt`（一行 `sha256 名字`）。
5. 补规则：从字符串/命令里提特征写进 `RULES`，同时加一条测试样本到 `scan/test.py`。
6. 跑两边测试：`python3 scan/test.py`、`busybox sh module/test_shell.sh`。

## 边界

- 指纹只认「这个文件」，改一个字节就不认；所以指纹和高危命令必须同时有。
- 压缩包里的样本只认包内的文本脚本；包内的 ELF 目前只报不拆。
- 不解包到磁盘：分析方法只在内存里读。

## 别做的事

- 不上传样本、不外发哈希以外的内容。
- 不写「已免疫」这种话：能拦的是我们见过的形态。
