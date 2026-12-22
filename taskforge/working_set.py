"""Project a bounded model view from immutable evidence. No lossy edit of a checkpoint."""

import json

from langchain_core.messages import HumanMessage, SystemMessage

from .context import Budget, BudgetExceeded


def encode(item):
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def project(system, pinned, entries, history, memory, target, compact, tail):
    """Retain instructions, goal, capabilities, result handles and the latest observation."""
    limit = Budget().maximum
    recent = list(history)
    hints = list(memory)
    evidence = {ref: dict(item) for ref, item in entries.items()}
    offloaded = []

    def size():
        payload = {**pinned, "结果": evidence, "操作": recent}
        if hints:
            payload["历史参考"] = hints
        body = encode({**payload, **tail})
        # Qwen's byte-level fallback needs at most one token per UTF-8 byte.
        # Keep the model's template and output allowance separate from this bound.
        count = len(system.encode()) + len(body.encode())
        return body, (count + 1) // 2 + 12, count

    text, before, upper = size()
    after = before

    def over():
        return after > target or upper > limit

    if compact and over():
        # Minimize loss of useful short scalar results. Keep the newest on a tie.
        for ref in sorted(evidence, key=lambda k: -len(evidence[k]["text"].encode())):
            value = evidence[ref]["text"]
            if not over() or len(value.encode()) <= 120:
                break
            preview = value[:26] + "…" + value[-16:]
            if len(preview.encode()) < len(value.encode()):
                evidence[ref]["text"] = preview
                offloaded.append(ref)
                text, after, upper = size()
        while over() and hints:
            hints.pop()
            text, after, upper = size()
        while over() and len(recent) > 1:
            recent.pop(0)
            text, after, upper = size()
        for ref, item in evidence.items():
            if not over():
                break
            # Never remove the last short result purely to meet a soft target.
            if ref == next(reversed(evidence)) and upper <= limit:
                break
            item.pop("text")
            if ref not in offloaded:
                offloaded.append(ref)
            text, after, upper = size()
    if upper > limit:
        raise BudgetExceeded("固定指令、工具说明和证据索引无法容纳，请缩小输入范围。")
    removed = len(history) - len(recent)
    stage = "summary" if removed else ("trimmed" if after < before else "full")
    info = dict(before_estimate=before, after_estimate=after, stage=stage, target=target,
                input_limit=limit, byte_bound=upper, offloaded=offloaded,
                kept_results=len(entries), omitted_turns=removed, omitted_memory=len(memory)-len(hints),
                above_target=after > target)
    return [SystemMessage(content=system), HumanMessage(content=text)], info
