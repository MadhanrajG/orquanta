// OrQuanta consent core — pure, storage-injectable (unit-testable under node --test).
// Categories: "necessary" is always on; "analytics" and "marketing" are optional.

export const CATEGORIES = ['necessary', 'analytics', 'marketing']
export const STORAGE_KEY = 'orquanta_consent'

export function defaultConsent() {
  return { necessary: true, analytics: false, marketing: false, ts: null, version: 1 }
}

// Coerce arbitrary parsed JSON into a valid consent object (fail-safe).
export function normalizeConsent(raw) {
  const base = defaultConsent()
  if (!raw || typeof raw !== 'object') return base
  return {
    necessary: true,
    analytics: raw.analytics === true,
    marketing: raw.marketing === true,
    ts: typeof raw.ts === 'string' ? raw.ts : null,
    version: 1,
  }
}

export function hasConsent(consent, category) {
  if (category === 'necessary') return true
  return normalizeConsent(consent)[category] === true
}

export function acceptAll() {
  return { necessary: true, analytics: true, marketing: true, ts: new Date().toISOString(), version: 1 }
}

export function rejectOptional() {
  return { necessary: true, analytics: false, marketing: false, ts: new Date().toISOString(), version: 1 }
}

// Storage-backed store. `storage` must implement getItem/setItem (localStorage-like).
export class ConsentStore {
  constructor(storage) {
    this.storage = storage
  }

  load() {
    try {
      const raw = this.storage.getItem(STORAGE_KEY)
      return raw ? normalizeConsent(JSON.parse(raw)) : null
    } catch {
      return null
    }
  }

  save(consent) {
    const normalized = normalizeConsent(consent)
    try {
      this.storage.setItem(STORAGE_KEY, JSON.stringify(normalized))
    } catch {}
    return normalized
  }

  has(category) {
    const c = this.load()
    return c ? hasConsent(c, category) : false
  }
}