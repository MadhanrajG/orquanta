import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

const SRC_DIR = path.resolve('src')
const PUB_DIR = path.resolve('public')

const read = (p) => fs.readFileSync(p, 'utf8')

test('OrQuantaLogo component uses the official emblem assets with contain + alt text', () => {
  const src = read(path.join(SRC_DIR, 'components', 'OrQuantaLogo.jsx'))
  assert.match(src, /brand\/orquanta-emblem\.png/)
  assert.match(src, /brand\/orquanta-emblem-dark\.png/)
  assert.match(src, /objectFit:\s*'contain'/)
  assert.match(src, /alt=\{emblemOnly \? 'OrQuanta' : 'OrQuanta emblem'\}/)
})

test('Official brand assets exist (both preserved original + new emblem, lockups, OG & icons)', () => {
  for (const rel of [
    'brand/orquanta-logo-original.jpg',
    'brand/orquanta-new-logo-source.jpg',
    'brand/orquanta-emblem.png',
    'brand/orquanta-emblem-dark.png',
    'brand/orquanta-logo.png',
    'brand/orquanta-logo-dark.png',
    'brand/orquanta-og.png',
    'favicon.ico',
    'favicon-32.png',
    'apple-touch-icon.png',
    'icon-192.png',
    'icon-512.png',
    'icon-maskable-192.png',
    'icon-maskable-512.png',
  ]) {
    assert.ok(fs.existsSync(path.join(PUB_DIR, rel)), `Missing asset: ${rel}`)
  }
})

test('AppShell sidebar, App login, LandingPage, and ForgotPasswordPage render OrQuantaLogo', () => {
  const shell = read(path.join(SRC_DIR, 'components', 'AppShell.jsx'))
  assert.match(shell, /import OrQuantaLogo from '\.\/OrQuantaLogo\.jsx'/)
  assert.match(shell, /<OrQuantaLogo/)

  const app = read(path.join(SRC_DIR, 'App.jsx'))
  assert.match(app, /import OrQuantaLogo from '\.\/components\/OrQuantaLogo\.jsx'/)

  const landing = read(path.join(SRC_DIR, 'pages', 'LandingPage.jsx'))
  assert.match(landing, /import OrQuantaLogo from '\.\.\/components\/OrQuantaLogo\.jsx'/)
  assert.match(landing, /<OrQuantaLogo/)
  // Crown must remain imported (regression guard)
  assert.match(landing, /Crown/)

  const fp = read(path.join(SRC_DIR, 'pages', 'ForgotPasswordPage.jsx'))
  assert.doesNotMatch(fp, /⚡|✓|○/)
  assert.match(fp, /OrQuantaLogo/)
})

test('index.html uses light theme-color, OG card, and drops emoji data-URI favicon', () => {
  const src = read(path.resolve('index.html'))
  assert.match(src, /name="theme-color"\s+content="#FFFFFF"/)
  assert.match(src, /orquanta-og\.png/)
  assert.doesNotMatch(src, /data:image\/svg\+xml/)
  assert.doesNotMatch(src, /⚡/)
})

test('manifest theme + background are light', () => {
  const m = JSON.parse(read(path.join(PUB_DIR, 'manifest.webmanifest')))
  assert.equal(m.theme_color, '#FFFFFF')
  assert.equal(m.background_color, '#FFFFFF')
})

test('Public landing_page.js fixes io.observe bug, hero-glow overflow, and white theme-color', () => {
  const lpJs = read(path.resolve('..', '..', 'landing_page.js'))
  assert.doesNotMatch(lpJs, /const io = \(s\) => new IntersectionObserver/)
  assert.match(lpJs, /width:min\(900px,100%\)/)
  assert.match(lpJs, /name="theme-color" content="#FFFFFF"/)
})
