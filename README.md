# opswatch · 给 AI 助手用的「干活库」

AI 助手最容易犯的错，不是能力不够，是**同一个坑踩两遍**：
上次构建失败是因为环境变量，这次又去改代码；上次写文档被 shell 吃掉反引号，这次又写花。

这个库把「踩过的坑」和「答错的事」存成结构化数据：开工前查一遍，踩完立刻记一笔。
另附一个 dsh-go 原生插件，把这些数据摆到手机界面上，顺带看当天花了多少 token、上下文涨到哪了。

> 文中示例都是中性场景，只讲机制。


## 四个库，各管一摊

`ops.db`（干活）：`gate` 卡点、`fault` 故障模式、`tool` / `playbook` / `step` 工具与流程。
`memory.db`（错题）：`memory` 事实、`evidence` 出处、`regress` 答错过的题。
`facts.db`（长期记忆）：`subject` / `memory` / `account` / `thread`，由 `cli/memo.py` 读写。
`ctx.db`（用量）：`usage` / `daily`，由插件从会话缓存算出，只记数字不记内容。

插件读 `ops.db` 的卡点和故障、`memory.db` 的错题、`ctx.db` 的用量；每个库各自 try/catch，一个读不到只少一行，不拖垮状态条。

## 四条设计原则

**1. 错误归因分层。** `fault.layer` 取 syntax / type / api / dependency / env / tool / model / other。
只有 `model` 层（真正属于模型疏忽）才进召回池；其余照收、留档、可查，但不注入。
不分层的话，「编译失败」会把环境问题和模型问题混成一锅。

**2. 存抽象，不存 diff。** `pattern` + `fix` + `trigger_cond` 三元组；原始案例放 `example`，只当证据。

**3. 召回带阈值。** `recall` 默认 0.45，不够像就明说「宁可不注入」。
中文没有分词器，用去虚词后的一元重合率与二元 Jaccard 取大——这是闸门，不是语义理解，所以阈值刻意偏高。
`fault.keywords`（逗号分隔）只用于加分，不会把字面命中多的条目压下去。

**4. 闭环验证。** `verified` 要等修正后真跑通才置 1，并写下 `verified_how`。
`--verified` 不给证据/不写 `--how` 会被自动降级成未验证，防止"自称验证过"。

## 目录

```
sql/ops.sql      gate / tool / playbook / step
sql/fault.sql    fault
sql/memory.sql   memory / evidence / regress（可选）
sql/facts.sql    长期记忆：subject / memory / account / thread
cli/ops.py       命令行：gate / fault / recall / before / verify / audit
cli/memo.py      命令行：add / search / list / forget / thread / done / subjects / stats
docs/            memory-rules.md（可直接粘进 AGENTS.md 的记忆判断规则）
plugin/          dsh-go 原生插件（胶囊、状态条、面板），package.json 的 main 指向 lib/index.js
```

## 用法

```sh
# 记一条卡点：什么时候必须做什么，哪一次坏的
python3 cli/ops.py gate "改配置文件之后" "先跑一次 lint" -w "否则 CI 红" -e "2026-11-26 本机实测" --verified

# 记一条故障模式：只收模型疏忽那层，写成抽象三元组
python3 cli/ops.py fault "用 printf 写文件时反引号被展开" -l model \
  -p "通过 shell 拼装含反引号或 \$ 的文本去写文件" \
  -f "用写入工具整段写，写完读回校验" -t "写文档/配置/代码片段" \
  -k "反引号,shell,写文件" --verified --how "重写后读回行数正常"

# 开工前查卡点；故障模式用 recall 查（before 只管卡点，末尾会提示）
python3 cli/ops.py before 构建
python3 cli/ops.py recall "写文件被吃掉反引号"

# 置为已验证（--fault 时作用于故障模式）
python3 cli/ops.py verify 3
python3 cli/ops.py verify 2 --fault --how "重跑通过"

# 体检：哪条没证据、哪条超期没复核、哪条故障没闭环
python3 cli/ops.py audit
```

环境变量：`OPS_DB` 改数据库路径（默认 `~/.opswatch/ops.db`；相对路径按当前目录解析）。

## 长期记忆（facts.db）

`cli/memo.py` 管「该记住的事」：一条一句，带类型、权重、来源、标签和敏感级。

敏感级闸门（写入时自动判）：S3 凭证类直接拒绝（退出码 2）；S2 高敏默认拒绝，加 `--allow-sensitive` 才写（退出码 3）；S1 照记但打标记。

```sh
# 记一条：类型 / 权重 / 标签（when: 和 drop: 约定见 docs/memory-rules.md）
python3 cli/memo.py add "项目主目录在 /opt/demo" -k fact -w 4 \
  -t "when:文件路径,drop:目录搬迁" -s "用户口述"

# 挂主体（不存在会自动建）、强制指定敏感级
python3 cli/memo.py add "妈妈是退休教师" --subject 妈妈 -k fact
python3 cli/memo.py add "她住在南山" --allow-sensitive -k fact

# 查：按关键词，宁可不漏
python3 cli/memo.py search 路径

# 列最近，按类型过滤
python3 cli/memo.py list -n 20 -k pref

# 待办与主题统计
python3 cli/memo.py thread "补一次回归测试" -d "跑完 ops.py audit"
python3 cli/memo.py subjects
```

环境变量：`MEMO_DB`（默认 `~/.opswatch/facts.db`）、`MEMO_SCHEMA`（默认 `sql/facts.sql`）。空值当没设。
内容以 `--` 开头时，把参数写在前面、内容放 `--` 后面：`memo.py add -k fact -- "--help 这段"`。

记住的规则写在哪：`docs/memory-rules.md` 是给 AGENTS.md 用的现成段落——判断什么该记、敏感级怎么拦、召回与审计怎么做。

## 花费与上下文（ctx.db）

插件读会话缓存里的 token 统计，增量记进 `ctx.db`，不算内容、不上传：

- 状态条：`今日 ¥x · ctx xxxk`，超 20 万加 ⚠
- 面板：近 7 天柱状图 + 最占地方的 5 个会话
- 「压缩」按钮：直接发 `/compact`，让引擎把上下文摘要掉

价格常量在 `plugin/lib/index.js` 顶部（`PRICE`），按自己用的模型改。缓存读一般比未命中便宜一个数量级。

## 插件

```sh
dsh plugin --profile web add ./plugin
```

装完会出现：

- 状态条：`今日 ¥x · ctx xxxk`，超 20 万 token 加 ⚠
- 面板「卡点与故障」：卡点、故障模式、答错的旧题，标 ✓（已验证）/?（线索）
- 面板「花费与上下文」：今日 metric + 近 7 天柱状图 + 最占地方的会话
- 加号工具：「查卡点」插入开工命令；「压缩」直接发 `/compact`
- 长按消息：「记进卡点」把输入框记成一条卡点；「质疑审核」派干净上下文的子 agent 出审计表

环境变量：`OPSWATCH_DB`、`OPSWATCH_MEM`、`OPSWATCH_CTX`、`OPSWATCH_CLI`，默认都在 `~/.opswatch/`。

## 幻觉自查（内置形态库 + 最高优先级规则）

两层：`cli/halluc.py` 判，`docs/halluc-rules.md` 改。

```sh
python3 data/seed_halluc.py      # 载入 12 条内置形态（幂等）
python3 cli/halluc.py list       # 看库
python3 cli/halluc.py check "一段回答"        # 启发式扫一遍
python3 cli/halluc.py check --strict "..."   # 命中就退出码 1，可当 CI 闸门
python3 cli/halluc.py check --no-count "..." # 只扫不记统计
python3 cli/halluc.py stats      # 哪些形态最常命中
```

内置 12 条形态（只写形态，不含任何具体案例）：无来源具体数字、绝对化断言、版本时间错位、编造引用、自述历史、静默补全、实体混淆、工具串台、过度概括、回避不确定性、数字漂移、格式幻觉。

规则块在 `docs/halluc-rules.md`：只约束事实层，不动人设，可整段撤销。插件面板「幻觉自查」把库摆出来。

## 坏了也能用

这套东西的目标不是精密，是**零件掉了还能打响**：

| 坏掉的东西 | 它怎么办 |
|---|---|
| 库文件损坏 / 被别的进程锁住 | 不崩，条目先写进库旁边的 `.journal.jsonl` 账本；读命令照样从账本里给你看 |
| 路径写不进去（权限、目录不存在） | 落到系统临时目录的账本里，提示你路径在哪 |
| `sql/facts.sql` 不见了 | 建库语句内嵌在 `memo.py` 里，照建 |
| `HOME` 没设 | 落到当前目录 `.opswatch/`，不往 `/` 写 |
| 索引/新增列缺失 | 打开时补齐；版本号记在 `PRAGMA user_version`，不重复扫全表 |
| 库修好了 | `memo.py replay` 把账本收回去，账本改名 `.done` |

唯一的硬停是**别人的库**：文件里有别的应用的表，它一个字不动，让你换 `MEMO_DB`。这是边界，不是脆弱。

## 测试

```sh
node test/smoke.mjs     # 用临时 HOME 和假会话缓存跑一遍插件，不碰真实库
```

覆盖：状态条数字、两个面板的视图与数据、记卡点落库、CLI 冒烟。

## 注意

- 插件只负责显示和递命令，召回与阈值在脚本里算，保证同一套规则。
- **库文件里是个人数据，不入仓库**：只提交 schema，别提交 `.db`。
- 花费是估算：价格常量按模型自己改，准确数字以账单为准。
- 子 agent 与主模型同基座时，「独立验证」不成立，审计报告会如实标注。
- 一条卡点必须写清「哪一次、怎么坏的」；没证据就标未验证。
- 写通用产物（README、模板、插件）时，示例用中性场景，个人实例留在本地库。

## License

MIT，见 [LICENSE](LICENSE)。