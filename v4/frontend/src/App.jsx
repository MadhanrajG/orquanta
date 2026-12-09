import { BrowserRouter, Routes, Route, NavLink, Navigate, useNavigate, useLocation, Link } from 'react-router-dom'
import { useState, useEffect, createContext, useContext, Component, lazy, Suspense } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { useAppStore } from './store'
import { API, extractApiError } from './api'
import {
    LayoutDashboard, Target, Server, DollarSign,
    ScrollText, Zap, LogOut, Menu, X, AlertTriangle, Leaf, Gift, BarChart2,
    Settings, HelpCircle, Loader2, CreditCard, Globe, Brain, Wand2, Crown, Clock, TrendingUp, Layers, Store,
    Eye, EyeOff, Mail, CheckCircle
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

function decodeJwtClaims(token) {
    try {
        return JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    } catch { return {} }
}

function formatOAuthError(code) {
    const map = {
        google_not_configured: 'Google sign-in is not enabled on this server yet. Use email and password below.',
        github_not_configured: 'GitHub sign-in is not enabled on this server yet. Use email and password below.',
        oauth_exchange_failed: 'Single sign-on session expired before completing. Please try signing in again.',
        invalid_state: 'Sign-in security check expired. Please try again.',
        account_disabled: 'This account has been disabled. Please contact support.',
    }
    return map[code] || 'Single sign-on could not be completed. Please try again or use email and password.'
}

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
    const [oauthBannerError, setOauthBannerError] = useState('')

    // OAuth redirect token capture " swaps single-use code (+ HttpOnly cookie) for short-lived 15-min JWT
    useEffect(() => {
        const params = new URLSearchParams(window.location.search)
        const oauthCode = params.get('oauth_code')
        const oauthError = params.get('error')
        if (oauthCode) {
            window.history.replaceState({}, '', window.location.pathname.includes('/app') ? '/app' : window.location.pathname)
            fetch(`${API}/auth/oauth/exchange`, {
                method: 'POST',
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ code: oauthCode }),
                signal: AbortSignal.timeout(30000),
            })
                .then(r => (r.ok ? r.json() : Promise.reject(new Error('exchange failed'))))
                .then(data => {
                    const claims = decodeJwtClaims(data.access_token)
                    const u = { email: claims.email || '', role: claims.role || 'member' }
                    localStorage.setItem('orquanta_token', data.access_token)
                    localStorage.setItem('orquanta_user', JSON.stringify(u))
                    setUser(u)
                    setToken(data.access_token)
                })
                .catch(() => setOauthBannerError(formatOAuthError('oauth_exchange_failed')))
        } else if (oauthError) {
            setOauthBannerError(formatOAuthError(oauthError))
            window.history.replaceState({}, '', window.location.pathname)
        }
    }, [])

    // Proactively evict token when it expires during the session
    useEffect(() => {
        if (!token) return
        try {
            const payload = decodeJwtClaims(token)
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
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email, password }),
                signal: AbortSignal.timeout(30000),
            })
        } catch (err) {
            if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
                throw new Error('Authentication service timed out while waking up. Please retry in a few seconds.')
            }
            throw new Error('We could not connect to the server. Please try again.')
        }
        if (!res.ok) {
            const ct = res.headers.get('content-type') || ''
            if (res.status >= 502 && !ct.includes('application/json')) {
                throw new Error('The authentication service is temporarily unavailable. Please retry in a few seconds.')
            }
            const err = await res.json().catch(() => ({}))
            const fallback = err.detail || err.error || (res.status === 503 ? 'The authentication service is temporarily unavailable. Please retry in a few seconds.' : 'Invalid email or password.')
            const authErr = new Error(extractApiError(err, typeof fallback === 'string' ? fallback : 'Invalid email or password.'))
            authErr.status = res.status
            authErr.code = err.code || ''
            throw authErr
        }
        const data = await res.json()
        setToken(data.access_token)
        const payload = decodeJwtClaims(data.access_token)
        const u = { email: payload.email || email, role: payload.role || 'member' }
        setUser(u)
        setOauthBannerError('')
        localStorage.setItem('orquanta_token', data.access_token)
        localStorage.setItem('orquanta_user', JSON.stringify(u))
    }

    const logout = async () => {
        const currentToken = token || localStorage.getItem('orquanta_token')
        setToken(null); setUser(null)
        localStorage.removeItem('orquanta_token')
        localStorage.removeItem('orquanta_user')
        if (currentToken) {
            try {
                await fetch(`${API}/auth/logout`, {
                    method: 'POST',
                    credentials: 'include',
                    keepalive: true,
                    headers: { Authorization: `Bearer ${currentToken}` },
                    signal: AbortSignal.timeout(2500),
                })
            } catch { /* best-effort revocation before redirect */ }
        }
        // Navigate to landing page (respect the /app/ deployment base path)
        window.location.href = import.meta.env.BASE_URL || '/'
    }

    useEffect(() => {
        const handleExpired = () => { if (token) logout() }
        window.addEventListener('orquanta:auth-expired', handleExpired)
        return () => window.removeEventListener('orquanta:auth-expired', handleExpired)
    }, [token])

    return (
        <AuthContext.Provider value={{ token, user, login, logout, isAuth: !!token, oauthBannerError, clearOAuthError: () => setOauthBannerError('') }}>
            {children}
        </AuthContext.Provider>
    )
}

/* "" Login Page "" */
function LoginPage() {
    const { login, isAuth, oauthBannerError, clearOAuthError } = useAuth()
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
    const [confirmPassword, setConfirmPassword] = useState('')
    const [showPassword, setShowPassword] = useState(false)
    const [error, setError] = useState('')
    const [notice, setNotice] = useState('')
    const [needsVerify, setNeedsVerify] = useState(false)
    const [resending, setResending] = useState(false)
    const [loading, setLoading] = useState(false)

    const displayedError = error || oauthBannerError

    const switchMode = (m) => {
        setMode(m)
        setError('')
        setNotice('')
        setNeedsVerify(false)
        clearOAuthError()
    }

    useEffect(() => {
        if (isAuth) navigate('/dashboard')
    }, [isAuth, navigate])

    const isValidEmail = (val) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(val || '').trim())

    const handleResendVerification = async () => {
        const cleanEmail = email.trim().toLowerCase()
        if (!isValidEmail(cleanEmail)) {
            setError('Enter your valid email address first to resend verification.')
            return
        }
        setResending(true); setError(''); setNotice('')
        try {
            const res = await fetch(`${API}/auth/request-verification`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email: cleanEmail }),
                signal: AbortSignal.timeout(30000),
            })
            const body = await res.json().catch(() => ({}))
            if (res.ok) {
                setNotice(body.message || 'If that email is registered, a verification link has been sent.')
            } else {
                setError(extractApiError(body, 'Unable to resend verification email. Please try again.'))
            }
        } catch {
            setError('We could not connect to the server. Please try again.')
        } finally {
            setResending(false)
        }
    }

    const handleLogin = async (e) => {
        e.preventDefault()
        if (loading) return
        setError(''); setNotice(''); setNeedsVerify(false); clearOAuthError()
        const cleanEmail = email.trim().toLowerCase()
        if (!isValidEmail(cleanEmail)) {
            setError('Enter a valid email address.')
            return
        }
        if (!password) {
            setError('Enter your password.')
            return
        }
        setLoading(true)
        try {
            await login(cleanEmail, password)
            navigate('/dashboard')
        } catch (err) {
            const msg = err.message || 'Invalid email or password.'
            setError(msg)
            if (err?.code === 'EMAIL_NOT_VERIFIED' || /verify your email/i.test(msg)) {
                setNeedsVerify(true)
            }
        } finally {
            setLoading(false)
        }
    }

    const handleRegister = async (e) => {
        e.preventDefault()
        if (loading) return
        setError(''); setNotice(''); setNeedsVerify(false); clearOAuthError()
        const cleanName = name.trim()
        const cleanEmail = email.trim().toLowerCase()
        if (cleanName.length < 2) {
            setError('Enter your full name (at least 2 characters).')
            return
        }
        if (!isValidEmail(cleanEmail)) {
            setError('Enter a valid email address.')
            return
        }
        if (password.length < 8) {
            setError('Password must be at least 8 characters.')
            return
        }
        if (password !== confirmPassword) {
            setError('Passwords do not match.')
            return
        }
        setLoading(true)
        try {
            const res = await fetch(`${API}/auth/register`, {
                method: 'POST',
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email: cleanEmail, password, name: cleanName }),
                signal: AbortSignal.timeout(30000),
            })
            if (!res.ok) {
                const ct = res.headers.get('content-type') || ''
                if (res.status >= 502 && !ct.includes('application/json')) {
                    throw new Error('The authentication service is temporarily unavailable. Please retry in a few seconds.')
                }
                const err = await res.json().catch(() => ({}))
                const fallback = err.detail || err.error || 'Registration failed.'
                throw new Error(extractApiError(err, typeof fallback === 'string' ? fallback : 'Registration failed.'))
            }
            const data = await res.json().catch(() => ({}))
            if (data.verification_required || !data.access_token) {
                setNeedsVerify(true)
                setNotice(data.message || 'Account created. Please verify your email before signing in.')
                setMode('login')
                return
            }
            await login(cleanEmail, password)
            navigate('/dashboard')
        } catch (err) {
            if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
                setError('Registration service timed out while waking up. Please retry in a few seconds.')
            } else {
                setError(err.message || 'Registration failed.')
            }
        } finally {
            setLoading(false)
        }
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

                    {notice && (
                        <div role="status" className="oq-fade-up" style={{ display: 'flex', gap: 8, alignItems: 'flex-start', padding: '10px 12px', marginBottom: 14, borderRadius: 'var(--oq-r-sm)', background: 'rgba(21,155,101,0.08)', border: '1px solid rgba(21,155,101,0.30)', color: '#159B65', fontSize: '0.8125rem' }}>
                            <CheckCircle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                            <span>{notice}</span>
                        </div>
                    )}

                    {displayedError && (
                        <div id="auth-error-alert" role="alert" className="oq-fade-up" style={{ display: 'flex', flexDirection: 'column', gap: 8, padding: '10px 12px', marginBottom: 16, borderRadius: 'var(--oq-r-sm)', background: 'var(--oq-danger-soft)', border: '1px solid rgba(248,113,113,0.30)', color: 'var(--oq-danger)', fontSize: '0.8125rem' }}>
                            <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
                                <AlertTriangle size={15} style={{ flexShrink: 0, marginTop: 1 }} />
                                <span>{displayedError}</span>
                            </div>
                            {needsVerify && (
                                <button
                                    type="button"
                                    onClick={handleResendVerification}
                                    disabled={resending}
                                    className="oq-btn oq-btn-secondary oq-btn-sm"
                                    style={{ alignSelf: 'flex-start' }}
                                >
                                    {resending ? 'Sending verification link...' : 'Resend verification email'}
                                </button>
                            )}
                        </div>
                    )}

                    <form onSubmit={mode === 'login' ? handleLogin : handleRegister} noValidate aria-describedby={displayedError ? 'auth-error-alert' : undefined}>
                        {mode === 'register' && (
                            <div style={{ marginBottom: 14 }}>
                                <label htmlFor="reg-name" className="oq-label">Full name</label>
                                <input id="reg-name" className="oq-input" type="text" value={name} onChange={e => setName(e.target.value)} required minLength={2} placeholder="Ada Lovelace" autoComplete="name" />
                            </div>
                        )}
                        <div style={{ marginBottom: 14 }}>
                            <label htmlFor="auth-email" className="oq-label">Email address</label>
                            <input id="auth-email" className="oq-input" type="email" value={email} onChange={e => setEmail(e.target.value)} required placeholder="you@company.com" autoComplete="email" aria-invalid={!!displayedError} />
                        </div>
                        <div style={{ marginBottom: mode === 'register' ? 14 : 12 }}>
                            <label htmlFor="auth-password" className="oq-label">Password</label>
                            <div style={{ position: 'relative' }}>
                                <input
                                    id="auth-password"
                                    className="oq-input"
                                    type={showPassword ? 'text' : 'password'}
                                    value={password}
                                    onChange={e => setPassword(e.target.value)}
                                    required
                                    minLength={8}
                                    placeholder="At least 8 characters"
                                    autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                                    aria-invalid={!!displayedError}
                                    style={{ paddingRight: 42 }}
                                />
                                <button
                                    type="button"
                                    onClick={() => setShowPassword(v => !v)}
                                    aria-label={showPassword ? 'Hide password' : 'Show password'}
                                    style={{
                                        position: 'absolute', right: 10, top: '50%', transform: 'translateY(-50%)',
                                        background: 'none', border: 'none', cursor: 'pointer', color: 'var(--oq-text-2)',
                                        display: 'inline-flex', alignItems: 'center', justifyContent: 'center', padding: 4,
                                    }}
                                >
                                    {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                                </button>
                            </div>
                        </div>
                        {mode === 'register' && (
                            <div style={{ marginBottom: 10 }}>
                                <label htmlFor="auth-confirm-password" className="oq-label">Confirm password</label>
                                <input
                                    id="auth-confirm-password"
                                    className="oq-input"
                                    type={showPassword ? 'text' : 'password'}
                                    value={confirmPassword}
                                    onChange={e => setConfirmPassword(e.target.value)}
                                    required
                                    minLength={8}
                                    placeholder="Re-enter your password"
                                    autoComplete="new-password"
                                    aria-invalid={!!displayedError}
                                />
                            </div>
                        )}
                        {mode === 'login' && (
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
                                <Link to="/resend-verification" style={{ fontSize: '0.8125rem', color: 'var(--oq-text-2)', textDecoration: 'none' }}>
                                    Verify email
                                </Link>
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
                                <button type="button" onClick={() => switchMode('register')} className="oq-btn oq-btn-ghost oq-btn-sm" style={{ height: 'auto', padding: 0, color: 'var(--oq-accent)', fontSize: '0.8125rem' }}>
                                    Create an account
                                </button>
                            </>
                        ) : (
                            <>Already have an account?{' '}
                                <button type="button" onClick={() => switchMode('login')} className="oq-btn oq-btn-ghost oq-btn-sm" style={{ height: 'auto', padding: 0, color: 'var(--oq-accent)', fontSize: '0.8125rem' }}>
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
    const [hasToken] = useState(() => Boolean(new URLSearchParams(window.location.search).get('token')))
    const [status, setStatus] = useState(() => (hasToken ? 'verifying' : 'resend'))
    const [message, setMessage] = useState(() => (hasToken ? 'Confirming your verification link...' : 'Enter your account email to receive a new verification link.'))
    const [resendEmail, setResendEmail] = useState('')
    const [sending, setSending] = useState(false)

    useEffect(() => {
        const params = new URLSearchParams(window.location.search)
        const token = params.get('token')
        if (!token) return
        fetch(`${API}/auth/verify-email`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token }),
            signal: AbortSignal.timeout(30000),
        })
            .then(async (r) => {
                const body = await r.json().catch(() => ({}))
                if (r.ok && body.verified) {
                    setStatus('verified')
                    setMessage(
                        body.already_verified
                            ? `Email ${body.email} is already verified. You can sign in anytime.`
                            : `Verified ${body.email}. Your account email is confirmed.`
                    )
                } else {
                    setStatus('error')
                    setMessage(extractApiError(body, 'Verification link is invalid or expired.'))
                }
            })
            .catch(() => {
                setStatus('error')
                setMessage('We could not connect to the server while verifying your email.')
            })
    }, [])

    const handleResend = async (e) => {
        e.preventDefault()
        const clean = resendEmail.trim().toLowerCase()
        if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(clean)) {
            setStatus('error'); setMessage('Enter a valid email address.'); return
        }
        setSending(true)
        try {
            const res = await fetch(`${API}/auth/request-verification`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ email: clean }),
                signal: AbortSignal.timeout(30000),
            })
            const body = await res.json().catch(() => ({}))
            if (res.ok) {
                setStatus('sent')
                setMessage(body.message || 'If that email is registered, a verification link has been sent.')
            } else {
                setStatus('error')
                setMessage(extractApiError(body, 'Unable to send verification link.'))
            }
        } catch {
            setStatus('error')
            setMessage('We could not connect to the server. Please try again.')
        } finally {
            setSending(false)
        }
    }

    return (
        <div className="oq-auth" style={{ padding: 24 }}>
            <div className="oq-auth-card" style={{ maxWidth: 440, width: '100%', textAlign: 'center' }}>
                <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 18 }}>
                    <OrQuantaLogo variant="full" size={34} />
                </div>
                <h1 className="oq-page-title" style={{ fontSize: '1.25rem', marginBottom: 10 }}>
                    {status === 'verifying' ? 'Verifying Email' : status === 'verified' ? 'Email Verified' : status === 'sent' ? 'Check Your Inbox' : status === 'resend' ? 'Verify Your Email' : 'Verification Failed'}
                </h1>
                <p style={{ fontSize: 14, color: 'var(--oq-text-2)', lineHeight: 1.6, marginBottom: 20 }}>{message}</p>

                {(status === 'resend' || status === 'error') && (
                    <form onSubmit={handleResend} noValidate style={{ textAlign: 'left', marginBottom: 18 }}>
                        <label htmlFor="verify-resend-email" className="oq-label">Account email address</label>
                        <div style={{ display: 'flex', gap: 8 }}>
                            <input
                                id="verify-resend-email"
                                type="email"
                                className="oq-input"
                                value={resendEmail}
                                onChange={(e) => setResendEmail(e.target.value)}
                                placeholder="you@company.com"
                                required
                                autoComplete="email"
                            />
                            <button type="submit" className="oq-btn oq-btn-primary" disabled={sending} style={{ whiteSpace: 'nowrap' }}>
                                {sending ? 'Sending...' : 'Send link'}
                            </button>
                        </div>
                    </form>
                )}

                <div style={{ display: 'flex', justifyContent: 'center', gap: 12 }}>
                    <Link to="/login" className="oq-btn oq-btn-secondary">
                        Sign in
                    </Link>
                    {status === 'verified' && (
                        <Link to="/dashboard" className="oq-btn oq-btn-primary">
                            Continue to Console
                        </Link>
                    )}
                </div>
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
                        <Route path="/resend-verification" element={<VerifyEmailPage />} />
                        <Route path="/forgot-password" element={
                            <Suspense fallback={null}>
                                <ForgotPasswordPage />
                            </Suspense>
                        } />
                        <Route path="/reset-password" element={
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



