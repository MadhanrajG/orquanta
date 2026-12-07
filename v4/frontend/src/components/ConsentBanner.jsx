import { useEffect, useState } from 'react'
import { ShieldCheck, X } from 'lucide-react'
import { useI18n } from '../i18n/index.jsx'
import { ConsentStore, acceptAll, rejectOptional, defaultConsent } from '../lib/consent.js'

const store = new ConsentStore(typeof window !== 'undefined' ? window.localStorage : { getItem: () => null, setItem: () => {} })

export default function ConsentBanner() {
  const { t } = useI18n()
  const [visible, setVisible] = useState(false)
  const [custom, setCustom] = useState(defaultConsent())

  useEffect(() => {
    if (!store.load()) setVisible(true)
  }, [])

  if (!visible) return null

  const persist = (c) => {
    store.save(c)
    setVisible(false)
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('orquanta:consent', { detail: c }))
    }
  }

  const toggle = (cat) => setCustom((s) => ({ ...s, [cat]: !s[cat] }))

  return (
    <div
      role="dialog"
      aria-label={t('consent.title')}
      style={{
        position: 'fixed', left: 16, right: 16, bottom: 16, zIndex: 70, maxWidth: 560, margin: '0 auto',
        background: 'var(--oq-surface-2, #191C24)', color: 'var(--oq-text, #ECEEF3)',
        border: '1px solid var(--oq-border)', borderRadius: 14, padding: 16,
        boxShadow: 'var(--oq-shadow-lg, 0 10px 30px rgba(0,0,0,0.4))',
        paddingBottom: 'calc(16px + env(safe-area-inset-bottom, 0px))',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10 }}>
        <ShieldCheck size={18} style={{ color: 'var(--oq-accent, #8B7CF6)', flexShrink: 0, marginTop: 2 }} />
        <div style={{ flex: 1 }}>
          <p style={{ fontWeight: 600, marginBottom: 4 }}>{t('consent.title')}</p>
          <p style={{ fontSize: 12, color: 'var(--oq-text-2, #A7ADBA)', lineHeight: 1.5 }}>{t('consent.body')}</p>
          <div style={{ display: 'flex', gap: 12, marginTop: 8, flexWrap: 'wrap', fontSize: 12 }}>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked disabled readOnly /> {t('consent.necessary')}
            </label>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={custom.analytics} onChange={() => toggle('analytics')} /> {t('consent.analytics')}
            </label>
            <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={custom.marketing} onChange={() => toggle('marketing')} /> {t('consent.marketing')}
            </label>
          </div>
          <div style={{ display: 'flex', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
            <button className="oq-btn oq-btn-primary oq-btn-sm" onClick={() => persist(acceptAll())}>{t('consent.acceptAll')}</button>
            <button className="oq-btn oq-btn-secondary oq-btn-sm" onClick={() => persist(custom)}>{t('consent.save')}</button>
            <button className="oq-btn oq-btn-ghost oq-btn-sm" onClick={() => persist(rejectOptional())}>{t('consent.reject')}</button>
          </div>
        </div>
        <button
          onClick={() => persist(rejectOptional())}
          aria-label={t('consent.close')}
          style={{ background: 'transparent', border: 'none', color: 'var(--oq-text-3, #6C7280)', cursor: 'pointer' }}
        >
          <X size={16} />
        </button>
      </div>
    </div>
  )
}