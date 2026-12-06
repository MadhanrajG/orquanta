/**
 * OrQuanta — Dark UI primitives (Oq* components)
 * Reusable, theme-scoped to .oq-app (see theme.css). No emojis.
 * These are additive; legacy pages are untouched.
 */
import { motion } from 'framer-motion'
import { Loader2, X, Search } from 'lucide-react'
import { useEffect, useRef } from 'react'

export function Card({ className = '', hover = false, children, ...rest }) {
  return <div className={`oq-card ${hover ? 'oq-card-hover' : ''} ${className}`} {...rest}>{children}</div>
}

export function Button({
  variant = 'secondary', size, block = false, loading = false,
  icon: Icon, children, className = '', disabled, ...rest
}) {
  const cls = [
    'oq-btn',
    `oq-btn-${variant}`,
    size === 'sm' ? 'oq-btn-sm' : size === 'lg' ? 'oq-btn-lg' : '',
    block ? 'oq-btn-block' : '',
    className,
  ].filter(Boolean).join(' ')
  return (
    <button className={cls} disabled={disabled || loading} {...rest}>
      {loading ? <Loader2 size={16} className="oq-spin" style={{ animation: 'spin .8s linear infinite' }} /> : Icon ? <Icon size={16} /> : null}
      {children}
    </button>
  )
}

export function Badge({ tone = 'default', children, className = '' }) {
  const map = { accent: 'oq-badge-accent', success: 'oq-badge-success', warning: 'oq-badge-warning', danger: 'oq-badge-danger' }
  return <span className={`oq-badge ${map[tone] || ''} ${className}`}>{children}</span>
}

export function Stat({ label, value, sub, icon: Icon, accent }) {
  return (
    <Card className="oq-stat">
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between' }}>
        <div>
          <div className="oq-stat-label">{label}</div>
          <div className="oq-stat-value" style={accent ? { color: accent } : undefined}>{value}</div>
          {sub && <div className="oq-stat-sub">{sub}</div>}
        </div>
        {Icon && (
          <div style={{ color: 'var(--oq-text-3)', background: 'var(--oq-surface-2)', borderRadius: 8, padding: 8 }}>
            <Icon size={18} />
          </div>
        )}
      </div>
    </Card>
  )
}

export function PageHeader({ eyebrow, title, sub, actions }) {
  return (
    <div className="oq-page-header" style={{ display: 'flex', alignItems: 'flex-end', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
      <div>
        {eyebrow && <div className="oq-eyebrow" style={{ marginBottom: 6 }}>{eyebrow}</div>}
        <h1 className="oq-page-title">{title}</h1>
        {sub && <div className="oq-page-sub">{sub}</div>}
      </div>
      {actions && <div style={{ display: 'flex', gap: 10 }}>{actions}</div>}
    </div>
  )
}

export function Skeleton({ height = 16, width = '100%', radius = 8, style }) {
  return <div className="oq-skeleton" style={{ height, width, borderRadius: radius, ...style }} />
}

export function EmptyState({ icon: Icon, title, message, action }) {
  return (
    <div className="oq-empty">
      {Icon && <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14, color: 'var(--oq-text-3)' }}><Icon size={34} strokeWidth={1.5} /></div>}
      <div className="oq-empty-title">{title}</div>
      {message && <div style={{ maxWidth: 420, margin: '0 auto', lineHeight: 1.6, fontSize: '0.875rem' }}>{message}</div>}
      {action && <div style={{ marginTop: 18 }}>{action}</div>}
    </div>
  )
}

export function ErrorState({ message = 'Something went wrong loading this view.', onRetry }) {
  return (
    <div className="oq-empty">
      <div className="oq-empty-title">Unable to load</div>
      <div style={{ maxWidth: 420, margin: '0 auto', lineHeight: 1.6, fontSize: '0.875rem' }}>{message}</div>
      {onRetry && <div style={{ marginTop: 18 }}><Button onClick={onRetry} size="sm">Try again</Button></div>}
    </div>
  )
}

export function Spinner({ size = 18 }) {
  return <Loader2 size={size} style={{ animation: 'spin .8s linear infinite', color: 'var(--oq-accent)' }} />
}

export function FadeIn({ children, delay = 0, ...rest }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35, ease: [0.23, 1, 0.32, 1], delay }}
      {...rest}
    >
      {children}
    </motion.div>
  )
}

export function Progress({ value = 0, tone = 'accent', height = 6 }) {
  const color = tone === 'success' ? 'var(--oq-success)' : tone === 'warning' ? 'var(--oq-warning)' : 'var(--oq-accent)'
  return (
    <div style={{ height, background: 'var(--oq-surface-2)', borderRadius: 999, overflow: 'hidden' }}>
      <div style={{ height: '100%', width: `${Math.max(0, Math.min(100, value))}%`, background: color, borderRadius: 999, transition: 'width .5s ease' }} />
    </div>
  )
}

/* ---- Accessible dialog primitives ---------------------------------------- */

export function Modal({ open, onClose, title, children, maxWidth = 520 }) {
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return
    const onKey = (e) => { if (e.key === 'Escape') onClose?.() }
    window.addEventListener('keydown', onKey)
    // Move focus into the dialog for keyboard users.
    const t = setTimeout(() => ref.current?.focus?.(), 0)
    return () => { window.removeEventListener('keydown', onKey); clearTimeout(t) }
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="oq-scrim" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose?.() }}>
      <div
        ref={ref}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === 'string' ? title : undefined}
        style={{ width: '100%', maxWidth, background: 'var(--oq-surface)', border: '1px solid var(--oq-border)', borderRadius: 'var(--oq-r-lg)', boxShadow: 'var(--oq-shadow-lg)', padding: 24, maxHeight: '85vh', overflow: 'auto' }}
      >
        {(title || onClose) && (
          <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: 16 }}>
            <div>{title}</div>
            {onClose && <Button size="sm" variant="ghost" onClick={onClose} aria-label="Close dialog"><X size={18} /></Button>}
          </div>
        )}
        {children}
      </div>
    </div>
  )
}

export function ConfirmDialog({
  open, title = 'Are you sure?', message,
  confirmLabel = 'Confirm', cancelLabel = 'Cancel', tone = 'primary',
  loading = false, onConfirm, onCancel,
}) {
  return (
    <Modal open={open} onClose={loading ? undefined : onCancel} title={<h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600 }}>{title}</h3>} maxWidth={420}>
      {message && <p style={{ margin: '0 0 18px', fontSize: '0.875rem', color: 'var(--oq-text-2)', lineHeight: 1.6 }}>{message}</p>}
      <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
        <Button onClick={onCancel} disabled={loading}>{cancelLabel}</Button>
        <Button variant={tone} loading={loading} disabled={loading} onClick={onConfirm}>{confirmLabel}</Button>
      </div>
    </Modal>
  )
}

/* ---- Tabs ---------------------------------------------------------------- */

export function Tabs({ tabs, value, onChange, ariaLabel = 'Tabs' }) {
  return (
    <div role="tablist" aria-label={ariaLabel} style={{ display: 'flex', gap: 4, borderBottom: '1px solid var(--oq-border)', marginBottom: 24, flexWrap: 'wrap' }}>
      {tabs.map((t) => {
        const Icon = t.icon
        const active = value === t.id
        return (
          <button
            key={t.id}
            role="tab"
            aria-selected={active}
            onClick={() => onChange(t.id)}
            style={{
              display: 'flex', alignItems: 'center', gap: 6, padding: '8px 16px',
              border: 'none', borderRadius: '8px 8px 0 0', cursor: 'pointer',
              background: 'transparent',
              color: active ? 'var(--oq-text)' : 'var(--oq-text-2)',
              fontWeight: active ? 600 : 500, fontSize: '0.8125rem',
              borderBottom: active ? '2px solid var(--oq-accent)' : '2px solid transparent',
            }}
          >
            {Icon && <Icon size={14} />} {t.label}
          </button>
        )
      })}
    </div>
  )
}

/* ---- Search input -------------------------------------------------------- */

export function SearchInput({ value, onChange, placeholder = 'Search…', ariaLabel = 'Search' }) {
  return (
    <div style={{ position: 'relative', maxWidth: 480 }}>
      <Search size={16} style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', color: 'var(--oq-text-3)' }} />
      <input
        className="oq-input"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={ariaLabel}
        style={{ paddingLeft: 36 }}
      />
    </div>
  )
}