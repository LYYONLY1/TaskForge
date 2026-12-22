# TaskForge 统一评测

模型 Qwen3-0.6B-Q8_0。8 个场景，8 种文本，每个场景 3 轮。收到模型响应的样本 24/24。

| 组别 | 样本通过 | 样本通过率 | 每轮均通过 | 稳定通过率 | 部分通过 | 全部失败 |
|---|---:|---:|---:|---:|---:|---:|
| 工具与数据 | 24/24 | 100.0% | 8/8 | 100.0% | 0 | 0 |
| 合计 | 24/24 | 100.0% | 8/8 | 100.0% | 0 | 0 |

记录 24 次模型请求，收到 24 个响应。输入 6,303、输出 384 Token。单个场景用时 P50 为 605 ms，P95 为 702 ms。

样本通过要求本场景全部预期成立。预期阻塞、拒绝、预算停止时，正确停止可算通过。同一模型进程复用，任务目录和跨任务库隔离。部分前置任务和复用阶段使用显式目标或脚本。多次重复只检验固定样本。

短任务记录 24 次模型决策，执行前显式规则纠正 0 次。上述决策与最终系统通过率分别统计。

## 断言覆盖

分母是实际执行该断言的样本数。提前结束的场景不会计入后续断言。

| 断言 | 通过 / 执行 |
|---|---:|
| `approval.no_files` | 24/24 |
| `approval.preview` | 24/24 |
| `approval.start` | 24/24 |
| `checkpoint.first` | 24/24 |
| `checkpoint.preserved` | 24/24 |
| `checkpoint.stop_at` | 24/24 |
| `export.chart` | 24/24 |
| `export.hashes` | 24/24 |
| `export.interrupted` | 24/24 |
| `export.preview` | 24/24 |
| `facts.manifest` | 24/24 |
| `facts.markdown` | 24/24 |
| `facts.result` | 24/24 |
| `model.live` | 24/24 |
| `model.usage` | 24/24 |
| `recovery.idempotent` | 24/24 |
| `recovery.no_rewrite` | 24/24 |
| `recovery.status` | 24/24 |
| `tools.failed` | 24/24 |
| `tools.path` | 24/24 |
| `tools.unique_calls` | 24/24 |

## 失败定位

本轮未记录失败。

[可筛选报告](report.html) · [场景定义](manifest.json) · [逐次证据](samples.jsonl) · [完整统计](summary.json)

评测契约 `eba7376aa760d38de63436710736eddea200f6dafed7e1d9bb5d7e91bdb9d824`。
