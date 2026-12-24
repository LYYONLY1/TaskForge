import { forwardRef, useRef } from 'react'
import * as D from '@radix-ui/react-dialog'
import * as S from '@radix-ui/react-select'
import { AnimatePresence, motion } from 'motion/react'
import { Check, ChevronDown, X, SearchX, CheckCircle2, Search } from 'lucide-react'

export const cx = (...classes) => classes.filter(Boolean).join(' ')
export const fmt = (n) => n.toLocaleString('en-US')
export const ms = (n) => (n >= 1000 ? (n / 1000).toFixed(2) + ' s' : n + ' ms')
export function Button({ className, variant = 'secondary', ...rest }) {
  return (
    <motion.button
      type="button"
      className={cx('btn', variant, className)}
      whileTap={{ scale: 0.975 }}
      {...rest}
    />
  )
}
export const Card = forwardRef(({ className, ...rest }, ref) => (
  <section ref={ref} className={cx('card', className)} {...rest} />
))
export function Input({
  value,
  onChange,
  placeholder = '搜索任务名称或编号',
  className,
  autoFocus,
  keys = false,
}) {
  const ref = useRef(null)
  return (
    <label className={cx('searchbox', className)}>
      <Search size={16} />
      <input
        ref={ref}
        autoFocus={autoFocus}
        type="text"
        aria-label={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
      />
      {value ? (
        <button
          type="button"
          aria-label="清空搜索"
          onClick={() => {
            onChange('')
            ref.current?.focus()
          }}
        >
          <X size={15} />
        </button>
      ) : keys ? (
        <kbd>Ctrl K</kbd>
      ) : null}
    </label>
  )
}
export function Picker({ label, value, items, onChange, icon: Icon, className }) {
  return (
    <S.Root value={String(value)} onValueChange={onChange}>
      <S.Trigger aria-label={label} className={cx('btn secondary picker', className)}>
        {Icon && <Icon size={15} />}
        <S.Value />
        <S.Icon>
          <ChevronDown size={14} />
        </S.Icon>
      </S.Trigger>
      <S.Portal>
        <S.Content
          position="popper"
          className="select-options glass"
          sideOffset={6}
          collisionPadding={12}
        >
          <S.Viewport>
            {items.map(([id, name]) => (
              <S.Item key={id} className="select-item" value={String(id)}>
                <S.ItemText>{name}</S.ItemText>
                <S.ItemIndicator>
                  <Check size={15} />
                </S.ItemIndicator>
              </S.Item>
            ))}
          </S.Viewport>
        </S.Content>
      </S.Portal>
    </S.Root>
  )
}
export function Modal({ title, description, onClose, children, wide = false, drawer = false }) {
  return (
    <D.Root
      open
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <D.Portal>
        <D.Overlay className="shade" />
        <D.Content
          className={cx('glass dialog', wide && 'wide', drawer && 'drawer')}
          onCloseAutoFocus={(e) => {
            e.preventDefault()
          }}
        >
          <header className="flex items-start justify-between gap-4 mb-6">
            <div className="min-w-0">
              <D.Title className="text-[19px] font-bold tracking-tight">{title}</D.Title>
              <D.Description className="text-[13px] text-muted mt-1.5">{description}</D.Description>
            </div>
            <D.Close aria-label="关闭" className="btn ghost icon shrink-0">
              <X size={19} />
            </D.Close>
          </header>
          {children}
        </D.Content>
      </D.Portal>
    </D.Root>
  )
}
export function Toast({ item }) {
  return (
    <div aria-live="polite" className="toast-area">
      <AnimatePresence>
        {item && (
          <motion.div
            key={item.id}
            className="toast glass"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 4 }}
          >
            <CheckCircle2 size={17} className="text-[#6dd8b3]" />
            {item.text}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
export function Empty({ onClear, saved = false }) {
  return (
    <div className="p-10 flex flex-col items-center gap-3 text-center">
      <SearchX size={29} strokeWidth={1.5} className="text-muted" />
      <h3 className="font-semibold">{saved ? '暂无已收藏的运行记录' : '没有匹配的记录'}</h3>
      <p className="text-sm text-muted">
        {saved ? '在任务详情中点击书签即可收藏。' : '试试其他关键词，或清除筛选条件。'}
      </p>
      <Button onClick={onClear}>{saved ? '显示全部记录' : '重置筛选'}</Button>
    </div>
  )
}
export function Switch({ value, onChange, label, desc }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={value}
      onClick={() => onChange(!value)}
      className="flex items-center text-left justify-between w-full gap-5 py-5 border-b border-white/10"
    >
      <span>
        <strong className="font-semibold text-sm">{label}</strong>
        <span className="block text-muted mt-1 text-[13px]">{desc}</span>
      </span>
      <span className={cx('switch', value && 'checked')}>
        <span />
      </span>
    </button>
  )
}
export function Logo() {
  return (
    <svg width="32" height="34" viewBox="0 0 34 36" fill="none" aria-hidden="true">
      <path fill="url(#brand-a)" d="M2 12.1 9.3 1.5H34L26.7 12H2Z" />
      <path fill="url(#brand-b)" d="M2 15.1h22.5l-7.1 10.2H9.1L2 35V15.1Z" />
      <path fill="#ff5e2a" d="M2 15.1h14L2 35z" />
      <defs>
        <linearGradient id="brand-a">
          <stop stopColor="#ff6b36" />
          <stop offset="1" stopColor="#ffad75" />
        </linearGradient>
        <linearGradient id="brand-b">
          <stop stopColor="#ee4b24" />
          <stop offset="1" stopColor="#ff8b53" />
        </linearGradient>
      </defs>
    </svg>
  )
}
export function Avatar() {
  return (
    <svg width="32" height="32" viewBox="0 0 36 36" aria-hidden="true">
      <defs>
        <linearGradient id="sky" x1=".2" x2=".7" y1="0" y2=".9">
          <stop stopColor="#ffcca0" />
          <stop offset=".55" stopColor="#f7936c" />
          <stop offset="1" stopColor="#775085" />
        </linearGradient>
        <clipPath id="sun-circle">
          <circle cx="18" cy="18" r="18" />
        </clipPath>
      </defs>
      <g clipPath="url(#sun-circle)">
        <rect width="36" height="36" fill="url(#sky)" />
        <circle cx="21" cy="13" r="6" fill="#ffedc4" />
        <path d="M0 21L9 16 13 18 18 16 24 19 31 14 36 18V36H0Z" fill="#9e5854" />
        <path d="M0 16L12 21 20 25 36 18V36H0Z" fill="#553944" />
        <path d="M0 23L9 26 14 25 21 23 27 23 36 19V36H0Z" fill="#312838" />
        <path d="M0 31L9 28 17 29 25 26 36 26V36H0Z" fill="#1e1d27" />
      </g>
    </svg>
  )
}
