import { useState, useEffect } from 'react'
import { motion } from 'framer-motion'
import { User, Key, Bell, Shield, Save, Eye, EyeOff, Copy, RefreshCw, CheckCircle, Plus, Trash2, Globe, Zap, ChevronDown, ChevronRight, ExternalLink } from 'lucide-react'
import { useAuth } from '../App.jsx'
import { deviceNotificationsSupported, deviceNotificationPermission, deviceNotificationsOptedIn, requestDeviceNotifications, disableDeviceNotifications } from '../lib/notify.js'
import { useI18n } from '../i18n/index.jsx'
import { CURRENCIES, currencyForLocale, formatPrice, convertFromUsd } from '../lib/currency.js'

const API = import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_API_URL || ''

export default function ProfilePage() {
    const { user, token } = useAuth()
    const { locale, locales, setLocale } = useI18n()
    const [currency, setCurrencyState] = useState(() => {
        try { const s = localStorage.getItem('orquanta_currency'); if (s && CURRENCIES.includes(s)) return s } catch {}
        return currencyForLocale(locale)
    })
    const setCurrency = (c) => { setCurrencyState(c); try { localStorage.setItem('orquanta_currency', c) } catch {} }
    const [tab, setTab] = useState('profile')
    const [saving, setSaving] = useState(false)
    const [saved, setSaved] = useState(false)
    const [showPass, setShowPass] = useState(false)
    const [apiKeyCopied, setApiKeyCopied] = useState(false)

    // Bug 5 fix: initialize from email (name is not stored in auth context)
    const [profileForm, setProfileForm] = useState({
        full_name: user?.name || user?.email?.split('@')[0] || '',
        email: user?.email || '',
    })
    const [emailVerified, setEmailVerified] = useState(false)
    const [verifyMsg, setVerifyMsg] = useState('')
    const [verifySending, setVerifySending] = useState(false)
    const [passForm, setPassForm] = useState({ current: '', next: '', confirm: '' })
    const [error, setError] = useState('')

    // Bug 7 fix: notification toggle state managed in React
    const NOTIFICATION_ITEMS = [
        { id: 'job_complete', label: 'Job completion alerts', desc: 'Get notified when your GPU jobs finish' },
        { id: 'cost_threshold', label: 'Cost threshold warnings', desc: 'Alert when daily spend exceeds 80% of budget' },
        { id: 'agent_failure', label: 'Agent failure alerts', desc: 'Notify on healing agent interventions' },
        { id: 'weekly_summary', label: 'Weekly spend summary', desc: 'Email digest every Monday at 9am' },
    ]
    const [notifState, setNotifState] = useState(() =>
        Object.fromEntries(NOTIFICATION_ITEMS.map(n => [n.id, true]))
    )
    const [notifSaved, setNotifSaved] = useState(false)

    // Device (OS) notifications opt-in — local only, no remote push backend.
    const [deviceNotif, setDeviceNotif] = useState(() => ({
        supported: deviceNotificationsSupported(),
        permission: deviceNotificationPermission(),
        optedIn: deviceNotificationsOptedIn(),
    }))
    const requestDeviceNotif = async () => {
        const perm = await requestDeviceNotifications()
        setDeviceNotif({ supported: deviceNotificationsSupported(), permission: perm, optedIn: perm === 'granted' })
    }
    const disableDeviceNotif = () => {
        disableDeviceNotifications()
        setDeviceNotif(s => ({ ...s, optedIn: false }))
    }

    // API key management state
    const [apiKeys, setApiKeys] = useState([])
    const [newKeyName, setNewKeyName] = useState('')
    const [createdKey, setCreatedKey] = useState(null) // shown once after creation
    const [keyCopied, setKeyCopied] = useState(false)
    const [keyLoading, setKeyLoading] = useState(false)

    // Webhook management state
    const WEBHOOK_EVENTS = ['job_completed', 'job_failed', 'job_started', 'cost_alert', 'agent_failure']
    const [webhooks, setWebhooks] = useState([])
    const [webhookForm, setWebhookForm] = useState({ url: '', events: ['job_completed', 'job_failed'], description: '' })
    const [webhookLoading, setWebhookLoading] = useState(false)
    const [webhookError, setWebhookError] = useState('')
    const [testingWebhook, setTestingWebhook] = useState(null) // id being tested
    const [testResult, setTestResult] = useState({}) // id ' {success, http_status}
    const [deliveries, setDeliveries] = useState({}) // id ' delivery[]
    const [expandedDeliveries, setExpandedDeliveries] = useState(null) // id or null
    const [copiedInbound, setCopiedInbound] = useState(null) // id whose inbound URL was copied

    useEffect(() => {
        if (!token) return
        fetch(`${API}/api/v1/auth/me`, { headers: { Authorization: `Bearer ${token}` } })
            .then(r => r.ok ? r.json() : null)
            .then(data => {
                if (data) {
                    setProfileForm({
                        full_name: data.name || data.full_name || '',
                        email: data.email || '',
                    })
                    setEmailVerified(Boolean(data.email_verified))
                }
            })
            .catch(() => {})
        fetch(`${API}/api/v1/auth/notifications`, { headers: { Authorization: `Bearer ${token}` } })
            .then(r => r.ok ? r.json() : null)
            .then(data => {
                if (data?.preferences && typeof data.preferences === 'object') {
                    setNotifState(prev => ({ ...prev, ...data.preferences }))
                }
            })
            .catch(() => {})
    }, [token])

    useEffect(() => {
        if (tab === 'api') fetchApiKeys()
        if (tab === 'webhooks') fetchWebhooks()
    }, [tab])

    const fetchApiKeys = async () => {
        try {
            const res = await fetch(`${API}/api/v1/api-keys`, {
                headers: { Authorization: `Bearer ${token}` },
            })
            if (res.ok) setApiKeys(await res.json())
        } catch { /* non-fatal */ }
    }

    const handleCreateKey = async (e) => {
        e.preventDefault()
        if (!newKeyName.trim()) return
        setKeyLoading(true)
        try {
            const res = await fetch(`${API}/api/v1/api-keys`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ name: newKeyName.trim() }),
            })
            if (res.ok) {
                const created = await res.json()
                setCreatedKey(created)
                setNewKeyName('')
                fetchApiKeys()
            } else {
                const err = await res.json().catch(() => ({}))
                setError(err.detail || 'Failed to create key')
            }
        } catch { setError('Network error') }
        finally { setKeyLoading(false) }
    }

    const handleRevokeKey = async (keyId) => {
        try {
            const res = await fetch(`${API}/api/v1/api-keys/${keyId}`, {
                method: 'DELETE',
                headers: { Authorization: `Bearer ${token}` },
            })
            if (res.ok) {
                setApiKeys(ks => ks.filter(k => (k.id || k.key_id) !== keyId))
            } else {
                const err = await res.json().catch(() => ({}))
                setError(err.detail || 'Failed to revoke API key')
            }
        } catch {
            setError('Network error while revoking API key')
        }
    }

    const copyCreatedKey = () => {
        navigator.clipboard.writeText(createdKey?.key || '')
        setKeyCopied(true); setTimeout(() => setKeyCopied(false), 2000)
    }

    const fetchWebhooks = async () => {
        try {
            const res = await fetch(`${API}/api/v1/webhooks`, {
                headers: { Authorization: `Bearer ${token}` },
            })
            if (res.ok) setWebhooks(await res.json())
        } catch { /* non-fatal */ }
    }

    const handleCreateWebhook = async (e) => {
        e.preventDefault()
        setWebhookError('')
        if (!webhookForm.url.trim()) return
        if (webhookForm.events.length === 0) { setWebhookError('Select at least one event'); return }
        setWebhookLoading(true)
        try {
            const res = await fetch(`${API}/api/v1/webhooks`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify(webhookForm),
            })
            if (res.ok) {
                setWebhookForm({ url: '', events: ['job_completed', 'job_failed'], description: '' })
                fetchWebhooks()
            } else {
                const err = await res.json().catch(() => ({}))
                setWebhookError(err.detail || 'Failed to create webhook')
            }
        } catch { setWebhookError('Network error') }
        finally { setWebhookLoading(false) }
    }

    const handleDeleteWebhook = async (id) => {
        try {
            await fetch(`${API}/api/v1/webhooks/${id}`, {
                method: 'DELETE',
                headers: { Authorization: `Bearer ${token}` },
            })
            setWebhooks(ws => ws.filter(w => w.id !== id))
            if (expandedDeliveries === id) setExpandedDeliveries(null)
        } catch { /* non-fatal */ }
    }

    const handleTestWebhook = async (id) => {
        setTestingWebhook(id)
        try {
            const res = await fetch(`${API}/api/v1/webhooks/${id}/test`, {
                method: 'POST',
                headers: { Authorization: `Bearer ${token}` },
            })
            const data = await res.json().catch(() => ({}))
            setTestResult(r => ({ ...r, [id]: data }))
        } catch { setTestResult(r => ({ ...r, [id]: { success: false, http_status: 0 } })) }
        finally { setTestingWebhook(null) }
    }

    const fetchDeliveries = async (id) => {
        try {
            const res = await fetch(`${API}/api/v1/webhooks/${id}/deliveries`, {
                headers: { Authorization: `Bearer ${token}` },
            })
            if (res.ok) {
                const data = await res.json()
                setDeliveries(d => ({ ...d, [id]: data }))
            }
        } catch { /* non-fatal */ }
    }

    const toggleDeliveries = (id) => {
        if (expandedDeliveries === id) {
            setExpandedDeliveries(null)
        } else {
            setExpandedDeliveries(id)
            fetchDeliveries(id)
        }
    }

    const copyInboundUrl = (id, url) => {
        navigator.clipboard.writeText(url)
        setCopiedInbound(id); setTimeout(() => setCopiedInbound(null), 2000)
    }

    const toggleWebhookEvent = (evt) => {
        setWebhookForm(f => ({
            ...f,
            events: f.events.includes(evt) ? f.events.filter(e => e !== evt) : [...f.events, evt],
        }))
    }

    const handleSaveProfile = async (e) => {
        e.preventDefault(); setSaving(true); setError('')
        try {
            const res = await fetch(`${API}/api/v1/auth/profile`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ full_name: profileForm.full_name, email: profileForm.email }),
            })
            if (res.ok) {
                setSaved(true); setTimeout(() => setSaved(false), 2500)
            } else {
                const err = await res.json().catch(() => ({}))
                setError(err.detail || err.error || `Failed to save profile (${res.status})`)
            }
        } catch {
            setError('Network error — could not save profile changes.')
        } finally { setSaving(false) }
    }

    // Bug 6 fix: change password with better error handling
    const handleChangePassword = async (e) => {
        e.preventDefault(); setError('')
        if (passForm.next !== passForm.confirm) { setError('Passwords do not match'); return }
        if (passForm.next.length < 8) { setError('Password must be at least 8 characters'); return }
        setSaving(true)
        try {
            const res = await fetch(`${API}/api/v1/auth/change-password`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ current_password: passForm.current, new_password: passForm.next }),
            })
            if (res.ok) {
                setSaved(true); setPassForm({ current: '', next: '', confirm: '' })
                setTimeout(() => setSaved(false), 2500)
            } else {
                const err = await res.json().catch(() => ({}))
                setError(err.detail || err.error || 'Current password is incorrect')
            }
        } catch (err) { setError('Network error "" please try again') }
        finally { setSaving(false) }
    }

    const copyApiKey = () => {
        navigator.clipboard.writeText(token || '')
        setApiKeyCopied(true); setTimeout(() => setApiKeyCopied(false), 2000)
    }

    const handleSaveNotifications = async () => {
        setSaving(true); setError('')
        try {
            const res = await fetch(`${API}/api/v1/auth/notifications`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
                body: JSON.stringify({ preferences: notifState }),
            })
            if (res.ok) {
                setNotifSaved(true)
                setTimeout(() => setNotifSaved(false), 2500)
            } else {
                const err = await res.json().catch(() => ({}))
                setError(err.detail || `Failed to save notification preferences (${res.status})`)
            }
        } catch {
            setError('Network error — could not save notification preferences.')
        } finally {
            setSaving(false)
        }
    }

    const TABS = [
        { id: 'profile', label: 'Profile', Icon: User },
        { id: 'security', label: 'Security', Icon: Shield },
        { id: 'api', label: 'API Keys', Icon: Key },
        { id: 'notifications', label: 'Notifications', Icon: Bell },
        { id: 'webhooks', label: 'Webhooks', Icon: Globe },
    ]

    return (
        <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, ease: [0.25, 0.46, 0.45, 0.94] }}
            className="space-y-6 animate-fade-in" style={{ maxWidth: 720 }}>
            <div>
                <h1 className="text-2xl font-bold text-slate-100">Settings</h1>
                <p className="text-slate-400 text-sm mt-0.5">Manage your account, security, and API access</p>
            </div>

            {/* Tab bar */}
            <div className="flex gap-1 border-b border-white/[0.08] pb-0">
                {TABS.map(({ id, label, Icon }) => (
                    <button key={id} onClick={() => { setTab(id); setError(''); setSaved(false); setNotifSaved(false) }}
                        className="flex items-center gap-2 px-4 py-2.5 text-sm font-medium transition-all duration-200"
                        style={{
                            color: tab === id ? '#7a9bfa' : '#94a3b8',
                            background: 'none',
                            borderBottom: tab === id ? '2px solid #7a9bfa' : '2px solid transparent',
                            cursor: 'pointer',
                        }}>
                        <Icon size={14} />
                        {label}
                    </button>
                ))}
            </div>

            {/* Error / Success */}
            {error && (
                <div className="glass-card p-3 border border-red-500/30 bg-red-500/10">
                    <p className="text-sm text-red-600">{error}</p>
                </div>
            )}
            {(saved || notifSaved) && (
                <div className="glass-card p-3 border border-emerald-500/30 bg-emerald-500/10 flex items-center gap-2">
                    <CheckCircle size={14} className="text-emerald-400" />
                    <p className="text-sm text-emerald-400">{notifSaved ? 'Notification preferences saved' : 'Saved successfully'}</p>
                </div>
            )}

            {/* Profile Tab */}
            {tab === 'profile' && (
                <form onSubmit={handleSaveProfile} className="glass-card p-6 space-y-5">
                    <div className="flex items-center gap-4 mb-2">
                        <div className="user-avatar" style={{ width: 52, height: 52, fontSize: 20 }}>
                            {user?.email?.[0]?.toUpperCase() || 'A'}
                        </div>
                        <div>
                            <div className="flex items-center gap-2 flex-wrap">
                                <p className="text-slate-100 font-semibold">{user?.email || 'admin@orquanta.com'}</p>
                                <span style={{
                                    fontSize: 11,
                                    fontWeight: 600,
                                    padding: '2px 8px',
                                    borderRadius: 9999,
                                    background: emailVerified ? 'rgba(21,155,101,0.14)' : 'rgba(245,158,11,0.14)',
                                    color: emailVerified ? '#159B65' : '#B45309',
                                }}>
                                    {emailVerified ? 'Email Verified' : 'Email Unverified'}
                                </span>
                            </div>
                            <p className="text-xs text-slate-500 mt-0.5">OrQuanta Member</p>
                            {!emailVerified && (
                                <div className="mt-2 flex items-center gap-2 flex-wrap">
                                    <button
                                        type="button"
                                        disabled={verifySending}
                                        onClick={async () => {
                                            setVerifySending(true); setVerifyMsg('')
                                            try {
                                                const r = await fetch(`${API}/auth/request-verification`, {
                                                    method: 'POST',
                                                    headers: { 'Content-Type': 'application/json' },
                                                    body: JSON.stringify({ email: profileForm.email || user?.email }),
                                                })
                                                const d = await r.json().catch(() => ({}))
                                                setVerifyMsg(d.message || (r.ok ? 'Verification link sent.' : 'Could not send email.'))
                                            } catch {
                                                setVerifyMsg('Network error sending verification link.')
                                            } finally { setVerifySending(false) }
                                        }}
                                        className="btn-ghost text-xs px-2.5 py-1"
                                    >
                                        {verifySending ? 'Sending...' : 'Send Verification Email'}
                                    </button>
                                    {verifyMsg && <span className="text-xs text-slate-500">{verifyMsg}</span>}
                                </div>
                            )}
                        </div>
                    </div>
                    <div>
                        <label className="block text-sm font-medium text-slate-600 mb-1.5">Full Name</label>
                        <input className="input-field" placeholder="Your full name"
                            value={profileForm.full_name}
                            onChange={e => setProfileForm(f => ({ ...f, full_name: e.target.value }))} />
                    </div>
                    <div>
                        <label className="block text-sm font-medium text-slate-600 mb-1.5">Email Address</label>
                        <input className="input-field" type="email" placeholder="you@example.com"
                            value={profileForm.email}
                            onChange={e => setProfileForm(f => ({ ...f, email: e.target.value }))} />
                    </div>
                    <button type="submit" className="btn-primary flex items-center gap-2" disabled={saving}>
                        {saving ? <RefreshCw size={14} className="animate-spin" /> : <Save size={14} />}
                        {saving ? 'Saving...' : 'Save Profile'}
                    </button>
                </form>
            )}

            {/* Security Tab */}
            {tab === 'security' && (
                <form onSubmit={handleChangePassword} className="glass-card p-6 space-y-5">
                    <h3 className="text-slate-100 font-semibold">Change Password</h3>
                    {[
                        { label: 'Current Password', field: 'current', autoComplete: 'current-password' },
                        { label: 'New Password', field: 'next', autoComplete: 'new-password' },
                        { label: 'Confirm New Password', field: 'confirm', autoComplete: 'new-password' },
                    ].map(({ label, field, autoComplete }) => (
                        <div key={field}>
                            <label className="block text-sm font-medium text-slate-600 mb-1.5">{label}</label>
                            <div className="relative">
                                <input className="input-field pr-10"
                                    type={showPass ? 'text' : 'password'}
                                    value={passForm[field]}
                                    onChange={e => setPassForm(f => ({ ...f, [field]: e.target.value }))}
                                    autoComplete={autoComplete}
                                    required />
                                <button type="button" onClick={() => setShowPass(s => !s)}
                                    style={{ position: 'absolute', right: 12, top: '50%', transform: 'translateY(-50%)', background: 'none', border: 'none', color: '#64748b', cursor: 'pointer' }}>
                                    {showPass ? <EyeOff size={15} /> : <Eye size={15} />}
                                </button>
                            </div>
                        </div>
                    ))}
                    <div className="glass-card p-3 bg-white/[0.03] text-xs text-slate-500 space-y-1">
                        <p>Password requirements:</p>
                        <p>- Minimum 8 characters</p>
                        <p>- Mix of letters and numbers recommended</p>
                    </div>
                    <button type="submit" className="btn-primary flex items-center gap-2" disabled={saving}>
                        {saving ? <RefreshCw size={14} className="animate-spin" /> : <Shield size={14} />}
                        {saving ? 'Updating...' : 'Update Password'}
                    </button>
                </form>
            )}

            {/* API Keys Tab */}
            {tab === 'api' && (
                <div className="space-y-4">
                    {/* One-time key reveal */}
                    {createdKey && (
                        <div className="glass-card p-5 border border-emerald-500/30" style={{ background: 'rgba(16,185,129,0.05)' }}>
                            <p className="text-emerald-400 font-semibold text-sm mb-1">API key created "" copy it now</p>
                            <p className="text-xs text-slate-500 mb-3">This key will not be shown again. Store it securely.</p>
                            <div className="flex items-center gap-2">
                                <code className="flex-1 input-field font-mono text-xs py-2 text-emerald-300 overflow-hidden text-ellipsis whitespace-nowrap">
                                    {createdKey.key}
                                </code>
                                <button onClick={copyCreatedKey} className="btn-ghost flex items-center gap-1.5 text-xs whitespace-nowrap" style={{ minWidth: 80 }}>
                                    {keyCopied ? <CheckCircle size={13} className="text-emerald-400" /> : <Copy size={13} />}
                                    {keyCopied ? 'Copied!' : 'Copy'}
                                </button>
                            </div>
                            <button onClick={() => setCreatedKey(null)} className="text-xs text-slate-500 mt-3 hover:text-slate-600">
                                I've saved it "" dismiss
                            </button>
                        </div>
                    )}

                    {/* Create new key */}
                    <div className="glass-card p-6">
                        <h3 className="text-slate-100 font-semibold mb-1">Create API Key</h3>
                        <p className="text-xs text-slate-500 mb-4">Keys use format <code className="text-slate-400">sk-orq-...</code> and work anywhere a Bearer JWT does.</p>
                        <form onSubmit={handleCreateKey} className="flex gap-2">
                            <input
                                className="input-field flex-1 text-sm py-2"
                                placeholder="Key name, e.g. CI pipeline"
                                value={newKeyName}
                                onChange={e => setNewKeyName(e.target.value)}
                                maxLength={80}
                            />
                            <button type="submit" disabled={keyLoading || !newKeyName.trim()} className="btn btn-primary flex items-center gap-1.5 text-sm px-4 py-2">
                                <Plus size={14} />
                                {keyLoading ? 'Creating"...' : 'Create'}
                            </button>
                        </form>
                    </div>

                    {/* Existing keys */}
                    <div className="glass-card p-6">
                        <h3 className="text-slate-100 font-semibold mb-4">Active Keys</h3>
                        {apiKeys.length === 0
                            ? <p className="text-xs text-slate-500">No API keys yet. Create one above.</p>
                            : <div className="space-y-3">
                                {apiKeys.map(k => {
                                    const id = k.id || k.key_id
                                    const lastUsed = k.last_used_at || k.last_used
                                    return (
                                    <div key={id} className="flex items-center justify-between py-2 border-b border-white/[0.04]">
                                        <div>
                                            <p className="text-sm text-slate-100 font-medium">{k.name}</p>
                                            <p className="text-xs text-slate-500 font-mono mt-0.5">{k.key_prefix}...</p>
                                            <p className="text-xs text-slate-600 mt-0.5">
                                                Created {new Date(k.created_at).toLocaleDateString()}
                                                {lastUsed ? ` - Last used ${new Date(lastUsed).toLocaleDateString()}` : ' - Never used'}
                                            </p>
                                        </div>
                                        <button onClick={() => handleRevokeKey(id)}
                                            className="btn-ghost text-red-600 hover:text-red-300 flex items-center gap-1 text-xs px-3 py-1.5">
                                            <Trash2 size={13} /> Revoke
                                        </button>
                                    </div>
                                    )
                                })}
                            </div>
                        }
                    </div>

                    <div className="glass-card p-5">
                        <h3 className="text-slate-100 font-semibold mb-2 text-sm">API Documentation</h3>
                        <p className="text-xs text-slate-500 mb-3">Full REST API with WebSocket streaming support.</p>
                        <a href="/docs" target="_blank" rel="noopener noreferrer" className="btn-ghost text-sm inline-flex items-center gap-2">
                            Open Swagger Docs
                        </a>
                    </div>
                </div>
            )}

            {/* Webhooks Tab */}
            {tab === 'webhooks' && (
                <div className="space-y-4">
                    {webhookError && (
                        <div className="glass-card p-3 border border-red-500/30 bg-red-500/10">
                            <p className="text-sm text-red-600">{webhookError}</p>
                        </div>
                    )}

                    {/* Create webhook */}
                    <div className="glass-card p-6">
                        <h3 className="text-slate-100 font-semibold mb-1">Register Webhook</h3>
                        <p className="text-xs text-slate-500 mb-4">OrQuanta will POST a signed JSON payload to your URL on the selected events.</p>
                        <form onSubmit={handleCreateWebhook} className="space-y-4">
                            <div>
                                <label className="block text-sm font-medium text-slate-600 mb-1.5">Target URL</label>
                                <input
                                    className="input-field text-sm"
                                    placeholder="https://your-server.com/webhooks/orquanta"
                                    value={webhookForm.url}
                                    onChange={e => setWebhookForm(f => ({ ...f, url: e.target.value }))}
                                    required
                                />
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-slate-600 mb-2">Events</label>
                                <div className="flex flex-wrap gap-2">
                                    {WEBHOOK_EVENTS.map(evt => (
                                        <button
                                            key={evt}
                                            type="button"
                                            onClick={() => toggleWebhookEvent(evt)}
                                            className="text-xs px-3 py-1.5 rounded-full border transition-all"
                                            style={{
                                                background: webhookForm.events.includes(evt) ? 'rgba(82,113,245,0.2)' : 'rgba(255,255,255,0.03)',
                                                borderColor: webhookForm.events.includes(evt) ? 'rgba(82,113,245,0.6)' : 'rgba(255,255,255,0.06)',
                                                color: webhookForm.events.includes(evt) ? '#7a9bfa' : '#94a3b8',
                                                cursor: 'pointer',
                                            }}>
                                            {evt}
                                        </button>
                                    ))}
                                </div>
                            </div>
                            <div>
                                <label className="block text-sm font-medium text-slate-600 mb-1.5">Description <span className="text-slate-600">(optional)</span></label>
                                <input
                                    className="input-field text-sm"
                                    placeholder="e.g. Notify Slack on job completion"
                                    value={webhookForm.description}
                                    onChange={e => setWebhookForm(f => ({ ...f, description: e.target.value }))}
                                    maxLength={200}
                                />
                            </div>
                            <button type="submit" disabled={webhookLoading || !webhookForm.url.trim()} className="btn-primary flex items-center gap-2 text-sm">
                                {webhookLoading ? <RefreshCw size={14} className="animate-spin" /> : <Plus size={14} />}
                                {webhookLoading ? 'Registering"...' : 'Register Webhook'}
                            </button>
                        </form>
                    </div>

                    {/* Existing webhooks */}
                    <div className="glass-card p-6">
                        <h3 className="text-slate-100 font-semibold mb-4">Active Webhooks</h3>
                        {webhooks.length === 0
                            ? <p className="text-xs text-slate-500">No webhooks yet. Register one above.</p>
                            : <div className="space-y-4">
                                {webhooks.map(w => (
                                    <div key={w.id} className="border border-white/[0.06] rounded-xl p-4 space-y-3">
                                        {/* Header row */}
                                        <div className="flex items-start justify-between gap-3">
                                            <div className="min-w-0 flex-1">
                                                <div className="flex items-center gap-2">
                                                    <Globe size={13} className="text-slate-400 shrink-0" />
                                                    <p className="text-sm text-slate-100 font-medium truncate">{w.url}</p>
                                                </div>
                                                {w.description && <p className="text-xs text-slate-500 mt-0.5 ml-5">{w.description}</p>}
                                                <div className="flex flex-wrap gap-1 mt-2 ml-5">
                                                    {w.events.map(e => (
                                                        <span key={e} className="text-xs px-2 py-0.5 rounded-full" style={{ background: 'rgba(82,113,245,0.12)', color: '#7a9bfa' }}>{e}</span>
                                                    ))}
                                                </div>
                                            </div>
                                            <div className="flex items-center gap-2 shrink-0">
                                                <button
                                                    onClick={() => handleTestWebhook(w.id)}
                                                    disabled={testingWebhook === w.id}
                                                    className="btn-ghost flex items-center gap-1 text-xs px-3 py-1.5"
                                                    title="Fire a test event">
                                                    {testingWebhook === w.id
                                                        ? <RefreshCw size={12} className="animate-spin" />
                                                        : <Zap size={12} />}
                                                    Test
                                                </button>
                                                <button
                                                    onClick={() => handleDeleteWebhook(w.id)}
                                                    className="btn-ghost text-red-600 hover:text-red-300 flex items-center gap-1 text-xs px-3 py-1.5">
                                                    <Trash2 size={12} /> Delete
                                                </button>
                                            </div>
                                        </div>

                                        {/* Test result */}
                                        {testResult[w.id] && (
                                            <div className="ml-5 flex items-center gap-2 text-xs">
                                                {testResult[w.id].success
                                                    ? <CheckCircle size={12} className="text-emerald-400" />
                                                    : <span style={{ color: '#f87171', fontSize: 12 }}>-</span>}
                                                <span style={{ color: testResult[w.id].success ? '#34d399' : '#f87171' }}>
                                                    {testResult[w.id].success ? 'Test delivered' : 'Delivery failed'}
                                                    {testResult[w.id].http_status ? ` (HTTP ${testResult[w.id].http_status})` : ''}
                                                </span>
                                            </div>
                                        )}

                                        {/* Inbound URL */}
                                        <div className="ml-5">
                                            <p className="text-xs text-slate-500 mb-1">Inbound trigger URL "" POST here to start a job</p>
                                            <div className="flex items-center gap-2">
                                                <code className="flex-1 text-xs font-mono text-slate-400 truncate" style={{ background: 'rgba(255,255,255,0.03)', padding: '4px 8px', borderRadius: 6 }}>
                                                    {w.inbound_url}
                                                </code>
                                                <button
                                                    onClick={() => copyInboundUrl(w.id, w.inbound_url)}
                                                    className="btn-ghost flex items-center gap-1 text-xs px-2 py-1 shrink-0">
                                                    {copiedInbound === w.id ? <CheckCircle size={11} className="text-emerald-400" /> : <Copy size={11} />}
                                                    {copiedInbound === w.id ? 'Copied' : 'Copy'}
                                                </button>
                                            </div>
                                        </div>

                                        {/* Stats + delivery log toggle */}
                                        <div className="ml-5 flex items-center justify-between">
                                            <p className="text-xs text-slate-600">
                                                {w.delivery_count} deliveries
                                                {w.last_delivery ? ` - Last: ${new Date(w.last_delivery).toLocaleString()}` : ''}
                                            </p>
                                            <button
                                                onClick={() => toggleDeliveries(w.id)}
                                                className="flex items-center gap-1 text-xs text-slate-400 hover:text-slate-200"
                                                style={{ background: 'none', border: 'none', cursor: 'pointer' }}>
                                                {expandedDeliveries === w.id ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                                                Delivery log
                                            </button>
                                        </div>

                                        {/* Delivery log */}
                                        {expandedDeliveries === w.id && (
                                            <div className="ml-5 space-y-1">
                                                {(deliveries[w.id] || []).length === 0
                                                    ? <p className="text-xs text-slate-600">No deliveries recorded yet.</p>
                                                    : [...(deliveries[w.id] || [])].reverse().map(d => (
                                                        <div key={d.id} className="flex items-center gap-3 py-1.5 border-b border-white/[0.04] text-xs">
                                                            <span style={{ color: d.status === 'success' ? '#34d399' : '#f87171', width: 48, flexShrink: 0 }}>
                                                                {d.status === 'success' ? '"' : '-'} {d.http_status || '""'}
                                                            </span>
                                                            <span className="text-slate-400 shrink-0">{d.event}</span>
                                                            <span className="text-slate-600 truncate">{new Date(d.attempted_at).toLocaleString()}</span>
                                                            {d.response && (
                                                                <span className="text-slate-700 truncate hidden md:block">{d.response}</span>
                                                            )}
                                                        </div>
                                                    ))}
                                            </div>
                                        )}
                                    </div>
                                ))}
                            </div>
                        }
                    </div>

                    {/* Docs callout */}
                    <div className="glass-card p-5">
                        <h3 className="text-slate-100 font-semibold mb-1 text-sm">Webhook Signature Verification</h3>
                        <p className="text-xs text-slate-500 mb-3">Every outbound request includes <code className="text-slate-400">X-OrQuanta-Signature: sha256=&lt;hex&gt;</code> and <code className="text-slate-400">X-OrQuanta-Event</code> headers. Verify with HMAC-SHA256.</p>
                        <a href="/docs#/webhooks" target="_blank" rel="noopener noreferrer" className="btn-ghost text-sm inline-flex items-center gap-2">
                            <ExternalLink size={13} /> Webhook API docs
                        </a>
                    </div>
                </div>
            )}

            {/* Notifications Tab "" Bug 7 Fix */}
            {tab === 'notifications' && (
                <div className="glass-card p-6 space-y-5">
                    <h3 className="text-slate-100 font-semibold">Notification Preferences</h3>
                    {NOTIFICATION_ITEMS.map(({ id, label, desc }) => (
                        <div key={id} className="flex items-center justify-between py-2 border-b border-white/[0.04]">
                            <div>
                                <p className="text-sm text-slate-100 font-medium">{label}</p>
                                <p className="text-xs text-slate-500 mt-0.5">{desc}</p>
                            </div>
                            {/* Proper toggle with visible thumb */}
                            <button
                                type="button"
                                onClick={() => setNotifState(s => ({ ...s, [id]: !s[id] }))}
                                style={{
                                    position: 'relative',
                                    display: 'inline-block',
                                    width: 44,
                                    height: 24,
                                    borderRadius: 24,
                                    border: 'none',
                                    cursor: 'pointer',
                                    flexShrink: 0,
                                    background: notifState[id] ? 'rgba(82,113,245,0.9)' : 'rgba(100,116,139,0.4)',
                                    transition: 'background 0.2s',
                                    padding: 0,
                                }}
                                aria-pressed={notifState[id]}
                                title={notifState[id] ? 'Enabled' : 'Disabled'}
                            >
                                <span style={{
                                    position: 'absolute',
                                    top: 3,
                                    left: notifState[id] ? 23 : 3,
                                    width: 18,
                                    height: 18,
                                    borderRadius: '50%',
                                    background: 'white',
                                    transition: 'left 0.2s',
                                    boxShadow: '0 1px 4px rgba(0,0,0,0.3)',
                                }} />
                            </button>
                        </div>
                    ))}
                    <button
                        type="button"
                        className="btn-primary flex items-center gap-2"
                        onClick={handleSaveNotifications}
                        disabled={saving}
                    >
                        {saving ? <RefreshCw size={14} className="animate-spin" /> : <Save size={14} />}
                        {saving ? 'Saving...' : 'Save Preferences'}
                    </button>
                </div>
            )}

            {/* Device notifications opt-in (PWA / OS-level, local only) */}
            {tab === 'notifications' && (
                <div className="glass-card p-6 space-y-3 mt-5">
                    <h3 className="text-slate-100 font-semibold flex items-center gap-2">
                        <Bell size={16} className="text-indigo-400" /> Device Notifications
                    </h3>
                    <p className="text-xs text-slate-500">
                        Receive OS-level alerts for job completion and failures while OrQuanta is installed
                        as an app or running in the background. This is a local capability on this device —
                        no remote push service is contacted.
                    </p>
                    {!deviceNotif.supported ? (
                        <p className="text-xs text-slate-400">This browser does not support device notifications.</p>
                    ) : deviceNotif.permission === 'denied' ? (
                        <p className="text-xs text-amber-400">
                            Notifications are blocked. Enable them in your browser's site settings, then reload.
                        </p>
                    ) : deviceNotif.optedIn && deviceNotif.permission === 'granted' ? (
                        <div className="flex items-center gap-3">
                            <span className="text-xs text-emerald-400 flex items-center gap-1">
                                <CheckCircle size={14} /> Device notifications enabled
                            </span>
                            <button type="button" className="btn-secondary text-xs" onClick={disableDeviceNotif}>
                                Disable
                            </button>
                        </div>
                    ) : (
                        <button type="button" className="btn-primary flex items-center gap-2" onClick={requestDeviceNotif}>
                            <Bell size={14} /> Enable device notifications
                        </button>
                    )}
                </div>
            )}

            {/* Language & Region (i18n) */}
            {tab === 'notifications' && (
                <div className="glass-card p-6 space-y-3 mt-5">
                    <h3 className="text-slate-100 font-semibold flex items-center gap-2">
                        <Globe size={16} className="text-indigo-400" /> Language &amp; Region
                    </h3>
                    <p className="text-xs text-slate-500">
                        Choose the interface language. Prices are shown in your region's currency using the
                        locale's number formatting.
                    </p>
                    <div className="flex items-center gap-2">
                        {locales.map((l) => (
                            <button
                                key={l}
                                type="button"
                                onClick={() => setLocale(l)}
                                className={l === locale ? 'btn-primary text-xs' : 'btn-secondary text-xs'}
                                aria-pressed={l === locale}
                            >
                                {l === 'en' ? 'English' : l === 'es' ? 'Español' : l}
                            </button>
                        ))}
                    </div>
                    <div className="flex items-center gap-2 pt-1">
                        <span className="text-xs text-slate-400">Currency</span>
                        {CURRENCIES.map((c) => (
                            <button
                                key={c}
                                type="button"
                                onClick={() => setCurrency(c)}
                                className={c === currency ? 'btn-primary text-xs' : 'btn-secondary text-xs'}
                                aria-pressed={c === currency}
                            >
                                {c}
                            </button>
                        ))}
                    </div>
                    <p className="text-xs text-slate-500 pt-1">
                        Indicative: $1.00 ≈ {formatPrice(1, locale, currency)} · 1 USD = {convertFromUsd(1, currency).toFixed(4)} {currency}. Rates are indicative, not live.
                    </p>
                </div>
            )}
        </motion.div>
    )
}



