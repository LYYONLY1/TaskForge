from contextlib import nullcontext
from copy import deepcopy
import json
from pathlib import Path

import pytest

from taskforge import bench, bench_report, bench_trial
from taskforge.bench_cases import GROUPS, select
from taskforge.requirements import explicit_choice
from taskforge.workflow import execute

BASE = Path("evals/harness/v1")


def dataset():
    return bench.read_results(BASE)


def sign(row):
    row["checksum"] = bench.digest({k: v for k, v in row.items() if k != "checksum"})
    return row


def test_frozen_contract_has_distinct_cases():
    current = select()
    assert len({c.id for c in current}) == len(current) == 68
    assert {c.suite for c in select("smoke")} == set(GROUPS)
    assert len(select(ids=["core-cents"])) == 1
    with pytest.raises(ValueError, match="未找到"):
        select("memory", ["skill-replay"])


@pytest.mark.parametrize("folder", [BASE, Path("evals/harness/v2"), Path("evals/harness/v3"), Path("evals/harness/v4")])
def test_frozen_summaries_and_model_evidence(folder):
    meta, rows = bench.read_results(folder)
    assert bench_report.summary(meta, rows) == json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    assert len(rows) == 204 and len({(r["id"], r["repeat"]) for r in rows}) == 204
    assert all(r["calls"] and len(r["usage"]) == r["calls"] for r in rows)
    assert all(r["passed"] == (not r["errors"]) for r in rows)
    assert all(not set(r["errors"]) - set(r["checks"]) for r in rows)


def test_real_regression_and_paired_comparison():
    before = dataset()
    after = bench.read_results(Path("evals/harness/v2"))
    result = bench_report.compare(before, after)
    assert result["improved"] == [["core-no-errors", n] for n in range(1, 4)]
    assert not result["regressed"]
    for row in after[1]:
        if row["id"] == "core-no-errors":
            assert row["trace"][-1]["tool"] == "group_errors"
            assert row["trace"][-1]["proposed"] == "count_levels"


def test_independent_log_probes_are_separate_from_full_suite():
    meta, rows = bench.read_results(Path("evals/harness/logs-extra"))
    stats = bench_report.summary(meta, rows)
    assert (stats["cases"], stats["trials"], stats["stable"]) == (8, 24, 8)
    assert not {c.id for c in select()} & {c.id for c in bench.log_probes()}
    with pytest.raises(ValueError, match="拒绝比较"):
        bench_report.compare(dataset(), (meta, rows))


def test_broken_files_cannot_be_published(tmp_path):
    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="损坏"):
        bench_report.publish(tmp_path)
    assert not (tmp_path / "report.md").exists()


def test_single_sample_is_not_a_stable_case_and_comparison_pairs_by_id():
    old = dataset()
    meta, rows = deepcopy(old)
    last = next(r for r in rows if r["id"] == "core-base-sales" and r["repeat"] == 2)
    last["errors"] = {"facts.result": {"expected": True, "actual": False}}
    last["passed"] = False
    sign(last)
    result = bench_report.summary(meta, rows)
    assert (result["passed"], result["stable"], result["mixed"], result["always_failed"]) == (200, 66, 1, 1)
    assert bench_report.compare(old, (meta, rows[::-1]))["regressed"] == [["core-base-sales", 2]]


def test_incomplete_duplicate_bad_checksum_and_false_success_rejected():
    meta, rows = dataset()
    assert bench.inspect_rows(meta, rows[1:], complete=False) == {(rows[0]["id"], 1)}
    with pytest.raises(ValueError, match="缺"):
        bench_report.summary(meta, rows[1:])
    with pytest.raises(ValueError, match="重复"):
        bench.inspect_rows(meta, rows + rows[:1])
    rows[0]["passed"] = False
    with pytest.raises(ValueError, match="校验值"):
        bench.inspect_rows(meta, rows)
    sign(rows[0])
    with pytest.raises(ValueError, match="判定"):
        bench.inspect_rows(meta, rows)


def test_different_model_and_changed_question_block_comparison():
    base = dataset()
    for changed in ("model", "question"):
        meta, rows = deepcopy(base)
        if changed == "model":
            meta["contract"]["model"] = "other"
        else:
            meta["contract"]["cases"][0]["question"] = "changed"
        meta["digest"] = bench.digest(meta["contract"])
        for row in rows:
            row["contract"] = meta["digest"]
            sign(row)
        with pytest.raises(ValueError, match="拒绝比较"):
            bench_report.compare(base, (meta, rows))


def test_interrupted_benchmark_resume_does_not_erase_a_failure(tmp_path, monkeypatch):
    # Use two existing signed observations for an offline runner fault injection.
    meta, rows = dataset()
    subset = select(ids=["core-no-errors", "core-cents"])
    meta["contract"]["cases"] = [c for c in meta["contract"]["cases"] if c["id"] in {s.id for s in subset}]
    meta["contract"]["repeats"] = 1
    meta["digest"] = bench.digest(meta["contract"])
    monkeypatch.setattr(bench, "manifest", lambda *args: meta)
    monkeypatch.setattr(bench, "local_model", nullcontext)
    calls = []

    def fake(case, n, model, workspace):
        calls.append(case.id)
        if len(calls) == 2:
            raise KeyboardInterrupt
        sample = next(deepcopy(r) for r in rows if r["id"] == case.id and r["repeat"] == 1)
        sample.pop("checksum")
        return sample

    monkeypatch.setattr(bench_trial, "run_one", fake)
    folder = tmp_path / "trial"
    with pytest.raises(KeyboardInterrupt):
        bench.measure(folder, subset[::-1], repeats=1)
    assert not (folder / "summary.json").exists()
    _, partial = bench.read_results(folder, complete=False)
    assert len(partial) == 1 and not partial[0]["passed"]
    with pytest.raises(ValueError, match="缺"):
        bench_report.publish(folder)
    _, finished = bench.measure(folder, subset, repeats=1, resume=True)
    assert len(calls) == 3 and finished[0] == partial[0]
    assert bench_report.publish(folder)["failed"] == 1
    assert "core-no-errors" in (folder / "report.html").read_text(encoding="utf-8")
    bench.measure(folder, subset, repeats=1, resume=True)
    assert len(calls) == 3


def test_chart_and_markdown_oracles_catch_corrupt_outputs(tmp_path):
    sample = select(ids=["core-base-sales"])[0]
    job = dict(mode="demo", task=sample.task, question=sample.question, source=sample.source)
    report = execute(tmp_path, "source", "start", job=job)
    assert bench_trial.rendered(sample, report["preview"])
    assert not bench_trial.rendered(sample, report["preview"].replace("519.00", "520.00"))
    execute(tmp_path, "source", "approve")
    path = tmp_path / "source/sales.svg"
    assert bench_trial.chart_matches(sample, path)
    path.write_text(path.read_text(encoding="utf-8").replace("519.00", "520.00"), encoding="utf-8")
    assert not bench_trial.chart_matches(sample, path)


def test_logs_explicit_empty_group_guard_has_narrow_scope():
    choices = ["group_errors", "count_levels"]
    for query in ("把ERROR消息分组计数", "按报错内容归类", "合并相同的 error 消息"):
        assert explicit_choice(query, choices) == "group_errors"
    for query in ("不需要按 ERROR 分组", "按级别归类 ERROR 和 WARN", "统计日志", "按 ERROR 计数",
                  "合并多个 INFO 和 ERROR", "把非 ERROR 消息按级别分组"):
        assert explicit_choice(query, choices) is None
    assert explicit_choice("把 ERROR 分组", ["count_levels"]) is None


@pytest.mark.parametrize("field,value", [
    ("elapsed_ms", "<b>unexpected</b>"), ("elapsed_ms", -1), ("elapsed_ms", True),
    ("repeat", True), ("passed", 1), ("calls", True), ("usage", [[0, 5]]), ("trace", []),
])
def test_recomputed_checksum_does_not_bypass_validation(field, value):
    meta, rows = dataset()
    rows[0][field] = value
    sign(rows[0])
    with pytest.raises(ValueError):
        bench.inspect_rows(meta, rows)


@pytest.mark.parametrize("case,check", [
    ("core-base-sales", "facts.markdown"), ("recovery-reject", "approval.rejected"),
    ("recovery-budget", "budget.terminal"), ("skill-replay", "skill.no_vote"),
    ("memory-threshold", "memory.applied"), ("recovery-tamper", "approval.changed"),
])
def test_success_must_include_intended_terminal_checks(case, check):
    meta, rows = dataset()
    row = next(r for r in rows if r["id"] == case)
    row["checks"].remove(check)
    sign(row)
    with pytest.raises(ValueError, match="必需断言"):
        bench.inspect_rows(meta, rows)


def test_duplicate_checks_rejected_and_inline_code_pinned():
    meta, rows = dataset()
    page = bench_report.html(bench_report.summary(meta, rows), meta, rows)
    assert "script-src 'sha256-" in page and "script-src 'unsafe-inline'" not in page
    rows[0]["checks"].append("model.live")
    sign(rows[0])
    with pytest.raises(ValueError, match="断言"):
        bench.inspect_rows(meta, rows)
