import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

const SRC_DIR = path.resolve('src')
const PAGES_DIR = path.join(SRC_DIR, 'pages')
const read = (p) => fs.readFileSync(p, 'utf8')

// ─── Accessibility contracts ────────────────────────────────────────────────

test('AppShell provides a skip-to-content link and a focusable main landmark', () => {
  const appSrc = read(path.join(SRC_DIR, 'App.jsx'))
  assert.match(appSrc, /className="oq-skip-link"/, 'must render a skip link')
  assert.match(appSrc, /href="#oq-main-content"/, 'skip link must target the main landmark')
  assert.match(appSrc, /<main[^>]*id="oq-main-content"/, 'main must carry the matching id')
  assert.match(appSrc, /tabIndex=\{-1\}/, 'main must be programmatically focusable')

  const theme = read(path.join(SRC_DIR, 'theme.css'))
  assert.match(theme, /\.oq-skip-link\s*\{/, 'skip link styles must exist')
  assert.match(theme, /\.oq-skip-link:focus\s*\{[^}]*top:/s, 'skip link must reveal on focus')
})

test('Shared UI primitives expose accessible roles and labels', () => {
  const ui = read(path.join(SRC_DIR, 'components', 'ui.jsx'))
  assert.match(ui, /role="dialog"/, 'Dialog must declare role=dialog')
  assert.match(ui, /aria-modal="true"/, 'Dialog must declare aria-modal')
  assert.match(ui, /aria-label=/, 'Dialog/close control must be labelled')
  assert.match(ui, /role="tablist"/, 'Tabs must declare role=tablist')
  assert.match(ui, /role="tab"/, 'Tabs must declare role=tab')
  assert.match(ui, /aria-selected=\{active\}/, 'Tabs must expose aria-selected')

  const theme = read(path.join(SRC_DIR, 'theme.css'))
  assert.match(theme, /:focus-visible/, 'theme must define a visible focus ring')
  assert.match(theme, /prefers-reduced-motion/, 'theme must honour reduced-motion')
})

test('Mobile navigation toggle is labelled for assistive tech', () => {
  const shell = read(path.join(SRC_DIR, 'components', 'AppShell.jsx'))
  assert.match(shell, /aria-label="Open navigation"/, 'hamburger must have an aria-label')
})

// ─── GPU workload visibility contracts ──────────────────────────────────────

test('GpuCloudPage labels every control and is honest about mock mode', () => {
  const src = read(path.join(PAGES_DIR, 'GpuCloudPage.jsx'))
  // Each <label htmlFor="x"> must have a matching id="x" on a control.
  const labels = [...src.matchAll(/htmlFor="([^"]+)"/g)].map((m) => m[1])
  assert.ok(labels.length >= 4, `expected several labelled controls, got ${labels.length}`)
  for (const id of labels) {
    assert.ok(new RegExp(`id="${id}"`).test(src), `label htmlFor="${id}" has no matching control id`)
  }
  // Honesty: simulated mode is disclosed, not silently faked.
  assert.match(src, /USE_REAL_PROVIDERS=false/, 'must disclose simulated execution mode')
})

test('GPU / observability surfaces real telemetry, not fabricated metrics', () => {
  const dash = read(path.join(PAGES_DIR, 'Dashboard.jsx'))
  assert.match(dash, /telemetryHistory/, 'Dashboard must bind to observed telemetry history')

  const observe = read(path.join(PAGES_DIR, 'ObservabilityCentrePage.jsx'))
  assert.match(observe, /\/api\/v1\/observability\//, 'Observability must use the real API')
  for (const tag of ['isReal', 'isHeuristic', 'isEstimated', 'isDemo']) {
    assert.ok(observe.includes(tag), `data-quality badge must support ${tag}`)
  }
})