import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

const SRC_DIR = path.resolve('src')
const PAGES_DIR = path.join(SRC_DIR, 'pages')

test('All sidebar routes in AppShell resolve in App.jsx', () => {
  const appSrc = fs.readFileSync(path.join(SRC_DIR, 'App.jsx'), 'utf8')
  const shellSrc = fs.readFileSync(path.join(SRC_DIR, 'components', 'AppShell.jsx'), 'utf8')

  const definedRoutes = new Set(
    [...appSrc.matchAll(/<Route\s+path="([^"]+)"/g)].map((m) => m[1])
  )
  assert.ok(definedRoutes.has('/'), 'Root dashboard route must exist')
  assert.ok(definedRoutes.has('/playground'), 'Playground route must exist')
  assert.ok(definedRoutes.has('/billing'), 'Billing route must exist')
  assert.ok(definedRoutes.has('/admin'), 'Admin route must exist')

  const navTargets = [...shellSrc.matchAll(/(?:to|to2):\s*'([^']+)'/g)].map((m) => m[1])
  for (const route of navTargets) {
    if (route === '/security' || route === '/governance') continue // aliased via to2
    assert.ok(definedRoutes.has(route), `Sidebar target "${route}" missing from App.jsx <Routes>`)
  }
})

test('BillingPage fails closed when Stripe gateway is unconfigured', () => {
  const billingSrc = fs.readFileSync(path.join(PAGES_DIR, 'BillingPage.jsx'), 'utf8')
  assert.match(billingSrc, /Billing Not Configured/)
  assert.match(billingSrc, /disabled=\{[^}]*!stripeReady/)
})

test('PlaygroundPage & CodeStudioPage distinguish non-generative models cleanly', () => {
  const playgroundSrc = fs.readFileSync(path.join(PAGES_DIR, 'PlaygroundPage.jsx'), 'utf8')
  assert.match(playgroundSrc, /chat_generation_capable/)
  assert.match(playgroundSrc, /\/api\/v1\/conversations/)
  assert.match(playgroundSrc, /\/api\/v1\/messages/)
  assert.match(playgroundSrc, /Non-generative model selected/)

  const codeSrc = fs.readFileSync(path.join(PAGES_DIR, 'CodeStudioPage.jsx'), 'utf8')
  assert.match(codeSrc, /chat_generation_capable/)
  assert.match(codeSrc, /task !== 'embeddings'/)
})

test('Workspace SSE streaming captures provider metadata dynamically and imports LogOut', () => {
  const wsSrc = fs.readFileSync(path.join(PAGES_DIR, 'Workspace.jsx'), 'utf8')
  assert.match(wsSrc, /streamMeta/)
  assert.match(wsSrc, /\bLogOut\b.*lucide-react|lucide-react.*\bLogOut\b/s)
  assert.doesNotMatch(wsSrc, /provider:\s*inferenceMode === 'real'\s*\?\s*'groq'\s*:\s*'mock'/)
})

test('No hardcoded localhost API URLs in production pages', () => {
  const files = fs.readdirSync(PAGES_DIR).filter((f) => f.endsWith('.jsx'))
  assert.ok(files.length >= 25, `Expected >=25 page modules, got ${files.length}`)
  for (const file of files) {
    const content = fs.readFileSync(path.join(PAGES_DIR, file), 'utf8')
    assert.doesNotMatch(content, /http:\/\/localhost:\d+/, `${file} must not hardcode localhost API URL`)
  }
})

test('CommandPalette renders proper directional and Enter keycap hints', () => {
  const cpSrc = fs.readFileSync(path.join(SRC_DIR, 'components', 'CommandPalette.jsx'), 'utf8')
  assert.match(cpSrc, /cmd\.shortcut\.split\(' '\)/)
  assert.match(cpSrc, /<Kbd>Enter<\/Kbd>/)
})

test('Amazon Ergo 1.0 integration wired into Model Hub, Provider Keys, and Agent Studio', () => {
  const mhSrc = fs.readFileSync(path.join(PAGES_DIR, 'ModelHubPage.jsx'), 'utf8')
  assert.match(mhSrc, /\/api\/v1\/models\/ergo\/status/)
  assert.match(mhSrc, /global\.amazon\.ergo-1\.0/)

  const pkSrc = fs.readFileSync(path.join(PAGES_DIR, 'ProviderKeysPage.jsx'), 'utf8')
  assert.match(pkSrc, /bedrock/)
  assert.match(pkSrc, /ergo_self_hosted/)

  const studioSrc = fs.readFileSync(path.join(SRC_DIR, 'components', 'ErgoStudioPanel.jsx'), 'utf8')
  assert.match(studioSrc, /\/api\/v1\/agents\/ergo\/execute/)
  assert.match(studioSrc, /amazon-ergo-1\.0/)
})

test('ModelHubPage Deploy CTA routes to /deploy wizard without Phase 3F placeholder', () => {
  const mhSrc = fs.readFileSync(path.join(PAGES_DIR, 'ModelHubPage.jsx'), 'utf8')
  assert.match(mhSrc, /navigate\(`\/deploy\?model=\$\{encodeURIComponent\(modelId\)\}`\)/)
  assert.doesNotMatch(mhSrc, /coming in Phase 3F/)
})

test('LivePricing and GpuCloudPage distinguish live vs reference pricing and AdminPage renders ok status', () => {
  const pricingSrc = fs.readFileSync(path.join(PAGES_DIR, 'LivePricing.jsx'), 'utf8')
  assert.match(pricingSrc, /is_live === false/)
  assert.match(pricingSrc, /reference_only/)
  assert.match(pricingSrc, /Unconfigured \(Ref\)/)

  const gpuSrc = fs.readFileSync(path.join(PAGES_DIR, 'GpuCloudPage.jsx'), 'utf8')
  assert.match(gpuSrc, /Reference GPU Catalog Rates/)
  assert.match(gpuSrc, /l\.is_live === false \? 'Reference' : 'Live'/)

  const adminSrc = fs.readFileSync(path.join(PAGES_DIR, 'AdminPage.jsx'), 'utf8')
  assert.match(adminSrc, /st === 'ok' \|\| st === 'healthy'/)
})

test('Refactored screens use the shared design system (ui.jsx) and light-first default', () => {
  const appSrc = fs.readFileSync(path.join(SRC_DIR, 'App.jsx'), 'utf8')
  // Light-first: authenticated shell defaults to light (dark mode is optional/future).
  assert.match(appSrc, /const isDark = false/, 'App shell must default to light-first (isDark = false)')
  for (const page of ['Dashboard.jsx', 'JobManager.jsx', 'MarketplacePage.jsx', 'AgentMonitor.jsx', 'AuditLog.jsx', 'CostAnalytics.jsx']) {
    const src = fs.readFileSync(path.join(PAGES_DIR, page), 'utf8')
    assert.match(src, /from '\.\.\/components\/ui\.jsx'/, `${page} must import shared ui.jsx primitives`)
  }
})

test('No fabricated savings metrics or emojis in BillingPage', () => {
  const src = fs.readFileSync(path.join(PAGES_DIR, 'BillingPage.jsx'), 'utf8')
  assert.doesNotMatch(src, /Average GPU savings|Idle compute eliminated|ROI at/)
  assert.doesNotMatch(src, /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u)
})

test('DeploymentWizard uses real APIs and never fakes success', () => {
  const src = fs.readFileSync(path.join(PAGES_DIR, 'DeploymentWizardPage.jsx'), 'utf8')
  // Real backend contract endpoints
  assert.match(src, /\/api\/v1\/wizard\/sessions/)
  assert.match(src, /\/api\/v1\/deployments\/\$\{session\.deployment_id\}/)
  assert.match(src, /check-compatibility/)
  // Honest states: demo/mock banner + ready only on real status
  assert.match(src, /Demo mode/)
  assert.match(src, /deployment\?\.status === 'ready'/)
  assert.match(src, /is_real/)
  // No hardcoded "success" that bypasses backend status
  assert.doesNotMatch(src, /deployment (successful|complete)!/i)
})

test('ObservabilityCentre labels data quality honestly and uses real APIs', () => {
  const src = fs.readFileSync(path.join(PAGES_DIR, 'ObservabilityCentrePage.jsx'), 'utf8')
  assert.match(src, /function DataQualityBadge/)
  assert.match(src, /function DisclaimerBox/)
  assert.match(src, /\/api\/v1\/observability\//)
  // Honest labels present
  for (const label of ['isReal', 'isHeuristic', 'isEstimated', 'isDemo']) {
    assert.ok(src.includes(label), `DataQualityBadge must support ${label}`)
  }
})

test('PWA manifest is valid and installable', () => {
  const manifest = JSON.parse(fs.readFileSync(path.resolve('public', 'manifest.webmanifest'), 'utf8'))
  assert.equal(manifest.display, 'standalone')
  assert.equal(manifest.start_url, '/app/')
  assert.equal(manifest.scope, '/app/')
  assert.ok(manifest.name && manifest.short_name, 'manifest must have name and short_name')
  assert.match(manifest.theme_color, /^#[0-9A-Fa-f]{6}$/)
  const icons = manifest.icons || []
  assert.ok(icons.some((i) => i.sizes === '192x192'), 'must include a 192x192 icon')
  assert.ok(icons.some((i) => i.sizes === '512x512'), 'must include a 512x512 icon')
  assert.ok(icons.some((i) => /maskable/.test(i.purpose || '')), 'must include a maskable icon')
  for (const icon of icons) {
    assert.ok(fs.existsSync(path.resolve('public', icon.src.replace(/^\//, ''))), `icon ${icon.src} must exist in public/`)
  }
})

test('index.html links the manifest, theme-color, and apple touch icon', () => {
  const html = fs.readFileSync(path.resolve('index.html'), 'utf8')
  assert.match(html, /rel="manifest"/)
  assert.match(html, /name="theme-color"/)
  assert.match(html, /rel="apple-touch-icon"/)
  assert.match(html, /viewport-fit=cover/, 'viewport must opt into safe-area insets')
})

test('Service worker exists and the app registers it with offline + update handling', () => {
  const sw = fs.readFileSync(path.resolve('public', 'sw.js'), 'utf8')
  assert.match(sw, /addEventListener\('install'/)
  assert.match(sw, /addEventListener\('fetch'/)
  assert.match(sw, /SKIP_WAITING/, 'SW must support skipWaiting for updates')

  const pwa = fs.readFileSync(path.join(SRC_DIR, 'components', 'PwaLayer.jsx'), 'utf8')
  assert.match(pwa, /serviceWorker[\s\S]*?\.register\(/, 'PwaLayer must register the service worker')
  assert.match(pwa, /navigator\.onLine|offline/, 'PwaLayer must surface offline state')
  assert.match(pwa, /updatefound|SKIP_WAITING/, 'PwaLayer must surface available updates')
})

test('Device notifications are opt-in and honest (local only, no remote push)', () => {
  const notify = fs.readFileSync(path.join(SRC_DIR, 'lib', 'notify.js'), 'utf8')
  assert.match(notify, /Notification\.requestPermission/, 'must request permission explicitly')
  assert.match(notify, /Notification\.permission !== 'granted'/, 'must gate on granted permission')
  assert.match(notify, /orquanta_device_notifications/, 'must persist opt-in state')
  // No remote push subscription (no VAPID / pushManager.subscribe) — local only.
  assert.doesNotMatch(notify, /pushManager|VAPID|applicationServerKey/, 'must not claim remote push')
})

test('Cloudflare Worker strips Render loading interstitials, supports CORS allowlist, and redirects SPA shortcuts', () => {
  const workerSrc = fs.readFileSync(path.resolve('..', '..', 'worker.js'), 'utf8')
  assert.match(workerSrc, /isRenderInterstitial/, 'worker must detect Render cold-start/loading HTML')
  assert.match(workerSrc, /orquantaWarmingResponse/, 'worker must return OrQuanta JSON/HTML instead of Render branding')
  assert.match(workerSrc, /corsHeadersFor/, 'worker must compute origin-aware CORS headers')
  assert.match(workerSrc, /https:\/\/orquanta-app\.pages\.dev/, 'worker CORS allowlist must include Cloudflare Pages origin')
  assert.match(workerSrc, /SPA_SHORTCUT_ROUTES/, 'worker must redirect /login, /dashboard, etc. to /app/*')
})

test('App.jsx handles slow backend wakeups, detail errors, and full-path Home/OAuth links', () => {
  const appSrc = fs.readFileSync(path.join(SRC_DIR, 'App.jsx'), 'utf8')
  assert.match(appSrc, /AbortSignal\.timeout\(30000\)/, 'auth requests should tolerate cold-start wakeups cleanly')
  assert.match(appSrc, /err\.detail \|\| err\.error/, 'login should surface FastAPI detail errors')
  assert.match(appSrc, /href=\{`\$\{API\}\/auth\/google\/login`\}/, 'Google OAuth link should target configured API origin')
  assert.match(appSrc, /<a href="\/"[^>]*>\s*Home\s*<\/a>/, 'Home link on LoginPage should exit /app to /')
})

test('PlatformHome avoids dangerouslySetInnerHTML and CommandPalette routes directly to /dashboard', () => {
  const ph = fs.readFileSync(path.join(SRC_DIR, 'pages', 'PlatformHome.jsx'), 'utf8')
  assert.doesNotMatch(ph, /dangerouslySetInnerHTML/, 'PlatformHome must not use dangerouslySetInnerHTML')

  const cp = fs.readFileSync(path.join(SRC_DIR, 'components', 'CommandPalette.jsx'), 'utf8')
  assert.match(cp, /action:\s*'nav:\/\/dashboard'/, 'Dashboard command must route directly to /dashboard')
  assert.match(cp, /aria-label="Search commands, pages, actions"/, 'CommandPalette search input needs aria-label')
})

test('Auth UX enforces password toggle, confirm password, error normalization, resend verification, and logout revocation', () => {
  const appSrc = fs.readFileSync(path.join(SRC_DIR, 'App.jsx'), 'utf8')
  assert.match(appSrc, /aria-label=\{showPassword \? 'Hide password' : 'Show password'\}/, 'Login form must provide accessible password visibility toggle')
  assert.match(appSrc, /id="auth-confirm-password"/, 'Registration form must provide confirm password input')
  assert.match(appSrc, /extractApiError/, 'Auth UI must format Pydantic/FastAPI error arrays safely')
  assert.match(appSrc, /\/auth\/logout/, 'logout() must revoke session server-side via /auth/logout')
  assert.match(appSrc, /path="\/resend-verification"/, 'App routes must expose /resend-verification')
  assert.match(appSrc, /path="\/reset-password"/, 'App routes must expose /reset-password')

  const workerSrc = fs.readFileSync(path.resolve('..', '..', 'worker.js'), 'utf8')
  assert.match(workerSrc, /Access-Control-Allow-Credentials/, 'Worker CORS must support credentialed cookie/OAuth requests on allow-listed origins')
  assert.match(workerSrc, /"\/reset-password"/, 'Worker shortcut routes must redirect /reset-password to /app/reset-password')
})

test('CommandPalette normalizes nav:// paths and white-first console pages maintain readable contrast', () => {
  const cp = fs.readFileSync(path.join(SRC_DIR, 'components', 'CommandPalette.jsx'), 'utf8')
  assert.match(cp, /onNavigate\(raw \? `\/\$\{raw\}` : '\/'\)/, 'CommandPalette must prefix nav:// targets with leading slash')

  for (const page of ['BillingPage.jsx', 'DeploymentWizardPage.jsx', 'ModelHubPage.jsx', 'WebhooksPage.jsx']) {
    const src = fs.readFileSync(path.join(SRC_DIR, 'pages', page), 'utf8')
    assert.doesNotMatch(src, /color:\s*['"]#(f1f5f9|F1F5F9|e2e8f0|E2E8F0|cbd5e1|CBD5E1)['"]/, `${page} must not use near-white text colors on white-first canvas`)
  }
  const wiz = fs.readFileSync(path.join(SRC_DIR, 'pages', 'DeploymentWizardPage.jsx'), 'utf8')
  assert.doesNotMatch(wiz, />Phase 3F</, 'DeploymentWizardPage must not render internal phase labels in JSX')
})
