import { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  LayoutGrid,
  History,
  FlaskConical,
  Search,
  Settings2,
  Settings,
  Download,
  Layers3,
  Cpu,
  Database,
  ArrowRight,
  Bookmark,
  Play,
  Github,
} from 'lucide-react'
import { motion, MotionConfig, useReducedMotion } from 'motion/react'
import Field from './Field'
import { Avatar, Logo, Button, Modal, Input, Switch, Picker, Toast, cx } from './ui'
import { Metrics, Graph, Donut } from './Analytics'
import { Records, Details, ExportDialog, initialFilters } from './Records'
import Lab from './Lab'
import Studio, { local } from './Studio'
import data from './archive.json'

const nav = [
  ['overview', '概览', LayoutGrid],
  ['records', '运行记录', History],
  ['lab', '压缩实验', FlaskConical],
  ['studio', local ? '运行任务' : '执行回放', Play],
]
const titles = ['运行概览', '运行记录', '压缩实验', local ? '任务控制台' : '执行回放']
function pageIndex() {
  return Math.max(
    0,
    nav.findIndex(([id]) => location.hash.split('/')[0] === '#' + id),
  )
}
function usePref(key, init) {
  const k = 'tf-dashboard-' + key
  const [val, set] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(k)) ?? init
    } catch {
      return init
    }
  })
  useEffect(() => {
    try {
      localStorage.setItem(k, JSON.stringify(val))
    } catch {}
  }, [val, k])
  return [val, set]
}
const pageMotion = { in: { opacity: 1, transition: { staggerChildren: 0.065 } }, out: { opacity: 0 } }
const cardMotion = {
  in: { opacity: 1, y: 0, transition: { duration: 0.44, ease: [0.2, 0.7, 0.22, 1] } },
  out: { opacity: 0, y: 9 },
}
function Workspace() {
  const [page, setPage] = useState(pageIndex)
  const [version, setVersion] = usePref('archive', 6)
  const [moving, setMoving] = usePref('motion', true)
  const [dense, setDense] = usePref('dense', false)
  const [saved, setSaved] = usePref('saved', [])
  const [modal, setModal] = useState(null),
    [row, setRow] = useState(null)
  const [filter, setFilter] = useState(initialFilters),
    [query, setQuery] = useState('')
  const [message, setMessage] = useState(null)
  const timer = useRef(0),
    trigger = useRef(null)
  const reduced = useReducedMotion(),
    animate = moving && !reduced
  const v = data.versions.find((x) => x.v === version) || data.versions[0]
  function toast(text) {
    setMessage({ text, id: Date.now() })
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setMessage(null), 2600)
  }
  function show(id) {
    if (!modal) trigger.current = document.activeElement
    setQuery('')
    setModal(id)
  }
  function close() {
    setModal(null)
    requestAnimationFrame(() => trigger.current?.focus?.({ preventScroll: true }))
  }
  function navigate(i, filters = {}) {
    if (modal) close()
    setFilter({ ...initialFilters, ...filters })
    if (page !== i) location.hash = nav[i][0]
    setPage(i)
    window.scrollTo(0, 0)
  }
  useEffect(() => {
    const onkey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (!modal) show('search')
      }
    }
    const hash = () => {
      setModal(null)
      setPage(pageIndex())
      window.scrollTo(0, 0)
    }
    window.addEventListener('keydown', onkey)
    window.addEventListener('hashchange', hash)
    return () => {
      window.removeEventListener('keydown', onkey)
      window.removeEventListener('hashchange', hash)
    }
  }, [modal])
  useEffect(() => {
    document.title = titles[page] + ' · TaskForge'
  }, [page])
  function bookmark(id) {
    const on = saved.includes(id)
    setSaved(on ? saved.filter((x) => x !== id) : [...saved, id])
    toast(on ? '已取消收藏' : '已收藏这条运行记录')
  }
  function changeVersion(k) {
    setVersion(Number(k))
    setFilter(initialFilters)
    toast('已切换到评测版本 v' + k)
  }
  const open = (r) => {
    setRow(r)
    show('detail')
  }
  const records = { v, filter, setFilter, open, saved, go: () => navigate(1) }
  const results = Object.entries(v.catalog)
    .filter(([id, c]) =>
      (id + ' ' + c.name + ' ' + c.question).toLowerCase().includes(query.toLowerCase().trim()),
    )
    .slice(0, 6)
  return (
    <MotionConfig reducedMotion={animate ? 'never' : 'always'}>
      <div className={cx('app', !animate && 'still', dense && 'dense')}>
        <div className="texture" aria-hidden="true" />
        <header className="masthead">
          <div className="wrap header-inner">
            <button className="brand" onClick={() => navigate(0)} aria-label="TaskForge 首页">
              <Logo />
              TaskForge
            </button>
            <i className="brand-divider" />
            <nav className="tabs" aria-label="主导航">
              {nav.map(([id, name, Icon], i) => (
                <a
                  key={id}
                  href={'#' + id}
                  aria-current={i === page ? 'page' : undefined}
                  onClick={(e) => {
                    e.preventDefault()
                    navigate(i)
                  }}
                >
                  <Icon size={16} strokeWidth={1.9} />
                  {name}
                  {page === i && (
                    <motion.span
                      layoutId="active-page"
                      className="navline"
                      transition={{ type: 'spring', stiffness: 400, damping: 35 }}
                    />
                  )}
                </a>
              ))}
            </nav>
            <div className="header-actions">
              <a
                className="btn ghost icon repo-icon"
                href="https://github.com/LYYONLY1/TaskForge"
                target="_blank"
                rel="noreferrer"
                title="GitHub 源码"
                aria-label="GitHub 源码"
              >
                <Github size={18} />
              </a>
              <button
                type="button"
                className="quick-search"
                onClick={() => show('search')}
                aria-label="搜索任务"
              >
                <Search size={16} />
                <span>搜索任务</span>
                <kbd>{/Mac/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'}</kbd>
              </button>
              <Button
                className="icon"
                variant="ghost"
                onClick={() => show('settings')}
                aria-label="显示设置"
              >
                <Settings size={18} />
              </Button>
              <button
                type="button"
                className="avatar"
                aria-label="本地工作区"
                onClick={() => show('workspace')}
              >
                <Avatar />
              </button>
            </div>
          </div>
        </header>
        <div className={cx('hero', page !== 0 && 'slim')}>
          <Field moving={animate} />
          <div className="wrap relative">
            <motion.div
              key={page}
              variants={pageMotion}
              initial={animate ? 'out' : false}
              animate="in"
              className="hero-body"
            >
              <motion.div variants={cardMotion} className="flex items-center gap-3.5">
                <h1>{titles[page]}</h1>
                {page === 0 && (
                  <span className="status">
                    <i />
                    评测完成
                  </span>
                )}
              </motion.div>
              <motion.div variants={cardMotion} className="hero-copy">
                <span>
                  <Cpu size={15} />
                  {page === 3 && local ? 'TaskForge · 本机服务' : v.model}
                </span>
                <i />
                <span>
                  {page === 3
                    ? local
                      ? '独立工作区'
                      : '历史样本 · 只读'
                    : page === 2
                      ? '上下文对照实验'
                      : '评测归档'}
                </span>
              </motion.div>
              {page < 2 && (
                <motion.div variants={cardMotion} className="hero-actions flex gap-3 items-center">
                  <Picker
                    label="评测版本"
                    value={v.v}
                    items={data.versions.map((x) => [x.v, '评测版本 v' + x.v])}
                    onChange={changeVersion}
                    icon={Layers3}
                    className="version"
                  />
                  <Button
                    aria-label="导出报告"
                    className="export"
                    variant={page === 0 ? 'secondary' : 'primary'}
                    onClick={() => show('export')}
                  >
                    <Download size={16} strokeWidth={2.1} />
                    <span>导出报告</span>
                  </Button>
                  {page === 0 && (
                    <Button variant="primary" onClick={() => navigate(3)}>
                      <Play size={15} fill="currentColor" />
                      {local ? '运行任务' : '体验回放'}
                    </Button>
                  )}
                </motion.div>
              )}
            </motion.div>
          </div>
        </div>
        <main className="wrap relative" key={page}>
          {page === 0 ? (
            <motion.div
              initial={animate ? 'out' : false}
              animate="in"
              variants={pageMotion}
              className="sections"
            >
              <motion.div variants={cardMotion}>
                <Metrics
                  v={v}
                  open={(kind) =>
                    navigate(
                      1,
                      kind === 'pass'
                        ? { state: 'pass' }
                        : ['tokens', 'time'].includes(kind)
                          ? { sort: kind }
                          : {},
                    )
                  }
                />
              </motion.div>
              <motion.div
                variants={cardMotion}
                className="grid gap-4 grid-cols-1 lg:grid-cols-[minmax(0,1.86fr)_minmax(380px,1fr)]"
              >
                <Graph v={v} />
                <Donut v={v} select={(group) => navigate(1, { group })} />
              </motion.div>
              <motion.div
                inherit={false}
                initial={animate ? { opacity: 0.58, y: 14 } : false}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0 }}
                transition={{ duration: 0.46, ease: [0.22, 0.75, 0.2, 1] }}
              >
                <Records {...records} preview />
              </motion.div>
            </motion.div>
          ) : (
            <motion.div initial={animate ? 'out' : false} animate="in" variants={cardMotion}>
              {page === 1 ? <Records {...records} /> : page === 2 ? <Lab /> : <Studio toast={toast} />}
            </motion.div>
          )}
        </main>
        <footer className="wrap">
          <span>
            TaskForge <i />{' '}
            {page === 3
              ? local
                ? 'Local Harness'
                : 'Agent Replay'
              : page === 2
                ? '配对实验'
                : 'Eval Harness · v' + v.v}
          </span>
          <button
            onClick={() => show('workspace')}
            className="flex gap-2 items-center hover:text-white"
          >
            <Database size={13} />
            评测归档
          </button>
        </footer>
        {modal === 'settings' && (
          <Modal title="显示设置" description="偏好保存在当前浏览器中" onClose={close}>
            <Switch
              value={moving}
              onChange={setMoving}
              label="界面动效"
              desc={reduced ? '系统已开启减弱动态效果' : '背景粒子和页面过渡'}
            />
            <Switch value={dense} onChange={setDense} label="紧凑列表" desc="减小运行记录的行距" />
            <div className="mt-6 flex justify-end">
              <Button
                variant="primary"
                onClick={() => {
                  close()
                  toast('显示设置已保存')
                }}
              >
                完成
              </Button>
            </div>
          </Modal>
        )}
        {modal === 'workspace' && (
          <Modal
            title="TaskForge 工作区"
            description={local ? '本地执行 · 评测归档' : '公开回放 · 评测归档'}
            onClose={close}
          >
            <div className="text-sm leading-7 text-[#b5b5bf]">
              运行数据来自 TaskForge 的 6 版合成场景评测。每版含 68 个场景，每个场景运行 3
              次。通过条件包含按预期停止与恢复。
              <p className="mt-3">
                压缩实验使用独立的报表和日志样本。所有数据均已随页面打包，浏览记录无需连接模型服务。
              </p>
            </div>
            <div className="flex gap-3 flex-wrap items-center justify-end mt-7">
              <Button onClick={() => show('settings')}>
                <Settings2 size={16} />
                显示设置
              </Button>
              <Button variant="primary" onClick={() => navigate(1, { saved: true })}>
                <Bookmark size={15} />
                当前版本收藏 ({saved.filter((id) => id.startsWith('v' + v.v + '-')).length})
              </Button>
            </div>
          </Modal>
        )}
        {modal === 'export' && <ExportDialog v={v} onClose={close} toast={toast} />}
        {modal === 'detail' && (
          <Details v={v} row={row} saved={saved} toggle={bookmark} close={close} />
        )}
        {modal === 'search' && (
          <Modal
            wide
            title="搜索任务"
            description={'评测版本 v' + v.v + ' · 支持场景编号与任务关键词'}
            onClose={close}
          >
            <form
              onSubmit={(e) => {
                e.preventDefault()
                navigate(1, { text: query })
              }}
            >
              <Input autoFocus value={query} onChange={setQuery} placeholder="输入关键词或任务编号" />
              <div className="py-3 grid gap-1">
                {results.map(([id, c]) => (
                  <button
                    type="button"
                    key={id}
                    onClick={() => navigate(1, { text: id })}
                    className="hit"
                  >
                    <Search size={15} />
                    <span>{c.name}</span>
                    <small>{id}</small>
                    <ArrowRight size={14} />
                  </button>
                ))}
                {!results.length && (
                  <p className="text-muted text-sm px-2 py-6">
                    没有匹配的场景，可前往运行记录搜索工具名或运行序号。
                  </p>
                )}
              </div>
              <Button type="submit" className="w-full" variant="secondary">
                查看匹配的运行记录 <ArrowRight size={16} />
              </Button>
            </form>
          </Modal>
        )}
        <Toast item={message} />
      </div>
    </MotionConfig>
  )
}

createRoot(document.getElementById('root')).render(<Workspace />)
