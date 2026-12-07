import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { createTranslator, resolveLocale, formatCurrency } from '../src/i18n/core.js'

const LOCALES_DIR = path.resolve('src/i18n/locales')

function loadLocale(name) {
  return JSON.parse(fs.readFileSync(path.join(LOCALES_DIR, `${name}.json`), 'utf8'))
}

test('locale catalogs are valid JSON with identical key sets', () => {
  const en = loadLocale('en')
  const es = loadLocale('es')
  assert.ok(Object.keys(en).length >= 15, 'en catalog must have starter keys')
  const enKeys = Object.keys(en).sort()
  const esKeys = Object.keys(es).sort()
  assert.deepEqual(esKeys, enKeys, 'es must mirror en keys (no missing/extra)')
})

test('translator resolves locale, falls back, and interpolates', () => {
  const resources = { en: loadLocale('en'), es: loadLocale('es') }
  const tEs = createTranslator(resources, 'es', 'en')
  assert.equal(tEs('nav.jobs'), 'Trabajos')
  assert.equal(tEs('dashboard.welcome', { name: 'Ada' }), 'Bienvenido de nuevo, Ada')
  // Unknown key returns the key itself (fail-safe, never blank).
  assert.equal(tEs('does.not.exist'), 'does.not.exist')
  // Fallback to en when a key is missing in the active locale.
  const partial = { en: { only: 'yes' }, es: {} }
  assert.equal(createTranslator(partial, 'es', 'en')('only'), 'yes')
})

test('resolveLocale matches exact then base then first available', () => {
  const avail = ['en', 'es']
  assert.equal(resolveLocale('es-ES', avail), 'es')
  assert.equal(resolveLocale('fr', avail), 'en')
  assert.equal(resolveLocale(undefined, avail), 'en')
})

test('formatCurrency uses Intl and is locale-aware', () => {
  const usd = formatCurrency(1234.5, 'en-US', 'USD')
  assert.match(usd, /\$\s?1,234\.50/)
  const eur = formatCurrency(1234.5, 'de-DE', 'EUR')
  assert.match(eur, /1\.234,50/)
})