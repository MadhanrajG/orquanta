import test from 'node:test'
import assert from 'node:assert/strict'
import { currencyForLocale, convertFromUsd, formatPrice, INDICATIVE_RATES, CURRENCIES } from '../src/lib/currency.js'

test('currencyForLocale maps BCP-47 to a default currency', () => {
  assert.equal(currencyForLocale('en-US'), 'USD')
  assert.equal(currencyForLocale('es-ES'), 'EUR')
  assert.equal(currencyForLocale('de-DE'), 'EUR')
  assert.equal(currencyForLocale('en-GB'), 'GBP')
  assert.equal(currencyForLocale('ja-JP'), 'JPY')
  assert.equal(currencyForLocale('pt-BR'), 'BRL')
  assert.equal(currencyForLocale(undefined), 'USD')
})

test('convertFromUsd uses the indicative table and is safe on bad input', () => {
  assert.equal(convertFromUsd(10, 'USD'), 10)
  assert.ok(Math.abs(convertFromUsd(10, 'EUR') - 9.2) < 1e-9)
  assert.ok(Math.abs(convertFromUsd(1, 'JPY') - 150.5) < 1e-9)
  // Unknown currency / bad amount returns the input unchanged.
  assert.equal(convertFromUsd(10, 'XXX'), 10)
  assert.equal(convertFromUsd(NaN, 'EUR') !== convertFromUsd(NaN, 'EUR'), true) // NaN stays NaN
})

test('formatPrice renders locale-aware currency strings', () => {
  assert.match(formatPrice(100, 'en-US', 'USD'), /\$\s?100\.00/)
  assert.match(formatPrice(100, 'de-DE', 'EUR'), /92,00/)
  assert.match(formatPrice(100, 'ja-JP', 'JPY'), /15.050/)
})

test('every currency has a positive indicative rate', () => {
  for (const c of CURRENCIES) {
    assert.ok(INDICATIVE_RATES[c] > 0, `${c} must have a positive rate`)
  }
})