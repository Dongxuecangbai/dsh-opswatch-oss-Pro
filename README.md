# opswatch-oss

给 AI 助手用的**长期记忆库**，附一套幻觉自查和干活闸门。SQLite 单文件，零第三方依赖，不需要联网，不需要 root。

## 它现在能干什么

- **记**：一条一句话，自动判敏感级（密码/密钥/证件号直接拒写；住址/收入默认拒写；病史标记后写）
- **不堆**：同一件事重复说只留一条，权重取最大；换个标点也算同一条
- **会忘**：半衰期 180 天，有效权重 = 权重 × 0.5^(龄期/180)。旧事不给它刷新就淡出；`touch` 一下重新计时
- **能捞**：`recall "<话题>"` 按 `when:` 标签捞，过期的 `drop:` 自动跳过
- **看得到**：一块面板显示记忆数、待办、快淡没、卡点、错题；S1/S2 不显示正文
- **坏不烂**：库损坏/被锁/路径不可写时，条目落进旁边的账本，库修好后 `replay` 收回

## 仓库结构

这个仓库装了两套东西，可以分开用：

- `cli/` `sql/` `plugin/` —— 长期记忆库与 dsh-go 插件（主功能）
- `scan/` `module/` —— 脚本体检器与 Magisk 模块（可选，不装不影响记忆库）

只想加记忆就只装插件；只想挡脚本就只装模块。

## 装

```sh
cd plugin && dsh plugin --profile=web add .
```
改 `lib/` 后要重启引擎。

## 用

用户不用敲命令。把下面这段粘进 AGENTS.md，助手每轮自己判断记什么、什么时候 `recall`：

```md
## 记忆判断（每轮生效）
- 默认全自动：每轮自己判断记不记、自己 recall，不要问用户。
- 该记：稳定事实（人、地点、日期、设备、偏好）、决定与承诺、情绪转折、要用的 ID 或路径。
- 不该记：寒暄、重复旧事实、工具中间输出、玩笑里的假设、只在本轮有效的细节。
- 每条带 when:（什么话题要想起）和 drop:（什么时候算过时），写进 tags。
- 话题切换用 recall "<话题>"；新会话开头跑一次 brief。
```

命令是给助手/脚本用的：

```
add / search / list / recall / brief / touch / forget
thread / done / threads / stats / subjects
evidence / regress / fixed / audit / retag
archive / backup / replay
```

## 库在哪

默认 `~/.opswatch/facts.db`；环境变量 `MEMO_DB` 可改，`MEMO_SCHEMA` 指 schema。
空值当没设；`HOME` 不可用时落当前目录并提示。

## 坏了也能用

| 坏掉的东西 | 它怎么办 |
|---|---|
| 库损坏/被锁 | 不崩，条目记账本；读命令照样从账本给你看 |
| 路径写不进去 | 落到系统临时目录的账本，任何一条库都能 `replay` 回来 |
| `sql/facts.sql` 不见了 | 建库语句内嵌在 `memo.py` 里 |
| `HOME` 没设 | 落当前目录 `.opswatch/` |
| 缺列/缺索引 | 打开时补齐，版本号记在 `PRAGMA user_version` |

硬停只有一种：**别人的库**。文件里有别的应用的表，它一个字不动。

## 测试

```sh
node test/smoke.mjs
```
38 项，用临时 HOME，不碰真实库。

## 边界

- 只抓形态，不做事实校验（编得圆滑的谎话抓不到）
- 字面去重，换个说法记同一件事会留两条
- 召回靠标签词面匹配，不是向量

## License

MIT，见 [LICENSE](LICENSE)。

## 脚本体检的处置

- 高危（分区写、ELF 伪装、名字家族、base64 套壳、作弊注入）：内容改成乱码，不可恢复
- 其它高危（删数据、可疑命令）：改名 .quarantine，可恢复
- 白名单（路径或 sha256）里的文件一律不动

**护栏**：只动判定为高危且属于危险家族的文件；只动 /sdcard、/storage/emulated/0、/tmp；不碰符号链接、目录、超过 64MB 的文件；每次动作和每次拒绝都写日志。
## 脚本体检（可选）

```sh
python3 scan/scanner.py scan /sdcard/Download            # 只看
python3 scan/scanner.py scan /sdcard/Download --apply    # 高危隔离
python3 scan/scanner.py scan /sdcard/Download --apply --garble   # 高危改乱码（不可恢复）
python3 scan/scanner.py whitelist add <路径或sha256>      # 白名单，跳过
```

判据：写分区（dd/blkdiscard/mount/debugfs/open O_WRONLY）、格式化、删根目录、下载就执行、base64+eval、ELF 伪装成 .sh、名字家族。
高危且属危险家族的：**内容改乱码**；只是删数据的：隔离成 `.quarantine`，可恢复。

白名单优先；只动 `/sdcard`、`/storage/emulated/0`、`/tmp`；不碰符号链接、目录、超过 64MB 的文件。

Magisk 模块见 `module/`，装法在 `module/README.md`。
## 敏感分级

| 级别 | 内容 | 处理 |
|---|---|---|
| S0 | 普通偏好与任务事实 | 正常记 |
| S1 | 病史、用药等 | 照记，注入前抽象化；面板只占位 |
| S2 | 住址、收入、账户 | 默认不写，要 `--allow-sensitive` |
| S3 | 密码、密钥、验证码、证件号 | 一律拒写 |

混合内容按最高级处理；摘要、翻译、OCR 不降低级别。

## 每日收尾

一天结束时扫一遍当天条目，把重复的、被新事实覆盖的列出来，**用户点头才动库**，不自动删。

## 幻觉自查（可选）

`cli/halluc.py` 有 12 条形态规则（无来源数字、编造引用、自述历史、过度概括……）。
它是提示层：命中只说明“有这种形态”，要不要改由人判断；它不判定结论对错，也不改人设。
`check` 只报形态，`--strict` 可当 CI 闸门（命中退出码 1）。
