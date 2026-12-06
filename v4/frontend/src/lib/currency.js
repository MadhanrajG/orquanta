// OrQuanta currency core — pure, testable. Costs are stored in USD (Decimal on
// the server); this module only formats/indicatively converts for display.
// Rates are STATIC and INDICATIVE (no live feed) — the UI must label them as such.

export const USD = 'USD'

// Indicative FX: 1 USD = <rate> <currency>. NOT live; for display only.
export const INDICATIVE_RATES = {
  USD: 1,
  EUR: 0.92,
  GBP: 0.79,
  JPY: 150.5,
  INR: 83.2,
  BRL: 5.05,
  SGD: 1.34,
}

export const CURRENCIES = Object.keys(INDICATIVE_RATES)

// Map a BCP-47 locale to a sensible default display currency.
export function currencyForLocale(locale) {
  const l = String(locale || 'en').toLowerCase()
  if (l.startsWith('en-gb')) return 'GBP'
  if (l.startsWith('en-in')) return 'INR'
  if (l.startsWith('en-sg')) return 'SGD'
  if (l.startsWith('en')) return 'USD'
  if (l.startsWith('es')) return 'EUR'
  if (l.startsWith('de') || l.startsWith('fr') || l.startsWith('it')) return 'EUR'
  if (l.startsWith('ja')) return 'JPY'
  if (l.startsWith('hi')) return 'INR'
  if (l.startsWith('pt') || l.startsWith('br')) return 'BRL'
  if (l.startsWith('zh')) return 'SGD'
  return 'USD'
}

// Convert a USD amount to the target currency using the indicative table.
export function convertFromUsd(amountUsd, currency) {
  const rate = INDICATIVE_RATES[currency]
  if (!rate || typeof amountUsd !== 'number' || Number.isNaN(amountUsd)) return amountUsd
  return amountUsd * rate
}

export function formatPrice(amountUsd, locale, currency) {
  const code = currency || currencyForLocale(locale)
  const converted = convertFromUsd(amountUsd, code)
  try {
    return new Intl.NumberFormat(locale, { style: 'currency', currency: code }).format(converted)
  } catch {
    return `${code} ${converted}`
  }
}