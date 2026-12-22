"""Check explicit presentation requirements without interpreting arbitrary user text."""

import re


EXCLUSIONS = re.compile(
    r"异常|无效|不合格|剔除|排除|过滤|跳过|遗漏|漏掉|落选|作废|拒收|"
    r"(?:未|没(?:有)?|无法|不)(?:被)?(?:算入|算进|进入|计入|参与|纳入|入账|通过|统计)"
)
PER_ROW = re.compile(r"明细|清单|列表|行号|逐[行条单笔项个]|每一?[行条单笔项]|哪(?:些|几[行条单笔]|一[行条单笔])")
OMIT = re.compile(r"不必|不要|无需|不用|不需要|不想|不再|(?<![分区特])别|省略|免去|隐藏|不列|不附|不展示|不显示|不提供")
REQUEST = re.compile(r"列出|列明|附|写|标|说明|注明|给|留|交代|需要|展示|提供|指出|加|补|告诉|哪些|哪几")


def exclusion_request(clause):
    """Require an exclusion reference and a per-row cue in the same clause."""
    if not (EXCLUSIONS.search(clause) and PER_ROW.search(clause)):
        return None
    if OMIT.search(clause):
        return "finish_brief"
    if REQUEST.search(clause):
        return "append_issues"
    return None


def explicit_choice(question: str, choices: list[str], *, expanded=True) -> str | None:
    """Match narrow affirmative/negative clauses only. Leave unclear wording to the model."""
    if set(choices) == {"group_errors", "count_levels"}:
        # An empty ERROR subset is still a valid group-by result. Never infer intent from its size.
        if re.search(r"INFO|WARN|级别|等级|严重性|不|(?<!分)别|无需|忽略|排除|省略", question, re.I):
            return None
        if (re.search(r"(?<![a-z0-9_])ERROR(?![a-z0-9_])|错误消息|报错内容", question, re.I)
                and re.search(r"分组|归类|合并|聚合", question)):
            return "group_errors"
        return None
    if "append_issues" in choices:
        yes, no = "append_issues", "finish_brief"
        obj = r"(?:异常|无效订单|剔除记录|排除记录)(?:的)?(?:明细|列表|行号|原因)"
    elif "draw_chart" in choices and "table_only" in choices:
        yes, no = "draw_chart", "table_only"
        obj = r"(?:图表|柱状图|销售图|可视化)"
    else:
        return None
    found = set()
    for clause in re.split(r"[，,；;。！？\n]", question):
        clause = clause.strip()
        if re.fullmatch(r"(?:请)?(?:不要|无需|不需要|不用|别)(?:列出?|展示|附上|生成|添加|画)?" + obj, clause):
            found.add(no)
        elif re.fullmatch(r"(?:请)?(?:需要|请给出|提供|列出|展示|附上|生成|添加|画出)" + obj, clause):
            found.add(yes)
        elif yes == "draw_chart" and re.fullmatch(r"(?:仅|只要|仅需)表格", clause):
            found.add(no)
        elif expanded and yes == "append_issues":
            if choice := exclusion_request(clause):
                found.add(choice)
    if len(found) > 1:
        raise ValueError("展示要求互相冲突，请先澄清后再开始新任务。")
    return next(iter(found), None)
