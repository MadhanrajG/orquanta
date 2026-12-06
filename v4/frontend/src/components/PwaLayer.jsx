import { useEffect, useState } from 'react'
import { WifiOff, RefreshCw, CloudOff } from 'lucide-react'

const BASE = import.meta.env.BASE_URL || '/'

export default function PwaLayer() {
  const [offline, setOffline] = useState(typeof navigator !== 'undefined' ? !navigator.onLine : false)
  const [updateReady, setUpdateReady] = useState(false)

  // Connectivity state
  useEffect(() => {
    const on = () => setOffline(false)
    const off = () => setOffline(true)
    window.addEventListener('online', on)
    window.addEventListener('offline', off)
    return () => {
      window.removeEventListener('online', on)
      window.removeEventListener('offline', off)
    }
  }, [])

  // Service worker registration + update detection
  useEffect(() => {
    if (!('serviceWorker' in navigator)) return
    // Register only in production builds or on localhost (dev), never on file://.
    const isLocal = ['localhost', '127.0.0.1'].includes(location.hostname)
    if (!import.meta.env.PROD && !isLocal) return

    let reg
    const onUpdate = () => setUpdateReady(true)
    navigator.serviceWorker
      .register(`${BASE}sw.js`, { scope: BASE })
      .then((r) => {
        reg = r
        // If a new worker is already waiting, surface the update.
        if (r.waiting) setUpdateReady(true)
        r.addEventListener('updatefound', () => {
          const sw = r.installing
          if (!sw) return
          sw.addEventListener('statechange', () => {
            if (sw.state === 'installed' && navigator.serviceWorker.controller) {
              setUpdateReady(true)
            }
          })
        })
      })
      .catch(() => { /* registration is best-effort; app still works online */ })

    return () => { reg = undefined }
  }, [])

  const applyUpdate = () => {
    const waiting = navigator.serviceWorker && navigator.serviceWorker.controller
    if (waiting) {
      navigator.serviceWorker.controller.postMessage('SKIP_WAITING')
    }
    // Reload to activate the new worker.
    location.reload()
  }

  if (!offline && !updateReady) return null

  return (
    <>
      {offline && (
        <div
          role="status"
          aria-live="polite"
          style={{
            position: 'fixed', left: 0, right: 0, bottom: 0, zIndex: 60,
            display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8,
            padding: '10px 16px', fontSize: 13, fontWeight: 600,
            background: 'var(--oq-warning-soft, rgba(251,191,36,0.12))',
            color: 'var(--oq-warning, #FBBF24)',
            borderTop: '1px solid var(--oq-border)',
            paddingBottom: 'calc(10px + env(safe-area-inset-bottom, 0px))',
          }}
        >
          <WifiOff size={15} />
          <span>You are offline. Showing the last loaded screen — actions require a connection and will not be sent until you reconnect.</span>
        </div>
      )}
      {updateReady && (
        <div
          role="status"
          aria-live="polite"
          style={{
            position: 'fixed', right: 16, bottom: offline ? 56 : 16, zIndex: 61,
            display: 'flex', alignItems: 'center', gap: 10,
            padding: '10px 14px', borderRadius: 12, fontSize: 13,
            background: 'var(--oq-surface-2, #191C24)', color: 'var(--oq-text, #ECEEF3)',
            border: '1px solid var(--oq-border)', boxShadow: 'var(--oq-shadow-lg, 0 10px 30px rgba(0,0,0,0.4))',
            maxWidth: 360,
          }}
        >
          <CloudOff size={16} style={{ color: 'var(--oq-accent, #8B7CF6)', flexShrink: 0 }} />
          <span style={{ flex: 1 }}>A new version of OrQuanta is available.</span>
          <button
            onClick={applyUpdate}
            className="oq-btn oq-btn-primary oq-btn-sm"
            style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <RefreshCw size={13} /> Reload
          </button>
        </div>
      )}
    </>
  )
}