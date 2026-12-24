import { useState, useRef, useId, useMemo } from 'react'
import { Layers3, CircleCheck, Coins, Timer, ArrowUpRight } from 'lucide-react'
import { motion } from 'motion/react'
import { Card, Button, Picker, cx, fmt, ms } from './ui'
import data from './archive.json'

export const colors = ['#ff8658', '#ad96ff', '#699efa', '#54c5b0', '#f5c277', '#878897']
export const suites = Object.fromEntries(data.groups)
export const colorOf = (id) => colors[data.groups.findIndex(([x]) => x === id)]
const pct = (a, b) => Number(((a * 100) / b).toFixed(1))
function split(arr, n) {
  return Array.from({ length: Math.ceil(arr.length / n) }, (_, i) => arr.slice(i * n, (i + 1) * n))
}
const sum = (arr, f) => arr.reduce((acc, r) => acc + f(r), 0)
const cut = (arr, p) => [...arr].sort((x, y) => x - y)[Math.ceil(p * arr.length) - 1]
const total = (r) => r.tokens[0] + r.tokens[1]

function smooth(coords) {
  return coords.reduce((s, [x, y], i) => {
    if (!i) return 'M' + x + ',' + y
    const [a, b] = coords[i - 1],
      prev = coords[Math.max(0, i - 2)][1],
      next = coords[Math.min(coords.length - 1, i + 1)][1]
    const d = (x - a) / 3
    const slope = (a, b, c) =>
      (b - a) * (c - b) > 0
        ? Math.sign(b - a) * Math.min(Math.abs(b - a), Math.abs(c - b), Math.abs(c - a) * 0.32)
        : 0
    return (
      s +
      ' C' +
      (a + d) +
      ' ' +
      (b + slope(prev, b, y) * 0.58) +
      ' ' +
      (x - d) +
      ' ' +
      (y - slope(b, y, next) * 0.58) +
      ' ' +
      x +
      ' ' +
      y
    )
  }, '')
}

function Mini({ series, color, kind }) {
  const id = useId(),
    max = Math.max(1, ...series)
  const pts = series.map((v, i) => [(i / (series.length - 1)) * 110, 42 - (36 * v) / max])
  const d = smooth(pts)
  return (
    <svg className="spark" viewBox="0 0 110 46" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop stopColor={color} stopOpacity=".3" />
          <stop offset="1" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      {kind === 'ticks' ? (
        series.map((n, i) => (
          <rect
            key={i}
            x={(i * 110) / series.length}
            width={2.9}
            rx={1.3}
            y={42 - 27 * n}
            height={27 * n}
            fill={color}
            opacity={0.4 + (0.56 * i) / series.length}
          />
        ))
      ) : kind === 'bars' ? (
        series.map((n, i) => (
          <rect
            key={i}
            x={(i * 110) / series.length}
            width={4.3}
            rx={1.3}
            y={42 - (36 * n) / max}
            height={(36 * n) / max}
            fill={color}
            opacity={0.52 + (0.4 * n) / max}
          />
        ))
      ) : (
        <>
          <path d={d + ' V46H0Z'} fill={'url(#' + id + ')'} />
          <path d={d} strokeWidth="1.65" vectorEffect="non-scaling-stroke" fill="none" stroke={color} />
        </>
      )}
    </svg>
  )
}

export function Metrics({ v, open }) {
  const chunks = split(v.rows, 8)
  const entries = [
    {
      title: '运行次数',
      value: v.trials,
      caption: v.cases + ' 个场景 · ' + v.repeats + ' 轮',
      icon: Layers3,
      color: '#ff895d',
      series: split(v.rows, 12).map((batch) => sum(batch, (r) => r.trace.length)),
      kind: 'bars',
      tip: '每 12 次运行的工具步数',
      filter: 'all',
    },
    {
      title: '通过率',
      value: pct(v.passed, v.trials),
      unit: '%',
      caption: v.passed + ' 次通过 · ' + (v.trials - v.passed) + ' 次失败',
      icon: CircleCheck,
      color: '#63d8b1',
      kind: 'ticks',
      series: chunks.map((a) => a.filter((r) => r.passed).length / a.length),
      tip: '每 8 次运行的通过率',
      filter: 'pass',
    },
    {
      title: 'Token 用量',
      value: fmt(v.input + v.output),
      caption: fmt(v.calls) + ' 次模型调用',
      icon: Coins,
      color: '#b095ff',
      series: split(v.rows, 6).map((batch) => sum(batch, total)),
      tip: '每 6 次运行的 Token 总量',
      filter: 'tokens',
    },
    {
      title: '中位耗时',
      value: v.p50,
      unit: 'ms',
      caption: 'P95  ·  ' + ms(v.p95),
      icon: Timer,
      color: '#72a5ff',
      series: chunks.map((batch) =>
        cut(
          batch.map((r) => r.ms),
          0.5,
        ),
      ),
      tip: '每 8 次运行的中位耗时',
      filter: 'time',
    },
  ]
  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 sm:gap-4">
      {entries.map(({ title, value, unit, caption, icon: Icon, color, series, kind, tip, filter }) => (
        <motion.button
          key={title}
          whileHover={{ y: -3 }}
          whileTap={{ scale: 0.99 }}
          type="button"
          style={{ '--tone': color }}
          onClick={() => open(filter)}
          title={tip + ' · 点击查看记录'}
          className="card metric text-left relative overflow-hidden"
        >
          <span className="flex gap-2 items-center metric-label">
            <Icon color={color} size={17} strokeWidth={1.8} />
            {title}
          </span>
          <div className="metric-n">
            {value}
            {unit && <span className={unit === '%' ? 'percent' : ''}>{unit}</span>}
          </div>
          <div className="caption">{caption}</div>
          <Mini {...{ series, color, kind }} />
        </motion.button>
      ))}
    </div>
  )
}

export function Graph({ v }) {
  const [round, setRound] = useState('all'),
    [focus, setFocus] = useState(null),
    [active, setActive] = useState([true, true])
  const [metric, setMetric] = useState('latency')
  const ref = useRef(null)
  const latency = metric === 'latency'
  const points = useMemo(() => {
    const rows = round === 'all' ? v.rows : v.rows.filter((r) => r.repeat === Number(round))
    return split(rows, round === 'all' ? 6 : 2).map((batch) => {
      const times = batch.map((r) => r.ms)
      return {
        start: batch[0].n,
        end: batch.at(-1).n,
        values: latency
          ? [cut(times, 0.95), cut(times, 0.5)]
          : [sum(batch, (r) => r.tokens[0]), sum(batch, (r) => r.tokens[1])],
      }
    })
  }, [v, round, latency])
  const names = latency ? ['P95', 'P50'] : ['输入', '输出']
  const shades = ['#ff8452', '#ad90ff']
  const maxValue = Math.max(...points.map((p) => Math.max(...p.values.filter((x, i) => active[i]))))
  const unit = latency
    ? maxValue > 2000
      ? 1000
      : 500
    : maxValue > 2000
      ? 1000
      : maxValue > 500
        ? 500
        : 100
  const top = Math.max(1, Math.ceil(maxValue / unit)) * unit
  const ticks = Array.from({ length: 5 }, (_, i) => top * (1 - i / 4))
  const rects = points.map((p, i) => ({
    x: (i * 800) / (points.length - 1),
    y: p.values.map((y) => 200 * (1 - y / top)),
  }))
  const f = focus === null ? null : points[focus]
  function hover(e) {
    const rect = ref.current.getBoundingClientRect()
    setFocus(
      Math.min(
        points.length - 1,
        Math.max(0, Math.round(((e.clientX - rect.left) / rect.width) * (points.length - 1))),
      ),
    )
  }
  function toggle(i) {
    const next = [...active]
    next[i] = !next[i]
    if (!next.some(Boolean)) next[1 - i] = true
    setActive(next)
  }
  return (
    <Card className="graph chart-card">
      <div className="flex items-center justify-between gap-3">
        <h2>运行趋势</h2>
        <div className="flex gap-2 items-center">
          <Picker
            label="趋势指标"
            items={[
              ['latency', '运行耗时'],
              ['tokens', 'Token 用量'],
            ]}
            value={metric}
            onChange={(x) => {
              setMetric(x)
              setActive([true, true])
              setFocus(null)
            }}
          />
          <Picker
            label="评测轮次"
            items={[
              ['all', '全部轮次'],
              ['1', '第 1 轮'],
              ['2', '第 2 轮'],
              ['3', '第 3 轮'],
            ]}
            value={round}
            onChange={(x) => {
              setRound(x)
              setFocus(null)
            }}
          />
        </div>
      </div>
      <div className="flex items-center gap-5 legend-row">
        {names.map((name, i) => (
          <button
            type="button"
            key={i}
            onClick={() => toggle(i)}
            aria-pressed={active[i]}
            style={{ opacity: active[i] ? 1 : 0.42 }}
            className="inline-flex items-center gap-2"
          >
            <i className="line-key" style={{ backgroundColor: shades[i] }} />
            {name}
          </button>
        ))}
        <span className="ml-auto text-[11px] text-[#898b98]">
          每 {round === 'all' ? 6 : 2} 次运行一组
        </span>
      </div>
      <div className="chart-space">
        <div
          ref={ref}
          className="plot"
          tabIndex="0"
          role="slider"
          aria-label={latency ? '每组耗时，左右键查看' : '每组 Token 用量，左右键查看'}
          aria-valuemin={1}
          aria-valuemax={points.length}
          aria-valuenow={(focus ?? 0) + 1}
          aria-valuetext={names
            .map((name, i) => name + (f || points[0]).values[i] + (latency ? ' 毫秒' : ' Token'))
            .join('，')}
          onPointerMove={hover}
          style={{ touchAction: 'pan-y pinch-zoom' }}
          onPointerDown={(e) => {
            if (e.pointerType === 'touch') e.currentTarget.focus({ preventScroll: true })
            hover(e)
          }}
          onPointerCancel={() => setFocus(null)}
          onPointerLeave={(e) => {
            if (e.pointerType !== 'touch') setFocus(null)
          }}
          onFocus={(e) => {
            if (e.target.matches(':focus-visible')) setFocus((n) => n ?? 0)
          }}
          onBlur={() => setFocus(null)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') setFocus(null)
            else if (['ArrowRight', 'ArrowLeft'].includes(e.key)) {
              e.preventDefault()
              setFocus((x) =>
                Math.max(0, Math.min(points.length - 1, (x ?? 0) + (e.key === 'ArrowRight' ? 1 : -1))),
              )
            }
          }}
        >
          {ticks.map((t, i) => (
            <div key={i} className="grid-line" style={{ top: i * 25 + '%' }}>
              <span>{latency ? (t === 0 ? '0' : t / 1000 + 's') : fmt(t)}</span>
            </div>
          ))}
          <svg
            className="absolute inset-0 w-full h-full overflow-visible"
            viewBox="0 0 800 200"
            preserveAspectRatio="none"
            aria-hidden="true"
          >
            <defs>
              {shades.map((color, i) => (
                <linearGradient id={'area' + i} key={i} x1="0" x2="0" y1="0" y2="1">
                  <stop stopColor={color} stopOpacity={i ? 0.2 : 0.32} />
                  <stop offset="1" stopColor={color} stopOpacity=".01" />
                </linearGradient>
              ))}
            </defs>
            {shades.map((color, i) => {
              if (!active[i]) return null
              const line = smooth(rects.map((p) => [p.x, p.y[i]]))
              return (
                <motion.g
                  key={metric + round + i + v.v + top}
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ duration: 0.4 }}
                >
                  <path d={line + ' V200H0Z'} fill={'url(#area' + i + ')'} />
                  <path
                    d={line}
                    fill="none"
                    vectorEffect="non-scaling-stroke"
                    stroke={color}
                    strokeWidth="2.15"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </motion.g>
              )
            })}
          </svg>
          {[0, 5, 11, 16, 22, 27, 33].map((n, i) => (
            <span
              key={n}
              className={cx('axis-label', i % 2 !== 0 && 'hide-xs')}
              style={{ left: rects[n].x / 8 + '%' }}
            >
              #{n === 0 ? points[n].start : points[n].end}
            </span>
          ))}
          {f && (
            <div className="guide" style={{ left: rects[focus].x / 8 + '%' }}>
              {f.values.map(
                (x, i) =>
                  active[i] && (
                    <span
                      key={i}
                      className="point"
                      style={{ top: rects[focus].y[i] / 2 + '%', backgroundColor: shades[i] }}
                    />
                  ),
              )}
              <div className="plot-tip glass" style={{ [focus > 16 ? 'right' : 'left']: 10 }}>
                <div className="text-[#c3c3ca] mb-2">
                  运行 #{f.start} – #{f.end}
                </div>
                {names.map(
                  (n, i) =>
                    active[i] && (
                      <div key={n} className="flex gap-4 items-center justify-between mt-1">
                        <div className="flex gap-1 items-center">
                          <i className="dot" style={{ backgroundColor: shades[i] }} />
                          {n}
                        </div>
                        <b>
                          {fmt(f.values[i])}
                          {latency ? ' ms' : ''}
                        </b>
                      </div>
                    ),
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </Card>
  )
}

export function Donut({ v, select }) {
  const [hover, setHover] = useState(null)
  const slices = data.groups.map(([id, name], i) => ({
    name,
    id,
    color: colors[i],
    n: Object.values(v.catalog).filter((c) => c.suite === id).length,
  }))
  let offset = 0
  const sel = hover === null ? null : slices[hover]
  return (
    <Card className="donut-card chart-card">
      <div className="flex items-center justify-between">
        <h2>场景分布</h2>
        <Button
          variant="ghost"
          className="icon subtle"
          aria-label="浏览所有场景"
          onClick={() => select('all')}
        >
          <ArrowUpRight size={18} />
        </Button>
      </div>
      <div className="ring-layout">
        <div className="scenario-ring">
          <svg viewBox="0 0 200 200" aria-label={'共 ' + v.cases + ' 个评测场景'}>
            {slices.map(({ n, id, color }, i) => {
              const a = (n / v.cases) * 100,
                start = offset
              offset += a
              return (
                <circle
                  className="ring-arc"
                  key={id}
                  cx="100"
                  cy="100"
                  pathLength="100"
                  r="83"
                  fill="none"
                  transform="rotate(-90 100 100)"
                  stroke={color}
                  strokeWidth={hover === i ? 24 : 19}
                  strokeDasharray={a - 0.78 + ' ' + (100 - a + 0.78)}
                  strokeDashoffset={-start - 0.39}
                  style={{ opacity: hover === null || hover === i ? 1 : 0.34 }}
                  onMouseEnter={() => setHover(i)}
                  onMouseLeave={() => setHover(null)}
                  onClick={() => select(id)}
                />
              )
            })}
          </svg>
          <div className="absolute inset-0 flex items-center justify-center flex-col pointer-events-none">
            <strong>{sel ? pct(sel.n, v.cases) + '%' : v.cases}</strong>
            <span className="caption">{sel?.name || '评测场景'}</span>
          </div>
        </div>
        <div className="key-list">
          {slices.map(({ name, n, color, id }, i) => (
            <button
              key={id}
              type="button"
              onClick={() => select(id)}
              onFocus={() => setHover(i)}
              onBlur={() => setHover(null)}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
              className="key-item"
            >
              <i className="dot" style={{ background: color }} />
              <span>{name}</span>
              <b>{n}</b>
            </button>
          ))}
        </div>
      </div>
    </Card>
  )
}
