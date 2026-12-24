# TaskForge

**面向长任务的本地 Agent 执行框架** · Python · Deep Agents · LangGraph · SQLite · MCP · React

**[打开在线工作台](https://lyyonly1.github.io/TaskForge/)**　·　[逐步看 Agent 纠错](https://lyyonly1.github.io/TaskForge/#studio)　·　[上下文压缩实验](https://lyyonly1.github.io/TaskForge/#lab)　·　[在本机运行](docs/CONSOLE.md)

TaskForge 记录模型选择、工具反馈、执行进度和人工审批。任务中断后，可以从 SQLite 检查点继续。工具结果有据可查，报告经批准后才会写入文件。

[![打开 TaskForge 工作台，查看 6 个版本的运行数据、执行轨迹和上下文对照实验](docs/console.png)](https://lyyonly1.github.io/TaskForge/)

### 一分钟体验

1. 打开[跨表工单回放](https://lyyonly1.github.io/TaskForge/#studio)，点击第 5 步。模型申请结束，验收器发现缺少累计工时。第 7 步改用支持千分位的工具，查出 1,245 分钟。
2. 切换到「文件问答」，查看第 3、4 步的上下文摘要和引用编号，再打开最终报告，核对两份 CSV 的合计值 **50.25 秒**。
3. 在[运行记录](https://lyyonly1.github.io/TaskForge/#records)切换到 v1，筛选「未通过」，对比预期工具路径和实际选择。回到 v6 可查看同组场景的回归结果。

线上版无需登录或模型密钥，提供 4 条本地 Qwen 实测回放和 6 版合成场景评测归档。**运行新任务**请克隆仓库，在根目录执行以下命令。需要 Python 3.11～3.14 和 uv，首次安装依赖需联网。

```sh
uv run --frozen python -m taskforge ui
```

打开 [本地任务控制台](http://127.0.0.1:8765/#studio)。默认固定流程可以直接执行工具、暂停、恢复和审批。配置[本地 Qwen](docs/USAGE.md#本地模型准备)后可以输入自己的问题、上传文件并查看逐轮决策。仓库已附构建好的 UI，无需安装 Node.js。

## 框架解决什么问题？

一份联合分析要读订单、核对每个地区的账目、汇总日志并生成图表。如果第 10 步意外中断，哪些结果可以保留？如果报告已写出，但进程来不及登记完成状态，重试时怎样避免覆盖文件？

这次联合分析共 23 步，分 9 批完成。[第 10 步](https://lyyonly1.github.io/TaskForge/#studio/plan/10)开始逐个分区复核，[第 22 步](https://lyyonly1.github.io/TaskForge/#studio/plan/22)核对 12 个分区与总表是否一致。恢复时，调度器核对输入、参数和上游结果的指纹，复用已完成且仍有效的步骤。发布重试时，程序校验已有文件的摘要。内容一致则复用，有冲突则停下等待人工核查。

[使用手册](docs/USAGE.md) · [4 轮文件任务回放](https://lyyonly1.github.io/TaskForge/#studio/files) · [8 轮纠错回放](https://lyyonly1.github.io/TaskForge/#studio/investigation) · [23 步长任务回放](https://lyyonly1.github.io/TaskForge/#studio/plan) · [示例报告](docs/example/report.md) · [评测结果](evals/README.md)

[![长任务回放，点击从第 10 步查看分区复核与工具返回值](docs/plan-replay.png)](https://lyyonly1.github.io/TaskForge/#studio/plan/10)

## 只给文件和问题，模型能做什么？

在一次[本地 Qwen 运行](https://lyyonly1.github.io/TaskForge/#studio/files/3)中，模型先分别汇总两份 CSV 的 `seconds` 列，得到 R1 和 R2。第 3 轮引用这两个编号调用计算工具，得到 **20 + 30.25 = 50.25 秒**。第 4 轮提交 R3，预览保留了两份原始文件的来源，等待人工审批。下面的命令在第 2 轮加入暂停，方便验证恢复过程。

按[本地模型准备](docs/USAGE.md#本地模型准备)配置后执行。没有模型时也可直接在下方[离线复算](#如何读评测结果)。

```sh
uv run --frozen python -m taskforge agent --id seconds1 --file examples/files/bench-a.csv --file examples/files/bench-b.csv --question "两份运行记录的 seconds 合计是多少？只给出最终总秒数。" --context-budget 455 --pause-after 2
uv run --frozen python -m taskforge resume seconds1
uv run --frozen python -m taskforge trace seconds1 --html var/seconds1.html --notes
```

[9 个只读工具](docs/USAGE.md#自然语言文件任务)覆盖文本、JSON、CSV、引用运算和结果回查。模型只能访问指定的文件快照。程序按实际列名、字段和已知结果核对调用参数，完整结果写入 SQLite。上下文超出软预算时先缩短较大的正文，保留结果编号，模型可以用 `recall` 回查原文。

- **能独立完成哪些新任务？** 最后留出的 8 道合成题只测一次，默认策略答对 6 题、正确停止 1 题，关闭问题相关约束后通过 2 题。失败题问工作日首班车，模型引用了周末的真实时间。来源核验无法发现这类语义错误。
- **压缩省了多少？** 固定相同的读日志步骤后，3 对样本的首次模型请求输入合计从 2,358 降到 741 Token，减少 68.58%。两组均能取回目标行。详见[逐次记录、失败样本和统计口径](evals/files/README.md)。

## 观察一次模型改计划

给定工单号，查影响范围、负责团队与总工时。一次本地 Qwen 执行中，单行查询遇到两条值班记录，模型改查共同组号，再按组号找负责团队。工时里的 `1,200` 让普通求和失败，模型随即申请结束。验收器发现总工时仍空缺，退回取证。按千分位核对后，合计 **1,245 分钟**，进入人工审批。

下面用确定性策略走一遍相同输入，安装依赖后即可运行。要观察模型每轮自己选择工具，按[本地模型准备](docs/USAGE.md#本地模型准备)配置后把 `--mode demo` 换成 `--mode local`，并使用新 ID。

```sh
uv run --frozen python -m taskforge agent --mode demo --id case1 --pause-after 3
uv run --frozen python -m taskforge resume case1
uv run --frozen python -m taskforge trace case1 --html var/case1.html --notes
```

[逐轮执行器](taskforge/agent_loop.py)按实际查到的键开放下一批只读动作，允许同一个工具换参数再次调用。每轮只执行当下的选择，暂定后继留到下轮复核。这个示例使用[跨表取证工具](taskforge/investigation.py)，用户明确指定交付字段。[10 个场景各测 3 次](evals/agent/README.md)，18 次正确交付，12 次按预期停止。117 次真实模型请求中，54 次有至少两种取证操作可选，6 次提前结束被拦下。

## 先跑一次中断恢复

在仓库根目录使用 Python 3.11～3.14 和 uv。下列命令使用示例输入与确定性分支，安装依赖后可离线执行，无需模型或 API Key。重复试跑请更换任务 ID。

```sh
uv sync --frozen
uv run --frozen python -m taskforge start --id walk1 --pause-after 2 --mcp
uv run --frozen python -m taskforge resume walk1
```

查看第二条任务命令的 `preview`，应有 5 笔有效订单，销售额 1,029.00 元。此时状态为 `awaiting_approval`，尚未发布。核对后可在示例中模拟写后中断。第一行预期返回退出码 **3**，请逐行执行。

```sh
uv run --frozen python -m taskforge approve walk1 --stop-after-write
uv run --frozen python -m taskforge resume walk1
uv run --frozen python -m taskforge trace walk1 --html var/walk1.html --notes
```

恢复后检查 `publication` 是否为 `verified_existing`。结果在 `var/runs/walk1/`。打开 `var/walk1.html` 查看工具轨迹，或阅读 [23 步长任务的复现命令](docs/USAGE.md#长任务演示)。本地模型模式需另备 [llama.cpp 和 Qwen 权重](docs/USAGE.md#本地模型准备)。

## 执行路径

```mermaid
flowchart LR
    A[问题与输入快照] --> B{任务类型}
    B -->|短任务| C[受限工具循环]
    B -->|长任务| D[目标选择与依赖图]
    B -->|逐轮调查或文件任务| K[模型选择当前动作]
    K --> L[执行只读工具或请求验收]
    L -->|反馈与重规划| K
    L -->|验收通过| E
    C --> E[持久化工具结果]
    D --> E
    E --> F[预览与文件摘要]
    F --> G{人工审批}
    G -->|拒绝| H[终止]
    G -->|批准| I[发布或核验已有文件]
    I --> J[反思与候选技能]
```

| 设计问题 | 实现与证据 |
|---|---|
| 模型可以做哪些决定？ | [短任务](taskforge/decision.py) 只开放当前可用的工具。[长任务](taskforge/planner.py) 保留原始目标建议，由代码补全依赖、排除循环并生成执行顺序。 |
| 如果证据推翻了原计划？ | [开放式循环](docs/USAGE.md#逐轮调查)保存已提交证据、失败原因、预算和暂定动作。模型逐轮改选，程序独立检查缺项和冲突。 |
| 历史过长怎么办？ | [文件任务](taskforge/working_set.py)保留问题、工具、证据索引和最新反馈，按需回查原文。[短任务](taskforge/context.py)先裁剪诊断样本，再压缩早期工具历史。 |
| 修改输入后如何恢复？ | [调度器](taskforge/plan_runtime.py) 按输入、操作、参数与上游指纹复用结果。每批最多并发执行 4 个只读工具，运行时按地区和异常数量展开新节点。 |
| 写文件时进程退出怎么办？ | [审批与发布](taskforge/workflow.py) 按清单核对 SHA-256。已有文件一致则复用，缺失则补写，冲突则进入人工核查。[进程强制退出测试](tests/test_runs.py) 覆盖部分发布。 |
| 如何积累可复用经验？ | [记忆库](taskforge/library.py) 按任务和关键词召回版本化偏好。三个不同任务的核验记录具有相同流程时，[技能提取](taskforge/recipes.py) 生成待审模板。人工批准后才可复用，换输入重新计算，导出仍需审批。 |

## 验证迁移与记忆收益

**迁移到软件测试分析。** 在[任务注册表](taskforge/tools.py)里接入 [CI 记录分析](taskforge/ci_analysis.py)，以同一版本中不同次执行的结果识别不稳定测试，或按 P95 排查慢用例。注册时检查工具路径，运行时仍需经过审批。[6 种新问法、18 次运行](evals/ci/summary.json)覆盖模型选工具、中途暂停、审批前无文件及写后恢复。下列命令直接使用合成测试记录。

```sh
uv run --frozen python -m taskforge start --task ci --id ci1 --pause-after 2
uv run --frozen python -m taskforge resume ci1
```

**换一种说法还能找到记忆吗？** 在 30 条留出问题上，关键词找回 14/28 个相关项，BM25 和 BGE 混合检索找回 26/28 个。为避免将弱匹配交给模型，自动注入增加了相似度门槛，同题复测有 21/22 个注入候选相关。另取 12 个新规划任务，关闭记忆和混合记忆分别通过 6 个和 11 个。详见[检索消融、额外 Token 与失败样本](evals/memory/README.md)。

## 如何读评测结果

在 Windows CPU 上运行 Qwen3-0.6B-Q8_0。六组 **68 个合成场景、52 种问题文本**，每场景独立执行 3 次。复用模型进程，每次新建任务和记忆库。通过条件包括正确拒绝、停止和恢复。

| 实验 | 样本通过 | 三轮均通过的场景 | 可核对的证据 |
|---|---:|---:|---|
| 首次执行 | 201/204 | 67/68 | [空错误集误选了日志级别统计](evals/harness/v1/report.md) |
| 修复后回归 | 204/204 | 68/68 | [同场景逐轮差异](evals/harness/v2/comparison.json) |
| 加固后复跑 | 204/204 | 68/68 | [原始记录](evals/harness/v3/samples.jsonl) · [断言覆盖](evals/harness/v3/report.md) |
| 加入混合记忆与任务注册表后 | 204/204 | 68/68 | [v4 报告](evals/harness/v4/report.md) · [相对 v3 的差异](evals/harness/v4/comparison.json) |
| 接入逐轮调查后复跑原题 | 204/204 | 68/68 | [v5 报告](evals/harness/v5/report.md) · [相对 v4 的差异](evals/harness/v5/comparison.json) |
| 接入文件工具和动态预算后复跑原题 | 204/204 | 68/68 | [v6 报告](evals/harness/v6/report.md) · [相对 v5 的差异](evals/harness/v6/comparison.json) |
| 独立追加的日志场景 | 24/24 | 8/8 | [单独计分](evals/harness/logs-extra/report.md) |

最新一轮包含 333 次模型请求。短任务的 153 次决策中，明确约束纠正了 9 次选择。长任务原始目标集合命中 84/93。固定回归衡量整套系统在既定输入上的表现，无法推断开放任务准确率。详见[评测方法与压缩对照](evals/README.md)。

```sh
uv run --frozen python -m pytest -q
uv run --frozen python -m taskforge bench-report evals/harness/v6 --baseline evals/harness/v5 --strict
uv run --frozen python -m taskforge.bench_agent --verify evals/agent/v1
uv run --frozen python -m taskforge.bench_files --verify evals/files/blind
uv run --frozen python -m taskforge.bench_context --verify evals/files/context
```

以上命令运行自动化测试并从归档复算结果。真实模型重跑使用 [bench 命令](docs/USAGE.md#评测与复现)。[在线工作台](https://lyyonly1.github.io/TaskForge/)可直接查看归档，单独的 HTML 文件也可下载后离线打开。

## 使用边界与参考

- 适用于单用户、可信的本地工作目录。模型和后台 Worker 无导出权限。运行记录含输入快照及业务数据，`var/` 默认由 Git 忽略。请勿加载来源不明的 SQLite 检查点。
- 文件发布依赖本地硬链接，逐文件生效。多文件发布期间可能短暂只看到部分结果。对外部写入服务应单独设计幂等键与结果核验。
- 短任务依托 [Deep Agents](https://github.com/langchain-ai/deepagents) 工具循环，状态持久化与调度使用 [LangGraph](https://github.com/langchain-ai/langgraph)。长任务恢复、记忆与评测设计参考了 [TaskMind](https://github.com/Tassel9/TaskMind/tree/d45efc0970e3940105cca84579b9a0aa0554c775) 的公开说明。场景、断言和统计口径见本仓库的[评测定义](taskforge/bench_cases.py)。
