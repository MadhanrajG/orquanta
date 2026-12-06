import test from 'node:test'
import assert from 'node:assert/strict'
import { ConsentStore, normalizeConsent, hasConsent, acceptAll, rejectOptional, defaultConsent, STORAGE_KEY } from '../src/lib/consent.js'

function fakeStorage() {
  const m = new Map()
  return {
    getItem: (k) => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
    _map: m,
  }
}

test('default consent is necessary-only', () => {
  const c = defaultConsent()
  assert.equal(c.necessary, true)
  assert.equal(c.analytics, false)
  assert.equal(c.marketing, false)
})

test('normalizeConsent coerces safely and forces necessary on', () => {
  assert.deepEqual(normalizeConsent(null).analytics, false)
  const n = normalizeConsent({ analytics: true, marketing: 'yes' })
  assert.equal(n.necessary, true)
  assert.equal(n.analytics, true)
  assert.equal(n.marketing, false) // non-boolean coerced to false
})

test('hasConsent: necessary always true, optional gated', () => {
  const c = rejectOptional()
  assert.equal(hasConsent(c, 'necessary'), true)
  assert.equal(hasConsent(c, 'analytics'), false)
  const a = acceptAll()
  assert.equal(hasConsent(a, 'marketing'), true)
})

test('ConsentStore persists, reloads, and gates', () => {
  const s = new ConsentStore(fakeStorage())
  assert.equal(s.load(), null) // nothing saved yet
  assert.equal(s.has('analytics'), false)
  s.save(acceptAll())
  assert.equal(s.has('analytics'), true)
  assert.equal(s.has('marketing'), true)
  const reloaded = new ConsentStore(fakeStorage())
  // new store instance shares nothing; simulate persistence by reusing storage
  const storage = fakeStorage()
  const s2 = new ConsentStore(storage)
  s2.save(rejectOptional())
  const s3 = new ConsentStore(storage)
  const loaded = s3.load()
  assert.equal(loaded.analytics, false)
  assert.ok(loaded.ts) // timestamp set
  assert.equal(STORAGE_KEY, 'orquanta_consent')
})