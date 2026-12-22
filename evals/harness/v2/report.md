# TaskForge 统一评测

模型 Qwen3-0.6B-Q8_0。68 个场景，52 种文本，每个场景 3 轮。收到模型响应的样本 204/204。

| 组别 | 样本通过 | 样本通过率 | 每轮均通过 | 稳定通过率 | 部分通过 | 全部失败 |
|---|---:|---:|---:|---:|---:|---:|
| 工具与数据 | 36/36 | 100.0% | 12/12 | 100.0% | 0 | 0 |
| 格式与压缩 | 42/42 | 100.0% | 14/14 | 100.0% | 0 | 0 |
| 长任务规划 | 48/48 | 100.0% | 16/16 | 100.0% | 0 | 0 |
| 故障与审批 | 30/30 | 100.0% | 10/10 | 100.0% | 0 | 0 |
| 跨任务记忆 | 24/24 | 100.0% | 8/8 | 100.0% | 0 | 0 |
| 技能学习 | 24/24 | 100.0% | 8/8 | 100.0% | 0 | 0 |
| 合计 | 204/204 | 100.0% | 68/68 | 100.0% | 0 | 0 |

记录 333 次模型请求，收到 333 个响应。输入 60,129、输出 4,132 Token。单个场景用时 P50 为 625 ms，P95 为 1370 ms。

样本通过要求本场景全部预期成立。预期阻塞、拒绝、预算停止时，正确停止可算通过。同一模型进程复用，任务目录和跨任务库隔离。部分前置任务和复用阶段使用显式目标或脚本。多次重复只检验固定样本。

短任务记录 153 次模型决策，执行前显式规则纠正 9 次。长任务排除否定分句后原始建议集合命中 84/93。上述决策与最终系统通过率分别统计。

## 断言覆盖

分母是实际执行该断言的样本数。提前结束的场景不会计入后续断言。

| 断言 | 通过 / 执行 |
|---|---:|
| `approval.changed` | 3/3 |
| `approval.conflict` | 3/3 |
| `approval.early_denied` | 3/3 |
| `approval.no_files` | 201/201 |
| `approval.preview` | 201/201 |
| `approval.rejected` | 3/3 |
| `approval.start` | 204/204 |
| `budget.calls` | 3/3 |
| `budget.no_files` | 3/3 |
| `budget.stopped` | 3/3 |
| `budget.terminal` | 3/3 |
| `checkpoint.first` | 204/204 |
| `checkpoint.preserved` | 201/201 |
| `checkpoint.stop_at` | 198/198 |
| `context.trimmed` | 24/24 |
| `export.chart` | 195/195 |
| `export.hashes` | 195/195 |
| `export.interrupted` | 195/195 |
| `export.preview` | 195/195 |
| `facts.manifest` | 201/201 |
| `facts.markdown` | 201/201 |
| `facts.result` | 201/201 |
| `memory.applied` | 3/3 |
| `memory.conflict` | 3/3 |
| `memory.evidence` | 3/3 |
| `memory.model` | 3/3 |
| `memory.newer_value` | 3/3 |
| `memory.recalled` | 24/24 |
| `model.live` | 204/204 |
| `model.usage` | 204/204 |
| `plan.dependencies` | 90/90 |
| `plan.goals` | 93/93 |
| `recovery.idempotent` | 192/192 |
| `recovery.no_rewrite` | 192/192 |
| `recovery.status` | 192/192 |
| `repair.blocked` | 3/3 |
| `repair.kept` | 3/3 |
| `repair.sibling` | 3/3 |
| `revision.stale` | 3/3 |
| `skill.conditional` | 6/6 |
| `skill.evidence` | 21/21 |
| `skill.fresh_input` | 9/9 |
| `skill.loader` | 9/9 |
| `skill.no_candidate` | 3/3 |
| `skill.no_model` | 9/9 |
| `skill.no_vote` | 3/3 |
| `skill.pending` | 21/21 |
| `skill.regions` | 6/6 |
| `skill.rejected` | 3/3 |
| `skill.review` | 9/9 |
| `skill.revoked` | 3/3 |
| `skill.single` | 21/21 |
| `skill.unapproved` | 21/21 |
| `skill.wrong_task` | 3/3 |
| `tools.failed` | 201/201 |
| `tools.no_duplicates` | 90/90 |
| `tools.path` | 201/201 |
| `tools.transport` | 6/6 |
| `tools.unique_calls` | 201/201 |

## 失败定位

本轮未记录失败。

## 同一契约下的配对差异

样本通过率变化 +1.47 个百分点，稳定通过率变化 +1.47 个百分点。改善 3 个样本，退化 0 个样本。

[配对记录](comparison.json)

[可筛选报告](report.html) · [场景定义](manifest.json) · [逐次证据](samples.jsonl) · [完整统计](summary.json)

评测契约 `6dd55a918f3b436dd7aa16c2373fa0b66e8d2f4884cf5b13617d189561dc6454`。
