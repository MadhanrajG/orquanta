/**
 * OrQuanta — Dark application shell (sidebar + topbar).
 * Wraps the existing router/pages. Legacy (light-themed) pages render inside a
 * light surface so they stay correct; new OrQuanta pages render full-dark.
 */
import { useState, useEffect } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { API } from '../api.js'
import {
  LayoutDashboard, Sparkles, Layers, Code2, Cloud, Cpu, Briefcase, Bot,
  ShieldCheck, Scale, Store, KeyRound, Receipt, Settings,
  ChevronLeft, Menu, LogOut, Search, Bell, Brain
} from 'lucide-react'
import { useAuth } from '../App.jsx'

/* Phase-4 information architecture. */
export const NAV_GROUPS = [
  {
    label: 'Platform',
    items: [
      { to: '/', label: 'Overview', icon: LayoutDashboard, exact: true },
      { to: '/playground', label: 'AI Playground', icon: Sparkles },
      { to: '/models', label: 'Models', icon: Layers },
      { to: '/knowledge', label: 'Knowledge', icon: Brain },
      { to: '/code', label: 'AI Code', icon: Code2 },
      { to: '/inference', label: 'Inference', icon: Cloud },
      { to: '/gpu', label: 'GPU Cloud', icon: Cpu },
      { to: '/jobs', label: 'Jobs', icon: Briefcase },
      { to: '/agents', label: 'Agents', icon: Bot },
    ],
  },
  {
    label: 'Trust',
    items: [
      { to: '/security', label: 'Security', icon: ShieldCheck, to2: '/trust' },
      { to: '/governance', label: 'Governance', icon: Scale, to2: '/audit' },
      { to: '/marketplace', label: 'Marketplace', icon: Store },
    ],
  },
  {
    label: 'Account',
    items: [
      { to: '/api-keys', label: 'API Keys', icon: KeyRound },
      { to: '/provider-keys', label: 'Provider Keys', icon: KeyRound },
      { to: '/billing', label: 'Usage & Billing', icon: Receipt },
      { to: '/settings', label: 'Settings', icon: Settings },
    ],
  },
]

/* Legacy routes still reachable (kept from v1 so nothing is orphaned). */
export const LEGACY_TOOLS = [
  { to: '/goals', label: 'Submit Goal', icon: Sparkles },
  { to: '/schedules', label: 'Schedules', icon: Briefcase },
  { to: '/costs', label: 'Cost Analytics', icon: Receipt },
  { to: '/pricing', label: 'Live Pricing', icon: Cloud },
  { to: '/free', label: 'Free GPU', icon: Cpu },
  { to: '/vero', label: 'Vero', icon: Bot },
  { to: '/nemoclaw', label: 'NemoClaw', icon: Bot },
  { to: '/observe', label: 'Observability', icon: Cloud },
  { to: '/webhooks', label: 'Webhooks', icon: Bell },
  { to: '/carbon', label: 'Carbon Tracker', icon: ShieldCheck },
  { to: '/self-improvement', label: 'Self-Improve', icon: Sparkles },
  { to: '/help', label: 'Help Center', icon: ShieldCheck },
]

const resolveTo = (it) => it.to2 || it.to

export function DarkSidebar({ mobileOpen, onNavigate }) {
  const { user, logout } = useAuth()
  return (
    <aside className={`oq-sidebar ${mobileOpen ? 'oq-open' : ''}`}>
      <div className="oq-sidebar-brand">
        <div className="oq-logo">
          <Cpu size={16} color="#FFFFFF" />
        </div>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontWeight: 700, fontSize: 14, letterSpacing: '-0.02em' }}>OrQuanta</div>
          <div style={{ fontSize: 10, color: 'var(--oq-text-3)', letterSpacing: '0.04em' }}>AI Infrastructure</div>
        </div>
      </div>

      <nav className="oq-nav">
        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            <div className="oq-nav-group-label">{group.label}</div>
            {group.items.map((it) => {
              const to = resolveTo(it)
              return (
                <NavLink
                  key={it.label}
                  to={to}
                  end={it.exact}
                  onClick={onNavigate}
                  title={it.dev ? 'In development' : undefined}
                  className={({ isActive }) => `oq-nav-link ${isActive ? 'active' : ''}`}
                >
                  <span className="oq-nav-icon"><it.icon size={17} /></span>
                  <span>{it.label}</span>
                  {it.dev && <span className="oq-badge oq-nav-badge">Soon</span>}
                </NavLink>
              )
            })}
          </div>
        ))}
        <div>
          <div className="oq-nav-group-label">Studio</div>
          <NavLink
            key="/studio"
            to="/studio"
            onClick={onNavigate}
            className={({ isActive }) => `oq-nav-link ${isActive ? 'active' : ''}`}
          >
            <span className="oq-nav-icon"><Brain size={17} /></span>
            <span>AI Studio</span>
          </NavLink>
        </div>

        <div>
          <div className="oq-nav-group-label">Tools</div>
          {LEGACY_TOOLS.map((it) => (
            <NavLink
              key={it.to}
              to={it.to}
              onClick={onNavigate}
              className={({ isActive }) => `oq-nav-link ${isActive ? 'active' : ''}`}
            >
              <span className="oq-nav-icon"><it.icon size={17} /></span>
              <span>{it.label}</span>
            </NavLink>
          ))}
          {user?.role === 'admin' && (
            <NavLink
              key="/admin"
              to="/admin"
              onClick={onNavigate}
              className={({ isActive }) => `oq-nav-link ${isActive ? 'active' : ''}`}
            >
              <span className="oq-nav-icon"><ShieldCheck size={17} /></span>
              <span>Admin Console</span>
            </NavLink>
          )}
        </div>
      </nav>

      <div style={{ padding: '12px', borderTop: '1px solid var(--oq-border)' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div className="user-avatar" style={{ width: 30, height: 30, borderRadius: 8, background: 'var(--oq-accent-soft)', color: 'var(--oq-accent)', display: 'flex', alignItems: 'center', justifyContent: 'center', fontWeight: 700, fontSize: 12 }}>
            {user?.email?.[0]?.toUpperCase() || 'A'}
          </div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 12.5, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {user?.email?.split('@')[0] || 'Account'}
            </div>
            <div style={{ fontSize: 10.5, color: 'var(--oq-text-3)' }}>{user?.role === 'admin' ? 'Admin' : 'Member'}</div>
          </div>
          <button className="oq-btn oq-btn-ghost oq-btn-sm" onClick={logout} title="Sign out" style={{ padding: 6 }}>
            <LogOut size={15} />
          </button>
        </div>
      </div>
    </aside>
  )
}

const TITLES = {
  '/': 'Overview', '/playground': 'AI Playground', '/models': 'Models', '/code': 'AI Code',
  '/inference': 'Inference', '/gpu': 'GPU Cloud', '/jobs': 'Jobs', '/agents': 'Agents',
  '/security': 'Security', '/trust': 'Trust Centre', '/governance': 'Governance', '/audit': 'Audit Log',
  '/marketplace': 'Marketplace', '/api-keys': 'API Keys', '/provider-keys': 'Provider Keys',
  '/knowledge': 'Knowledge', '/billing': 'Usage & Billing', '/settings': 'Settings',
  '/platform': 'Platform', '/studio': 'AI Studio', '/goals': 'Submit Goal',
  '/schedules': 'Schedules', '/costs': 'Cost Analytics', '/pricing': 'Live Pricing',
  '/free': 'Free GPU', '/vero': 'Vero', '/nemoclaw': 'NemoClaw', '/observe': 'Observability',
  '/self-improvement': 'Self-Improve', '/deploy': 'Deployment Wizard', '/webhooks': 'Webhooks',
  '/carbon': 'Carbon Tracker', '/admin': 'Admin Console', '/help': 'Help Center',
}

export function Topbar({ onMenuClick }) {
  const location = useLocation()
  const title = TITLES[location.pathname] || 'Overview'
  const [sysStatus, setSysStatus] = useState({ label: 'Checking...', healthy: true })

  useEffect(() => {
    let cancelled = false
    const probe = async () => {
      try {
        const res = await fetch(`${API}/api/health`, { signal: AbortSignal.timeout(4000) })
        if (!res.ok) throw new Error('unhealthy')
        const data = await res.json()
        if (!cancelled) {
          const degCount = Array.isArray(data.degraded_features) ? data.degraded_features.length : 0
          setSysStatus({
            label: data.status === 'healthy'
              ? (degCount > 0 ? 'Local Ready' : 'All Systems Healthy')
              : 'Degraded',
            healthy: data.status === 'healthy',
          })
        }
      } catch {
        if (!cancelled) {
          setSysStatus({ label: 'API Unreachable', healthy: false })
        }
      }
    }
    probe()
    const t = setInterval(probe, 20000)
    return () => { cancelled = true; clearInterval(t) }
  }, [])

  return (
    <header className="oq-topbar">
      <button className="oq-btn oq-btn-ghost oq-btn-sm oq-hamburger" onClick={onMenuClick} aria-label="Open navigation" style={{ padding: 6 }}>
        <Menu size={18} />
      </button>
      <div className="oq-topbar-title">{title}</div>
      <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 8 }}>
        <div className="oq-badge" style={{ gap: 6 }}>
          <span className={`oq-dot ${sysStatus.healthy ? 'oq-dot-live' : ''}`} style={!sysStatus.healthy ? { background: '#ef4444' } : undefined} />
          {sysStatus.label}
        </div>
      </div>
    </header>
  )
}