# 自然语言文件任务与上下文实验

[工具调用与校验](../../taskforge/tool_calls.py) · [评测执行器](../../taskforge/bench_files.py) · [压缩对照](../../taskforge/bench_context.py) · [使用说明](../../docs/USAGE.md#自然语言文件任务)

## 陌生任务的首测

本地 Qwen3-0.6B-Q8_0，温度 0。每组任务分别运行两次，一次关闭问题相关约束，一次启用默认策略。交替两组的先后次序，使用同一个模型进程，每次新建任务库。所有文件均为合成数据，只有文件和自然语言问题进入任务，不传标准答案。每次最多 8 轮。已见题目修改后的结果在下表中单列为回归。

| 题集与策略 | 关闭问题约束 | 默认策略 | 默认组触发问题约束 | 可复核记录 |
|---|---:|---:|---:|---|
| [第一批](../../taskforge/bench_novel_cases.py) 首测 · v1 | 6/12 | 9/12 | 5/12 | [汇总](first/summary.json) · [逐次](first/samples.jsonl) |
| 第一批同题回归 · v2 | 6/12 | 12/12 | 7/12 | [汇总](regression/summary.json) · [逐次](regression/samples.jsonl) |
| [第二批](../../taskforge/bench_fresh_cases.py) 首测 · v2 | 3/8 | 6/8 | 5/8 | [汇总](fresh/summary.json) · [逐次](fresh/samples.jsonl) |
| 第二批同题回归 · v3 | 3/8 | 8/8 | 6/8 | [汇总](retest/summary.json) · [逐次](retest/samples.jsonl) |
| [最终留出](../../taskforge/bench_blind_cases.py) 首测 · v3 | 2/8 | 7/8 | 5/8 | [汇总](blind/summary.json) · [逐次](blind/samples.jsonl) |

**如何解释 7/8。** 6 题正确生成带依据的预览，1 题查无记录后正确停止，1 题选错字段。默认策略共发出 19 次模型请求，10 次能在至少两种取证工具之间选择，计数时排除提交与停止。一题可能多次选择。关闭问题约束时保留文件类型、参数合法性、已执行动作去重和证据引用检查。默认策略还会按明确行号、计数、列名、键值、运算和多来源要求过滤候选，有些轮次只有一个合法选项。两组之差包含工具目录、提示与模型决策变化。

| 最终任务 | 关闭问题约束 | 默认 | 默认输出 |
|---|---|---|---|
| notice · 文字检索 | 通过 | 通过 | ORBIT-29 starts at 19:35 |
| canteen · 指定行号 | 未通过 | 通过 | 豆浆 2 元 |
| tram · 工作日首班车 | 未通过 | 未通过 | 误选周末 07:50，应为 05:45 |
| boxes · 由包裹号查货架 | 未通过 | 通过 | K12 |
| signals · 统计匹配行 | 未通过 | 通过 | 3 |
| compile · 两份表合计 | 未通过 | 通过 | 35.5 |
| booking · JSON 关联 CSV | 未通过 | 通过 | PR-5 |
| stamps · 数据缺失 | 通过 | 通过 | 检索指定编号无匹配，停止 |

**判分。** 对预览逐项提取结果，并与人工给定的标准答案精确比较，忽略条目的顺序。多答、少答和仅选对工具都不算通过。缺失题必须实际搜索目标编号、观察到无匹配并明确停止。所有试验都检查未审批不落盘。每题只测一遍，任务是本项目编写的合成用例。留出表示没用这些问题和数据作前期推理调试。无法判断预训练语料覆盖情况，也不能据此推断普遍成功率。

**保留失败。** 第一批出现了同名 JSON 字段选错父节点、等值查表列名混淆、跨文件多提交字段。v2 加入显式路径消歧与字段绑定。第二批出现输入值只在一个列中存在却拿另一列查询、只查预算不算差额。v3 补入唯一字面值所在列的约束，并要求明确的运算产生可提交的计算结果。留出任务 tram 中，模型查到的 `weekend.first` 确实存在。它误解了中文问题与英文键的对应关系，结果引用校验无法保证语义正确。此样本保留原始得分。

## 长结果是否值得压缩

对照实验在两组里都用脚本指定第一步 `read_file(F1)`，实际执行只读工具、落库后暂停，恢复后由 Qwen 决策。脚本指定的步骤没有模型请求，不计为自主选对工具。第一条真实请求拥有相同的问题和工具观察。以模型返回的实际输入 Token 对比这一条，避免把后续轨迹变化误计成压缩收益。

| 合成日志 | 完整上下文 | 预算管理 | 目标行核验 |
|---|---:|---:|---|
| 656 字节 | 494 | 246 | 两组均正确 |
| 1,323 字节 | 768 | 248 | 两组均正确 |
| 2,136 字节 | 1,096 | 247 | 两组均正确 |
| 三对合计 | **2,358** | **741** | **首请求减少 68.58%** |
| 12,942 字节 | 达到硬上限，未请求 | 249 | 启用压缩后正确，单列统计 |

[原始记录](context/samples.jsonl)里共 14 次真实模型请求，7 条完成路径都通过 recall 从 R1 找到了原始目标行。另 1 条按预算停止。统计口径仅覆盖配对样本中的首次真实请求，无法代表全程总成本或缓存命中率。[汇总](context/summary.json)

## 离线核对与重新实跑

```sh
uv run --frozen python -m taskforge.bench_files --verify evals/files/blind
uv run --frozen python -m taskforge.bench_context --verify evals/files/context
```

离线命令用归档中的模型响应及合成数据重新执行工具、检查终点和重新评分。复算通过代表原始数据一致，失败任务仍然保留。未签名归档无法单独证明模型调用发生过。

配置[本地模型](../../docs/USAGE.md#本地模型准备)后，可使用新目录重新推理。当前代码使用最新策略，第一、二批重跑属于回归。

```sh
uv run --frozen python -m taskforge.bench_files --out var/batch1
uv run --frozen python -m taskforge.bench_files --fresh --out var/batch2
uv run --frozen python -m taskforge.bench_files --blind --out var/batch3
uv run --frozen python -m taskforge.bench_context --out var/context-run
```
