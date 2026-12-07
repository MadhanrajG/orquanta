import { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity, ArrowRight, Bot, CheckCircle2, ChevronDown, Cloud, Code2,
  Copy, Check, Cpu, Crown, Database, GitBranch, Globe, KeyRound, Layers,
  Lock, Menu, Network, ShieldCheck, Server, Sparkles, Terminal, Workflow, X, Zap
} from 'lucide-react'
import OrQuantaLogo from '../components/OrQuantaLogo.jsx'
import { API } from '../api.js'
import './landing.css'

const EarthGlobe3D = lazy(() => import('../components/EarthGlobe3D.jsx'))

const APP_BASE = '/app'
const consoleHref = (route) => `${APP_BASE}${route.startsWith('/') ? route : `/${route}`}`

function getConfiguredBaseUrl() {
  if (API) return API.replace(/\/+$/, '')
  if (typeof window !== 'undefined' && window.location?.origin) {
    return window.location.origin.replace(/\/+$/, '')
  }
  return 'https://orquanta.com'
}

function buildCodeSnippets(baseUrl) {
  return {
    python: `import os
from openai import OpenAI

# Set ORQUANTA_BASE_URL (e.g. "${baseUrl}") and ORQUANTA_API_KEY
client = OpenAI(
    base_url=f"{os.environ.get('ORQUANTA_BASE_URL', '${baseUrl}').rstrip('/')}/v1",
    api_key=os.environ["ORQUANTA_API_KEY"],
)

try:
    stream = client.chat.completions.create(
        model="llama-3.1-8b-groq",
        messages=[{"role": "user", "content": "Summarize multi-region GPU routing."}],
        stream=True,
    )
    for chunk in stream:
        delta = chunk.choices[0].delta.content
        if delta:
            print(delta, end="")
except Exception as exc:
    print(f"Inference error: {exc}")`,
    curl: `export ORQUANTA_BASE_URL="\${ORQUANTA_BASE_URL:-${baseUrl}}"
curl -N "\${ORQUANTA_BASE_URL}/v1/chat/completions" \\
  -H "Authorization: Bearer \${ORQUANTA_API_KEY}" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "llama-3.1-8b-groq",
    "messages": [{"role": "user", "content": "Explain Safety Governor limits."}],
    "stream": true
  }'`,
    keys: `export ORQUANTA_BASE_URL="\${ORQUANTA_BASE_URL:-${baseUrl}}"
# 1. Create a scoped API key (returns key once; requires user JWT)
curl -X POST "\${ORQUANTA_BASE_URL}/api/v1/api-keys" \\
  -H "Authorization: Bearer \${ORQUANTA_JWT}" \\
  -H "Content-Type: application/json" \\
  -d '{"name": "ci-runner", "scopes": ["read", "inference"]}'

# 2. Inspect models + live credential availability
curl "\${ORQUANTA_BASE_URL}/v1/models"`,
    agent: `export ORQUANTA_BASE_URL="\${ORQUANTA_BASE_URL:-${baseUrl}}"
curl -X POST "\${ORQUANTA_BASE_URL}/api/v1/goals" \\
  -H "Authorization: Bearer \${ORQUANTA_JWT}" \\
  -H "Content-Type: application/json" \\
  -d '{
    "raw_text": "Run QLoRA fine-tuning on 1x A100 under $3/hr budget",
    "budget_usd": 12.0,
    "priority": 0.7
  }'`,
  }
}

/* ---- Top Navigation Mega-Menu Data (all routes/anchors strictly valid) --- */
const MEGA_MENUS = {
  Platform: [
    {
      title: 'Infrastructure Overview',
      desc: 'Unified compute, inference, orchestration, and governance plane.',
      href: '#platform-overview',
      icon: Layers,
    },
    {
      title: 'Multi-Cloud GPU Fabric',
      desc: 'Unified scheduling across RunPod, Lambda, CoreWeave, AWS, GCP & Azure.',
      href: '#gpu-cloud',
      icon: Cpu,
    },
    {
      title: 'OpenAI-Compatible Gateway',
      desc: 'Serve & stream open foundation models via /v1/chat/completions.',
      href: '#ai-models',
      icon: Sparkles,
    },
    {
      title: 'Agentic Orchestration',
      desc: 'Scheduler, Cost Optimizer, Healing & Safety Governor loops.',
      href: '#agentic-platform',
      icon: Bot,
    },
  ],
  Products: [
    {
      title: 'GPU Cloud Marketplace',
      desc: 'Compare provider pricing and dispatch containerized workloads.',
      to: '/gpu',
      icon: Server,
    },
    {
      title: 'AI Model Hub & Playground',
      desc: 'Test prompts with SSE streaming and Amazon Ergo 1.0 runtime.',
      to: '/playground',
      icon: Terminal,
    },
    {
      title: 'Autonomous Job Engine',
      desc: 'Goal-driven compute lifecycle backed by PostgreSQL, Redis & Celery.',
      to: '/jobs',
      icon: Workflow,
    },
    {
      title: 'Observability & Cost Analytics',
      desc: 'Track GPU-hour spend, daily safety limits, and audit logs.',
      to: '/observe',
      icon: Activity,
    },
  ],
  Solutions: [
    {
      title: 'Model Training & Fine-Tuning',
      desc: 'Route high-VRAM workloads across multi-provider GPU clusters.',
      href: '#solutions',
      icon: Cpu,
    },
    {
      title: 'Unified Inference Routing',
      desc: 'Provider-agnostic /v1 endpoints with tenant audit attribution.',
      href: '#solutions',
      icon: Network,
    },
    {
      title: 'Governed Enterprise AI',
      desc: 'RBAC, tenant-scoped HMAC audit logs, and BYOK encrypted storage.',
      href: '#security',
      icon: ShieldCheck,
    },
  ],
  Developers: [
    {
      title: 'API & SDK Quickstart',
      desc: 'Integrate using Python, OpenAI SDK compatibility, or cURL.',
      href: '#developers',
      icon: Code2,
    },
    {
      title: 'API Keys & Provider BYOK',
      desc: 'Manage scoped API tokens and encrypted cloud credentials.',
      to: '/api-keys',
      icon: KeyRound,
    },
    {
      title: 'System Health (/api/health)',
      desc: 'Inspect live backend health across database, Redis, Celery, and providers.',
      href: '/api/health',
      external: true,
      icon: Activity,
    },
    {
      title: 'Interactive API Docs',
      desc: 'OpenAPI specification served directly from the OrQuanta API.',
      href: '/docs',
      external: true,
      icon: Database,
    },
  ],
  Resources: [
    {
      title: 'Architecture Principles',
      desc: 'How compute discovery, inference, and Safety Governor connect.',
      href: '#platform-overview',
      icon: GitBranch,
    },
    {
      title: 'Security Architecture',
      desc: 'JWT revocation, password recovery, and cryptographic audit integrity.',
      href: '#security',
      icon: Lock,
    },
    {
      title: 'Console Help Center',
      desc: 'Guided workflows and troubleshooting inside the workspace.',
      to: '/help',
      icon: Globe,
    },
  ],
  Company: [
    {
      title: 'Platform Vision',
      desc: 'Building the intelligence infrastructure for enterprise AI operations.',
      href: '#platform-overview',
      icon: Crown,
    },
    {
      title: 'Trust & Safety Governor',
      desc: 'Policy-enforced spend caps, emergency stop, and transparent status.',
      href: '#security',
      icon: ShieldCheck,
    },
    {
      title: 'Get Access',
      desc: 'Sign in or create an account to open the control console.',
      to: '/login',
      icon: ArrowRight,
    },
  ],
}

const FOOTER_COLUMNS = [
  {
    heading: 'Platform',
    links: [
      { label: 'Infrastructure Overview', href: '#platform-overview' },
      { label: 'GPU Cloud', href: '#gpu-cloud' },
      { label: 'AI Model Hub', href: '#ai-models' },
      { label: 'Agentic Platform', href: '#agentic-platform' },
    ],
  },
  {
    heading: 'Developers',
    links: [
      { label: 'SDK & API Quickstart', href: '#developers' },
      { label: 'API Reference (OpenAPI)', href: '/docs', external: true },
      { label: 'System Health', href: '/api/health', external: true },
      { label: 'Console Login', to: '/login' },
    ],
  },
  {
    heading: 'Governance',
    links: [
      { label: 'Security Controls', href: '#security' },
      { label: 'Trust & Safety Governor', href: '#agentic-platform' },
      { label: 'Audit Logs', to: '/audit' },
      { label: 'Password Recovery', to: '/forgot-password' },
    ],
  },
  {
    heading: 'Solutions',
    links: [
      { label: 'Training & Fine-Tuning', href: '#solutions' },
      { label: 'Production Inference', href: '#solutions' },
      { label: 'Enterprise Governance', href: '#solutions' },
      { label: 'Open Console', to: '/dashboard' },
    ],
  },
]

export default function LandingPage() {
  const [scrolled, setScrolled] = useState(false)
  const [openMenu, setOpenMenu] = useState(null)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [activeTab, setActiveTab] = useState('python')
  const [copied, setCopied] = useState(false)
  const codeSnippets = buildCodeSnippets(getConfiguredBaseUrl())

  // Honest dynamic data from public backend endpoints (never fabricates fake live states)
  const [gpuCatalog, setGpuCatalog] = useState({
    items: [],
    loading: true,
    error: false,
    mode: 'loading',
    updatedAt: null,
    isStale: false,
  })
  const [providerMatrix, setProviderMatrix] = useState({ providers: [], loading: true, error: false })
  const [modelCatalog, setModelCatalog] = useState({
    items: [],
    summary: null,
    loading: true,
    error: false,
  })

  const navRef = useRef(null)

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12)
    window.addEventListener('scroll', onScroll, { passive: true })
    return () => window.removeEventListener('scroll', onScroll)
  }, [])

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setOpenMenu(null)
        setMobileOpen(false)
      }
    }
    const onOutside = (e) => {
      if (navRef.current && !navRef.current.contains(e.target)) {
        setOpenMenu(null)
      }
    }
    window.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onOutside)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onOutside)
    }
  }, [])

  useEffect(() => {
    let active = true
    fetch(`${API}/api/v1/pricing`, { signal: AbortSignal.timeout(5000) })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('unavailable'))))
      .then((data) => {
        if (!active) return
        const listings = Array.isArray(data?.listings) ? data.listings.slice(0, 6) : []
        const hasLive = Boolean(data?.has_live_pricing) && listings.some((x) => x.is_live === true)
        setGpuCatalog({
          items: listings,
          loading: false,
          error: false,
          mode: listings.length === 0 ? 'empty' : hasLive ? 'live' : 'reference',
          updatedAt: data?.updated_at || null,
          isStale: Boolean(data?.is_stale),
        })
      })
      .catch(() => {
        if (active) {
          setGpuCatalog({
            items: [],
            loading: false,
            error: true,
            mode: 'unavailable',
            updatedAt: null,
            isStale: false,
          })
        }
      })

    fetch(`${API}/api/v1/pricing/capabilities`, { signal: AbortSignal.timeout(5000) })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('unavailable'))))
      .then((data) => {
        if (!active) return
        setProviderMatrix({
          providers: Array.isArray(data?.providers) ? data.providers : [],
          loading: false,
          error: false,
        })
      })
      .catch(() => {
        if (active) setProviderMatrix({ providers: [], loading: false, error: true })
      })

    fetch(`${API}/v1/models`, { signal: AbortSignal.timeout(5000) })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error('unavailable'))))
      .then((data) => {
        if (!active) return
        const list = Array.isArray(data?.data) ? data.data : []
        setModelCatalog({ items: list, summary: data?.summary || null, loading: false, error: false })
      })
      .catch(() => {
        if (active) setModelCatalog({ items: [], summary: null, loading: false, error: true })
      })

    return () => { active = false }
  }, [])

  const copySnippet = () => {
    navigator.clipboard?.writeText(codeSnippets[activeTab]).catch(() => {})
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  const scrollToAnchor = (href) => {
    setOpenMenu(null)
    setMobileOpen(false)
    if (!href?.startsWith('#')) return
    const target = document.querySelector(href)
    target?.scrollIntoView({ behavior: 'smooth' })
  }

  return (
    <div className="oql-root">
      {/* Top Enterprise Navigation */}
      <header ref={navRef} className={`oql-nav ${scrolled ? 'oql-nav-scrolled' : ''}`}>
        <div className="oql-container oql-nav-inner">
          <Link to="/" aria-label="OrQuanta Home" style={{ display: 'inline-flex', alignItems: 'center', textDecoration: 'none' }}>
            <OrQuantaLogo variant="full" size={34} />
          </Link>

          <nav aria-label="Primary navigation" className="oql-nav-menu">
            {Object.keys(MEGA_MENUS).map((label) => {
              const isOpen = openMenu === label
              return (
                <button
                  key={label}
                  type="button"
                  className="oql-nav-trigger"
                  aria-expanded={isOpen}
                  aria-controls={`megamenu-${label}`}
                  onClick={() => setOpenMenu(isOpen ? null : label)}
                >
                  {label}
                  <ChevronDown
                    size={14}
                    style={{
                      transform: isOpen ? 'rotate(180deg)' : 'none',
                      transition: 'transform 0.16s ease',
                    }}
                  />
                </button>
              )
            })}
          </nav>

          <div className="oql-nav-actions">
            <a href="#developers" onClick={(e) => { e.preventDefault(); scrollToAnchor('#developers') }} className="oql-btn-ghost oql-hide-sm">
              Documentation
            </a>
            <a href={consoleHref('/login')} className="oql-btn-secondary oql-hide-sm">
              Sign In
            </a>
            <a href={consoleHref('/dashboard')} className="oql-btn-primary">
              Get Started <ArrowRight size={15} />
            </a>
            <button
              type="button"
              className="oql-mobile-toggle"
              aria-label={mobileOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen((v) => !v)}
            >
              {mobileOpen ? <X size={19} /> : <Menu size={19} />}
            </button>
          </div>
        </div>

        {/* Desktop Mega-Menu Dropdown */}
        {openMenu && (
          <div id={`megamenu-${openMenu}`} className="oql-megamenu" role="region" aria-label={`${openMenu} menu`}>
            <div className="oql-container">
              <div className="oql-megamenu-grid">
                {MEGA_MENUS[openMenu].map((item) => {
                  const Icon = item.icon
                  const content = (
                    <>
                      <div className="oql-icon-box" style={{ width: 38, height: 38, marginBottom: 0 }}>
                        <Icon size={18} />
                      </div>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 600, color: '#151922', marginBottom: 3 }}>
                          {item.title}
                        </div>
                        <div style={{ fontSize: 12.5, lineHeight: 1.5, color: '#657080' }}>
                          {item.desc}
                        </div>
                      </div>
                    </>
                  )
                  if (item.to) {
                    return (
                      <a key={item.title} href={consoleHref(item.to)} className="oql-megamenu-item" onClick={() => setOpenMenu(null)}>
                        {content}
                      </a>
                    )
                  }
                  if (item.external) {
                    return (
                      <a key={item.title} href={item.href} target="_blank" rel="noopener noreferrer" className="oql-megamenu-item" onClick={() => setOpenMenu(null)}>
                        {content}
                      </a>
                    )
                  }
                  return (
                    <a
                      key={item.title}
                      href={item.href}
                      className="oql-megamenu-item"
                      onClick={(e) => { e.preventDefault(); scrollToAnchor(item.href) }}
                    >
                      {content}
                    </a>
                  )
                })}
              </div>
            </div>
          </div>
        )}
      </header>

      {/* Mobile Navigation Drawer */}
      {mobileOpen && (
        <div className="oql-mobile-drawer" role="dialog" aria-label="Mobile navigation">
          <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
            {Object.entries(MEGA_MENUS).map(([group, items]) => (
              <div key={group}>
                <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.08em', color: '#657080', marginBottom: 8 }}>
                  {group}
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {items.map((item) =>
                    item.to ? (
                      <a
                        key={item.title}
                        href={consoleHref(item.to)}
                        onClick={() => setMobileOpen(false)}
                        style={{ padding: '8px 10px', borderRadius: 8, background: '#F7F8FA', color: '#151922', fontWeight: 500, fontSize: 14, textDecoration: 'none' }}
                      >
                        {item.title}
                      </a>
                    ) : (
                      <a
                        key={item.title}
                        href={item.href}
                        target={item.external ? '_blank' : undefined}
                        rel={item.external ? 'noopener noreferrer' : undefined}
                        onClick={(e) => {
                          if (!item.external) { e.preventDefault(); scrollToAnchor(item.href) }
                          else setMobileOpen(false)
                        }}
                        style={{ padding: '8px 10px', borderRadius: 8, background: '#F7F8FA', color: '#151922', fontWeight: 500, fontSize: 14, textDecoration: 'none' }}
                      >
                        {item.title}
                      </a>
                    )
                  )}
                </div>
              </div>
            ))}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10, paddingTop: 12, borderTop: '1px solid #E4E7EC' }}>
              <a href={consoleHref('/login')} className="oql-btn-secondary" onClick={() => setMobileOpen(false)}>Sign In</a>
              <a href={consoleHref('/dashboard')} className="oql-btn-primary" onClick={() => setMobileOpen(false)}>Get Started</a>
            </div>
          </div>
        </div>
      )}

      {/* B. Hero Section with Cinematic 3D Earth-from-Space */}
      <section className="oql-hero">
        <div className="oql-hero-grid-bg" aria-hidden="true" />
        <div className="oql-container">
          <div className="oql-hero-layout">
            <div>
              <div className="oql-eyebrow">
                <span style={{ width: 7, height: 7, borderRadius: '50%', background: '#159B65' }} />
                OrQuanta 2.0 · Global AI Infrastructure
              </div>

              <h1 className="oql-hero-title">
                THE INTELLIGENCE INFRASTRUCTURE FOR THE AI ERA.
              </h1>

              <p className="oql-hero-lead">
                Unify multi-cloud GPU capacity, OpenAI-compatible model inference, and governed autonomous AI agents inside a single, verifiable control plane built for modern engineering teams.
              </p>

              <div className="oql-hero-actions">
                <a href={consoleHref('/dashboard')} className="oql-btn-primary oql-btn-lg">
                  Launch Control Console <ArrowRight size={17} />
                </a>
                <a
                  href="#platform-overview"
                  onClick={(e) => { e.preventDefault(); scrollToAnchor('#platform-overview') }}
                  className="oql-btn-secondary oql-btn-lg"
                >
                  Explore Architecture
                </a>
              </div>

              <div className="oql-pillars-strip">
                {[
                  { label: 'GPU Providers', value: '6 Adapters', sub: 'AWS, GCP, Azure, CoreWeave, RunPod, Lambda (key-gated)' },
                  { label: 'Inference API', value: 'OpenAI v1', sub: 'Streaming SSE & Amazon Ergo 1.0' },
                  { label: 'Execution Plane', value: 'Goal-Driven', sub: 'PostgreSQL/Redis/Celery (or SQLite dev)' },
                  { label: 'Governance', value: 'Safety Governor', sub: 'RBAC, process spend caps & HMAC audit' },
                ].map((stat) => (
                  <div key={stat.label}>
                    <div style={{ fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: '#657080' }}>
                      {stat.label}
                    </div>
                    <div style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.125rem', fontWeight: 700, color: '#151922', marginTop: 3 }}>
                      {stat.value}
                    </div>
                    <div style={{ fontSize: 11.5, color: '#657080', marginTop: 2, lineHeight: 1.4 }}>
                      {stat.sub}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div>
              <Suspense
                fallback={
                  <div
                    aria-label="Loading 3D Earth visualization"
                    style={{
                      width: '100%',
                      maxWidth: 480,
                      aspectRatio: '1 / 1',
                      margin: '0 auto',
                      borderRadius: '50%',
                      background: 'radial-gradient(circle, #18325C 0%, #0D1B36 68%, transparent 72%)',
                      border: '1px solid #E4E7EC',
                    }}
                  />
                }
              >
                <EarthGlobe3D size={490} />
              </Suspense>
            </div>
          </div>
        </div>
      </section>

      {/* C. Infrastructure Overview */}
      <section id="platform-overview" className="oql-section oql-section-tinted">
        <div className="oql-container">
          <div className="oql-sec-header">
            <div className="oql-eyebrow">Platform Architecture</div>
            <h2 className="oql-sec-title">Four integrated layers from silicon to governance</h2>
            <p className="oql-sec-sub">
              Every compute request, inference stream, and agentic workflow flows through a transparent software stack with zero opaque black-box state.
            </p>
          </div>

          <div className="oql-grid-4">
            {[
              {
                step: '01 · COMPUTE LAYER',
                title: 'Multi-Cloud GPU Fabric',
                desc: 'Compare provider catalogs, configure encrypted BYOK credentials, and schedule containerized jobs across heterogeneous GPU nodes.',
                icon: Cpu,
              },
              {
                step: '02 · INFERENCE LAYER',
                title: 'Unified Model Gateway',
                desc: 'Standard /v1/chat/completions endpoint with token streaming, Bedrock Amazon Ergo 1.0 routing, and capability validation.',
                icon: Sparkles,
              },
              {
                step: '03 · ORCHESTRATION',
                title: 'Autonomous Agent Mesh',
                desc: 'Master Orchestrator coordinates Scheduler, Cost Optimizer, Healing, and Audit agents against persisted Redis/Celery queues.',
                icon: Bot,
              },
              {
                step: '04 · GOVERNANCE',
                title: 'Safety Governor & Audit',
                desc: 'Enforces process spend caps, emergency stop, RBAC tenant scoping, and HMAC-SHA256 audit signing when AUDIT_HMAC_KEY is configured.',
                icon: ShieldCheck,
                emerald: true,
              },
            ].map((layer) => (
              <article key={layer.title} className="oql-card">
                <div style={{ fontSize: 11, fontWeight: 700, letterSpacing: '0.08em', color: layer.emerald ? '#159B65' : '#5B4AD1', marginBottom: 14 }}>
                  {layer.step}
                </div>
                <div className={`oql-icon-box ${layer.emerald ? 'oql-icon-emerald' : ''}`}>
                  <layer.icon size={20} />
                </div>
                <h3 style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.125rem', fontWeight: 700, color: '#151922', marginBottom: 8 }}>
                  {layer.title}
                </h3>
                <p style={{ fontSize: '0.9rem', lineHeight: 1.65, color: '#657080' }}>
                  {layer.desc}
                </p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* D. GPU Cloud Section (Honest Catalog / Live API State) */}
      <section id="gpu-cloud" className="oql-section">
        <div className="oql-container">
          <div className="oql-sec-header" style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', maxWidth: '100%', gap: 20 }}>
            <div style={{ maxWidth: 680 }}>
              <div className="oql-eyebrow">GPU Cloud</div>
              <h2 className="oql-sec-title">Cross-provider GPU discovery &amp; lifecycle control</h2>
              <p className="oql-sec-sub" style={{ margin: 0 }}>
                OrQuanta surfaces real provider pricing when API keys are active and clearly labels reference catalog rates when providers are unconfigured.
              </p>
            </div>
            <a href={consoleHref('/gpu')} className="oql-btn-secondary">
              Open GPU Marketplace <ArrowRight size={15} />
            </a>
          </div>

          <div className="oql-card" style={{ padding: 0, overflow: 'hidden', marginBottom: 20 }}>
            <div style={{ padding: '14px 20px', background: '#F7F8FA', borderBottom: '1px solid #E4E7EC', display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                <span style={{ fontSize: 13, fontWeight: 600, color: '#151922' }}>
                  GPU Pricing Feed ({gpuCatalog.loading ? 'Querying backend...' : gpuCatalog.mode === 'live' ? 'Live Provider Quotes' : gpuCatalog.mode === 'reference' ? 'Reference Catalog (No Live Quotes Active)' : gpuCatalog.error ? 'Pricing Feed Error' : 'No Listings Returned'})
                </span>
                <span style={{ fontSize: 11.5, color: '#657080' }}>
                  {gpuCatalog.updatedAt
                    ? `Last updated: ${new Date(gpuCatalog.updatedAt).toLocaleString()}${gpuCatalog.isStale ? ' (Stale >5m)' : ''}`
                    : 'Reference rates reflect static catalog baselines, not live inventory guarantees.'}
                </span>
              </div>
              <span style={{
                padding: '3px 10px',
                borderRadius: 9999,
                fontSize: 11,
                fontWeight: 600,
                background: gpuCatalog.mode === 'live' ? 'rgba(21,155,101,0.12)' : gpuCatalog.error ? '#FEF2F2' : '#F1EDFF',
                color: gpuCatalog.mode === 'live' ? '#159B65' : gpuCatalog.error ? '#B91C1C' : '#5B4AD1',
              }}>
                {gpuCatalog.loading ? 'LOADING' : gpuCatalog.mode === 'live' ? 'LIVE DATA' : gpuCatalog.error ? 'UNAVAILABLE' : gpuCatalog.isStale ? 'STALE REFERENCE' : 'REFERENCE CATALOG'}
              </span>
            </div>

            {gpuCatalog.loading ? (
              <div style={{ padding: 28, fontSize: 13.5, color: '#657080' }}>
                Querying <code>/api/v1/pricing</code> and provider capability registry...
              </div>
            ) : gpuCatalog.error ? (
              <div style={{ padding: 28, fontSize: 13.5, color: '#991B1B', background: '#FEF2F2' }}>
                Unable to reach pricing API (<code>/api/v1/pricing</code>). Live and reference GPU quotes are currently unavailable.
              </div>
            ) : gpuCatalog.items.length > 0 ? (
              <div style={{ overflowX: 'auto' }}>
                <table className="oq-table">
                  <thead>
                    <tr>
                      <th>GPU Model</th>
                      <th>Provider</th>
                      <th>VRAM</th>
                      <th>Region</th>
                      <th>Hourly Rate</th>
                      <th>Availability</th>
                      <th>Data Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {gpuCatalog.items.map((item, idx) => {
                      const modelLabel = item.gpu_model || item.gpu_name || item.gpu || 'Unknown GPU'
                      const priceVal = typeof item.price_per_hr === 'number'
                        ? item.price_per_hr
                        : typeof item.price_per_hour === 'number'
                          ? item.price_per_hour
                          : null
                      const availMap = {
                        available: 'Available',
                        limited: 'Limited',
                        reference_only: 'Reference Only',
                        unavailable: 'Unavailable',
                      }
                      const availLabel = availMap[item.availability] || (item.is_live ? 'Available' : 'Reference Only')
                      return (
                        <tr key={`${item.provider}-${modelLabel}-${item.region || 'na'}-${idx}`}>
                          <td style={{ fontWeight: 600, color: '#151922' }}>{modelLabel}</td>
                          <td>{item.provider_label || item.provider}</td>
                          <td>{item.vram_gb ? `${item.vram_gb} GB` : '—'}</td>
                          <td>{item.region || '—'}</td>
                          <td style={{ fontFamily: 'var(--oq-font-mono)', fontWeight: 600, color: '#151922' }}>
                            {priceVal !== null ? `$${priceVal.toFixed(2)} ${item.currency || 'USD'}/hr` : 'Pricing unavailable'}
                          </td>
                          <td>
                            <span style={{ fontSize: 12, fontWeight: 500, color: item.availability === 'available' ? '#159B65' : '#657080' }}>
                              {availLabel}
                            </span>
                          </td>
                          <td>
                            <span className={`oq-badge ${item.is_live ? 'oq-badge-success' : 'oq-badge-accent'}`}>
                              {item.is_live ? 'Live Provider API' : 'Reference Rate'}
                            </span>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div style={{ padding: 28, fontSize: 13.5, color: '#657080' }}>
                No GPU listings returned by the pricing aggregator. Check provider configuration inside the console.
              </div>
            )}
          </div>

          {providerMatrix.providers.length > 0 && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
              {providerMatrix.providers.map((p) => (
                <div key={p.id} style={{ padding: 14, borderRadius: 12, background: '#F7F8FA', border: '1px solid #E4E7EC' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 4 }}>
                    <span style={{ fontWeight: 600, fontSize: 13, color: '#151922' }}>{p.name}</span>
                    <span style={{ fontSize: 10.5, fontWeight: 700, color: p.capabilities?.UNAVAILABLE ? '#657080' : '#159B65' }}>
                      {p.primary_status}
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: '#657080' }}>{p.pricing_label}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* E. AI Model Platform */}
      <section id="ai-models" className="oql-section oql-section-tinted">
        <div className="oql-container">
          <div className="oql-grid-2" style={{ alignItems: 'center' }}>
            <div>
              <div className="oql-eyebrow">AI Model Platform</div>
              <h2 className="oql-sec-title">Transparent model routing &amp; Amazon Ergo 1.0 readiness</h2>
              <p className="oql-sec-sub" style={{ marginBottom: 18 }}>
                OrQuanta separates runnable local/cloud inference models from deployment catalog targets. A model listed in the registry requires active credentials or cluster deployment before inference can execute.
              </p>
              {modelCatalog.summary && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBottom: 20 }}>
                  {[
                    `Available Now: ${modelCatalog.summary.inference_available_count ?? 0}`,
                    `Local: ${modelCatalog.summary.categories?.local ?? 0}`,
                    `Cloud Routes: ${modelCatalog.summary.categories?.cloud_inference ?? 0}`,
                    `Embeddings: ${modelCatalog.summary.categories?.embedding ?? 0}`,
                    `Reranking: ${modelCatalog.summary.categories?.reranking ?? 0}`,
                  ].map((pill) => (
                    <span key={pill} style={{ fontSize: 11.5, fontWeight: 600, padding: '4px 10px', borderRadius: 9999, background: '#FFFFFF', border: '1px solid #E4E7EC', color: '#151922' }}>
                      {pill}
                    </span>
                  ))}
                </div>
              )}
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                <a href={consoleHref('/models')} className="oql-btn-primary">Explore Model Hub</a>
                <a href={consoleHref('/playground')} className="oql-btn-secondary">Open AI Playground</a>
              </div>
            </div>

            <div className="oql-card">
              <div style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.06em', textTransform: 'uppercase', color: '#5B4AD1', marginBottom: 14 }}>
                {modelCatalog.items.length > 0 ? 'Live /v1/models Availability' : modelCatalog.loading ? 'Querying /v1/models...' : 'Gateway Capabilities'}
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {(modelCatalog.items.length > 0
                  ? modelCatalog.items.slice(0, 6).map((m) => {
                      const oq = m.orquanta || {}
                      const ready = Boolean(oq.inference_available)
                      return {
                        name: m.id,
                        type: oq.model_type || 'chat',
                        provider: oq.provider || m.owned_by || 'registry',
                        status: ready ? 'Available' : oq.requires_credentials && oq.in_routing_table ? 'Credentials Missing' : 'Catalog Only',
                        ready,
                      }
                    })
                  : [
                      { name: 'amazon-ergo-1.0', type: 'chat', provider: 'bedrock', status: 'Bedrock Adapter Implemented (Key-Gated)', ready: false },
                      { name: 'llama-3.1-8b-groq', type: 'chat', provider: 'groq', status: 'Groq Adapter Implemented (Key-Gated)', ready: false },
                      { name: 'BAAI/bge-m3', type: 'embedding', provider: 'registry', status: 'Catalog Only (Deploy Required)', ready: false },
                      { name: 'local-embed/all-MiniLM-L6-v2', type: 'embedding', provider: 'local_onnx', status: 'Local ONNX When Cached', ready: false },
                    ]
                ).map((entry) => (
                  <div
                    key={entry.name}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 12,
                      padding: '11px 14px',
                      borderRadius: 10,
                      background: '#F7F8FA',
                      border: '1px solid #E4E7EC',
                    }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontFamily: 'var(--oq-font-mono)', fontSize: 13, fontWeight: 600, color: '#151922', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {entry.name}
                      </div>
                      <div style={{ fontSize: 11.5, color: '#657080' }}>
                        {entry.type} · {entry.provider}
                      </div>
                    </div>
                    <span style={{
                      fontSize: 11,
                      fontWeight: 600,
                      flexShrink: 0,
                      padding: '3px 9px',
                      borderRadius: 9999,
                      background: entry.ready ? 'rgba(21,155,101,0.12)' : '#F1EDFF',
                      color: entry.ready ? '#159B65' : '#5B4AD1',
                    }}>
                      {entry.status}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* F. Agentic AI Platform */}
      <section id="agentic-platform" className="oql-section">
        <div className="oql-container">
          <div className="oql-sec-header">
            <div className="oql-eyebrow">Agentic Orchestration</div>
            <h2 className="oql-sec-title">Goal-oriented agents constrained by explicit safety boundaries</h2>
            <p className="oql-sec-sub">
              Submit declarative compute goals rather than fragile provisioning scripts. Specialized agents coordinate planning, provider pricing, recovery, and compliance.
            </p>
          </div>

          <div className="oql-grid-4">
            {[
              { name: 'Master Orchestrator', role: 'Decomposes infrastructure goals into tracked execution pipelines.', icon: Crown },
              { name: 'Scheduler & Cost Optimizer', role: 'Evaluates regional rates and VRAM requirements before provisioning.', icon: Zap },
              { name: 'Healing Agent', role: 'Detects stalled jobs or instance faults and triggers safe recovery.', icon: Activity },
              { name: 'Safety Governor', role: 'Enforces daily spend limits, org isolation, and emergency kill switch.', icon: ShieldCheck, emerald: true },
            ].map((agent) => (
              <div key={agent.name} className="oql-card">
                <div className={`oql-icon-box ${agent.emerald ? 'oql-icon-emerald' : ''}`}>
                  <agent.icon size={20} />
                </div>
                <h3 style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.05rem', fontWeight: 700, color: '#151922', marginBottom: 8 }}>
                  {agent.name}
                </h3>
                <p style={{ fontSize: '0.88rem', lineHeight: 1.6, color: '#657080' }}>{agent.role}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* G. Developer Experience */}
      <section id="developers" className="oql-section oql-section-tinted">
        <div className="oql-container">
          <div className="oql-grid-2" style={{ alignItems: 'center' }}>
            <div>
              <div className="oql-eyebrow">Developer Experience</div>
              <h2 className="oql-sec-title">Drop-in OpenAI SDK compatibility &amp; REST control</h2>
              <p className="oql-sec-sub" style={{ marginBottom: 24 }}>
                Point existing OpenAI clients at your OrQuanta gateway URL for streaming completions, or submit autonomous GPU goals directly over REST.
              </p>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {[
                  'Tenant-scoped API keys with hashed token persistence',
                  'Server-Sent Events (SSE) token streaming without proxy buffering',
                  'Inspect interactive Swagger documentation at /docs',
                ].map((bullet) => (
                  <div key={bullet} style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 14, color: '#151922', fontWeight: 500 }}>
                    <CheckCircle2 size={17} color="#159B65" style={{ flexShrink: 0 }} />
                    <span>{bullet}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="oql-terminal">
              <div className="oql-terminal-head">
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {[
                    { id: 'python', label: 'Python SDK' },
                    { id: 'curl', label: 'cURL Inference' },
                    { id: 'keys', label: 'API Keys' },
                    { id: 'agent', label: 'Goal API' },
                  ].map((tab) => (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setActiveTab(tab.id)}
                      style={{
                        padding: '5px 11px',
                        borderRadius: 6,
                        border: 'none',
                        fontSize: 12,
                        fontWeight: 600,
                        cursor: 'pointer',
                        background: activeTab === tab.id ? '#8B7CF6' : 'transparent',
                        color: activeTab === tab.id ? '#FFFFFF' : '#B9C1CB',
                      }}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={copySnippet}
                  aria-label="Copy code snippet"
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 5,
                    padding: '4px 10px',
                    borderRadius: 6,
                    border: '1px solid #2A3142',
                    background: '#151922',
                    color: '#E4E7EC',
                    fontSize: 11.5,
                    cursor: 'pointer',
                  }}
                >
                  {copied ? <Check size={13} color="#159B65" /> : <Copy size={13} />}
                  {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
              <pre className="oql-terminal-code"><code>{codeSnippets[activeTab]}</code></pre>
            </div>
          </div>
        </div>
      </section>

      {/* H. Security & Governance */}
      <section id="security" className="oql-section">
        <div className="oql-container">
          <div className="oql-sec-header">
            <div className="oql-eyebrow">Security &amp; Governance</div>
            <h2 className="oql-sec-title">Zero-trust controls built into every endpoint</h2>
            <p className="oql-sec-sub">
              Authentication, tenant isolation, provider credential encryption, and cryptographic audit trails are enforced in backend middleware and validated at startup.
            </p>
          </div>

          <div className="oql-grid-3">
            {[
              {
                title: 'Tenant Isolation & RBAC',
                desc: 'Role-based access control and organization_id scoping enforced on jobs, goals, wizard sessions, usage ledger, and audit queries.',
                icon: Lock,
              },
              {
                title: 'Hashed Keys & Encrypted BYOK',
                desc: 'API keys are SHA-256 hashed after creation; BYOK secrets require Fernet ORQUANTA_ENCRYPTION_KEY (fail-closed if unset).',
                icon: KeyRound,
              },
              {
                title: 'HMAC Audit & Kill Switch',
                desc: 'SafetyGovernor enforces process daily caps and admin emergency-stop; HMAC-SHA256 audit signing persists when AUDIT_HMAC_KEY is set.',
                icon: ShieldCheck,
              },
            ].map((sec) => (
              <div key={sec.title} className="oql-card">
                <div className="oql-icon-box oql-icon-emerald">
                  <sec.icon size={20} />
                </div>
                <h3 style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.1rem', fontWeight: 700, color: '#151922', marginBottom: 8 }}>
                  {sec.title}
                </h3>
                <p style={{ fontSize: '0.9rem', lineHeight: 1.65, color: '#657080' }}>{sec.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* I. Enterprise Solutions */}
      <section id="solutions" className="oql-section oql-section-tinted">
        <div className="oql-container">
          <div className="oql-sec-header">
            <div className="oql-eyebrow">Enterprise Solutions</div>
            <h2 className="oql-sec-title">Engineered for AI teams scaling beyond single-cloud scripts</h2>
          </div>

          <div className="oql-grid-4">
            {[
              { title: 'Foundation Model Teams', desc: 'Coordinate training jobs, checkpoints, and telemetry without custom glue code.' },
              { title: 'Production Inference Platforms', desc: 'Unify open weights and Bedrock endpoints under a single OpenAI-compatible surface.' },
              { title: 'Governed R&D Organizations', desc: 'Enforce daily spend ceilings, approval gates, and org-scoped audit visibility.' },
              { title: 'Multi-Provider Cost Ops', desc: 'Track per-job GPU hours alongside indicative regional cost breakdowns.' },
            ].map((sol) => (
              <div key={sol.title} className="oql-card">
                <h3 style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.05rem', fontWeight: 700, color: '#151922', marginBottom: 8 }}>
                  {sol.title}
                </h3>
                <p style={{ fontSize: '0.88rem', lineHeight: 1.6, color: '#657080', marginBottom: 16 }}>
                  {sol.desc}
                </p>
                <a href={consoleHref('/dashboard')} style={{ fontSize: 13, fontWeight: 600, color: '#5B4AD1', textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                  Open Workspace <ArrowRight size={14} />
                </a>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* J. Final CTA */}
      <section className="oql-section" style={{ textAlign: 'center', background: '#FFFFFF' }}>
        <div className="oql-container" style={{ maxWidth: 760 }}>
          <div className="oql-eyebrow" style={{ marginBottom: 16 }}>Ready for Deployment</div>
          <h2
            style={{
              fontFamily: 'var(--oq-font-display)',
              fontSize: 'clamp(2rem, 4.2vw, 3.25rem)',
              fontWeight: 700,
              letterSpacing: '-0.03em',
              color: '#151922',
              marginBottom: 16,
            }}
          >
            BUILD WHAT COMES NEXT.
          </h2>
          <p className="oql-sec-sub" style={{ margin: '0 auto 30px' }}>
            Enter the OrQuanta control plane to configure providers, test models, and orchestrate GPU workloads with transparent governance.
          </p>
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: 12 }}>
            <a href={consoleHref('/dashboard')} className="oql-btn-primary oql-btn-lg">
              Get Started <ArrowRight size={17} />
            </a>
            <a href="/docs" target="_blank" rel="noopener noreferrer" className="oql-btn-secondary oql-btn-lg">
              API Documentation
            </a>
          </div>
        </div>
      </section>

      {/* K. White-First Multi-Column Footer (Zero dead routes) */}
      <footer style={{ background: '#F7F8FA', borderTop: '1px solid #E4E7EC', padding: '56px 0 32px' }}>
        <div className="oql-container">
          <div
            className="oql-footer-grid"
            style={{
              display: 'grid',
              gridTemplateColumns: '1.8fr repeat(4, minmax(0, 1fr))',
              gap: 36,
              marginBottom: 40,
            }}
          >
            <div>
              <Link to="/" aria-label="OrQuanta Home" style={{ display: 'inline-flex', textDecoration: 'none', marginBottom: 14 }}>
                <OrQuantaLogo variant="full" size={36} subtitle />
              </Link>
              <p style={{ fontSize: 13.5, lineHeight: 1.65, color: '#657080', maxWidth: 300 }}>
                The intelligence infrastructure for the AI era — unifying GPU cloud orchestration, model inference, and governed agents.
              </p>
            </div>

            {FOOTER_COLUMNS.map((col) => (
              <div key={col.heading}>
                <h3 style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.08em', textTransform: 'uppercase', color: '#151922', marginBottom: 14 }}>
                  {col.heading}
                </h3>
                <ul style={{ listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
                  {col.links.map((lk) => (
                    <li key={lk.label}>
                      {lk.to ? (
                        <a href={consoleHref(lk.to)} style={{ fontSize: 13.5, color: '#657080', textDecoration: 'none' }}>
                          {lk.label}
                        </a>
                      ) : lk.external ? (
                        <a href={lk.href} target="_blank" rel="noopener noreferrer" style={{ fontSize: 13.5, color: '#657080', textDecoration: 'none' }}>
                          {lk.label}
                        </a>
                      ) : (
                        <a
                          href={lk.href}
                          onClick={(e) => { e.preventDefault(); scrollToAnchor(lk.href) }}
                          style={{ fontSize: 13.5, color: '#657080', textDecoration: 'none' }}
                        >
                          {lk.label}
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>

          <div
            style={{
              paddingTop: 24,
              borderTop: '1px solid #E4E7EC',
              display: 'flex',
              flexWrap: 'wrap',
              justifyContent: 'space-between',
              alignItems: 'center',
              gap: 12,
              fontSize: 12.5,
              color: '#657080',
            }}
          >
            <span>&copy; {new Date().getFullYear()} OrQuanta. All rights reserved.</span>
            <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap' }}>
              <a href="#security" onClick={(e) => { e.preventDefault(); scrollToAnchor('#security') }} style={{ color: '#657080', textDecoration: 'none' }}>Security</a>
              <a href="/docs" target="_blank" rel="noopener noreferrer" style={{ color: '#657080', textDecoration: 'none' }}>API Docs</a>
              <a href={consoleHref('/help')} style={{ color: '#657080', textDecoration: 'none' }}>Help Center</a>
              <a href="mailto:support@orquanta.com" style={{ color: '#657080', textDecoration: 'none' }}>support@orquanta.com</a>
              <a href={consoleHref('/login')} style={{ color: '#657080', textDecoration: 'none' }}>Console Sign In</a>
            </div>
          </div>
        </div>
      </footer>
    </div>
  )
}
