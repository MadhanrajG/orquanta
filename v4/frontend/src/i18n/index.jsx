import { createContext, useContext, useEffect, useMemo, useState } from 'react'
import en from './locales/en.json'
import es from './locales/es.json'
import { createTranslator, resolveLocale, formatCurrency, formatNumber, formatDate } from './core.js'

const RESOURCES = { en, es }
const AVAILABLE = Object.keys(RESOURCES)
const FALLBACK = 'en'
const STORAGE_KEY = 'orquanta_locale'

const I18nContext = createContext(null)

function detectLocale() {
  try {
    const saved = localStorage.getItem(STORAGE_KEY)
    if (saved && AVAILABLE.includes(saved)) return saved
  } catch {}
  const nav = typeof navigator !== 'undefined' ? navigator.language : 'en'
  return resolveLocale(nav, AVAILABLE)
}

export function I18nProvider({ children }) {
  const [locale, setLocaleState] = useState(detectLocale)

  useEffect(() => {
    try { localStorage.setItem(STORAGE_KEY, locale) } catch {}
    if (typeof document !== 'undefined') document.documentElement.lang = locale
  }, [locale])

  const value = useMemo(() => {
    const t = createTranslator(RESOURCES, locale, FALLBACK)
    return {
      locale,
      locales: AVAILABLE,
      setLocale: (l) => setLocaleState(AVAILABLE.includes(l) ? l : FALLBACK),
      t,
      formatCurrency: (v, currency = 'USD') => formatCurrency(v, locale, currency),
      formatNumber: (v) => formatNumber(v, locale),
      formatDate: (v) => formatDate(v, locale),
    }
  }, [locale])

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>
}

export function useI18n() {
  const ctx = useContext(I18nContext)
  if (!ctx) throw new Error('useI18n must be used within I18nProvider')
  return ctx
}