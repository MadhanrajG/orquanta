import { BrowserRouter, Routes, Route, NavLink, Navigate, useNavigate, useLocation, Link } from 'react-router-dom'
import { useState, useEffect, createContext, useContext, Component, lazy, Suspense } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { useAppStore } from './store'
import { API } from './api'
import {
    LayoutDashboard, Target, Server, DollarSign,
    ScrollText, Zap, LogOut, Menu, X, AlertTriangle, Leaf, Gift, BarChart2,
    Settings, HelpCircle, Loader2, CreditCard, Globe, Brain, Wand2, Crown, Clock, TrendingUp, Layers, Store
} from 'lucide-react'
import OrQuantaLogo from './components/OrQuantaLogo.jsx'
import { CommandPalette, ShortcutsModal, useCommandPalette } from './components/CommandPalette.jsx'
import OnboardingWizard from './components/OnboardingWizard.jsx'
import Toaster from './components/toast.jsx'
import { DarkSidebar, Topbar } from './components/AppShell.jsx'
import PwaLayer from './components/PwaLayer.jsx'
import ConsentBanner from './components/ConsentBanner.jsx'
import PlatformHome from './pages/PlatformHome.jsx'
import Workspace from './pages/Workspace.jsx'
import './theme.css'

const LandingPage = lazy(() => import('./pages/LandingPage.jsx'))
const PlaygroundPage = lazy(() => import('./pages/PlaygroundPage.jsx'))
const CodeStudioPage = lazy(() => import('./pages/CodeStudioPage.jsx'))
const GpuCloudPage = lazy(() => import('./pages/GpuCloudPage.jsx'))

const Dashboard = lazy(() => import('./pages/Dashboard.jsx'))
const GoalSubmit = lazy(() => import('./pages/GoalSubmit.jsx'))
const VeroControl = lazy(() => import('./pages/VeroControl.jsx'))
const AgentMonitor = lazy(() => import('./pages/AgentMonitor.jsx'))
const JobManager = lazy(() => import('./pages/JobManager.jsx'))
const CostAnalytics = lazy(() => import('./pages/CostAnalytics.jsx'))
const AuditLog = lazy(() => import('./pages/AuditLog.jsx'))
const FreeTier = lazy(() => import('./pages/FreeTier.jsx'))
const LivePricing = lazy(() => import('./pages/LivePricing.jsx'))
const ProfilePage = lazy(() => import('./pages/ProfilePage.jsx'))
const SchedulesPage = lazy(() => import('./pages/SchedulesPage.jsx'))
const BillingPage = lazy(() => import('./pages/BillingPage.jsx'))
const NemoClawPage = lazy(() => import('./pages/NemoClawPage.jsx'))
const UIXAgentPage = lazy(() => import('./pages/UIXAgentPage.jsx'))
const HelpPage = lazy(() => import('./pages/HelpPage.jsx'))
const ForgotPasswordPage = lazy(() => import('./pages/ForgotPasswordPage.jsx'))
const SelfImprovementPage = lazy(() => import('./pages/SelfImprovementPage.jsx'))
const ModelHubPage = lazy(() => import('./pages/ModelHubPage.jsx'))
const DeploymentWizardPage = lazy(() => import('./pages/DeploymentWizardPage.jsx'))
const TrustCentrePage = lazy(() => import('./pages/TrustCentrePage.jsx'))
const ObservabilityCentrePage = lazy(() => import('./pages/ObservabilityCentrePage.jsx'))
const MarketplacePage = lazy(() => import('./pages/MarketplacePage.jsx'))
const ProviderKeysPage = lazy(() => import('./pages/ProviderKeysPage.jsx'))
const KnowledgePage = lazy(() => import('./pages/KnowledgePage.jsx'))
const WebhooksPage = lazy(() => import('./pages/WebhooksPage.jsx'))
const ApiKeysPage = lazy(() => import('./pages/ApiKeysPage.jsx'))
const InferencePage = lazy(() => import('./pages/InferencePage.jsx'))
const AdminPage = lazy(() => import('./pages/AdminPage.jsx'))
const OrQuantaAssistant = lazy(() => import('./components/OrQuantaAssistant.jsx'))

/* "" Error Boundary " catches unhandled render errors across all routes "" */
class ErrorBoundary extends Component {
    constructor(props) { super(props); this.state = { hasError: false, error: null } }
    static getDerivedStateFromError(error) { return { hasError: true, error } }
    componentDidCatch(error, info) {
        // Log to backend in production; console in dev only
        if (import.meta.env.DEV) {
            console.error('[OrQuanta] Unhandled render error:', error, info)
        }
    }
    render() {
        if (this.state.hasError) return (
            <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#F8FAFC', color: '#0F172A', flexDirection: 'column', gap: 16, padding: 24 }}>
                <AlertTriangle size={40} color="#F59E0B" />
                <h2 style={{ fontFamily: 'var(--font-display)', fontSize: '1.4rem', color: '#0F172A' }}>Something went wrong</h2>
                <p style={{ color: '#64748B', fontSize: 14, maxWidth: 400, textAlign: 'center' }}>
                    An unexpected error occurred. Please refresh the page or contact support.
                </p>
                <button
                    onClick={() => { this.setState({ hasError: false, error: null }); window.location.reload() }}
                    style={{ padding: '10px 24px', background: 'linear-gradient(135deg,#7C6BF0,#9B8BF4)', border: 'none', borderRadius: 8, color: '#ffffff', cursor: 'pointer', fontSize: 14 }}
                >
                    Reload App
                </button>
            </div>
        )
        return this.props.children
    }
}

/* "" JWT expiry helper " decode exp claim without a library "" */
function isTokenExpired(token) {
    if (!token) return true
    try {
        const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
        return payload.exp ? Date.now() / 1000 > payload.exp : false
    } catch { return true }
}

/* "" Auth Context "" */
export const AuthContext = createContext(null)
export const useAuth = () => useContext(AuthContext)

function AuthProvider({ children }) {
    const [token, setToken] = useState(() => {
        const t = localStorage.getItem('orquanta_token')
        // Evict expired token on load " don't silently accept stale auth
        if (t && isTokenExpired(t)) {
            localStorage.removeItem('orquanta_token')
            localStorage.removeItem('orquanta_user')
            return null
        }
        return t
    })
    const [user, setUser] = useState(() => {
        try { return JSON.parse(localStorage.getItem('orquanta_user')) } catch { return null }
    })

    // OAuth redirect token capture " handles ?token=xxx from /auth/google or /auth/github
    useEffect(() => {
        const params = new URLSearchParams(window.location.search)
        const oauthCode = params.get('oauth_code')
        const oauthError = params.get('error')
        if (oauthCode) {
            // Remove the one-time code from the address bar before anything else.
            window.history.replaceState({}, '', window.location.pathname.includes('/app') ? '/app' : window.location.pathname)
            // Exchange the single-use code (bound to an HttpOnly cookie) for the JWT;
            // the token itself never appears in a URL.
            fetch(`${API}/auth/oauth/exchange`, {
                method: 'POST',
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ code: oauthCode }),
            })
                .then(r => (r.ok ? r.json() : Promise.reject(new Error('exchange failed'))))
                .then(data => {
                    localStorage.setItem('orquanta_token', data.access_token)
                    setToken(data.access_token)
                })
                .catch(() => window.history.replaceState({}, '', '/app?error=oauth_exchange_failed'))
        }
        if (oauthError) console.warn('OAuth error:', oauthError)
    }, [])

    // Proactively evict token when it expires during the session
    useEffect(() => {
        if (!token) return
        try {
            const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
            if (!payload.exp) return
            const msUntilExpiry = payload.exp * 1000 - Date.now()
            if (msUntilExpiry <= 0) { logout(); return }
            const t = setTimeout(logout, msUntilExpiry)
            return () => clearTimeout(t)
        } catch { /* ignore malformed token */ }
    }, [token])

    const login = async (email, password) => {
        let res
        try {
            res = await fetch(`${API}/auth/login`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email, password }),
                signal: AbortSignal.timeout(30000),
            })
        } catch (err) {
            if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
                throw new Error('Authentication service timed out while waking up. Please retry in a few seconds.')
            }
            throw new Error('Unable to reach authentication service. Please check your connection and retry.')
        }
        if (!res.ok) {
            const ct = res.headers.get('content-type') || ''
            if (res.status >= 502 && !ct.includes('application/json')) {
                throw new Error('Backend service is starting up. Please retry in a few seconds.')
            }
            const err = await res.json().catch(() => ({}))
            throw new Error(err.detail || err.error || (res.status === 503 ? 'Backend service is starting up. Please retry in a few seconds.' : 'Invalid credentials'))
        }
        const data = await res.json()
        setToken(data.access_token)
        // Decode JWT to get role without a library
        let role = 'member'
        try {
            const payload = JSON.parse(atob(data.access_token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
            role = payload.role || 'member'
        } catch { /* ignore */ }
        const u = { email, role }
        setUser(u)
        localStorage.setItem('orquanta_token', data.access_token)
        localStorage.setItem('orquanta_user', JSON.stringify(u))
    }

    const logout = () => {
        setToken(null); setUser(null)
        localStorage.removeItem('orquanta_token')
        localStorage.removeItem('orquanta_user')
        // Navigate to landing page (respect the /app/ deployment base path)
        window.location.href = import.meta.env.BASE_URL || '/'
    }

    useEffect(() => {
        const handleExpired = () => { if (token) logout() }
        window.addEventListener('orquanta:auth-expired', handleExpired)
        return () => window.removeEventListener('orquanta:auth-expired', handleExpired)
    }, [token])

    return (
        <AuthContext.Provider value={{ token, user, login, logout, isAuth: !!token }}>
            {children}
        </AuthContext.Provider>
    )
}

/* "" Login Page "" */
function LoginPage() {
    const { login, isAuth } = useAuth()
    const navigate = useNavigate()
    const [mode, setMode] = useState(() => {
        if (typeof window !== 'undefined') {
            const p = new URLSearchParams(window.location.search).get('mode')
            if (p === 'register') return 'register'
        }
        return 'login'
    })
    const [name, setName] = useState('')
    const [email, setEmail] = useState('')
    const [password, setPassword] = useState('')
    const [error, setError] = useState('')
    const [loading, setLoading] = useState(false)
    const switchMode = (m) => { setMode(m); setError('') }

    useEffect(() => {
        if (isAuth) navigate('/dashboard')
    }, [isAuth, navigate])

    const handleLogin = async (e) => {
        e.preventDefault(); setError(''); setLoading(true)
        try { 
            await login(email, password)
            navigate('/dashboard')
        }
        catch (err) { setError(err.message || 'Invalid email or password') }
        finally { setLoading(false) }
    }

    const handleRegister = async (e) => {
        e.preventDefault(); setError(''); setLoading(true)
        try {
            const res = await fetch(`${API}/auth/register`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email, password, name }),
                signal: AbortSignal.timeout(30000),
            })
            if (!res.ok) {
                const ct = res.headers.get('content-type') || ''
                if (res.status >= 502 && !ct.includes('application/json')) {
                    throw new Error('Backend service is starting up. Please retry in a few seconds.')
                }
                const err = await res.json().catch(() => ({}))
                throw new Error(err.detail || err.error || 'Registration failed')
            }
            await login(email, password)
            navigate('/dashboard')
        } catch (err) {
            if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
                setError('Registration service timed out while waking up. Please retry in a few seconds.')
            } else {
                setError(err.message || 'Registration failed')
            }
        }
        finally { setLoading(false) }
    }

    return (
        <div className="oq-auth">
            <div style={{ width: '100%', maxWidth: '440px', padding: '0 16px', position: 'relative', zIndex: 1 }}>
                <div className="oq-auth-card oq-fade-up">
                    <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, marginBottom: 22 }}>
                        <a href="/" aria-label="Back to OrQuanta homepage" style={{ textDecoration: 'none', display: 'inline-flex' }}>
                            <OrQuantaLogo variant="full" size={38} />
                        </a>
                        <a href="/" style={{ fontSize: 12.5, fontWeight: 500, color: 'var(--oq-text-2)', textDecoration: 'none' }}>
                            Home
                        </a>
                    </div>

                    <div className="oq-eyebrow" style={{ marginBottom: 10 }}>The Intelligence Infrastructure</div>
                    <h1 className="oq-page-title" style={{ fontSize: '1.375rem', marginBottom: 6 }}>
                        {mode === 'login' ? 'Welcome back' : 'Create your account'}
                    </h1>
                    <p className="oq-page-sub" style={{ fontSize: '0.875rem', marginBottom: 22 }}>
                        {mode === 'login'
                            ? 'Sign in to manage your models, inference, GPUs and agents.'
                            : 'Create an account to start building on OrQuanta.'}
                    </p>

                    {error && (
                        <div role="alert" className="oq-fade-up" style={{ display: 'flex', gap: 8, alignItems: 'flex-start', padding: '10px 12px', marginBottom: 16, borderRadius: 'var(--oq-r-sm)', background: 'var(--oq-danger-soft)', border: '1px solid rgba(248,113,113,0.30)', color: 'var(--oq-danger)', fontSize: '0.8125rem' }}>
                            <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                            <span>{error}</span>
                        </div>
                    )}

                    <form onSubmit={mode === 'login' ? handleLogin : handleRegister} noValidate>
                        {mode === 'register' && (
                            <div style={{ marginBottom: 14 }}>
                                <label htmlFor="reg-name" className="oq-label">Full name</label>
                                <input id="reg-name" className="oq-input" type="text" value={name} onChange={e => setName(e.target.value)} required minLength={2} placeholder="Ada Lovelace" autoComplete="name" />
                            </div>
                        )}
                        <div style={{ marginBottom: 14 }}>
                            <label htmlFor="auth-email" className="oq-label">Email address</label>
                            <input id="auth-email" className="oq-input" type="email" value={email} onChange={e => setEmail(e.target.value)} required placeholder="you@company.com" autoComplete="email" aria-invalid={!!error} />
                        </div>
                        <div style={{ marginBottom: mode === 'register' ? 8 : 12 }}>
                            <label htmlFor="auth-password" className="oq-label">Password</label>
                            <input id="auth-password" className="oq-input" type="password" value={password} onChange={e => setPassword(e.target.value)} required minLength={8} placeholder="At least 8 characters" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} aria-invalid={!!error} />
                        </div>
                        {mode === 'login' && (
                            <div style={{ textAlign: 'right', marginBottom: 16 }}>
                                <Link to="/forgot-password" style={{ fontSize: '0.8125rem', color: 'var(--oq-accent)', textDecoration: 'none', fontWeight: 500 }}>
                                    Forgot password?
                                </Link>
                            </div>
                        )}
                        {mode === 'register' && (
                            <p style={{ fontSize: 12, color: 'var(--oq-text-3)', marginBottom: 16, lineHeight: 1.5 }}>By creating an account you agree to our Terms of Service.</p>
                        )}
                        <button id="auth-submit" type="submit" className="oq-btn oq-btn-primary oq-btn-lg oq-btn-block" disabled={loading}>
                            {loading
                                ? <><Loader2 size={16} style={{ animation: 'spin 0.8s linear infinite' }} />{mode === 'login' ? 'Signing in...' : 'Creating account...'}</>
                                : mode === 'login' ? 'Sign in' : 'Create account'}
                        </button>
                    </form>

                    {/* OAuth SSO buttons */}
                    <div style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '20px 0 12px' }}>
                        <div style={{ flex: 1, height: 1, background: '#E2E8F0' }} />
                        <span style={{ color: '#94A3B8', fontSize: 12 }}>or continue with</span>
                        <div style={{ flex: 1, height: 1, background: '#E2E8F0' }} />
                    </div>
                    <div style={{ display: 'flex', gap: 10, marginBottom: 16 }}>
                        <a href={`${API}/auth/google/login`} className="oq-btn oq-btn-secondary" style={{ flex: 1 }}>
                            <svg width="15" height="15" viewBox="0 0 24 24"><path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/><path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/><path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l3.66-2.84z"/><path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/></svg>
                            Google
                        </a>
                        <a href={`${API}/auth/github/login`} className="oq-btn oq-btn-secondary" style={{ flex: 1 }}>
                            <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.531 1.032 1.531 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z"/></svg>
                            GitHub
                        </a>
                    </div>

                    <div style={{ marginTop: 4, paddingTop: 16, borderTop: '1px solid var(--oq-border)', textAlign: 'center', fontSize: '0.8125rem', color: 'var(--oq-text-2)' }}>
                        {mode === 'login' ? (
                            <>New to OrQuanta?{' '}
                                <button onClick={() => switchMode('register')} className="oq-btn oq-btn-ghost oq-btn-sm" style={{ height: 'auto', padding: 0, color: 'var(--oq-accent)', fontSize: '0.8125rem' }}>
                                    Create an account
                                </button>
                            </>
                        ) : (
                            <>Already have an account?{' '}
                                <button onClick={() => switchMode('login')} className="oq-btn oq-btn-ghost oq-btn-sm" style={{ height: 'auto', padding: 0, color: 'var(--oq-accent)', fontSize: '0.8125rem' }}>
                                    Sign in
                                </button>
                            </>
                        )}
                    </div>
                </div>
                <div style={{ marginTop: 18, textAlign: 'center', fontSize: 12, color: 'var(--oq-text-3)', display: 'flex', flexDirection: 'column', gap: 6 }}>
                    <span>Open AI Infrastructure · Models, Inference, GPU Cloud &amp; Agents</span>
                    <a href="/" style={{ color: 'var(--oq-accent)', textDecoration: 'none', fontWeight: 500 }}>
                        ← Return to OrQuanta homepage
                    </a>
                </div>
            </div>
        </div>
    )
}

/* "" Carbon Tracker (estimated from real executed GPU-hours) "" */
function CarbonTrackerPage() {
    const { token } = useAuth()
    const [jobs, setJobs] = useState([])
    const [loading, setLoading] = useState(true)

    useEffect(() => {
        if (!token) return
        fetch(`${API}/api/v1/jobs?limit=100`, { headers: { Authorization: `Bearer ${token}` } })
            .then(r => r.ok ? r.json() : { jobs: [] })
            .then(d => setJobs(d.jobs || []))
            .catch(() => setJobs([]))
            .finally(() => setLoading(false))
    }, [token])

    const gpuHours = jobs.reduce((acc, j) => acc + ((Number(j.duration_seconds) || 0) / 3600) * (Number(j.gpu_count) || 1), 0)
    // Standard estimate: ~0.40 kW per GPU * 0.475 kg CO2/kWh global average grid intensity
    const estKwh = gpuHours * 0.4
    const estKgCo2 = estKwh * 0.475

    return (
        <div className="space-y-6 animate-fade-in">
            <div>
                <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>Carbon Tracker</h1>
                <p className="text-slate-400 text-sm mt-0.5">Estimated energy &amp; emissions from executed GPU job hours (0.40 kW/GPU · 0.475 kg CO₂/kWh reference factor)</p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                {[
                    { icon: Zap, title: 'Tracked GPU Hours', value: loading ? '…' : `${gpuHours.toFixed(2)} hrs`, desc: `Across ${jobs.length} job(s)`, color: '#10b981' },
                    { icon: Globe, title: 'Est. Energy', value: loading ? '…' : `${estKwh.toFixed(2)} kWh`, desc: 'Estimated from GPU runtime', color: '#3b82f6' },
                    { icon: BarChart2, title: 'Est. Emissions', value: loading ? '…' : `${estKgCo2.toFixed(3)} kg CO₂`, desc: 'Estimate only (no grid API configured)', color: '#8b5cf6' },
                ].map(c => (
                    <div key={c.title} className="glass-card p-5">
                        <div style={{ marginBottom: 12, width: 40, height: 40, borderRadius: 10, background: c.color + '12', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                            <c.icon size={20} color={c.color} />
                        </div>
                        <div className="text-2xl font-bold mb-1" style={{ color: 'var(--text-primary)' }}>{c.value}</div>
                        <h3 className="font-semibold text-sm mb-1" style={{ color: 'var(--text-primary)' }}>{c.title}</h3>
                        <p className="text-xs text-slate-500 leading-relaxed">{c.desc}</p>
                    </div>
                ))}
            </div>
        </div>
    )
}





/* "" Protected App Layout "" */
const ROUTE_TITLES = {
    '/dashboard': 'Dashboard',
    '/goals': 'Submit Goal',
    '/agents': 'Agent Monitor',
    '/jobs': 'Job Manager',
    '/schedules': 'Schedules',
    '/costs': 'Cost Analytics',
    '/audit': 'Audit Log',
    '/carbon': 'Carbon Tracker',
    '/billing': 'Billing & Plans',
    '/webhooks': 'Webhooks',
    '/free': 'Free GPU',
    '/pricing': 'Live Pricing',
    '/settings': 'Settings',
    '/vero': 'Vero',
    '/nemoclaw': 'NemoClaw',
    '/uix': 'UIXAgent',
    '/help': 'Help Center',
    '/marketplace': 'Marketplace',
}

/* "" Public Layout (no sidebar, no auth required) "" */
function PublicLayout({ children }) {
    const [mobileOpen, setMobileOpen] = useState(false)
    const location = useLocation()

    useEffect(() => {
        document.title = 'OrQuanta — Autonomous GPU Cloud Orchestration'
    }, [location.pathname])

    return (
        <div className="oq-app oq-app-public">
            <main className="oq-main-public">
                <ErrorBoundary>
                    <Suspense fallback={
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '40vh', gap: 10 }}>
                            <Loader2 size={24} style={{ animation: 'spin 0.8s linear infinite' }} />
                            <span style={{ color: '#94A3B8', fontSize: '0.9rem' }}>Loading…</span>
                        </div>
                    }>
                        {children}
                    </Suspense>
                </ErrorBoundary>
            </main>
        </div>
    )
}

function AppLayout() {
    const [mobileOpen, setMobileOpen] = useState(false)
    const [collapsed, setCollapsed] = useState(() => {
        try { return localStorage.getItem('orquanta_sidebar_collapsed') === 'true' } catch { return false }
    })
    const navigate = useNavigate()
    const location = useLocation()
    const { paletteOpen, setPaletteOpen, shortcutsOpen, setShortcutsOpen } = useCommandPalette(navigate)

    const toggleCollapse = () => {
        setCollapsed((v) => {
            const next = !v
            try { localStorage.setItem('orquanta_sidebar_collapsed', String(next)) } catch { /* ignore */ }
            return next
        })
    }

    // Light-first default for all authenticated routes. Dark mode is an optional
    // future user preference; code/terminal panels keep their own dark styling.
    const isDark = false

    // Per-route document.title
    useEffect(() => {
        const page = ROUTE_TITLES[location.pathname] || 'Overview'
        document.title = `OrQuanta — ${page}`
    }, [location.pathname])

    // Close the mobile drawer on route change
    useEffect(() => { setMobileOpen(false) }, [location.pathname])

    return (
        <div className={`oq-app ${isDark ? 'dark' : ''}`}>
            <a href="#oq-main-content" className="oq-skip-link">Skip to main content</a>
            <DarkSidebar
                mobileOpen={mobileOpen}
                onNavigate={() => setMobileOpen(false)}
                collapsed={collapsed}
                onToggleCollapse={toggleCollapse}
            />
            {mobileOpen && (
                <div className="oq-scrim" onClick={() => setMobileOpen(false)} />
            )}

            <div className={`oq-shell-main ${collapsed ? 'oq-shell-collapsed' : ''}`}>
                <Topbar onMenuClick={() => setMobileOpen(true)} onOpenSearch={() => setPaletteOpen(true)} />
            <main id="oq-main-content" tabIndex={-1} className={`oq-main ${isDark ? 'oq-main-dark' : 'oq-main-light'}`}>
                <ErrorBoundary>
                        <Suspense fallback={
                            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '40vh', gap: 10 }}>
                                <Loader2 size={24} style={{ animation: 'spin 0.8s linear infinite' }} />
                                <span style={{ color: '#94A3B8', fontSize: '0.9rem' }}>Loading page…</span>
                            </div>
                        }>
                            <Routes>
                            {/* New dark OrQuanta pages */}
                            <Route path="/platform" element={<PlatformHome />} />
                            <Route path="/studio" element={<Workspace />} />
                            <Route path="/playground" element={<PlaygroundPage />} />
                            <Route path="/code" element={<CodeStudioPage />} />
                            <Route path="/inference" element={<InferencePage />} />
                            <Route path="/gpu" element={<GpuCloudPage />} />
                            <Route path="/api-keys" element={<ApiKeysPage />} />
                            {/* Legacy pages (preserved) */}
                            <Route path="/dashboard" element={<Dashboard />} />
                            <Route path="/goals" element={<GoalSubmit />} />
                            <Route path="/agents" element={<AgentMonitor />} />
                            <Route path="/jobs" element={<JobManager />} />
                            <Route path="/schedules" element={<SchedulesPage />} />
                            <Route path="/costs" element={<CostAnalytics />} />
                            <Route path="/audit" element={<AuditLog />} />
                            <Route path="/carbon" element={<CarbonTrackerPage />} />
                            <Route path="/billing" element={<BillingPage />} />
                            <Route path="/webhooks" element={<WebhooksPage />} />
                            <Route path="/free" element={<FreeTier />} />
                            <Route path="/pricing" element={<LivePricing />} />
                            <Route path="/settings" element={<ProfilePage />} />
                            <Route path="/provider-keys" element={<ProviderKeysPage />} />
                            <Route path="/knowledge" element={<KnowledgePage />} />
                            <Route path="/vero" element={<VeroControl />} />
                            <Route path="/nemoclaw" element={<NemoClawPage />} />
                            <Route path="/uix" element={<UIXAgentPage />} />
                            <Route path="/self-improvement" element={<SelfImprovementPage />} />
                            <Route path="/models" element={<ModelHubPage />} />
                            <Route path="/deploy" element={<DeploymentWizardPage />} />
                            <Route path="/trust" element={<TrustCentrePage />} />
                            <Route path="/observe" element={<ObservabilityCentrePage />} />
                            <Route path="/marketplace" element={<MarketplacePage />} />
                            <Route path="/admin" element={<AdminPage />} />
                            <Route path="/help" element={<HelpPage />} />
                            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
                            <Route path="*" element={<NotFound />} />
                        </Routes>
                        </Suspense>
                    </ErrorBoundary>
                </main>
            </div>

            {paletteOpen && <CommandPalette onClose={() => setPaletteOpen(false)} onNavigate={navigate} />}
            {shortcutsOpen && <ShortcutsModal onClose={() => setShortcutsOpen(false)} />}
            <Toaster />
        </div>
    )
}

function NotFound() {
    return (
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', minHeight: '60vh', gap: 16, textAlign: 'center', padding: '2rem' }}>
            <div style={{ fontSize: 64, opacity: 0.15 }}>404</div>
            <h2 style={{ fontSize: '1.5rem', fontWeight: 700, color: '#0F172A', margin: 0 }}>Page not found</h2>
            <p style={{ color: '#94A3B8', margin: 0 }}>The page you're looking for doesn't exist or was moved.</p>
            <Link to="/dashboard" style={{ marginTop: 8, padding: '0.625rem 1.5rem', borderRadius: 10, background: 'linear-gradient(135deg,#7C6BF0,#9B8BF4)', color: '#fff', fontWeight: 600, textDecoration: 'none', fontSize: '0.9rem' }}>
                ← Back to Dashboard
            </Link>
        </div>
    )
}

function resolveRouterBasename() {
    const configured = (import.meta.env.BASE_URL || '/').replace(/\/$/, '')
    if (typeof window !== 'undefined' && configured && configured !== '/') {
        const p = window.location.pathname
        if (p === configured || p.startsWith(`${configured}/`)) {
            return configured
        }
        // When built with base '/app/' but served at root (e.g. FastAPI direct localhost:8000/),
        // allow React Router to resolve '/' and SPA routes cleanly from root as well.
        return '/'
    }
    return configured || '/'
}

function VerifyEmailPage() {
    const [status, setStatus] = useState('verifying')
    const [message, setMessage] = useState('Confirming your verification link...')
    useEffect(() => {
        const params = new URLSearchParams(window.location.search)
        const token = params.get('token')
        if (!token) {
            setStatus('error')
            setMessage('Missing verification token in URL.')
            return
        }
        fetch(`${API}/auth/verify-email`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token }),
        })
            .then(async (r) => {
                const body = await r.json().catch(() => ({}))
                if (r.ok && body.verified) {
                    setStatus('verified')
                    setMessage(`Verified ${body.email}. You can now use all workspace features.`)
                } else {
                    setStatus('error')
                    setMessage(body.detail || body.error || 'Verification link is invalid or expired.')
                }
            })
            .catch(() => {
                setStatus('error')
                setMessage('Network error while verifying email.')
            })
    }, [])
    return (
        <div style={{ minHeight: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: '#F7F8FA', padding: 24 }}>
            <div style={{ maxWidth: 420, width: '100%', background: '#FFFFFF', border: '1px solid #E4E7EC', borderRadius: 16, padding: 28, textAlign: 'center' }}>
                <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 18 }}>
                    <OrQuantaLogo variant="full" size={34} />
                </div>
                <h1 style={{ fontSize: '1.25rem', fontWeight: 700, color: '#151922', marginBottom: 10 }}>
                    {status === 'verifying' ? 'Verifying Email' : status === 'verified' ? 'Email Verified' : 'Verification Failed'}
                </h1>
                <p style={{ fontSize: 14, color: '#657080', lineHeight: 1.6, marginBottom: 20 }}>{message}</p>
                <Link to="/dashboard" className="oq-btn oq-btn-primary" style={{ display: 'inline-flex' }}>
                    Continue to Console
                </Link>
            </div>
        </div>
    )
}

function ConsoleIndexRedirect() {
    const { isAuth } = useAuth()
    return <Navigate to={isAuth ? '/dashboard' : '/login'} replace />
}

/* "" Root App "" */
export default function App() {
    const routerBasename = resolveRouterBasename()
    const isConsoleMount = routerBasename === '/app'
    return (
        <ErrorBoundary>
            <AuthProvider>
                <BrowserRouter basename={routerBasename}>
                    <Routes>
                        {/* Public homepage on '/', console redirect on '/app/' */}
                        <Route path="/" element={
                            isConsoleMount ? (
                                <ConsoleIndexRedirect />
                            ) : (
                                <PublicLayout>
                                    <LandingPage />
                                </PublicLayout>
                            )
                        } />
                        <Route path="/login" element={<LoginPage />} />
                        <Route path="/verify-email" element={<VerifyEmailPage />} />
                        <Route path="/forgot-password" element={
                            <Suspense fallback={null}>
                                <ForgotPasswordPage />
                            </Suspense>
                        } />
                        {/* Protected routes - auth required (AppLayout renders the full route table) */}
                        <Route path="*" element={<ProtectedRoutes />} />
                    </Routes>
                    <PwaLayer />
                    <ConsentBanner />
                </BrowserRouter>
            </AuthProvider>
        </ErrorBoundary>
    )
}

function ProtectedRoutes() {
    const { isAuth } = useAuth()
    const navigate = useNavigate()
    
    useEffect(() => {
        if (!isAuth) {
            navigate('/login')
        }
    }, [isAuth, navigate])
    
    if (!isAuth) {
        return null // Will redirect via useEffect
    }
    
    return (
        <>
            <OrQuantaAssistant />
            <OnboardingWizard />
            <AppLayout />
        </>
    )
}



