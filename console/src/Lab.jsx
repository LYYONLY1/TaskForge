import { useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { motion } from 'motion/react'
import { Card, Picker, fmt, Modal } from './ui'
import data from './archive.json'

function Options({ labels, index, onChange }) {
  return (
    <div className="segmented flex gap-1">
      {labels.map((s, i) => (
        <button key={s} type="button" onClick={() => onChange(i)} aria-pressed={index === i}>
          {s}
        </button>
      ))}
    </div>
  )
}
const sum = (items, f) => items.reduce((acc, item) => acc + f(item), 0)
const reduction = (a, b) => (a ? Number(((100 * (a - b)) / a).toFixed(2)) + '%' : '—')
function Compare({ a, b }) {
  return (
    <div className="mt-6 flex flex-col gap-6">
      {[
        ['完整输入', a, '#aa96fe'],
        ['压缩输入', b, '#ff8658'],
      ].map(([name, v, c]) => (
        <div key={name}>
          <div className="flex justify-between items-center gap-2 mb-2 text-sm">
            <span>{name}</span>
            <span>{v === undefined ? '超过保护线' : fmt(v) + ' Token'}</span>
          </div>
          <div className="w-full bg-white/[.05] rounded-sm h-[8px]">
            <motion.div
              initial={false}
              animate={{ width: (v ? (100 * v) / Math.max(a || 0, b) : 0) + '%' }}
              className="h-full rounded-sm"
              style={{ background: c }}
            />
          </div>
        </div>
      ))}
    </div>
  )
}

export default function Lab() {
  const [mode, setMode] = useState(0)
  const [batch, setBatch] = useState('details-stress')
  const [length, setLength] = useState('large')
  const [view, setView] = useState(null)
  const test = data.lab.find((t) => t.id === batch)
  const item = data.logs.find((t) => t.id === length)
  const a = mode ? item.full[0] : sum(test.tests, (s) => s.full.usage)
  const b = mode ? item.compact[0] : sum(test.tests, (s) => s.compact.usage)
  const valid = data.logs.filter((l) => l.full.length)
  const saving = reduction(
    sum(valid, (l) => l.full[0]),
    sum(valid, (l) => l.compact[0]),
  )
  return (
    <div className="space-y-5">
      <div className="lab-switches flex flex-wrap gap-3 items-center justify-between">
        <Options labels={['报表实验', '日志回查']} index={mode} onChange={setMode} />
        {mode ? (
          <Picker
            label="日志长度"
            items={data.logs.map((l) => [l.id, l.lines + ' 行日志'])}
            value={length}
            onChange={setLength}
          />
        ) : (
          <Picker
            label="报表实验组"
            value={batch}
            items={data.lab.map((t) => [t.id, t.title])}
            onChange={setBatch}
          />
        )}
      </div>
      <div className="grid md:grid-cols-2 gap-4">
        <Card className="lab-pad">
          <h2>{mode ? '首轮输入降幅' : '累计输入降幅'}</h2>
          <div className="text-accent text-4xl font-bold mt-5 tabular-nums">{reduction(a, b)}</div>
          <Compare a={a} b={b} />
          <p className="caption mt-6 leading-5">
            {mode
              ? '统计读完同一份日志后的首次模型输入。完整组未发送请求时不计算降幅。'
              : '相同问题、数据和模型，每条问法各跑 3 次。每次运行合计两次模型决策的实际输入。'}
          </p>
        </Card>
        {mode ? (
          <Card className="lab-pad">
            <h2>原文回查</h2>
            <p className="text-sm text-muted mt-4">读取 {item.lines} 行 · 原文存为 R1</p>
            <div className="lab-code">
              上下文估算　{fmt(item.before)} → {fmt(item.after)} Token
            </div>
            <p className="text-sm text-muted mt-4">回查原文 · recall(R1, {item.key})</p>
            <div className="lab-code text-[#83daa8]">{item.answer}</div>
            <p className="caption mt-5">
              以上为程序对上下文长度的估算，软目标为 {item.target} Token。输入降幅按模型实际用量计算。
            </p>
          </Card>
        ) : (
          <Card className="lab-pad">
            <h2>明细校验</h2>
            <div className="space-y-5 mt-6">
              {[
                ['完整组通过', test.tests.filter((t) => t.full.pass).length],
                ['压缩组通过', test.tests.filter((t) => t.compact.pass).length],
                [
                  '压缩组规则修正',
                  test.tests.filter((t) => t.compact.proposed !== t.compact.chosen).length,
                ],
              ].map(([label, value]) => (
                <div
                  className="flex items-baseline justify-between text-sm text-muted border-b border-white/[.07] pb-3"
                  key={label}
                >
                  <span>{label}</span>
                  <span>
                    <b className="text-[21px] text-white mr-1">{value}</b> / {test.tests.length}
                  </span>
                </div>
              ))}
            </div>
            <p className="caption mt-5">软目标 {test.target} Token · 最终结果包含程序校验与修正。</p>
          </Card>
        )}
      </div>
      <Card className="overflow-hidden">
        <div className="records-heading">
          <h2>{mode ? '不同长度的日志' : '配对运行明细'}</h2>
          <span className="caption">
            {mode ? '三组可比样本合计节省 ' + saving : test.tests.length + ' 对样本'}
          </span>
        </div>
        {mode
          ? data.logs.map((l) => (
              <button
                className="lab-row"
                key={l.id}
                onClick={() => {
                  setLength(l.id)
                  window.scrollTo({ top: 0 })
                }}
              >
                <span>
                  {l.lines} 行 · {l.key}
                </span>
                <span>
                  {l.full.length ? fmt(l.full[0]) : '拦截'} → {l.compact[0]} Token
                </span>
                <span className="text-[#70d6b0]">原文匹配</span>
                <ArrowRight size={15} />
              </button>
            ))
          : test.tests.map((t) => (
              <button key={t.name + t.repeat} className="lab-row" onClick={() => setView(t)}>
                <span className="truncate">{t.question}</span>
                <span>
                  {t.full.usage} → {t.compact.usage} Token
                </span>
                <span style={{ color: t.compact.pass ? '#70d6b0' : '#fc805d' }}>
                  第 {t.repeat} 轮 · {t.compact.pass ? '通过' : '未通过'}
                </span>
                <ArrowRight size={15} />
              </button>
            ))}
      </Card>
      {view && (
        <Modal
          title="配对样本"
          description={view.name + ' · 第 ' + view.repeat + ' 轮'}
          onClose={() => setView(null)}
        >
          <p className="text-sm leading-6 mb-5">{view.question}</p>
          {['full', 'compact'].map((key, i) => (
            <div key={key} className="py-4 text-[13px] leading-7 border-t border-white/10">
              <div className="flex justify-between">
                <strong>
                  {i ? '压缩组' : '完整组'} · {view[key].usage} Token
                </strong>
                <span>{view[key].pass ? '通过' : '未通过'}</span>
              </div>
              <div className="text-muted">
                模型建议 {view[key].proposed} → 实际 {view[key].chosen}
              </div>
              <div className="text-muted">上下文 {view[key].stages.join(' / ')}</div>
            </div>
          ))}
        </Modal>
      )}
    </div>
  )
}
