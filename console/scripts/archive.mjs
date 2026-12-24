// Build the static console only from the public evaluation fixtures.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs'
import { join, resolve } from 'node:path'
import assert from 'node:assert/strict'
const root = resolve(process.argv[2] ?? '../evals')
const raw = (f) => readFileSync(join(root, f), 'utf8').replace(/^\uFEFF/, '')
const read = (f) => JSON.parse(raw(f))
const lines = (f) =>
  raw(f)
    .trim()
    .split(/\r?\n/)
    .map((x) => JSON.parse(x))
const groups = [
  ['plan', '长任务规划'],
  ['audit', '报表审计'],
  ['core', '基础任务'],
  ['recovery', '异常恢复'],
  ['memory', '长期记忆'],
  ['skill', '技能复用'],
]
const labels = [
  '日志错误分组',
  '日志级别统计',
  '分地区销售汇总',
  '订单质量检查',
  '异常订单下的销售统计',
  '异常订单质量分析',
  '金额精度核对',
  '零值订单汇总',
  '带引号字段解析',
  '金额精度异常检查',
  '空字段检查',
  '无错误日志分组',
  '图表与异常清单',
  '销售简表',
  '销售图表简报',
  '表格与异常明细',
  '财务对账清单',
  '销售概览图',
  '交接班排除明细',
  '未入账单据核查',
  '原始行号追踪',
  '异常单逐笔核对',
  '地区销售简报',
  '异常订单分类计数',
  '省略无效记录清单',
  '单页地区汇总',
  '地区销售统计',
  '错误日志聚合',
  '多级日志计数',
  '订单异常追踪',
  '销售图表生成',
  '订单与日志联合分析',
  '地区复核与日志统计',
  '跨文件综合分析',
  '过滤记录追踪',
  '重复订单核查',
  '无效订单计数',
  '错误聚合与异常明细',
  '分区与日志复核',
  '销售与异常清单',
  '日志联合统计',
  '图表与分区复核',
  '拒绝发布测试',
  '提前审批拦截',
  '文件冲突检测',
  '报告变更检测',
  'MCP 绘图恢复',
  '跨文件修订恢复',
  '旧结果失效检测',
  '绘图服务降级',
  '执行预算耗尽',
  '移除计划目标',
  '核心偏好召回',
  '关键词记忆召回',
  '跨范围记忆隔离',
  '关闭记忆注入',
  '分区复核阈值',
  '偏好冲突处理',
  '复核经验反思',
  '无关记忆过滤',
  '技能待审批检查',
  '技能拒绝检查',
  '已撤销技能检查',
  '技能适用范围检查',
  '短任务技能执行',
  '技能复用条件检查',
  '动态技能规划',
  '跨表技能复用',
]
const versions = []
for (let v = 6; v >= 1; v--) {
  const src = 'harness/v' + v + '/'
  const {
    model,
    cases,
    trials,
    passed,
    stable,
    calls,
    repeats,
    input_tokens,
    output_tokens,
    elapsed_p50_ms,
    elapsed_p95_ms,
  } = read(src + 'summary.json')
  const list = read(src + 'manifest.json').contract.cases
  assert.equal(list.length, labels.length)
  const catalog = Object.fromEntries(
    list.map((c, i) => [c.id, { suite: c.suite, question: c.question, name: labels[i] }]),
  )
  const rows = lines(src + 'samples.jsonl').map((r, i) => {
    assert(catalog[r.id])
    const trace = r.trace.map((s) => [
      s.tool,
      s.status,
      s.origin,
      s.via,
      s.wave ?? null,
      s.proposed ?? null,
      s.required ?? null,
    ])
    const tokens = r.usage.reduce(([a, b], [x, y]) => [a + x, b + y], [0, 0])
    return {
      id: r.id,
      n: i + 1,
      repeat: r.repeat,
      ms: r.elapsed_ms,
      passed: r.passed,
      calls: r.calls,
      tokens,
      trace,
      errors: Object.keys(r.errors),
      toolMismatch: r.errors['tools.path'],
      checks: r.checks.length,
    }
  })
  assert.equal(rows.length, trials)
  assert.equal(rows.filter((r) => r.passed).length, passed)
  assert.equal(
    rows.reduce((acc, r) => acc + r.tokens[0] + r.tokens[1], 0),
    input_tokens + output_tokens,
  )
  assert.equal(
    rows.reduce((acc, r) => acc + r.calls, 0),
    calls,
  )
  versions.push({
    v,
    model,
    cases,
    trials,
    passed,
    stable,
    calls,
    repeats,
    input: input_tokens,
    output: output_tokens,
    p50: elapsed_p50_ms,
    p95: elapsed_p95_ms,
    catalog,
    rows,
  })
}
const lab = [
  ['qwen-new', '初版 · 口语问法'],
  ['details-regression', '原始请求独立判断'],
  ['details-unseen', '第一批新问法'],
  ['details-guarded', '明确要求校验'],
  ['details-stress', '长表压力测试'],
].map(([id, title]) => {
  const { fixtures, samples, preferred_tokens } = read(id + '.json')
  const tests = samples
    .filter((s) => s.arm === 'full')
    .map((s) => {
      const alt = samples.find((t) => t.arm === 'compact' && t.repeat === s.repeat && s.case === t.case)
      const compact = (t) => ({
        pass: t.passed,
        usage: t.usage.input_tokens,
        proposed: t.proposals.at(-1),
        chosen: t.chosen,
        stages: t.context.map((c) => c.view || c.stage),
      })
      return {
        name: s.case,
        repeat: s.repeat,
        question: fixtures.find((c) => c.name === s.case).question,
        full: compact(s),
        compact: compact(alt),
      }
    })
  return { id, title, tests, target: preferred_tokens }
})
const logRows = lines('files/context/samples.jsonl')
const logs = logRows
  .filter((s) => s.arm === 'compact')
  .sort((a, b) => a.bytes - b.bytes)
  .map((s, i) => {
    const other = logRows.find((t) => t.id === s.id && t.arm === 'full')
    const { before_estimate, after_estimate, target } = s.steps[0].context
    assert.equal(s.answers[0], s.expected)
    assert(s.preserved)
    return {
      id: s.id,
      lines: [18, 36, 58, 350][i],
      bytes: s.bytes,
      answer: s.answers[0],
      key: JSON.parse(s.responses[0]).query,
      full: other.usage.map((t) => t[0]),
      compact: s.usage.map((t) => t[0]),
      before: before_estimate,
      after: after_estimate,
      target,
    }
  })
mkdirSync('src', { recursive: true })
writeFileSync('src/archive.json', JSON.stringify({ groups, versions, lab, logs }))
console.log(versions.map((v) => 'v' + v.v + ' ' + v.passed + '/' + v.trials).join('   '))
