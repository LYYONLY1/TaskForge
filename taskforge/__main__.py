"""Entry point for the local TaskForge CLI."""

import argparse
import csv
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from .journal import run_note
from .library import lesson_status, memories, note, recall, search as search_memory, skill
from .planner import TARGETS, SAMPLE_GOAL
from .tools import REGISTRY
from .workflow import SimulatedStop, execute

ROOT = Path("var/runs")


def start_options(start):
    start.add_argument("--task", choices=REGISTRY, default="sales")
    start.add_argument("--input", type=Path)
    start.add_argument("--mode", choices=["demo", "local", "codex"], default="demo",
                       help="demo 固定分支，local 本地 Qwen，codex 使用已登录的 CLI")
    start.add_argument("--id", default=uuid4().hex[:12])
    start.add_argument("--question")
    start.add_argument("--context-budget", type=int, default=900, help="压缩触发阈值，单位为估算 Token")
    start.add_argument("--max-steps", type=int, default=8)
    start.add_argument("--no-compact", action="store_true")
    start.add_argument("--with-memory", action="store_true", help="本地模型按任务和关键词召回记忆")
    start.add_argument("--hybrid-memory", action="store_true", help="本地模型使用 BM25 和 BGE 召回记忆")
    start.add_argument("--skill", help="执行经人工确认的步骤模板，重新计算输入")
    start.add_argument("--mcp", action="store_true", help="用本机 MCP stdio 服务绘图")


def read_job(args):
    definition = REGISTRY[args.task]
    sample, default = definition.sample, definition.question
    with (args.input or Path("examples", sample)).open("rb") as file:
        data = file.read(5_000_001)
    if args.skill and args.question:
        raise ValueError("已选择固定技能时请省略 --question。")
    if args.mode == "demo" and args.question not in (None, default):
        raise ValueError("demo 只演示固定问题。自定义提问请选择 local 或 codex。")
    if args.mcp and not definition.chart:
        raise ValueError("MCP 绘图仅用于销售任务。")
    return dict(source=data, mode=args.mode, task=args.task, question=args.question or default,
                compact=not args.no_compact, context_budget=args.context_budget,
                mcp=args.mcp, max_steps=args.max_steps, recall=args.with_memory,
                hybrid_memory=args.hybrid_memory, skill_name=args.skill)


def snapshot(path):
    with path.open("rb") as stream:
        return stream.read(5_000_001)


def planning(args):
    options = {}
    if args.input:
        options["sales"] = snapshot(args.input)
    if args.log_input:
        options["logs"] = snapshot(args.log_input)
    if args.goals:
        options["goals"] = args.goals
    if args.issues_at is not None:
        options["issues_at"] = args.issues_at or None
    if args.action == "revise":
        return execute(ROOT, args.id, "revise", revision=args.revision, changes=options)
    if args.skill and args.question:
        raise ValueError("使用已批准的计划技能时请省略 --question。")
    if args.mode == "demo" and args.question:
        raise ValueError("自定义问题请使用 --mode local，或用 --goals 明确指定目标。")
    question = args.question or (SAMPLE_GOAL if not args.goals else "、".join(TARGETS[g] for g in args.goals))
    using_examples = not args.input and not args.log_input
    if using_examples:
        options.update(sales=snapshot(Path("examples/sales.csv")), logs=snapshot(Path("examples/service.txt")))
    missing = [key for key in ("sales", "logs") if key not in options]
    job = dict(task="plan", question=question, mode=args.mode, max_steps=args.max_steps, mcp=args.mcp,
               skill_name=args.skill, recall=args.with_memory, reuse_threshold=args.reuse_threshold,
               hybrid_memory=getattr(args, "hybrid_memory", False),
               source=options.pop("sales", b""), log_source=options.pop("logs", b""),
               missing_sources=missing, using_examples=using_examples,
               **options)
    return execute(ROOT, args.id, "start", job=job)


def run(args):
    if args.action == "agent":
        from .investigation import bundle, example
        custom = bool(args.input or args.key or args.need)
        if args.file:
            from .file_tools import snapshot as files
            if custom or not args.question or args.mode == "demo":
                raise ValueError("--file 请配合 --question 使用，省略 --key、--input、--need 与 demo。")
            target = 650 if args.context_budget is None else args.context_budget
            job = dict(task="agent", workspace="files", source=files(args.file), question=args.question,
                       mode="local", max_steps=args.max_steps, context_budget=target,
                       compact=not args.no_compact, guided=not args.unguided, recall=args.with_memory)
            if args.token_limit is not None:
                job["token_limit"] = args.token_limit
            return execute(ROOT, args.id, "start", job=job, pause_after=args.pause_after)
        args.mode = args.mode or "demo"
        if args.unguided:
            raise ValueError("请配合 --file 使用 --unguided。")
        if custom and not (args.input and args.key and args.need):
            raise ValueError("自定义调查需同时提供 --input、--key 和 --need。")
        if args.mode == "demo" and args.question:
            raise ValueError("demo 按确定性策略执行，指定问题请用 --mode local。")
        source = bundle(args.input, args.key, args.need) if custom else example()
        job = dict(task="agent", question=args.question or "核对所有指定字段并标明来源。",
                   source=source, mode=args.mode, max_steps=args.max_steps, recall=args.with_memory)
        if args.context_budget is not None or args.no_compact:
            job.update(context_budget=650 if args.context_budget is None else args.context_budget, compact=not args.no_compact)
        if args.token_limit is not None:
            job["token_limit"] = args.token_limit
        return execute(ROOT, args.id, "start", job=job, pause_after=args.pause_after)
    if args.action in ("bench", "bench-report"):
        from .bench import run as run_bench
        return run_bench(args)
    if args.action in ("plan", "revise"):
        return planning(args)
    if args.action == "trace" and args.html:
        from .replay import render
        outcome = execute(ROOT, args.id, "trace")
        if args.html.suffix.lower() != ".html":
            raise ValueError("请提供 .html 文件名。")
        args.html.parent.mkdir(parents=True, exist_ok=True)
        with args.html.open("x", encoding="utf-8") as file:
            file.write(render(outcome))
        if args.notes:
            outcome["html"] = str(args.html.resolve())
            return outcome
        return {"status": outcome["status"], "html": str(args.html.resolve())}
    if args.action in ("enqueue", "work"):
        from .worker import enqueue, work
        if args.action == "enqueue":
            return enqueue(ROOT, args.id, read_job(args))
        return work(ROOT, args.lease_seconds, args.id)
    if args.action == "memory":
        if args.op == "list":
            return memories(ROOT)
        if args.op == "search":
            if args.hybrid_memory:
                from .memory_search import eligible
                result = search_memory(ROOT, args.task, args.question)
                for item in result["memory"]:
                    item["eligible"] = eligible(item)
                return result
            return {"memory": recall(ROOT, args.task, args.question)}
        if args.op in ("mute", "restore"):
            return lesson_status(ROOT, args.name, args.version, "muted" if args.op == "mute" else "active")
        return note(ROOT, args.name, getattr(args, "value", None), task=getattr(args, "task", "all"),
                    keyword=getattr(args, "match", ""), version=args.version, core=getattr(args, "core", False))
    if args.action == "skill":
        source = execute(ROOT, args.id, "status") if args.op == "propose" else None
        return skill(ROOT, args.op, getattr(args, "name", None), source=source)
    if args.action == "evaluate":
        from .evaluate import evaluate
        return evaluate(args.out, args.repeats, args.suite, args.legacy_detail_context)
    job = read_job(args) if args.action == "start" else None
    return execute(ROOT, args.id, args.action, job=job,
                   reflect_model=getattr(args, "reflect_model", False),
                   pause_after=getattr(args, "pause_after", None),
                   switch_mode=getattr(args, "switch_mode", None),
                   stop_after_write=getattr(args, "stop_after_write", False))


def main():
    parser = argparse.ArgumentParser(description="可恢复的多步工具执行、报告审批与核验")
    commands = parser.add_subparsers(dest="action", required=True)
    from .bench import register
    register(commands)
    memory = commands.add_parser("memory", help="本地偏好与完成记录").add_subparsers(dest="op", required=True)
    memory.add_parser("list")
    search = memory.add_parser("search", help="预览命中的核心偏好、普通偏好和历史经验")
    search.add_argument("--task", choices=[*REGISTRY, "plan", "agent"], required=True)
    search.add_argument("question")
    search.add_argument("--hybrid-memory", action="store_true", help="返回匹配理由和离线语义检索状态")
    for op in ("mute", "restore"):
        cmd = memory.add_parser(op, help="停用或恢复自动提取的经验")
        cmd.add_argument("name")
        cmd.add_argument("--version", type=int, required=True)
    for op in ("set", "forget"):
        cmd = memory.add_parser(op)
        cmd.add_argument("name")
        cmd.add_argument("--version", type=int, default=0)
        if op == "set":
            cmd.add_argument("value")
            cmd.add_argument("--task", choices=["all", *REGISTRY, "plan"], default="all")
            cmd.add_argument("--core", action="store_true", help="显式保存为核心偏好")
            cmd.add_argument("--match", default="")
    skills = commands.add_parser("skill", help="提取、审核、查看技能").add_subparsers(dest="op", required=True)
    skills.add_parser("list")
    for op in ("propose", "approve", "reject", "revoke", "show"):
        cmd = skills.add_parser(op)
        if op == "propose":
            cmd.add_argument("id")
        cmd.add_argument("name")
    benchmark = commands.add_parser("evaluate", help="本地 Qwen 压缩对照和中断恢复测试")
    benchmark.add_argument("--out", type=Path, default=Path("var/eval.json"))
    benchmark.add_argument("--suite", choices=["base", "audit", "audit-en", "audit-zh", "audit-new", "audit-unseen", "audit-stress"],
                           default="base")
    benchmark.add_argument("--legacy-detail-context", action="store_true", help="评测时复用带工具历史的旧明细分支")
    benchmark.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
    start_options(commands.add_parser("enqueue", help="保存输入并等待后台进程领取"))
    worker = commands.add_parser("work", help="领取一项任务，最多运行至人工审核")
    worker.add_argument("--id")
    worker.add_argument("--lease-seconds", type=int, default=30)
    start = commands.add_parser("start", help="创建并运行任务")
    start_options(start)
    start.add_argument("--pause-after", type=int, choices=range(1, 21), help="完成第 N 个工具后暂停")
    agent = commands.add_parser("agent", help="在输入快照上逐轮选择工具，核对跨表证据")
    agent.add_argument("--id", default=uuid4().hex[:12])
    agent.add_argument("--mode", choices=("demo", "local"), help="普通调查默认 demo，--file 使用 local")
    agent.add_argument("--file", type=Path, action="append", help="让本地模型直接回答文件问题，可重复")
    agent.add_argument("--context-budget", type=int, metavar="N", help="上下文软目标，1～3520 估算 Token")
    agent.add_argument("--no-compact", action="store_true", help="停用工作上下文压缩，保留硬上限")
    agent.add_argument("--unguided", action="store_true", help="对照实验，关闭从问题提取的显式约束")
    agent.add_argument("--input", type=Path, action="append", help="可重复，表的第一列是查询键")
    agent.add_argument("--key", help="起始键，例如 ticket_id=INC-72")
    agent.add_argument("--need", action="append", help="必需字段，可重复，求和写 sum:列名")
    agent.add_argument("--question", help="文件任务的自然语言问题，跨表调查的偏好")
    agent.add_argument("--max-steps", type=int, default=16)
    agent.add_argument("--token-limit", type=int, help="本地模型累计 Token 达到阈值后停止发起新请求")
    agent.add_argument("--with-memory", action="store_true", help="召回调查经验作为本地模型的参考")
    agent.add_argument("--pause-after", type=int, choices=range(1, 41), metavar="N")
    plan = commands.add_parser("plan", help="生成长任务计划，等待 resume 确认执行")
    plan.add_argument("--id", default=uuid4().hex[:12])
    plan.add_argument("--mode", choices=["demo", "local"], default="demo")
    plan.add_argument("--question")
    plan.add_argument("--mcp", action="store_true")
    plan.add_argument("--skill", help="加载已审核的动态技能，按新数据重新展开")
    plan.add_argument("--with-memory", action="store_true", help="按需召回本地经验")
    plan.add_argument("--hybrid-memory", action="store_true", help="本地模型使用 BM25 和 BGE 召回记忆")
    plan.add_argument("--reuse-threshold", action="store_true", help="明确沿用最近学习的异常阈值")
    plan.add_argument("--max-steps", type=int, default=64)
    change = commands.add_parser("revise", help="修改计划，保留输入及依赖未变的已完成步骤")
    change.add_argument("id")
    change.add_argument("--revision", type=int, required=True)
    for cmd in (plan, change):
        cmd.add_argument("--goals", nargs="+", choices=TARGETS)
        cmd.add_argument("--input", type=Path)
        cmd.add_argument("--log-input", type=Path)
        cmd.add_argument("--issues-at", type=int, help="剔除条数达到阈值时自动附明细，0 关闭")
    for action in ("approve", "reject", "status", "resume", "trace", "progress", "reflect"):
        cmd = commands.add_parser(action)
        cmd.add_argument("id")
        if action == "trace":
            cmd.add_argument("--notes", action="store_true", help="把已有任务的执行轨迹补录到复盘笔记")
            cmd.add_argument("--html", type=Path, help="生成本地只读回放页")
        if action == "resume":
            cmd.add_argument("--pause-after", type=int, choices=range(1, 129), metavar="N",
                             help="本轮最多新增 N 个工具调用")
            cmd.add_argument("--mode", dest="switch_mode", choices=["local", "codex"],
                             help="从检查点继续，在尚未决策时改用其他模型")
        if action == "approve":
            cmd.add_argument("--stop-after-write", action="store_true", help="模拟文件写出后中断")
        if action in ("approve", "reflect", "resume"):
            cmd.add_argument("--reflect-model", action="store_true", help="首次反思时让本地 Qwen 优先选择有证据的经验")
    ui = commands.add_parser("ui", help="启动浏览器工作台，仅监听 127.0.0.1")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--allow-codex", action="store_true", help="允许短任务调用已登录的 Codex CLI")
    args = parser.parse_args()
    if args.action == "ui":
        from .console import serve
        try:
            serve(args.port, args.allow_codex)
        except (OSError, ValueError, TimeoutError) as error:
            print(f"工作台未启动，请检查端口、目录和现有进程。{error}", file=sys.stderr)
            return 1
        return 0
    def record(outcome):
        if not outcome.get("run_id"):
            return
        try:
            path = run_note(Path("var/notes"), args.action, outcome)
            outcome["study_notes"] = str(path)
        except (OSError, ValueError) as error:
            print(f"学习记录未写入。{error}", file=sys.stderr)

    try:
        outcome = run(args)
        if args.action in ("start", "agent", "plan", "revise", "resume", "work", "approve", "reject", "reflect") or getattr(args, "notes", False):
            record(outcome)
        if args.action == "trace" and args.html:
            outcome = {k: outcome[k] for k in ("status", "html", "study_notes") if k in outcome}
    except SimulatedStop as error:
        record({"run_id": args.id, "status": "write_interrupted"})
        print(f"{error} 用 python -m taskforge resume {args.id} 核验。", file=sys.stderr)
        return 3
    except (RuntimeError, ValueError, OSError, sqlite3.Error, csv.Error, subprocess.TimeoutExpired) as error:
        if args.action in ("start", "agent", "resume"):
            try:
                last = execute(ROOT, args.id, "status")
                if last["status"] == "interrupted":
                    record(last)
            except (ValueError, OSError, sqlite3.Error):
                pass
        print(f"操作未完成。{error}", file=sys.stderr)
        return 1
    print(json.dumps(outcome, ensure_ascii=False, indent=2))
    if getattr(args, "strict", False) and outcome.get("failed"):
        return 2
    return 2 if outcome.get("status") in ("manual_review", "budget_exhausted", "interrupted", "blocked") else 0


if __name__ == "__main__":
    sys.exit(main())
