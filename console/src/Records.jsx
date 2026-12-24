import { useMemo, useState } from 'react'
import {
  ArrowRight,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Check,
  Orbit,
  Workflow,
  ArchiveRestore,
  BrainCircuit,
  ScrollText,
  Download,
  Box,
} from 'lucide-react'
import { Button, Input, Modal, Picker, Empty, Card, cx, fmt, ms } from './ui'
import data from './archive.json'
import { suites, colorOf } from './Analytics'
const icons = {
  core: Box,
  plan: Workflow,
  audit: ScrollText,
  recovery: ArchiveRestore,
  memory: BrainCircuit,
  skill: Orbit,
}
const toolNames = {
  inspect_log: '读取日志',
  group_errors: '错误分组',
  count_levels: '统计日志级别',
  inspect_csv: '检查数据表',
  clean_orders: '清洗订单',
  sales_summary: '汇总销售额',
  draw_chart: '生成图表',
  quality_check: '检查数据质量',
  append_issues: '附上异常明细',
  table_only: '仅生成表格',
  finish_brief: '生成简报',
  compose_report: '汇总报告',
  excluded_rows: '提取异常记录',
  check_region: '分区复核',
  reconcile: '核对汇总',
}
export const runKey = (v, r) => 'v' + v.v + '-' + r.n
const cost = (r) => r.tokens[0] + r.tokens[1]
export const initialFilters = {
  group: 'all',
  state: 'all',
  sort: 'latest',
  text: '',
  saved: false,
  page: 1,
}
export function Status({ pass }) {
  return (
    <span className={cx('pill', pass ? 'ok' : 'bad')}>
      <i className="dot" />
      {pass ? '通过' : '未通过'}
    </span>
  )
}
export function Records({ v, preview = false, open, go, filter, setFilter, saved }) {
  const { group, state, sort, text, saved: onlySaved, page } = filter
  const change = (patch) => setFilter({ ...filter, page: 1, ...patch })
  const matches = useMemo(() => {
    if (preview) return v.rows.slice(-6).reverse()
    return v.rows
      .filter((r) => {
        const info = v.catalog[r.id]
        const query =
          '#' +
          r.n +
          ' ' +
          r.id +
          ' ' +
          info.name +
          ' ' +
          info.question +
          ' ' +
          suites[info.suite] +
          ' ' +
          r.trace.map((t) => t[0]).join(' ')
        return (
          (group === 'all' || info.suite === group) &&
          (state === 'all' || r.passed === (state === 'pass')) &&
          (!onlySaved || saved.includes(runKey(v, r))) &&
          query.toLowerCase().includes(text.trim().toLowerCase())
        )
      })
      .sort((a, b) =>
        sort === 'time'
          ? b.ms - a.ms
          : sort === 'tokens'
            ? cost(b) - cost(a)
            : sort === 'earliest'
              ? a.n - b.n
              : b.n - a.n,
      )
  }, [v, preview, state, group, onlySaved, saved, sort, text])
  const pages = Math.max(1, Math.ceil(matches.length / 12)),
    p = Math.min(pages, page)
  const sample = matches.slice((p - 1) * 12, p * 12)
  return (
    <Card className="records overflow-hidden">
      {preview ? (
        <div className="records-heading">
          <h2>最近运行</h2>
          <Button variant="ghost" className="text-link" onClick={go}>
            查看全部 <ArrowRight size={15} />
          </Button>
        </div>
      ) : (
        <div className="record-toolbar">
          <Input className="filter-input" value={text} onChange={(text) => change({ text })} />
          <div className="flex flex-wrap gap-2">
            <Picker
              label="场景分组"
              value={group}
              onChange={(group) => change({ group })}
              items={[['all', '全部场景'], ...data.groups]}
            />
            <Picker
              label="运行状态"
              value={state}
              onChange={(state) => change({ state })}
              items={[
                ['all', '全部状态'],
                ['pass', '通过'],
                ['fail', '未通过'],
              ]}
            />
            <Picker
              label="排序方式"
              value={sort}
              onChange={(sort) => change({ sort })}
              items={[
                ['latest', '最新优先'],
                ['earliest', '最早优先'],
                ['tokens', 'Token 从多到少'],
                ['time', '耗时从长到短'],
              ]}
            />
            <Button
              title="仅看收藏"
              aria-label="仅看收藏"
              aria-pressed={onlySaved}
              onClick={() => change({ saved: !onlySaved })}
              className="icon"
            >
              <Bookmark fill={onlySaved ? 'currentColor' : 'none'} size={16} />
            </Button>
          </div>
        </div>
      )}
      {sample.length ? (
        <div>
          <div className="run-line table-header">
            <span>任务名称</span>
            <span>场景分组</span>
            <span>运行状态</span>
            <span>工具步数</span>
            <span>Token 用量</span>
            <span>耗时</span>
            <span />
          </div>
          {sample.map((r) => {
            const { name, suite } = v.catalog[r.id],
              Icon = icons[suite]
            return (
              <button type="button" key={r.n} className="run-line record-row" onClick={() => open(r)}>
                <span className="run-name">
                  <span className="type-icon" style={{ '--tone': colorOf(suite) }}>
                    <Icon size={16} />
                  </span>
                  <span className="truncate">{name}</span>
                  <small>#{r.n}</small>
                  {saved.includes(runKey(v, r)) && (
                    <Bookmark size={13} fill="currentColor" className="text-accent shrink-0" />
                  )}
                </span>
                <span>{suites[suite]}</span>
                <span>
                  <Status pass={r.passed} />
                </span>
                <span>{r.trace.length} 步</span>
                <span>{fmt(cost(r))}</span>
                <span>{ms(r.ms)}</span>
                <ChevronRight className="text-[#71747f]" size={15} />
              </button>
            )
          })}
        </div>
      ) : (
        <Empty
          saved={onlySaved && !saved.some((id) => id.startsWith('v' + v.v + '-'))}
          onClear={() => setFilter(initialFilters)}
        />
      )}
      {!preview && !!sample.length && (
        <div className="records-foot">
          <span>共 {matches.length} 次运行</span>
          <div className="flex gap-3 items-center">
            <Button
              disabled={p <= 1}
              className="icon"
              aria-label="上一页"
              onClick={() => {
                change({ page: p - 1 })
                window.scrollTo(0, 0)
              }}
            >
              <ChevronLeft size={15} />
            </Button>
            {p} / {pages}
            <Button
              disabled={p >= pages}
              className="icon"
              aria-label="下一页"
              onClick={() => {
                change({ page: p + 1 })
                window.scrollTo(0, 0)
              }}
            >
              <ChevronRight size={15} />
            </Button>
          </div>
        </div>
      )}
    </Card>
  )
}

export function Details({ v, row: r, saved, toggle, close }) {
  const meta = v.catalog[r.id],
    bookmarked = saved.includes(runKey(v, r))
  return (
    <Modal
      drawer
      title={meta.name}
      description={'v' + v.v + '  /  #' + r.n + '  /  ' + r.id + '  /  第 ' + r.repeat + ' 轮'}
      onClose={close}
    >
      <div className="flex items-center justify-between gap-3">
        <Status pass={r.passed} />
        <Button onClick={() => toggle(runKey(v, r))}>
          <Bookmark size={15} fill={bookmarked ? 'currentColor' : 'none'} />
          {bookmarked ? '取消收藏' : '收藏记录'}
        </Button>
      </div>
      <p className="mt-4 bg-white/[.04] p-4 rounded-lg text-sm leading-6 text-[#dedee2]">
        {meta.question}
      </p>
      <div className="grid grid-cols-2 gap-5 my-7">
        {[
          ['模型输入', fmt(r.tokens[0]) + ' Token'],
          ['模型输出', fmt(r.tokens[1]) + ' Token'],
          ['调用次数', r.calls + ' 次'],
          ['总耗时', r.ms + ' ms'],
        ].map(([name, val]) => (
          <div key={name}>
            <div className="caption mb-1">{name}</div>
            <b className="font-semibold">{val}</b>
          </div>
        ))}
      </div>
      {!r.passed && (
        <div className="issue mb-6">
          <strong>未通过的检查项</strong>
          {r.toolMismatch && (
            <div className="py-2 text-[#efccbf]">
              <p>预期路径　{r.toolMismatch.expected.join(' → ')}</p>
              <p>实际路径　{r.toolMismatch.actual.join(' → ')}</p>
            </div>
          )}
          <p className="text-xs">{r.errors.join(' · ')}</p>
        </div>
      )}
      <div className="flex items-baseline justify-between border-t border-white/10 pt-5 mb-4">
        <h2>执行轨迹</h2>
        <span className="caption">
          {r.trace.length} 个工具步骤 · {r.checks} 项检查
        </span>
      </div>
      <ol className="trace">
        {r.trace.map(([tool, status, origin, via, wave, proposed, required], i) => (
          <li key={i}>
            <span className="step-index">{i + 1}</span>
            <div className="flex-1 min-w-0">
              <div className="flex items-center justify-between gap-2 mb-1">
                <b className="text-sm font-semibold">{toolNames[tool] || tool}</b>
                {status === 'done' ? (
                  <Check size={14} color="#6ad6ad" />
                ) : (
                  <span className="text-[#ff987a] text-xs">已阻断</span>
                )}
              </div>
              <p className="caption">
                {tool} · {via === 'mcp' ? 'MCP' : origin === 'local' ? '模型决策' : '依赖调度'}
                {wave ? ' · 批次 ' + wave : ''}
              </p>
              {proposed && proposed !== tool && (
                <div className="pt-1.5 text-xs text-accent">原提议 {proposed}，按明确要求修正</div>
              )}
            </div>
          </li>
        ))}
      </ol>
    </Modal>
  )
}
export function ExportDialog({ v, onClose, toast }) {
  const [kind, setKind] = useState('csv')
  function download() {
    const csv = [
      '版本,序号,任务名称,任务编号,场景,轮次,通过,工具步数,模型调用,输入Token,输出Token,耗时ms',
      ...v.rows.map((r) =>
        [
          'v' + v.v,
          r.n,
          v.catalog[r.id].name,
          r.id,
          suites[v.catalog[r.id].suite],
          r.repeat,
          r.passed,
          r.trace.length,
          r.calls,
          ...r.tokens,
          r.ms,
        ].join(','),
      ),
    ].join('\r\n')
    const content =
      kind === 'csv'
        ? '\uFEFF' + csv
        : JSON.stringify(
            {
              ...v,
              rows: v.rows.map((r) => ({
                ...r,
                trace: r.trace.map(([tool, status, origin, via, wave, proposed, required]) => ({
                  tool,
                  status,
                  origin,
                  via,
                  wave,
                  proposed,
                  required,
                })),
              })),
            },
            null,
            2,
          )
    const url = URL.createObjectURL(
      new Blob([content], { type: kind === 'csv' ? 'text/csv;charset=utf-8' : 'application/json' }),
    )
    const a = document.createElement('a')
    a.href = url
    a.download = 'TaskForge-v' + v.v + '.' + kind
    document.body.append(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 5000)
    onClose()
    toast('已生成 ' + a.download)
  }
  return (
    <Modal
      title="导出报告"
      description={'评测版本 v' + v.v + ' · 全部 ' + v.trials + ' 条运行记录'}
      onClose={onClose}
    >
      <div className="grid gap-3">
        {[
          ['csv', 'CSV 表格', '汇总每次运行的状态、用量和耗时'],
          ['json', 'JSON 数据', '包含场景信息、检查项统计和工具轨迹'],
        ].map(([id, name, detail]) => (
          <label key={id} className={cx('export-choice', id === kind && 'selected')}>
            <input
              name="format"
              className="accent-[#ff8355]"
              type="radio"
              checked={kind === id}
              onChange={() => setKind(id)}
            />
            <div>
              <b className="text-sm">{name}</b>
              <p className="caption mt-1">{detail}</p>
            </div>
          </label>
        ))}
      </div>
      <div className="flex justify-end gap-2 mt-7">
        <Button onClick={onClose}>取消</Button>
        <Button variant="primary" onClick={download}>
          <Download size={16} />
          下载 {kind.toUpperCase()}
        </Button>
      </div>
    </Modal>
  )
}
