import { useState, useEffect, useRef } from 'react'
import {
  Play,
  Pause,
  StepForward,
  ChevronLeft,
  FileText,
  Check,
  CircleAlert,
  BookOpen,
  GitBranch,
  ArrowUpRight,
  Terminal,
  Upload,
  History,
  Database,
  X,
} from 'lucide-react'
import { motion } from 'motion/react'
import { Card, Button, Modal, Picker, Switch, cx, fmt } from './ui'
import samples from './samples.json'

const token = document.querySelector('meta[name="taskforge-session"]')?.content
export const local = Boolean(token)
const repo = 'https://github.com/LYYONLY1/TaskForge'
const modes = { demo: '固定流程', local: '本地 Qwen', codex: 'Codex CLI' }
const stages = { full: '完整', trimmed: '裁剪', summary: '摘要' }
const states = {
  running: '正在执行',
  paused: '已暂停',
  interrupted: '已中断',
  awaiting_approval: '待审批',
  completed: '已发布',
  rejected: '已拒绝',
  budget_exhausted: '预算耗尽',
  blocked: '已阻断',
  manual_review: '需要核查',
  error: '未完成',
}
const goals = {
  sales: '销售汇总',
  quality: '质量统计',
  issues: '异常明细',
  chart: '销售图表',
  regions: '分区复核',
  levels: '日志级别',
  errors: '错误分组',
}
const tools = {
  lookup: '查表取证',
  common: '提取共同字段',
  finish: '提交验收',
  sum: '汇总数值',
  sum_grouped: '按千分位求和',
  sum_column: '列求和',
  calculate: '引用计算',
  read_text: '读取文本',
  recall: '回查原文',
  inspect_csv: '检查数据表',
  clean_orders: '清洗订单',
  sales_summary: '汇总销售额',
  quality_check: '核对数据质量',
  draw_chart: '生成图表',
  inspect_log: '读取日志',
  count_levels: '统计日志级别',
  group_errors: '错误分组',
  check_region: '分区复核',
  excluded_rows: '提取异常记录',
  reconcile: '核对汇总',
  compose_report: '生成报告',
  append_issues: '附上异常明细',
  finish_brief: '生成简报',
}
const feedback = {
  multiple_rows: '单行查询命中多条记录，需换一个查询方法。',
  missing_evidence: '缺少必要证据，验收器退回了这次提交。',
  grouped_number: '普通求和未能解析带千分位的数字。',
  duplicate: '阻止重复调用，等待下一轮选择。',
  invalid_decision: '工具请求未通过校验。',
  conflict: '证据存在冲突，已阻断执行。',
}
const notes = {
  investigation: [
    '从工单定位影响范围，并取得下一次查询需要的字段。',
    '排班表命中两行，不能任选一行作为负责人。',
    '改查两条记录共有的组号，缩小检索范围。',
    '用组号查出负责团队，还缺累计工时。',
    '模型尝试提前结束。累计工时仍未查到，验收器要求继续取证。',
    '工时包含 1,200 这样的写法，普通求和无法解析。',
    '改用支持千分位的工具，核对出 1,245 分钟。',
    '必需字段齐全。报告进入人工审批，没有自动发布。',
  ],
  files: [
    '汇总第一份 CSV 的 seconds 列，保存为 R1。',
    '汇总第二份 CSV 的相同字段，保存为 R2。',
    '引用 R1 与 R2 计算总秒数，结果保存为 R3。',
    '提交 R3。模型看到压缩后的上下文，原始结果仍可按编号回查。',
  ],
}
function Report({ run, close, review }) {
  return (
    <Modal
      wide
      title={review ? '核对并审批' : '报告预览'}
      description={review ? '批准后会在本机写入报告并执行任务反思。' : '执行快照 · Markdown 原文'}
      onClose={close}
    >
      <pre className="studio-code report-view">{run.preview}</pre>
      {review && (
        <div className="mt-5 flex justify-end gap-3">
          <Button onClick={() => review('reject')}>拒绝发布</Button>
          <Button variant="primary" onClick={() => review('approve')}>
            批准并写入
          </Button>
        </div>
      )}
    </Modal>
  )
}
function stepNote(run, step, index) {
  if (step.tool === 'check_region' && step.output?.matched) {
    return `分区 ${step.node.split('-').at(-1)} 共 ${step.output.orders} 笔订单，独立复核结果与汇总一致。`
  }
  if (step.tool === 'reconcile' && step.output?.matched) {
    return `${step.output.regions} 个分区均已复核，订单数和金额与总表一致。`
  }
  return notes[run.run_id]?.[index] || feedback[step.output?.code]
}

function Trace({ run, index, jump }) {
  const step = run.steps[index]
  const ref = useRef(null)
  useEffect(() => {
    const list = ref.current,
      item = list?.children[index]
    if (!item) return
    if (
      item.offsetTop + item.offsetHeight > list.scrollTop + list.clientHeight ||
      item.offsetTop < list.scrollTop
    )
      list.scrollTop = item.offsetTop - list.clientHeight * 0.38
  }, [index, run.run_id])
  if (!step) return null
  const c = step.context || {},
    bad = step.status !== 'done'
  const why = stepNote(run, step, index)
  const origin = step.origin === 'dependency' ? '依赖调度' : modes[step.origin] || step.origin
  return (
    <div className="trace-box">
      <div className="studio-head">
        <h2>执行轨迹</h2>
        <span className="caption">
          {index + 1} / {run.steps.length} 步
        </span>
      </div>
      <div className="timeline" ref={ref}>
        {run.steps.map((s, i) => (
          <button
            key={i}
            onClick={() => jump(i)}
            className={cx('timeline-item', index === i && 'active')}
            aria-current={index === i ? 'step' : undefined}
          >
            <span className="step-index">{String(i + 1).padStart(2, '0')}</span>
            <span className="font-medium truncate">
              {tools[s.tool] || s.tool}
              {s.tool === 'check_region' && s.node ? ' · ' + s.node.split('-').at(-1) : ''}
            </span>
            <span className="caption truncate">{s.action || s.tool}</span>
            {s.status === 'done' ? (
              <Check size={15} color="#65cfab" />
            ) : (
              <CircleAlert size={14} color="#ff9267" />
            )}
          </button>
        ))}
      </div>
      <motion.div
        className="step-view"
        key={index}
        initial={{ opacity: 0.6 }}
        animate={{ opacity: 1 }}
        transition={{ duration: 0.2 }}
      >
        <div className="studio-head">
          <b className="text-[15px]">
            第 {index + 1} 步 · {step.action || step.tool}
          </b>
          <span className={cx('pill', bad && 'bad')}>{bad ? '未通过' : '已完成'}</span>
        </div>
        {why && (
          <p className={cx('my-3 leading-6', bad ? 'text-[#ffa785]' : 'text-[#d6d7df]')}>{why}</p>
        )}
        <div className="data-line">
          <span>{origin}</span>
          {step.wave && <span>第 {step.wave} 批</span>}
          {step.usage && (
            <span>
              输入 {step.usage.input_tokens} · 输出 {step.usage.output_tokens} Token
            </span>
          )}
          {step.tool_ms != null && <span>工具 {step.tool_ms} ms</span>}
          {step.proposed && step.proposed !== step.tool && <span>修正前 {step.proposed}</span>}
        </div>
        {c.before_estimate != null && (
          <div className="ctx-info">
            <div className="studio-head">
              <span>上下文估算 · {stages[c.stage] || c.stage}</span>
              <b>
                {fmt(c.before_estimate)} → {fmt(c.after_estimate)} Token
              </b>
            </div>
            <div className="meter">
              <div
                style={{
                  width: Math.min(100, (100 * c.after_estimate) / Math.max(1, c.before_estimate)) + '%',
                }}
              />
            </div>
            <span className="caption">
              软目标 {c.target} Token{' '}
              {c.offloaded?.length > 0 ? ' · 已移出正文 ' + c.offloaded.join('、') : ''}
            </span>
          </div>
        )}
        <details key={run.run_id} className="raw-data">
          <summary>工具选项与返回值</summary>
          <pre className="studio-code">
            {JSON.stringify(
              { choices: step.choices, selected: step.action || step.tool, output: step.output },
              null,
              2,
            )}
          </pre>
        </details>
      </motion.div>
    </div>
  )
}

// Share the sample and the one-based step number without requiring server-side routing.
function replayLocation() {
  const [, id, number] = location.hash.split('/')
  const which = samples.findIndex((s) => s.run_id === id)
  if (which < 0) return { which: 0, index: 0 }
  const step = Number(number)
  return {
    which,
    index: Number.isInteger(step) && step >= 1 && step <= samples[which].steps.length ? step - 1 : 0,
  }
}

function Gallery() {
  const [{ which, index }, setPosition] = useState(replayLocation)
  const [playing, setPlaying] = useState(false),
    [report, setReport] = useState(false)
  const run = samples[which],
    n = run.steps.length
  const jump = (i, sample = which) => {
    setPosition({ which: sample, index: i })
    setPlaying(false)
  }
  useEffect(() => {
    function followLink() {
      setPosition(replayLocation())
      setPlaying(false)
      setReport(false)
    }
    window.addEventListener('hashchange', followLink)
    return () => window.removeEventListener('hashchange', followLink)
  }, [])
  useEffect(() => {
    if (location.hash.split('/')[0] !== '#studio') return
    const hash = '#studio/' + run.run_id + (index ? '/' + (index + 1) : '')
    if (location.hash !== hash) history.replaceState(history.state, '', hash)
  }, [run.run_id, index])
  useEffect(() => {
    if (!playing) return
    if (index === n - 1) {
      setPlaying(false)
      return
    }
    const timer = setTimeout(() => setPosition({ which, index: index + 1 }), 2100)
    return () => clearTimeout(timer)
  }, [index, playing, n, which])
  return (
    <div className="studio-grid">
      <div className="space-y-4">
        <Card className="studio-pad">
          <div className="studio-head">
            <h2>选择任务</h2>
            <span className="caption">4 条实测轨迹</span>
          </div>
          <div className="catalog">
            {samples.map((s, i) => (
              <button key={s.run_id} aria-pressed={which === i} onClick={() => jump(0, i)}>
                <i className="dot" />
                <b>{s.title}</b>
                <small>{s.steps.length} 步</small>
              </button>
            ))}
          </div>
          <p className="text-[15px] leading-7">{run.question}</p>
          <div className="data-line">
            <span>{run.source}</span>
            {run.plan && <span>{run.plan.wave} 批调度</span>}
          </div>
          <div className="flex items-center gap-2 mt-5">
            <Button
              className="icon"
              aria-label="上一步"
              disabled={!index}
              onClick={() => jump(index - 1)}
            >
              <ChevronLeft size={16} />
            </Button>
            <Button
              className="grow"
              variant="primary"
              onClick={() => {
                if (index === n - 1) setPosition({ which, index: 0 })
                setPlaying(!playing)
              }}
            >
              {playing ? <Pause size={15} /> : <Play size={15} />}
              {playing ? '暂停回放' : index === n - 1 ? '重新播放' : index ? '继续播放' : '播放轨迹'}
            </Button>
            <Button
              className="icon"
              aria-label="下一步"
              disabled={index === n - 1}
              onClick={() => jump(index + 1)}
            >
              <StepForward size={16} />
            </Button>
          </div>
          <Button
            className="w-full mt-3"
            onClick={() => {
              setPlaying(false)
              setReport(true)
            }}
          >
            <FileText size={15} />
            查看最终报告
          </Button>
        </Card>
        <Card className="studio-pad">
          <h2 className="flex gap-2 items-center">
            <Terminal size={17} className="text-accent" />
            运行自己的任务
          </h2>
          <p className="caption leading-6 mt-3">
            这里播放已保存的 Qwen 决策与工具结果。克隆仓库后，在根目录启动本地控制台。
          </p>
          <pre className="studio-code my-3">uv run --frozen python -m taskforge ui</pre>
          <a
            className="inline-flex gap-1 items-center text-accent text-[13px]"
            href={repo + '/blob/main/docs/CONSOLE.md'}
            target="_blank"
            rel="noreferrer"
          >
            本地运行指南 <ArrowUpRight size={14} />
          </a>
        </Card>
      </div>
      <Card className="studio-pad trace-panel">
        <Trace {...{ run, index, jump }} />
      </Card>
      {report && <Report run={run} close={() => setReport(false)} />}
    </div>
  )
}

async function api(data) {
  const res = await fetch(data ? '/api/command' : '/api/state', {
    method: data ? 'POST' : 'GET',
    headers: { 'X-TaskForge': token, 'Content-Type': 'application/json' },
    body: data ? JSON.stringify(data) : undefined,
    cache: 'no-store',
    redirect: 'error',
  })
  const result = await res.json()
  if (!res.ok) throw Error(result.error || '本地请求未完成。')
  return result
}
function Library({ data, close, review, reuse }) {
  const notes = [...data.preferences.filter((n) => n.active), ...data.experiences]
  return (
    <Modal
      title="记忆与技能"
      description="本机独立工作区 · 只有审批发布后才会积累经验"
      onClose={close}
      wide
    >
      <h3 className="font-semibold">长期记忆 · {notes.length}</h3>
      {notes.map((n) => (
        <div className="memory" key={n.name}>
          <p>{n.summary || n.value}</p>
          <div className="caption mt-1">
            {n.task} · v{n.version} · {n.name}
          </div>
        </div>
      ))}
      {!notes.length && (
        <p className="caption py-3">暂无可复用经验。反思只有在发现相关信号时才写入。</p>
      )}
      <h3 className="font-semibold mt-5">Skill · {data.skills.length}</h3>
      {!data.skills.length && (
        <p className="caption py-3 leading-6">
          三个独立任务完成相同的可复用流程后，会产生一项待审技能。可试跑三次日志分析并逐次批准。
        </p>
      )}
      {data.skills.map((s) => (
        <div key={s.name} className="memory">
          <b>{s.name}</b> ·{' '}
          {{ approved: '已批准', pending: '待审核', rejected: '已拒绝', revoked: '已撤销' }[s.status]}
          <p className="mt-2">{s.description}</p>
          <div className="caption my-2">来源 · {s.sources.join(' / ')}</div>
          {s.status === 'pending' && (
            <div className="flex gap-2">
              <Button onClick={() => review(s.name, 'reject')}>拒绝</Button>
              <Button variant="primary" onClick={() => review(s.name, 'approve')}>
                批准技能
              </Button>
            </div>
          )}
          {s.status === 'approved' && (
            <div className="flex gap-2">
              <Button disabled={!reuse} variant="primary" onClick={() => reuse(s)}>
                使用此技能
              </Button>
              <Button onClick={() => review(s.name, 'revoke')}>撤销</Button>
            </div>
          )}
        </div>
      ))}
      <h3 className="font-semibold mt-5">最近完成 · {data.recent_outcomes.length}</h3>
      {data.recent_outcomes.map((r, i) => (
        <div key={i} className="memory">
          {r.task} · {r.tool} · {r.steps} 步 {r.compressed ? ' · 曾压缩上下文' : ''}
        </div>
      ))}
    </Modal>
  )
}
function Live({ toast }) {
  const [state, setState] = useState(null),
    [sending, setSending] = useState(false),
    [error, setError] = useState('')
  const [kind, setKind] = useState('investigation'),
    [mode, setMode] = useState('demo'),
    [question, setQuestion] = useState('')
  const [budget, setBudget] = useState(900),
    [compact, setCompact] = useState(true),
    [recall, setRecall] = useState(false)
  const [files, setFiles] = useState([]),
    [library, setLibrary] = useState(null),
    [skill, setSkill] = useState(null)
  const [report, setReport] = useState(false),
    [cursor, setCursor] = useState(null)
  const serial = useRef(0)
  async function send(payload) {
    const seq = ++serial.current
    setSending(true)
    setError('')
    try {
      const out = await api(payload)
      if (seq !== serial.current) return
      if (out.skills) setLibrary(out)
      else {
        setState(out)
        setCursor(null)
      }
      if (payload?.op === 'review') toast('技能状态已更新')
    } catch (e) {
      setError(e.message)
      setLibrary(null)
    } finally {
      if (serial.current === seq) setSending(false)
    }
  }
  useEffect(() => {
    send()
    return () => {
      serial.current++
    }
  }, [])
  useEffect(() => {
    if (!state?.busy || sending || error) return
    const seq = serial.current
    const timer = setTimeout(async () => {
      try {
        const out = await api()
        if (serial.current === seq) setState(out)
      } catch {
        if (serial.current === seq) setError('本地连接中断。重新连接即可查看已保存的进度。')
      }
    }, 300)
    return () => clearTimeout(timer)
  }, [state, sending, error])
  const run = state?.run,
    busy = state?.busy,
    locked = busy || sending
  const message = error || state?.error
  const problem = message && (
    <div role="alert" className="issue studio-head mb-4">
      <span>{message}</span>
      <Button disabled={sending} onClick={() => send()}>
        重新连接
      </Button>
    </div>
  )
  if (!state) return problem || <Card className="studio-pad">正在连接本地工作区…</Card>
  const preset = state.presets[kind]
  const available = state.modes.filter((m) =>
    kind === 'files' ? m === 'local' : m !== 'codex' || !['plan', 'investigation'].includes(kind),
  )
  const size = run?.steps.length || 0,
    index = cursor === null ? size - 1 : Math.min(cursor, size - 1)
  function select(k, s = null) {
    setKind(k)
    setQuestion('')
    setBudget(state.presets[k][3])
    setSkill(s)
    setFiles([])
    setMode(
      s
        ? 'demo'
        : k === 'files'
          ? 'local'
          : mode === 'codex' && ['plan', 'investigation'].includes(k)
            ? 'demo'
            : mode,
    )
  }
  async function upload(e) {
    const list = Array.from(e.target.files)
    e.target.value = ''
    if (list.length > 8 || list.some((f) => f.size > 500000)) {
      toast('最多 8 份文件，每份不超过 500 KB')
      return
    }
    try {
      const decoder = new TextDecoder('utf-8', { fatal: true })
      setFiles(
        await Promise.all(
          list.map(async (f) => ({ name: f.name, text: decoder.decode(await f.arrayBuffer()) })),
        ),
      )
    } catch {
      toast('请使用 UTF-8 文本文件')
    }
  }
  const start = (single) =>
    send({
      op: 'start',
      kind,
      mode,
      question: mode === 'demo' ? preset[1] : question || preset[1],
      budget: Number(budget),
      single,
      compact,
      files: kind === 'files' ? files : [],
      recall: mode === 'local' && recall,
      skill: skill?.name,
    })
  const resume = (single) => send({ op: 'resume', id: run.run_id, step: size, single })
  const decide = (op) => {
    setReport(false)
    send({ op, id: run.run_id, digest: run.files['report.md'] })
  }
  const progress = busy ? (state.pausing ? '正在暂停' : '执行中') : states[run?.status] || run?.status
  const needsReview = run?.status === 'awaiting_approval'
  return (
    <>
      {problem}
      <div className="studio-grid">
        <div className="space-y-4">
          <Card className="studio-pad setup">
            <div className="studio-head">
              <h2>新建任务</h2>
              <Button
                disabled={sending}
                className="text-link"
                variant="ghost"
                onClick={() => send({ op: 'library' })}
              >
                <BookOpen size={15} />
                记忆与技能
              </Button>
            </div>
            <div className="config-pickers">
              <Picker
                label="任务类型"
                items={Object.entries(state.presets)
                  .filter(([id]) => id !== 'files' || state.modes.includes('local'))
                  .map(([id, p]) => [id, p[0]])}
                value={kind}
                onChange={(k) => select(k)}
              />
              {!skill && (
                <Picker
                  label="执行方式"
                  items={available.map((m) => [m, modes[m]])}
                  value={mode}
                  onChange={(m) => {
                    setMode(m)
                    setQuestion('')
                  }}
                />
              )}
            </div>
            {skill && (
              <Button className="w-full" onClick={() => select(kind)}>
                {skill.name}
                <X size={14} />
              </Button>
            )}
            <div className="data-line">
              <Database size={14} />
              <span>{files.length ? files.map((x) => x.name).join('、') : preset[2]}</span>
            </div>
            {kind === 'files' && (
              <div className="flex gap-2 items-center mb-3">
                <label className="upload btn secondary">
                  <Upload size={14} />
                  选择 UTF-8 文件
                  <input
                    type="file"
                    aria-label="选择文件"
                    multiple
                    accept=".txt,.log,.csv,.json,.md"
                    onChange={upload}
                  />
                </label>
                {!!files.length && <Button onClick={() => setFiles([])}>恢复示例</Button>}
              </div>
            )}
            <textarea
              aria-label="任务问题"
              rows={3}
              maxLength={256}
              readOnly={mode === 'demo'}
              value={skill ? skill.description : mode === 'demo' ? preset[1] : question || ''}
              placeholder={preset[1]}
              onChange={(e) => setQuestion(e.target.value)}
            />
            <p className="caption leading-5">
              {skill
                ? '按已审核的步骤重新计算，本次发布仍需审批。'
                : mode === 'demo'
                  ? '固定流程执行真实工具，不调用模型。'
                  : mode === 'codex'
                    ? '问题与工具说明会发送到已登录的 Codex CLI。'
                    : '可自定义提问，留空使用上方示例。文件快照仅保存在本机。'}
            </p>
            {!state.modes.includes('local') && (
              <a
                href={repo + '/blob/main/docs/USAGE.md#本地模型准备'}
                target="_blank"
                rel="noreferrer"
                className="caption text-accent mt-3 inline-flex gap-1 items-center"
              >
                配置 Qwen 后可自定义提问和上传文件 <ArrowUpRight size={14} />
              </a>
            )}
            {mode === 'local' && (
              <div className="options">
                {kind !== 'plan' && (
                  <>
                    <div className="studio-head">
                      <label htmlFor="budget">软目标 · Token</label>
                      <input
                        id="budget"
                        type="number"
                        value={budget}
                        min="1"
                        max="3520"
                        onChange={(e) => setBudget(e.target.value)}
                      />
                    </div>
                    <Switch
                      label="动态压缩"
                      desc="保留硬性输入上限"
                      value={compact}
                      onChange={setCompact}
                    />
                  </>
                )}
                <Switch
                  label="记忆召回"
                  desc="按任务与关键词检索"
                  value={recall}
                  onChange={setRecall}
                />
              </div>
            )}
            <div className="mt-5 flex items-center gap-2">
              <Button disabled={locked} variant="primary" className="grow" onClick={() => start(false)}>
                <Play size={15} />
                {kind === 'plan' ? '生成计划' : '开始执行'}
              </Button>
              {kind !== 'plan' && (
                <Button disabled={locked} onClick={() => start(true)}>
                  <StepForward size={14} />
                  单步
                </Button>
              )}
            </div>
          </Card>
          <Card className="studio-pad recent">
            <h2 className="flex items-center gap-2">
              <History size={16} />
              本机历史
            </h2>
            {state.recent.length ? (
              <div className="mt-3">
                {state.recent.map((id) => (
                  <button
                    key={id}
                    disabled={locked}
                    aria-pressed={run?.run_id === id}
                    onClick={() => send({ op: 'select', id })}
                  >
                    <span>{state.presets[id.split('-')[1]]?.[0]}</span>
                    <span className="caption">{id.slice(-12)}</span>
                  </button>
                ))}
              </div>
            ) : (
              <p className="caption mt-3">首次执行后可在此切换任务。</p>
            )}
          </Card>
        </div>
        <Card className="studio-pad trace-panel">
          {!run ? (
            <div className="studio-empty">
              <GitBranch size={35} strokeWidth={1.4} />
              <h2>等待第一个任务</h2>
              <p className="text-sm text-muted leading-6 max-w-sm">
                选择「单步」观察一次调用，再从保存的检查点继续。报告经过人工审批后才会写入本机。
              </p>
            </div>
          ) : (
            <>
              <div className="studio-head">
                <h2>
                  {modes[run.mode]} · {run.run_id.slice(-12)}
                </h2>
                <span aria-live="polite" className={cx('pill', run.reason && 'bad')}>
                  <i className="dot" />
                  {progress}
                </span>
              </div>
              <p className="leading-6 my-3">{run.question}</p>
              {run.plan && (
                <p className="caption mb-2">
                  计划目标 · {run.plan.goals.map((g) => goals[g] || g).join('、')}
                </p>
              )}
              {run.memory?.length > 0 && (
                <details className="raw-data">
                  <summary>已召回 {run.memory.length} 条记忆</summary>
                  <pre className="studio-code">{JSON.stringify(run.memory, null, 2)}</pre>
                </details>
              )}
              {run.reason && <div className="issue">{run.reason}</div>}
              <div className="run-actions">
                {busy ? (
                  <Button
                    disabled={sending || state.pausing}
                    onClick={() => send({ op: 'pause', id: run.run_id })}
                  >
                    <Pause size={15} />
                    在检查点暂停
                  </Button>
                ) : ['paused', 'interrupted'].includes(run.status) ? (
                  <>
                    <Button variant="primary" disabled={sending} onClick={() => resume(false)}>
                      <Play size={15} />
                      {run.plan && !size ? '确认计划并执行' : '继续执行'}
                    </Button>
                    <Button disabled={sending} onClick={() => resume(true)}>
                      <StepForward size={15} />
                      下一步
                    </Button>
                  </>
                ) : (
                  run.preview && (
                    <Button
                      variant={needsReview ? 'primary' : 'secondary'}
                      onClick={() => setReport(true)}
                    >
                      <FileText size={14} />
                      {needsReview ? '查看并审批' : '查看报告'}
                    </Button>
                  )
                )}
                {busy && <span className="caption">当前调用结束后保存进度</span>}
              </div>
              {run.status === 'completed' && (
                <div className="feedback">
                  报告已写入 var/console/{run.run_id}/report.md
                  {run.reflection && (
                    <div className="mt-2">
                      任务反思 · 更新 {run.reflection.changes.length} 条经验 ·{' '}
                      {run.reflection.skill.action === 'collect'
                        ? '技能样本 ' + run.reflection.skill.count + '/3'
                        : {
                            propose: '已生成候选技能',
                            known: '已识别现有技能',
                            skip_replay: '技能复用不重复计数',
                            skip_dynamic: '动态调查不提取固定技能',
                          }[run.reflection.skill.action]}
                    </div>
                  )}
                  {run.warning}
                </div>
              )}
              {!!size && <Trace run={run} index={index} jump={setCursor} />}
              {cursor !== null && index < size - 1 && (
                <Button className="mt-3" onClick={() => setCursor(null)}>
                  跟随最新步骤
                </Button>
              )}
              {!size && (
                <p className="caption py-7">
                  {busy
                    ? '正在准备输入、模型和工具…'
                    : run.plan
                      ? '确认目标后开始调度工具。'
                      : '尚无已提交的工具调用。'}
                </p>
              )}
            </>
          )}
        </Card>
        {report && run?.preview && (
          <Report run={run} close={() => setReport(false)} review={needsReview ? decide : null} />
        )}
        {library && (
          <Library
            data={library}
            close={() => setLibrary(null)}
            review={(name, decision) => send({ op: 'review', name, decision })}
            reuse={
              !locked
                ? (s) => {
                    select(s.task, s)
                    setLibrary(null)
                  }
                : null
            }
          />
        )}
      </div>
    </>
  )
}
export default function Studio({ toast }) {
  return local ? <Live toast={toast} /> : <Gallery />
}
