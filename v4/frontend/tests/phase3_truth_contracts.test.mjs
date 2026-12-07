import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

const SRC_DIR = path.resolve('src')

test('App.jsx separates "/" homepage from "/app/" console mount', () => {
  const appSrc = fs.readFileSync(path.join(SRC_DIR, 'App.jsx'), 'utf8')
  assert.match(appSrc, /function ConsoleIndexRedirect\(\)/)
  assert.match(appSrc, /isConsoleMount\s*\?\s*\(\s*<ConsoleIndexRedirect \/>/)
  assert.match(appSrc, /href="\/"/)
})

test('LandingPage uses truthful GPU fields, capability matrix, canonical /app links, and real goal schema', () => {
  const lp = fs.readFileSync(path.join(SRC_DIR, 'pages', 'LandingPage.jsx'), 'utf8')
  assert.match(lp, /item\.gpu_model/)
  assert.match(lp, /item\.price_per_hr/)
  assert.match(lp, /Pricing unavailable/)
  assert.match(lp, /\/api\/v1\/pricing\/capabilities/)
  assert.match(lp, /consoleHref\('\/login'\)/)
  assert.match(lp, /consoleHref\('\/dashboard'\)/)
  assert.match(lp, /"raw_text":/)
  assert.match(lp, /"budget_usd":/)
  assert.match(lp, /support@orquanta\.com/)
  assert.doesNotMatch(lp, /your-orquanta-host/)
  assert.doesNotMatch(lp, /'Accelerator'/)

  const appSrc = fs.readFileSync(path.join(SRC_DIR, 'App.jsx'), 'utf8')
  assert.match(appSrc, /path="\/verify-email"/)
  const profSrc = fs.readFileSync(path.join(SRC_DIR, 'pages', 'ProfilePage.jsx'), 'utf8')
  assert.match(profSrc, /\/auth\/request-verification/)
  assert.match(profSrc, /Email Verified/)
})
