// OrQuanta i18n core — dependency-free translation + Intl formatting.
// Pure JS (no JSX) so it is unit-testable under `node --test`.

// Resolve the best available locale from a navigator/BCP-47 language tag.
export function resolveLocale(lang, available) {
  if (!lang) return available[0]
  const lower = String(lang).toLowerCase()
  const exact = available.find((l) => l.toLowerCase() === lower)
  if (exact) return exact
  const base = lower.split('-')[0]
  return available.find((l) => l.toLowerCase().split('-')[0] === base) || available[0]
}

// Interpolate {var} placeholders. Missing vars are left as-is.
function interpolate(template, vars) {
  if (!vars) return template
  return template.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m))
}

// Build a translator with fallback chain: locale -> fallback -> key.
export function createTranslator(resources, locale, fallback = 'en') {
  const primary = resources[locale] || {}
  const fb = resources[fallback] || {}
  return function t(key, vars) {
    const raw = key in primary ? primary[key] : key in fb ? fb[key] : key
    return interpolate(raw, vars)
  }
}

export function formatCurrency(value, locale, currency = 'USD') {
  try {
    return new Intl.NumberFormat(locale, { style: 'currency', currency }).format(value)
  } catch {
    return `${currency} ${value}`
  }
}

export function formatNumber(value, locale) {
  try {
    return new Intl.NumberFormat(locale).format(value)
  } catch {
    return String(value)
  }
}

export function formatDate(value, locale) {
  try {
    return new Intl.DateTimeFormat(locale, { dateStyle: 'medium' }).format(value)
  } catch {
    return String(value)
  }
}