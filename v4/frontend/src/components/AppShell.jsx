/**
 * OrQuanta — White-first enterprise application shell (collapsible sidebar + topbar).
 * Preserves every existing route and backend contract while providing a crisp
 * white-first workspace header with search trigger, breadcrumbs, system status,
 * docs shortcut, notifications popover, and org/user menu.
 */
import { useState, useEffect } from 'react'
import { NavLink, Link, useLocation } from 'react-router-dom'
import { API } from '../api.js'
import {
  LayoutDashboard, Sparkles, Layers, Code2, Cloud, Cpu, Briefcase, Bot,
  ShieldCheck, Scale, Store, KeyRound, Receipt, Settings,
  ChevronLeft, ChevronRight, Menu, LogOut, Search, Bell, Brain,
  HelpCircle, Rocket, CalendarClock, TrendingUp
} from 'lucide-react'
import { useAuth } from '../App.jsx'
import OrQuantaLogo from './OrQuantaLogo.jsx'

/* Core enterprise navigation groups */
export const NAV_GROUPS = [
  {
    label: 'Platform',
    items: [
      { to: '/dashboard', label: 'Overview', icon: LayoutDashboard, exact: true },
      { to: '/gpu', label: 'GPU Cloud', icon: Cpu },
      { to: '/playground', label: 'AI Playground', icon: Sparkles },
      { to: '/models', label: 'Models', icon: Layers },
      { to: '/studio', label: 'Agent Studio', icon: Brain },
      { to: '/schedules', label: 'Workflows', icon: CalendarClock },
      { to: '/deploy', label: 'Deployments', icon: Rocket },
      { to: '/jobs', label: 'Jobs', icon: Briefcase },
    ],
  },
  {
    label: 'Operations & Trust',
    items: [
      { to: '/api-keys', label: 'API Keys', icon: KeyRound },
      { to: '/knowledge', label: 'Knowledge', icon: Brain },
      { to: '/costs', label: 'Cost Analytics', icon: TrendingUp },
      { to: '/billing', label: 'Billing', icon: Receipt },
      { to: '/observe', label: 'Observability', icon: Cloud },
      { to: '/security', label: 'Security', icon: ShieldCheck, to2: '/trust' },
      { to: '/governance', label: 'Governance', icon: Scale, to2: '/audit' },
      { to: '/settings', label: 'Settings', icon: Settings },
    ],
  },
]

/* Extended modules (all preserved so zero routes are orphaned) */
export const LEGACY_TOOLS = [
  { to: '/code', label: 'AI Code', icon: Code2 },
  { to: '/inference', label: 'Inference', icon: Cloud },
  { to: '/agents', label: 'Agent Monitor', icon: Bot },
  { to: '/goals', label: 'Submit Goal', icon: Sparkles },
  { to: '/pricing', label: 'Live Pricing', icon: Cloud },
  { to: '/marketplace', label: 'Marketplace', icon: Store },
  { to: '/provider-keys', label: 'Provider Keys', icon: KeyRound },
  { to: '/free', label: 'Free GPU', icon: Cpu },
  { to: '/webhooks', label: 'Webhooks', icon: Bell },
  { to: '/carbon', label: 'Carbon Tracker', icon: ShieldCheck },
  { to: '/vero', label: 'Vero', icon: Bot },
  { to: '/nemoclaw', label: 'NemoClaw', icon: Bot },
  { to: '/self-improvement', label: 'Self-Improve', icon: Sparkles },
  { to: '/help', label: 'Help Center', icon: HelpCircle },
]

const resolveTo = (it) => it.to2 || it.to

export function DarkSidebar({ mobileOpen, onNavigate, collapsed = false, onToggleCollapse }) {
  const { user, logout } = useAuth()
  return (
    <aside
      aria-label="Workspace navigation"
      className={`oq-sidebar ${mobileOpen ? 'oq-open' : ''} ${collapsed ? 'oq-sidebar-collapsed' : ''}`}
    >
      <div className="oq-sidebar-brand">
        <Link to="/dashboard" onClick={onNavigate} aria-label="OrQuanta Overview" style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}>
          <OrQuantaLogo
            variant={collapsed ? 'emblem' : 'full'}
            size={collapsed ? 30 : 32}
            subtitle={!collapsed ? 'Control Plane' : false}
          />
        </Link>
        {onToggleCollapse && !mobileOpen && (
          <button
            type="button"
            className="oq-btn oq-btn-ghost oq-btn-sm"
            onClick={onToggleCollapse}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            style={{ padding: 6, height: 28, width: 28 }}
          >
            {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
          </button>
        )}
      </div>

      <nav className="oq-nav">
        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            {!collapsed && <div className="oq-nav-group-label">{group.label}</div>}
            {group.items.map((it) => {
              const to = resolveTo(it)
              return (
                <NavLink
                  key={it.label}
                  to={to}
                  end={it.exact}
                  onClick={onNavigate}
                  title={collapsed ? it.label : undefined}
                  className={({ isActive }) => `oq-nav-link ${isActive ? 'active' : ''}`}
                  style={collapsed ? { justifyContent: 'center', padding: 0 } : undefined}
                >
                  <span className="oq-nav-icon"><it.icon size={17} /></span>
                  {!collapsed && <span>{it.label}</span>}
                </NavLink>
              )
            })}
          </div>
        ))}

        <div>
          {!collapsed && <div className="oq-nav-group-label">Tools &amp; Runtimes</div>}
          {LEGACY_TOOLS.map((it) => (
            <NavLink
              key={it.to}
              to={it.to}
              onClick={onNavigate}
              title={collapsed ? it.label : undefined}
              className={({ isActive }) => `oq-nav-link ${isActive ? 'active' : ''}`}
              style={collapsed ? { justifyContent: 'center', padding: 0 } : undefined}
            >
              <span className="oq-nav-icon"><it.icon size={17} /></span>
              {!collapsed && <span>{it.label}</span>}
            </NavLink>
          ))}
          {user?.role === 'admin' && (
            <NavLink
              key="/admin"
              to="/admin"
              onClick={onNavigate}
              title={collapsed ? 'Admin Console' : undefined}
              className={({ isActive }) => `oq-nav-link ${isActive ? 'active' : ''}`}
              style={collapsed ? { justifyContent: 'center', padding: 0 } : undefined}
            >
              <span className="oq-nav-icon"><ShieldCheck size={17} /></span>
              {!collapsed && <span>Admin Console</span>}
            </NavLink>
          )}
        </div>
      </nav>

      <div style={{ padding: '12px', borderTop: '1px solid var(--oq-border)', background: '#FFFFFF' }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: collapsed ? 'center' : 'flex-start', gap: 10 }}>
          <div
            className="user-avatar"
            title={user?.email || 'Account'}
            style={{
              width: 32,
              height: 32,
              borderRadius: 9,
              background: 'var(--oq-lavender-soft, #F1EDFF)',
              border: '1px solid rgba(139,124,246,0.22)',
              color: 'var(--oq-lavender-text, #5B4AD1)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontWeight: 700,
              fontSize: 12,
              flexShrink: 0,
            }}
          >
            {user?.email?.[0]?.toUpperCase() || 'A'}
          </div>
          {!collapsed && (
            <>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--oq-text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {user?.email?.split('@')[0] || 'Account'}
                </div>
                <div style={{ fontSize: 11, color: 'var(--oq-text-2)' }}>
                  {user?.role === 'admin' ? 'Administrator' : 'Workspace Member'}
                </div>
              </div>
              <button
                type="button"
                className="oq-btn oq-btn-ghost oq-btn-sm"
                onClick={logout}
                title="Sign out"
                aria-label="Sign out"
                style={{ padding: 6 }}
              >
                <LogOut size={15} />
              </button>
            </>
          )}
        </div>
      </div>
    </aside>
  )
}

const TITLES = {
  '/': 'Overview',
  '/dashboard': 'Overview',
  '/playground': 'AI Playground',
  '/models': 'Models',
  '/code': 'AI Code',
  '/inference': 'Inference',
  '/gpu': 'GPU Cloud',
  '/jobs': 'Jobs',
  '/agents': 'Agent Monitor',
  '/security': 'Security',
  '/trust': 'Trust Centre',
  '/governance': 'Governance',
  '/audit': 'Audit Log',
  '/marketplace': 'Marketplace',
  '/api-keys': 'API Keys',
  '/provider-keys': 'Provider Keys',
  '/knowledge': 'Knowledge',
  '/billing': 'Usage & Billing',
  '/settings': 'Settings',
  '/platform': 'Platform',
  '/studio': 'Agent Studio',
  '/goals': 'Submit Goal',
  '/schedules': 'Workflows',
  '/costs': 'Cost Analytics',
  '/pricing': 'Live Pricing',
  '/free': 'Free GPU',
  '/vero': 'Vero',
  '/nemoclaw': 'NemoClaw',
  '/observe': 'Observability',
  '/self-improvement': 'Self-Improve',
  '/deploy': 'Deployments',
  '/webhooks': 'Webhooks',
  '/carbon': 'Carbon Tracker',
  '/admin': 'Admin Console',
  '/help': 'Help Center',
}

export function Topbar({ onMenuClick, onOpenSearch }) {
  const { user } = useAuth()
  const location = useLocation()
  const title = TITLES[location.pathname] || 'Overview'
  const [sysStatus, setSysStatus] = useState({ label: 'Checking...', healthy: true, degraded: [] })
  const [notifOpen, setNotifOpen] = useState(false)

  useEffect(() => {
    let cancelled = false
    const probe = async () => {
      try {
        const res = await fetch(`${API}/api/health`, { signal: AbortSignal.timeout(4000) })
        if (!res.ok) throw new Error('unhealthy')
        const data = await res.json()
        if (!cancelled) {
          const degList = Array.isArray(data.degraded_features) ? data.degraded_features : []
          setSysStatus({
            label: data.status === 'healthy'
              ? (degList.length > 0 ? 'Local Ready' : 'Systems Healthy')
              : 'Degraded',
            healthy: data.status === 'healthy',
            degraded: degList,
          })
        }
      } catch {
        if (!cancelled) {
          setSysStatus({ label: 'API Unreachable', healthy: false, degraded: ['Backend unreachable'] })
        }
      }
    }
    probe()
    const t = setInterval(probe, 20000)
    return () => { cancelled = true; clearInterval(t) }
  }, [])

  return (
    <header className="oq-topbar">
      <button
        type="button"
        className="oq-btn oq-btn-ghost oq-btn-sm oq-hamburger"
        onClick={onMenuClick}
        aria-label="Open navigation"
        style={{ padding: 6 }}
      >
        <Menu size={18} />
      </button>

      {/* Breadcrumbs */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, minWidth: 0 }}>
        <Link to="/dashboard" style={{ fontSize: 12.5, color: 'var(--oq-text-2)', textDecoration: 'none' }}>
          OrQuanta
        </Link>
        <span style={{ color: 'var(--oq-silver, #B9C1CB)', fontSize: 12 }}>/</span>
        <span className="oq-topbar-title" style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
          {title}
        </span>
      </div>

      {/* Right Workspace Utilities */}
      <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 8, position: 'relative' }}>
        {onOpenSearch && (
          <button
            type="button"
            onClick={onOpenSearch}
            className="oq-btn oq-btn-secondary oq-btn-sm"
            aria-label="Open command palette"
            style={{ gap: 8, color: 'var(--oq-text-2)', fontWeight: 500 }}
          >
            <Search size={14} />
            <span className="hidden sm:inline">Command</span>
            <kbd
              className="hidden sm:inline"
              style={{
                padding: '1px 5px',
                borderRadius: 4,
                fontSize: 10.5,
                background: 'var(--oq-surface-secondary, #F1F3F6)',
                border: '1px solid var(--oq-border)',
                color: 'var(--oq-text-2)',
              }}
            >
              Ctrl K
            </kbd>
          </button>
        )}

        <Link
          to="/help"
          className="oq-btn oq-btn-ghost oq-btn-sm hidden md:inline-flex"
          title="Documentation & Help"
          aria-label="Documentation and Help Center"
        >
          <HelpCircle size={15} />
          <span>Docs</span>
        </Link>

        <button
          type="button"
          className="oq-btn oq-btn-ghost oq-btn-sm"
          onClick={() => setNotifOpen((v) => !v)}
          aria-label="System notifications"
          aria-expanded={notifOpen}
          style={{ position: 'relative', padding: '0 8px' }}
        >
          <Bell size={15} />
          {(!sysStatus.healthy || sysStatus.degraded.length > 0) && (
            <span
              aria-hidden="true"
              style={{
                position: 'absolute',
                top: 6,
                right: 6,
                width: 6,
                height: 6,
                borderRadius: '50%',
                background: sysStatus.healthy ? '#D99018' : '#C93B3B',
              }}
            />
          )}
        </button>

        <div className="oq-badge" style={{ gap: 6 }}>
          <span
            className={`oq-dot ${sysStatus.healthy ? 'oq-dot-live' : ''}`}
            style={!sysStatus.healthy ? { background: '#C93B3B' } : undefined}
          />
          <span className="hidden sm:inline">{sysStatus.label}</span>
        </div>

        <Link
          to="/settings"
          className="oq-badge hidden lg:inline-flex"
          title="Workspace profile & settings"
          style={{ textDecoration: 'none', color: 'var(--oq-text)' }}
        >
          {user?.role === 'admin' ? 'Admin Org' : 'Member'}
        </Link>

        {notifOpen && (
          <div
            role="region"
            aria-label="System status notifications"
            style={{
              position: 'absolute',
              top: 'calc(100% + 8px)',
              right: 0,
              width: 280,
              background: '#FFFFFF',
              border: '1px solid #E4E7EC',
              borderRadius: 12,
              padding: 14,
              boxShadow: '0 14px 32px rgba(21, 25, 34, 0.12)',
              zIndex: 60,
            }}
          >
            <div style={{ fontSize: 12.5, fontWeight: 700, color: '#151922', marginBottom: 6 }}>
              Control Plane Status
            </div>
            <div style={{ fontSize: 12, color: '#657080', marginBottom: 10 }}>
              State: <strong style={{ color: sysStatus.healthy ? '#159B65' : '#C93B3B' }}>{sysStatus.label}</strong>
            </div>
            {sysStatus.degraded.length > 0 ? (
              <div style={{ fontSize: 11.5, color: '#657080', marginBottom: 10 }}>
                Notices: {sysStatus.degraded.join(', ')}
              </div>
            ) : (
              <div style={{ fontSize: 11.5, color: '#657080', marginBottom: 10 }}>
                No active backend alerts detected.
              </div>
            )}
            <Link
              to="/observe"
              onClick={() => setNotifOpen(false)}
              style={{ fontSize: 12, fontWeight: 600, color: '#5B4AD1', textDecoration: 'none' }}
            >
              Open Observability Centre →
            </Link>
          </div>
        )}
      </div>
    </header>
  )
}
