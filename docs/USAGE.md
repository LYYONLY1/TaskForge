# TaskForge 使用手册

[返回首页](../README.md) · [评测方法与历史结果](../evals/README.md)

TaskForge 是单机多步任务执行框架。用户提交问题和文件，框架在允许的工具范围内运行，记录每次调用，生成可审批的预览。中途退出后，可以按任务 ID 从 SQLite 继续。

| 示例 | 工具步数 | 模型决策点 | 可以观察什么 |
|---|---:|---:|---|
| `sales` 销售汇总或质量检查 | 3～4 | 1 | 清洗、分支选择、图表及审批 |
| `logs` 日志分析 | 2 | 1 | 换成日志工具集后，继续使用相同的恢复和审批流程 |
| `ci` 测试记录分析 | 3 | 1 | 同版本测试波动，或测试时长 P95 排名 |
| `audit` 报表定制 | 5 | 2 | 先决定是否绘图，再选择是否附异常清单，核对明确的格式要求 |
| `plan` 跨文件长任务 | 示例 23 | 示例 5 次分句推理 | 模型提议目标，依赖调度、动态分区、人工修订、按步骤恢复 |
| `agent` 逐轮调查 | 随数据变化 | local 每轮 1 次 | 查看当前证据与缺项，重选操作，核对结果后再审批 |
| `agent --file` 文件任务 | 随问题变化 | 每轮 1 次 | 模型填写查询参数、跨工具引用结果、压缩与回查 |

短任务在固定流程的分支调用模型。`plan` 从七项可组合目标推导工具依赖，再根据运行结果调整。当前验证范围为单机、注册工具和示例数据。

## 自然语言文件任务

只提供文件和问题。这个入口使用[本机 Qwen](#本地模型准备)，可重复指定 `--file`，无需提供查询键或交付字段。示例在第 2 轮暂停，恢复后继续计算。可以先看[文件问答回放](https://lyyonly1.github.io/TaskForge/#studio/files)。

```sh
uv run --frozen python -m taskforge agent --id seconds1 --file examples/files/bench-a.csv --file examples/files/bench-b.csv --question "两份运行记录的 seconds 合计是多少？只给出最终总秒数。" --context-budget 455 --pause-after 2
uv run --frozen python -m taskforge progress seconds1
uv run --frozen python -m taskforge resume seconds1
uv run --frozen python -m taskforge trace seconds1 --html var/seconds1.html --notes
```

预期为 50.25 秒。以实际 `preview` 和引用来源为准，确认正确才运行 `uv run --frozen python -m taskforge approve seconds1`，发现选错字段可以 `reject`。若无需模型，可从[离线评测](../evals/files/README.md)重放预录响应和真实工具。

[![文件问答第 3 步，计算工具引用 R1 和 R2 得到 R3](files-replay.png)](https://lyyonly1.github.io/TaskForge/#studio/files/3)

### 参数与证据

| 工具 | 模型选择什么 | 程序核对什么 |
|---|---|---|
| read_file、read_line、search | 文本文件、行号或关键词 | 限定在 TXT、MD、LOG 快照内。行号从 1 开始，关键词按字面匹配整行，忽略大小写 |
| get_json | JSON 文件及点分路径 | 只允许真实存在的标量字段，数组下标从 0 开始，忽略 null |
| lookup、count_rows、sum_column | CSV 文件、列、精确匹配值或目标列 | 同一匹配集有不同返回值时拒绝任取一条。只对整列均为十进制数的字段求和 |
| calculate | 四则操作和两个数值结果编号 | 使用 Decimal，除法最多保留 8 位小数。无效引用、除零或非数值会失败 |
| recall | 结果编号及关键词 | 读取完整工具产物，核对摘要后重新匹配原始行 |

输入按顺序分配 F1、F2 等编号，结果按成功顺序分配 R1、R2 等编号。CSV 的查找值可用 `@R1` 精确引用上一次的值。提交与停止是独立控制动作。提交只接受至多 6 个不同的短结果编号，每项最多 320 个字符。报告直接取回引用内容与来源链，保留人审。语义问题仍有可能导致错误引用。

- 输入需为 1～8 个 UTF-8 文件，每个最大 500 KB。文件名限 80 个字内的字母、数字、汉字、空格、下划线、点和短横线。CSV 最多 24 列和 20,000 行，JSON 最多 10 层和 64 条标量路径。问题至多 256 个字符。支持有限的等值筛选、单列聚合和引用运算，不支持任意脚本、联网、目录扫描或模型自行发布文件。
- 本地运行时依据工具类型、文件结构及既有结果生成 JSON Schema，收到调用后重新校验。问题明确指出行号、计数、字段、跨源合计或操作时，再收窄可用范围。唯一字面值绑定可能扫描给定表的单元格，给模型的结果是候选列和参数。回放标出启用的约束。`--unguided` 关闭问题相关约束，保留类型、权限和结果校验。
- 先持久化待执行动作，完整结果与观察在同一 SQLite 事务中提交。恢复时验证输入快照与参数。相同工具换参数可以继续调用，重复参数被拒。无效或重复动作连续 3 次触发停止。原文、工具参数和结果都留在本地任务库，`status` 和待审预览可能含业务数据，公开前请自行检查。

### 上下文预算

[工作上下文](../taskforge/working_set.py)默认使用 650 个估算 Token 的软目标，`--context-budget N` 可指定 1～3520。按长度先压缩大结果，再移除低优先级记忆与早期操作，必要时将较早正文缩为编号和来源索引。固定保留问题、工具、最近反馈和证据索引。回查从 SQLite 原文取值。目标过小时允许超过软目标，仍受硬上限控制。

本地窗口为 4096，预留 192 输出和 384 安全余量。正文 UTF-8 字节数作为保守上界，与模型返回的 Token 数分开记录。`--no-compact` 仅关闭压缩。`--token-limit` 是独立的累计计量阈值。另一个跨表调查入口显式传入上下文选项也走预算管理，未指定时保留原来的四轮观察策略。参考 [TaskMind 的预算策略](https://github.com/Tassel9/TaskMind/blob/d45efc0970e3940105cca84579b9a0aa0554c775/backend/app/context/budget.py)和 [Deep Agents](https://github.com/langchain-ai/deepagents) 的长结果卸载思路。

## 逐轮调查

默认读取[四份合成表格](../examples/investigation/)。按[本地模型准备](#本地模型准备)配置后运行以下命令。首次使用请从仓库根目录启动。查看 `preview` 确认来源后再批准。若只需演示恢复和取证工具，换成 `--mode demo` 并省略 `--question`。两种策略互不回退。

```sh
uv run --frozen python -m taskforge agent --id investigate1 --mode local --question "查工单影响、负责人和累计耗时，先找负责人。" --pause-after 3
uv run --frozen python -m taskforge progress investigate1
uv run --frozen python -m taskforge resume investigate1
uv run --frozen python -m taskforge trace investigate1 --html var/investigate1.html --notes
uv run --frozen python -m taskforge approve investigate1
```

以下命令展示如何替换数据。按命令行顺序编号 T1、T2、T3，输入在启动时一起保存，恢复时不重新打开原路径。提交任一自定义输入后，必须同时指定起始键和交付字段。自然语言问题用于引导选择，验收以明确指定的字段为准。

```sh
uv run --frozen python -m taskforge agent --id custom1 --input examples/investigation/tickets.csv --input examples/investigation/roster.csv --input examples/investigation/teams.csv --key ticket_id=INC-72 --need impact --need owner
```

- 每次 1～6 份 UTF-8 CSV，序列化快照合计至多 5 MB，每表 2～12 列、最多 20,000 条数据，单元格至多 256 个可打印字符。第一列为查询键，列名唯一且至多 24 字符。跨表同名字段须有相同业务含义。键按原字符串精确匹配，每个字段只绑定一个值。
- 用 1～6 个 `--need` 指定交付字段。普通字段只取单行或匹配的所有行一致且非空的值。用 `--need sum:minutes` 汇总该键下的全部匹配记录，含重复行。数值允许符号、至多 12 位整数与两位小数。规范千分位须经独立工具检查，空白、非法分组或坏值阻止部分求和。这里不执行订单去重。
- 模型每轮看到问题、字段名、可用操作、缺项、已有字段和最近四次反馈，启用 `--with-memory` 时还有本地经验。表中原始行和已查到的键值保存在本地。操作如 `sum:T2:F4` 中的 F4 指按全局首次出现顺序分配的字段编号。模型无法传入文件路径或自行发布报告。
- `--max-steps` 默认 16，最多 40，含无效选择与验收轮次。local 可加 `--token-limit 4096`。在轮次之间按累计输入输出量停止新请求，最后一次调用可能越过阈值。请求中断或缺用量时按窗口上限记账。暂停和恢复均保留计数。连续 3 次非法或重复决策会阻塞，相同只读动作遇到暂时性错误最多再试 1 次。
- `agent.sqlite` 先存待决策状态，再存已选动作与调用 ID，最后将观察与证据一起提交。未提交的只读动作可重放。每轮检查已取证字段与已尝试的操作，模型可改变暂定后继。验收检查必需字段和**已知关联键能匹配的表**中的矛盾，无法代替对缺失数据源或所有潜在关联的人工查证。
- `blocked` 表示无可用路径、数据冲突或连续决策失效，`budget_exhausted` 表示预算用尽。确认输入、目标或预算后使用新 ID 重开。现有 `revise` 命令仅用于 `plan`。调查通过审批后可以提取有依据的经验，按本次表号生成的动作序列不参与固定技能学习。

[执行循环](../taskforge/agent_loop.py)通过 Workspace 接口接收宿主提供的只读工具、合法操作、反馈和验收逻辑。[已接入的工具集](../taskforge/investigation.py)处理跨表调查。[策略](../taskforge/agent_policy.py)分别提供本地模型与确定性演示。[故障测试](../tests/test_agent.py)还用小型搜索与阅读替身检查执行器能否脱离表格工具工作。对照 [TaskMind 的循环入口](https://github.com/Tassel9/TaskMind/blob/d45efc0970e3940105cca84579b9a0aa0554c775/backend/app/agent/loop.py)时，重点看观察反馈、检查点时机与预算。两边的工具集和评测场景不同。

## 增加另一类任务

[注册表](../taskforge/tools.py)提供示例文件、默认问题、构造器、绘图能力和可选决策说明。[任务定义](../taskforge/task_spec.py)包含工具、合法路径与渲染器。工具名在单条路径内不可重复，终点不能兼作中间步骤。新工具由开发者静态注册，用户输入不会触发动态代码导入。

以 [CI 测试记录](../examples/ci.jsonl)为例。每行 JSON 包含 revision、run、test、status、ms。状态为 pass、fail 或 skip。只读取已有记录，无需运行测试代码。版本、运行编号、测试名三者组合必须唯一。每次输入最多 20,000 行记录，另受 5 MB 文件限制。

- 结果波动按版本和测试名分组。同组内至少一次通过、一次失败才算波动。示例中 checkout 在 v1 下三次执行失败一次。catalog 在不同版本中表现不同，不能据此判为波动。
- 耗时按组从小到大排列，取第 ⌈0.95 × 组内样本数⌉ 个值。跳过未执行项，按 P95 从大到小展示前 20 组。小样本 P95 可能等于最大值。

```sh
uv run --frozen python -m taskforge start --task ci --id ci2 --mode local --question "这轮哪些用例最慢？"
uv run --frozen python -m taskforge trace ci2 --html var/ci2.html
uv run --frozen python -m taskforge.bench_ci --out var/ci-eval
```

最后一条命令使用本地 Qwen 和[独立样例](../evals/ci/samples.jsonl)，六个问题各运行三次。评分检查模型原始选择、数值结果、暂停前两步的调用记录、审批与写后恢复。单独计分，不计入 68 个主场景。

## 长任务演示

在仓库目录使用 PowerShell，先执行 `uv sync --frozen`。以下命令用显式目标生成计划，不消耗模型额度。每次演示更换 ID。订单、日志使用合成样例，换数据时可同时指定 `--input` 和 `--log-input`，每个输入最多 5 MB，只有两项全部省略时才使用示例。提供自定义文件后，缺少计划依赖的另一份输入会返回 blocked。用 progress 查版本后，通过 revise 补齐文件。显式传入空日志表示日志行数为零。

```powershell
uv run --frozen python -m taskforge plan --id branches1 --input examples/branches.csv --log-input examples/service.txt --goals sales regions chart levels errors --issues-at 3 --mcp
uv run --frozen python -m taskforge resume branches1 --pause-after 10
uv run --frozen python -m taskforge progress branches1
uv run --frozen python -m taskforge resume branches1
uv run --frozen python -m taskforge trace branches1 --html var/branches1.html
```

第一条只生成计划。第一次恢复表示同意执行其中的只读工具。第二次恢复生成待审预览。核对预览后执行 `uv run --frozen python -m taskforge approve branches1` 或 `reject branches1`。如需改目标，在预览生成前用 `progress` 查版本，再执行例如 `uv run --frozen python -m taskforge revise branches1 --revision 2 --goals sales levels --issues-at 0`。版本过期会拒绝修改。修订后再恢复。已生成预览的任务不能变更内容。

配置好本地 Qwen 后，可用以下命令替换第一条，后续命令使用同一个新 ID。规划器最多处理 12 个分句，保留模型原始建议。复核 `plan.goals`、`plan.targets` 和 `plan.proposals` 后再继续。

```powershell
uv run --frozen python -m taskforge plan --id branches2 --mode local --question "按地区汇总销售额，逐地区独立复核账目，制作销售图表，附上不同等级的日志条数，合并相同的报错。" --input examples/branches.csv --log-input examples/service.txt --issues-at 3 --mcp
```

- `--issues-at 3` 开启质量检查。重复和无效记录合计至少 3 条才自动追加明细。显式请求明细时直接列出，最多 48 条。阈值由参数设置。
- 每批最多 4 个只读工具，累计调用默认 64 次，`--max-steps` 上限 128。每个地区单独复算，地区过多或耗尽预算会停止，保留证据。MCP 绘图失败后改用本地绘图。其他工具异常先阻塞，可以用 `revise ... --log-input <文件>` 等方式更换输入。
- `progress` 读取最近提交的计划快照，`prepared` 表示已备好预览。审批、导出和当前文件核验请看 `status`。`plan.sqlite` 含本地数据，和其他检查点一样留在 `var/` 内。动态计划支持显式目标、本地 Qwen 和已审核动态技能，暂不支持 Codex CLI 规划或后台队列。
- [规划器](../taskforge/planner.py) 计算依赖闭包和节点指纹，[调度器](../taskforge/plan_runtime.py) 负责按批并发、检查点和输入修订。

## 先跑一个会中断两次的例子

在仓库目录运行 PowerShell，依赖为 Python 3.11～3.14 和 uv，本机验证环境为 Windows、Python 3.14。首次在新环境运行 `uv sync --frozen`。示例使用内置数据，重复演示请更换任务 ID。

```powershell
uv run --frozen python -m taskforge start --id walk1 --mode demo --pause-after 2 --mcp
uv run --frozen python -m taskforge resume walk1
uv run --frozen python -m taskforge approve walk1 --stop-after-write
uv run --frozen python -m taskforge resume walk1
uv run --frozen python -m taskforge trace walk1 --html var/walk1.html
```

1. 首次停在清洗后。7 行记录中去掉 1 行重复订单、1 行金额缺失，剩余 5 笔。记下前两步的 `call_id`。
2. 恢复后总额为 1,029.00 元。前两步 ID 不变，绘图使用本机 MCP 子进程。`awaiting_approval` 时还没有正式报告。选择拒绝时运行 `uv run --frozen python -m taskforge reject walk1`，后续步骤跳过。
3. 审批命令故意在文件发布后抛出中断，退出码为 3。此时数据库还没有提交完成状态。按行运行，继续第四条命令。
4. 恢复显示 `completed` 和 `verified_existing`。结果在 `var/runs/walk1/report.md`、`sales.svg`。如果中断期间文件被修改，恢复会保留原文件，返回 `manual_review`。
5. 浏览器打开 `var/walk1.html` 可逐步展开核验。页面无外部依赖。`trace` 不带 `--html` 返回 JSON，包含问题和结果，请勿公开含业务数据的记录。

## 使用真实模型

| 选项 | 执行方式 |
|---|---|
| `--mode demo` | 固定选择第一个合法分支，验证工程路径，无模型推理 |
| `--mode local` | 从本机 GGUF 启动仅监听回环地址的 llama.cpp，用 Qwen3-0.6B-Q8_0 做工具选择，CPU 推理 |
| `--mode codex` | 在临时目录用本机已登录的 Codex CLI 请求结构化工具名。只显式传入问题、决策提示和候选名。使用 CLI 账号及对应额度，适用于本人可信任务。已测试接口替身，未实测在线选择 |

```powershell
uv run --frozen python -m taskforge start --mode local --question "只做数据质量检查，统计重复、缺失或错误记录。"
uv run --frozen python -m taskforge start --mode local --task logs --question "统计 INFO、WARN、ERROR 各级别日志的条数。"
uv run --frozen python -m taskforge start --mode local --task audit --context-budget 300 --mcp --id multi1 --pause-after 4
uv run --frozen python -m taskforge resume multi1
uv run --frozen python -m taskforge trace multi1
```

也可以在 **尚有模型决策** 的分析检查点切换。下面第四条会实际调用 Codex，按需执行。切换由使用者显式触发，程序不会因为本地推理失败自动发送数据。若要切回，可在下一决策前用 `resume swap1 --mode local`。切换不改变已完成工具、输入快照和审批要求。

```powershell
codex login status
uv run --frozen python -m taskforge start --mode local --id swap1 --pause-after 2
uv run --frozen python -m taskforge status swap1
uv run --frozen python -m taskforge resume swap1 --mode codex
```

[Codex 登录](https://developers.openai.com/codex/auth/) · [非交互 CLI](https://developers.openai.com/codex/noninteractive/) · [额度说明](https://developers.openai.com/codex/pricing/)

### 本地模型准备

本地推理实测环境为 Windows x64。请单独下载以下两项并放到对应位置，二进制及权重均由 Git 忽略。

- 将 [llama.cpp b13598 Windows CPU x64 压缩包](https://github.com/ggml-org/llama.cpp/releases/download/b13598/llama-b13598-bin-win-cpu-x64.zip) 的可执行程序及随附库解压到 `var/llama/`，确认有 `var/llama/llama-server.exe`。压缩包 SHA-256 为 `570a05048497678f732a779620721096a44110b7f1ee064cb8388e02fa875577`。
- 将 [Qwen 官方模型](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/tree/23749fefcc72300e3a2ad315e1317431b06b590a) 放到 `var/model/Qwen3-0.6B-Q8_0.gguf`。SHA-256 为 `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031`。

## 短任务工具循环

```mermaid
flowchart TD
    Q[问题和文件快照] --> A[外层 LangGraph · state.sqlite]
    A --> P[内层 Deep Agents · loop.sqlite]
    P --> G{匹配合法路径与轮次预算}
    G -->|唯一后继或已审核技能| D[确定性选择]
    G -->|多个候选| M[压缩模型可见历史并决策]
    M --> V[校验工具、参数与显式输出约束]
    D --> V
    V --> T[本地或 MCP 只读工具]
    T --> S[同步保存调用 ID、结果和摘要]
    S -->|继续| G
    S -->|路径完成| R[预览与 SHA-256 清单]
    R --> H{人工确认}
    H -->|拒绝| X[结束]
    H -->|批准| E[逐文件发布或核验已有结果]
    E --> O[回放与任务后记录]
```

- [decision.py](../taskforge/decision.py) 复用 Deep Agents 0.7.54 的模型与工具循环。自定义中间件在决策和执行两处检查候选，仅允许每轮调用一个无参工具。默认上限 8 步，可用 `--max-steps` 调整。`origin` 区分依赖、真实模型、演示和技能。
- [tools.py](../taskforge/tools.py) 定义任务路径及工具。新任务需要提供合法序列、只读工具和报告渲染器。现有实现按工具名保存结果，路径内工具名应唯一。`--input` 接受 5 MB 以内的 UTF-8 数据。销售表头为 `order_id,region,amount`。同一订单的地区或金额冲突会中止。图表最多展示 12 个地区。
- [context.py](../taskforge/context.py) 将调用与返回按 ID 配对，给模型发送结构化观察。默认软目标 900 Token。超出时先裁剪异常行样本，再归纳旧轮次，保留原问题和最新工具结果。4096 窗口扣除 192 输出、384 余量，估算输入超过 3520 时停止。估算可能与实际分词有差异。`--no-compact` 关闭软压缩，硬限仍生效。
- [requirements.py](../taskforge/requirements.py) 在 `audit` 路径识别少量明确的独立格式要求。`proposed` 是原始选择，`required` 是命中的约束，`tool` 是最终执行动作。未识别的表达沿用模型意见，识别到正反冲突时停止。只验证展示形式和明细，仍需审核业务结论。
- 本地 `audit` 的第 5 步仅根据原始请求选择明细或简报，轨迹中的 `context.view` 为 `request_only`。绘图决策仍使用经过预算管理的工具历史。通过 `evaluate --suite audit-stress` 检查长诊断样例是否触发压缩，并逐行核验预览和导出。参见[失败样例与复测记录](../evals/README.md)。
- [workflow.py](../taskforge/workflow.py) 外层管理审批与发布，内层保存每步工具结果。用户确认后核验清单，通过同目录临时文件、刷盘和硬链接逐文件发布。中途只有报告时，可核验报告并补齐图表。依赖支持硬链接的本地文件系统。多文件发布存在短暂的部分可见窗口，异常退出可能留下临时文件。外部 API 仍需各自的幂等机制。
- [replay.py](../taskforge/replay.py) 把检查点和工具摘要呈现为离线网页，回放不会重新调用工具。模型耗时和工具耗时分开记录。HTML 中的哈希值仅显示前缀，实际校验采用完整值。
- [worker.py](../taskforge/worker.py) 的单机进程采用 SQLite 事务领取任务。租约到期后可以再领取，旧令牌不能续租或提交队列状态。每个 Run 还有文件锁。进程仍存活且持锁时，租约不能强行夺锁。Worker 只计算到审批，导出需显式操作。

## 后台执行、记忆和技能

```powershell
uv run --frozen python -m taskforge enqueue --id queued1 --mode demo
uv run --frozen python -m taskforge work --id queued1 --lease-seconds 30
uv run --frozen python -m taskforge approve queued1
uv run --frozen python -m taskforge skill propose queued1 regional
uv run --frozen python -m taskforge skill list
uv run --frozen python -m taskforge skill approve regional
uv run --frozen python -m taskforge start --id reuse1 --task sales --skill regional --input examples/sales.csv
```

`work` 每次最多领取一个任务，默认每 10 秒续租。若进程崩溃，租约过期后再次执行 `work`。普通输入错误会标为失败，查明原因后再操作。短任务技能从已核验任务提取工具名序列，不含可执行代码、上次结果和导出许可。`skill reject regional` 可拒绝待审核候选。使用技能时无需规划模型，换数据会重新计算。

```powershell
uv run --frozen python -m taskforge memory set order-note "优先关注无效订单" --task sales --match 质量
uv run --frozen python -m taskforge memory list
uv run --frozen python -m taskforge start --mode local --with-memory --question "只做订单质量检查。"
uv run --frozen python -m taskforge memory forget order-note --version 1
```

### 跨任务学习

[library.py](../taskforge/library.py) 管理本地 `var/runs/.library.sqlite`。最多 32 条活跃人工偏好，其中最多 4 条可用 `--core` 标记为核心偏好。启用 `--with-memory` 后按任务范围读取核心偏好、最多 3 条普通偏好和 2 条匹配经验。短任务没有命中时可参考最近一条同类完成摘要。提示只进入本地模型，明细决策继续单独读取原问题。召回结果固定到任务快照，后续停用不会改写历史。

```powershell
uv run --frozen python -m taskforge memory set style "回答使用中文" --task plan --core
uv run --frozen python -m taskforge memory search --task plan "分区复核和剔除阈值"
uv run --frozen python -m taskforge plan --id check1 --mode local --with-memory --question "请对每个地区分别核完账。" --issues-at 3
uv run --frozen python -m taskforge resume check1
```

核对预览后，`uv run --frozen python -m taskforge approve check1 --reflect-model` 会批准导出并让本地 Qwen 从有执行记录的经验中选出优先项。省略该选项则使用规则。反思失败不会回滚报告。可用 `uv run --frozen python -m taskforge reflect check1` 补记，已有反思会直接返回。若模拟写后中断，可在恢复时指定 `--reflect-model`。完成后才会写入新经验。

- `memory list` 查看版本。用 `memory mute plan-threshold --version 1` 停用某条经验，用 `memory restore plan-threshold --version 2` 恢复，实际操作使用当前版本号。经验保留最多 12 条活跃和 24 条归档，停用记录单独保留。完成摘要保留最近 64 条，反思去重记录和技能来源另存。
- `plan --id check2 --goals sales --reuse-threshold` 明确沿用已学习的异常阈值。`--with-memory` 本身不设置阈值。已有任务的阈值和当前输入分别核验，旧技能不能把旧阈值重新写成新设置。
- 三个不同任务 ID 的已核验记录有相同流程时，自动生成待审核候选。用 `skill list` 找名字，`skill show 名称` 查看正文和来源，`skill approve 名称` 批准或 `skill reject 名称` 拒绝。已批准的技能可用 `skill revoke 名称` 禁止后续加载。也可用 `skill propose check1 my-check` 从一个已完成任务手工提出候选。
- 用 `plan --id check3 --skill my-check --input examples/branches.csv` 加载已审核的动态技能。任务目标和阈值来自技能，实际地区数和异常明细从新数据确定。再用 `resume check3` 生成预览，仍需批准导出。使用技能时不能另加目标或改阈值，执行中允许更换输入。
- 只用合成数据独立复现整套评测可执行 `uv run --frozen python -m taskforge.learning_eval var/learning-demo`，另一组使用新目录并加 `--extra`。脚本只在新建的独立目录模拟审批。参见 [技能学习样本](../evals/learning/samples.jsonl) 和 [追加实验](../evals/learning-extra/summary.json)。

记忆、反思、偏好和技能按本地运行根目录隔离。该版本没有多用户权限隔离，`var/` 内可能含输入和报告，不应提交。

### 可选混合记忆

普通运行无需向量依赖。`--with-memory` 保留关键词路径，`--hybrid-memory` 单独启用本地混合检索。先执行 `uv sync --locked --extra semantic`。将 [BGE 中文 ONNX 固定版本](https://huggingface.co/Qdrant/bge-small-zh-v1.5/tree/46fbe35fd4374a00fee7de77dfddaeb6dd6a2c59) 的 model_optimized.onnx、config.json、tokenizer.json、tokenizer_config.json 和 special_tokens_map.json 放入 `var/model/bge-small-zh-v1.5/`。实测 ONNX 文件 SHA-256 为 `1294ea4b6331115a353d81f96b85e8c8d7fdcc284453d5b2fab5b016230aad38`。

```sh
uv run --frozen --extra semantic python -m taskforge memory set reconcile "对照每个地区的流水、笔数和金额，逐个核对账目。" --task plan --match 分区复核
uv run --frozen --extra semantic python -m taskforge memory search --task plan --hybrid-memory "先逐个地区核对账目，再合并同样的报错。"
uv run --frozen --extra semantic python -m taskforge plan --id mem1 --mode local --hybrid-memory --question "先逐个地区核对账目，再合并同样的报错。"
```

第一条会向本地库写入一条偏好。第二条只检索，不需要聊天模型。第三条还需本地 Qwen。检索按当前任务与活跃版本筛选，再计算全文和向量排名。搜索结果包括两路名次、相似度、融合得分和注入资格。模型实际看到几条可查 `plan.proposals`。权重或依赖缺失时，正常任务会显示 `memory_search.used=keyword` 并记录回退原因，专项评测则停止。检索不联网，不永久存储向量。运行中的任务继续使用已冻结的记忆快照。

## 评测与复现

当前版本的实测结果见 [v6 汇总](../evals/harness/v6/report.md)、[离线筛选报告](../evals/harness/v6/report.html)、[独立调查实验](../evals/agent/README.md)及[文件任务与压缩对照](../evals/files/README.md)。下面保留早期版本用于故障对照。

查看 [修复前 3 次失败](../evals/harness/v1/report.html#core-no-errors)、[修复后交互报告](../evals/harness/v2/report.html) 和 [日志追加测试](../evals/harness/logs-extra/report.md)。HTML 下载到本地后可以离线搜索问题、场景 ID 和失败断言，展开每轮工具轨迹。GitHub 上直接看 [Markdown 汇总](../evals/harness/v2/report.md)。详细说明见 [评测口径](../evals/README.md)。

```powershell
uv run --frozen python -m taskforge bench --list
uv run --frozen python -m taskforge bench --suite smoke --repeats 1 --out var/smoke1 --strict
uv run --frozen python -m taskforge bench --case core-no-errors --out var/log-recheck
uv run --frozen python -m taskforge bench --suite all --repeats 3 --out var/full1 --strict
uv run --frozen python -m taskforge bench --suite logs-extra --out var/log-probes
uv run --frozen python -m taskforge bench-report var/full1
```

- `bench --list` 和 `bench-report` 无需启动模型。实跑需要本机 llama.cpp 与 Qwen 权重。只在独立临时目录中使用合成输入和模拟审批，复用单个模型进程。每个样本重新建立任务库、记忆和检查点。后续下载不同量化权重或更换运行环境时，请先省略 `--baseline`，建立本机第一版。
- 运行中可查看 `progress.md`。新实验选择新目录。中断后在原命令追加 `--resume`，只补未记录的场景轮次。归档中的失败完整保留。环境或运行代码发生变化后请另建目录。演示集每组 1 题，完整题集每轮 68 个场景，追加日志集独立运行。
- `bench-report` 从 `manifest.json` 和 `samples.jsonl` 复算并在同目录写入报告。只有模型、输入、轮次、判分定义及依赖兼容的完整题集才可用 `--baseline` 比较。加 `--strict` 时出现样本失败返回退出码 2，参数或完整性错误返回 1。
- 下列原有专项命令继续用于压缩开关对照。统一评测关注实际工作流结果，各套成绩独立解读。

```powershell
uv run --frozen python -m pytest -q
uv run --frozen python -m taskforge evaluate --suite base --out var/base-results.json
uv run --frozen python -m taskforge evaluate --suite audit --out var/audit-results.json
```

评测输出使用新文件名以保留历史证据。详细指标、失败样例和对照口径见 [评测记录](../evals/README.md)。所有示例仅使用随仓库提供的模拟数据。

## 边执行边复盘

`start`、`plan`、`revise`、`resume`、`work`、`approve` 和 `reject` 在命令返回时把关键步骤追加到 `var/notes/<任务 ID>.md`。模拟写后中断也有单独记录。用 `uv run --frozen python -m taskforge trace walk1 --notes` 可以为既有任务补录当前快照。普通任务笔记包含工具名、调用 ID、模型纠错和复盘问题，省略问题原文与文件内容。

压缩专项每完成一个样例即追加 `*.samples.jsonl` 与 `*.notes.md`。统一评测逐条保存到 `samples.jsonl` 和 `progress.md`，正式结果在完整性检查通过后汇总。
