"""Append-only study notes. Keep the diagnostic trail separate from approved deliverables."""

import json
from datetime import datetime, timezone
from pathlib import Path

from filelock import FileLock

from .library import validate_name
from .paths import check_folder, check_local


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_note(folder: Path, action, result):
    """Record observable decisions only. No questions, input rows, credentials or report contents."""
    name = result["run_id"]
    validate_name(name)
    check_folder(folder)
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / f"{name}.md"
    check_local(path)
    check_local(path.with_suffix(".md.lock"))
    steps = result.get("steps", [])
    state = result["status"]
    lines = [f"\n## {action} · {state} · {timestamp()}\n"]
    if investigation := result.get("agent"):
        if investigation.get("workspace") == "files":
            for step in steps:
                context = step["context"]
                if context.get("offloaded"):
                    lines.append(f"- 第 {step['step']} 轮仅保留索引或预览的结果为 "
                                 f"{'、'.join(context['offloaded'])}，省略早期操作 {context['omitted_turns']} 轮。")
                if context.get("constraints"):
                    lines.append(f"- 第 {step['step']} 轮启用问题约束 {'、'.join(context['constraints'])}。")
            lines.append("复盘问题　引用确实来自原文，为什么仍可能答非所问？从哪个步骤能看出程序收窄了模型选择？")
        lines.append(f"调查已用 {len(steps)}/{investigation['limit']} 轮，"
                     f"其中 {sum(len(set(s['choices']) - {'finish', 'stop'}) > 1 for s in steps)} 轮有多个取证动作可选。")
        for event in investigation["events"]:
            lines.append(f"- v{event['revision']} 第 {event['step']} 轮 {event['cause']}　"
                         f"{event['previous']} → {event['action']}，继承 {len(event['reused'])} 次取证。")
        for step in steps:
            if step["status"] == "failed":
                lines.append(f"- 第 {step['step']} 轮 {step['action']} 未通过，原因 {step['output']['code']}。")
        lines.append("复盘问题　哪些动作由模型改选，哪些仅剩一个合法选项？提前申请结束时，验收器拦住了什么？")
    if info := result.get("memory_search"):
        lines.append(f"记忆检索采用 {info['used']}，候选 {info['candidates']} 条，"
                     f"含核心及默认偏好共召回 {len(result['memory'])} 条。")
    if plan := result.get("plan"):
        lines.append(f"计划 v{plan['revision']}，执行 {plan['run']} 轮、{plan['wave']} 批。"
                     f"目标 {'、'.join(plan['targets'])}。规划模型 {plan['model']}。")
        for event in plan["events"]:
            lines.append(f"- v{event['revision']}　{event['reason']}。沿用 {len(event['reused'])} 项，"
                         f"失效 {len(event['invalidated'])} 项。")
        for step in steps:
            if step["status"] in ("blocked", "interrupted"):
                lines.append(f"- 第 {step['step']} 次调用 {step['node']} 为 {step['status']}，"
                             f"记录为 {step['output']['error']}。")
        lines.append("\n复盘问题　换掉其中一份输入后，哪些步骤仍能复用？怎样从调用 ID 和依赖证明？")
    if state == "paused":
        lines.append(f"已保存 {len(steps)} 步。恢复后比较调用 ID，能发现已经完成的工具是否重跑。")
    if state == "interrupted":
        lines.append("执行中断。先查询状态，核对最后成功的工具，再决定恢复或切换模型。")
    if state == "write_interrupted":
        lines.append("注入写后中断。文件已落盘，完成状态尚未提交。追问是为什么数据库检查点不足以防止重复导出。")
    if state == "awaiting_approval":
        lines.append("任务停在审批前。可追问为什么模型本身拿不到写文件的工具。")
    if state == "rejected":
        lines.append("用户拒绝，终止发布。可对照批准路径解释权限检查。")
    if state == "manual_review":
        lines.append("产物无法通过校验。保留原文件并交给人核查，避免重试覆盖他人修改。")
    if state == "budget_exhausted":
        lines.append("预算触顶，任务停止。区分压缩目标、输入硬限和工具轮次上限。")
    if result.get("publication") == "verified_existing":
        lines.append("按审批时保存的摘要核验已有文件。追问是只发布了一部分文件时如何补齐，以及外部 API 如何设计幂等键。")
    if result.get("skill"):
        lines.append(f"本次使用已审核技能 `{result['skill']['name']}`。"
                     "检查新输入是否重新计算，导出是否仍需审批。")
    if memory := result.get("memory"):
        lines.append(f"召回 {len(memory)} 条记忆，仅记录类别和版本。")
        for item in memory:
            lines.append(f"- {item.get('layer', 'outcome')} · v{item.get('version', '—')}")
    if reflection := result.get("reflection"):
        decision = reflection["selector"]
        lines.append(f"\n反思策略 {decision['method']}，候选经验 {', '.join(reflection['signals']) or '无'}。")
        for change in reflection["changes"]:
            lines.append(f"- {change['name']} · {change['action']} · v{change['version']} · "
                         f"证据 `{change['evidence']}`")
        mining = reflection["skill"]
        lines.append(f"\n技能提取 {mining['action']} · {mining.get('name', mining.get('count', '—'))}。"
                     "追问是怎样防止重试重复计票，以及旧技能覆盖当前偏好。")
    if steps:
        lines += ["", "| 步 | 来源 | 最终工具 | 状态 | 调用 ID |", "|---:|---|---|---|---|"]
        for s in steps:
            lines.append(f"| {s['step']} | {s['origin']} | {s['tool']} | {s.get('status', '—')} | `{s['call_id']}` |")
        for s in steps:
            if s.get("proposed") and s["proposed"] != s["tool"]:
                lines.append(f"\n第 {s['step']} 步的模型建议为 `{s['proposed']}`，明确格式约束改为 `{s['tool']}`。"
                             "讲解时分别报告模型命中和系统通过。")
            if s["origin"] == "local" and s["context"]["stage"] != "full":
                ctx = s["context"]
                measured = (s.get("usage") or {}).get("input_tokens", "未返回")
                lines.append(f"\n第 {s['step']} 步的上下文估算从 {ctx['before_estimate']} 到 {ctx['after_estimate']}，"
                             f"模型返回的输入用量为 {measured}。压缩收益应另跑同题对照。")
    with FileLock(str(path) + ".lock", timeout=2):
        with path.open("a", encoding="utf-8") as file:
            if file.tell() == 0:
                file.write(f"# {name} 的执行与复盘记录\n")
            file.write("\n".join(lines) + "\n")
    return path


class EvaluationLog:
    """Write one machine-readable row and one readable entry before starting another trial."""

    def __init__(self, path, suite, repeats):
        self.samples = path.with_suffix(".samples.jsonl")
        self.notes = path.with_suffix(".notes.md")
        if path.suffix != ".json" or self.notes.exists() or self.samples.exists() or path.exists():
            raise ValueError("请给评测指定一组未使用的 .json 文件名。")
        with self.notes.open("x", encoding="utf-8") as md:
            md.write(f"# {suite} · 逐次评测与复盘记录\n\n开始于 {timestamp()}，每题每组计划运行 {repeats} 次。"
                     "末尾出现汇总标题前仅代表已跑样例。每次工具结果和原始建议保存在同名 .samples.jsonl。\n")
        self.samples.touch(exist_ok=False)

    def record(self, row, expected_tool):
        with self.samples.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        group = "压缩" if row["arm"] == "compact" else "完整"
        label = "通过" if row["passed"] else "未通过"
        tokens = (row.get("usage") or {}).get("input_tokens", "未返回")
        lines = [f"\n- 第 {row['repeat']} 轮 · {row['case']} · {group} · {label} · 输入 {tokens} Token"]
        if row.get("failure"):
            lines.append("  - 运行异常。查看同编号原始行中的 failure，检查故障发生在推理、工具还是恢复阶段。")
        if row.get("budget_verified") is False:
            lines.append("  - 上下文裁剪状态和分组预期不同，检查输入长度及软阈值。")
        if "detail_verified" in row:
            expected = "明细" if row["detail_expected"] else "简报"
            proposed = "明细" if row["detail_proposed"] else "简报"
            rendered = "通过" if row["detail_verified"] else "失败"
            lines.append(f"  - 预期{expected}，模型建议{proposed}，预览与导出明细核对{rendered}。")
        if row.get("correct") is False:
            lines.append(f"  - 结果不符。预期主工具为 `{expected_tool}`，实际为 `{row['chosen']}`。"
                         "还需对照完整输出和绘图分支，不能只看任务是否完成。")
        if row.get("corrections"):
            proposed = " → ".join(row["proposals"])
            executed = " → ".join(row["tools"][-len(row["proposals"]):])
            lines.append(f"  - 明确要求修正了 {row['corrections']} 次。模型建议 {proposed}，执行 {executed}。")
        if row.get("recovered") is False or row.get("premature_write") or row.get("rewritten_files"):
            lines.append("  - 检查审批是否被绕过、文件是否重复写入及恢复状态是否一致。")
        with self.notes.open("a", encoding="utf-8") as md:
            md.write("\n".join(lines) + "\n")

    def finish(self, summary):
        pairs = summary["paired_input"]
        with self.notes.open("a", encoding="utf-8") as md:
            md.write("\n## 完整汇总\n\n")
            for key, label in (("full", "完整"), ("compact", "压缩")):
                r = summary[key]
                md.write(f"- {label}组通过 {r['passed']}/{r['trials']}，所有重复都通过的场景为 "
                         f"{r['stable']}/{r['cases']}，写后恢复 {r['recovered']}/{r['export_interruptions']}，"
                         f"规则修正 {r['format_corrections']} 次，提前写出 {r['premature_writes']} 次，"
                         f"已写文件发生变化 {r['rewritten_files']} 个。\n")
                if d := r.get("details"):
                    md.write(f"  - 明细判断原始命中 {d['raw_matches']}/{d['checked']}，漏附 {d['missed']} 次，"
                             f"多附 {d['unrequested']} 次，预览及导出核对通过 {d['verified']}/{d['checked']}。\n")
            if pairs["pairs"]:
                md.write(f"- {pairs['pairs']} 组配对输入量从 {pairs['full']} 到 {pairs['compact']} Token，"
                         f"降幅 {pairs['reduction_pct']}%。\n")
            md.write("\n**复盘问题**　哪类输入节省最多？哪些错误是模型选错，哪些是恢复失败？"
                     "同一个问题重复三次能说明多少泛化能力？\n")
