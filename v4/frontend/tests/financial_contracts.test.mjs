import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

const SRC_DIR = path.resolve('src')
const PAGES_DIR = path.join(SRC_DIR, 'pages')
const read = (p) => fs.readFileSync(p, 'utf8')

// Financial mandate: indicative FX is DISPLAY-ONLY and must never feed billing.

test('currency.js is explicitly display-only (static, indicative, non-live)', () => {
  const src = read(path.join(SRC_DIR, 'lib', 'currency.js'))
  assert.match(src, /INDICATIVE/, 'rates must be labelled indicative')
  assert.match(src, /NOT live|not live|display only/i, 'must state rates are not live / display only')
  assert.match(src, /stored in USD/i, 'must document that storage is USD')
})

test('indicative conversion is confined to display surfaces, never billing', () => {
  const files = fs.readdirSync(PAGES_DIR).filter((f) => f.endsWith('.jsx'))
  const importers = []
  for (const f of files) {
    const c = read(path.join(PAGES_DIR, f))
    if (/from ['"]\.\.\/lib\/currency/.test(c)) importers.push(f)
  }
  // Only ProfilePage (a display/preferences surface) may import the FX helpers.
  assert.deepEqual(importers, ['ProfilePage.jsx'],
    `indicative FX must be display-only; unexpected importers: ${importers}`)

  // BillingPage must charge in USD and never call the indicative converter.
  const billing = read(path.join(PAGES_DIR, 'BillingPage.jsx'))
  assert.doesNotMatch(billing, /convertFromUsd|INDICATIVE_RATES/,
    'BillingPage must not use indicative FX conversion')
})