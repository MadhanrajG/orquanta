import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { CheckCircle2, AlertTriangle, Info, X } from 'lucide-react'

const EVENT = 'oq-toast'
let seq = 0

export function notify(message, tone = 'info', timeout = 5000) {
  if (typeof window === 'undefined') return
  const detail = { id: ++seq, message: String(message), tone, timeout }
  window.dispatchEvent(new CustomEvent(EVENT, { detail }))
  return detail.id
}

export function dismiss(id) {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new CustomEvent(`${EVENT}-dismiss`, { detail: { id } }))
}

const TONE = {
  success: { icon: CheckCircle2, color: 'var(--oq-success, #34D399)', bg: 'var(--oq-success-soft, rgba(52,211,153,0.12))' },
  error: { icon: AlertTriangle, color: 'var(--oq-danger, #F87171)', bg: 'var(--oq-danger-soft, rgba(248,113,113,0.12))' },
  warning: { icon: AlertTriangle, color: '#d97706', bg: 'rgba(217,119,6,0.12)' },
  info: { icon: Info, color: 'var(--oq-accent, #8B7CF6)', bg: 'rgba(139,124,246,0.12)' },
}

function ToastItem({ toast, onDismiss }) {
  useEffect(() => {
    if (!toast.timeout) return undefined
    const t = setTimeout(() => onDismiss(toast.id), toast.timeout)
    return () => clearTimeout(t)
  }, [toast, onDismiss])

  const tone = TONE[toast.tone] || TONE.info
  const Icon = tone.icon
  return (
    <motion.div
      layout
      initial={{ opacity: 0, y: -12, scale: 0.97 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: -8, scale: 0.97 }}
      transition={{ duration: 0.18, ease: [0.25, 0.46, 0.45, 0.94] }}
      role={toast.tone === 'error' ? 'alert' : 'status'}
      aria-live={toast.tone === 'error' ? 'assertive' : 'polite'}
      style={{
        display: 'flex', alignItems: 'flex-start', gap: 10, minWidth: 280, maxWidth: 420,
        padding: '12px 14px', borderRadius: 12, background: 'var(--oq-surface, #14161D)',
        border: '1px solid rgba(255,255,255,0.08)', boxShadow: '0 8px 30px rgba(0,0,0,0.45)',
        color: 'var(--oq-text, #ECEEF3)',
      }}
    >
      <span style={{ width: 28, height: 28, borderRadius: 8, display: 'flex', alignItems: 'center', justifyContent: 'center', background: tone.bg, flexShrink: 0 }}>
        <Icon size={16} style={{ color: tone.color }} />
      </span>
      <span style={{ flex: 1, fontSize: '0.8125rem', lineHeight: 1.5, paddingTop: 3 }}>{toast.message}</span>
      <button onClick={() => onDismiss(toast.id)} aria-label="Dismiss notification"
        style={{ background: 'transparent', border: 'none', cursor: 'pointer', color: 'var(--oq-text-3, #94A3B8)', padding: 2, flexShrink: 0 }}>
        <X size={15} />
      </button>
    </motion.div>
  )
}

export default function Toaster() {
  const [toasts, setToasts] = useState([])

  useEffect(() => {
    const add = (e) => {
      const t = e.detail
      setToasts(prev => [...prev.filter(x => x.id !== t.id), t].slice(-5))
    }
    const remove = (e) => setToasts(prev => prev.filter(x => x.id !== e.detail.id))
    window.addEventListener(EVENT, add)
    window.addEventListener(`${EVENT}-dismiss`, remove)
    return () => {
      window.removeEventListener(EVENT, add)
      window.removeEventListener(`${EVENT}-dismiss`, remove)
    }
  }, [])

  const onDismiss = (id) => setToasts(prev => prev.filter(x => x.id !== id))

  return (
    <div aria-live="polite" style={{ position: 'fixed', top: 16, right: 16, zIndex: 200, display: 'flex', flexDirection: 'column', gap: 10 }}>
      <AnimatePresence initial={false}>
        {toasts.map(t => <ToastItem key={t.id} toast={t} onDismiss={onDismiss} />)}
      </AnimatePresence>
    </div>
  )
}