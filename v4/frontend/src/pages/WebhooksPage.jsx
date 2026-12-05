import { useState, useEffect, useCallback } from 'react'
import {
    Plus, Trash2, Edit3, Play, Pause, ShieldAlert, Clock,
    Eye, EyeOff, Copy, AlertCircle, CheckCircle, Loader2,
    Link, Mail, Globe as GlobeIcon
} from 'lucide-react'

import { API } from '../api.js'

const API_BASE = `${API}/api/v1/webhooks`

function maskSecret(secret, show = 4) {
    if (!secret) return '****'
    if (secret.length <= show) return '****'
    return '*'.repeat(secret.length - show) + secret.slice(-show)
}

export default function WebhooksPage() {
    const [webhooks, setWebhooks] = useState([])
    const [loading, setLoading] = useState(true)
    const [saving, setSaving] = useState(false)
    const [deleting, setDeleting] = useState(null)
    const [message, setMessage] = useState({ text: '', type: 'info' })
    const [creating, setCreating] = useState(false)
    const [editingId, setEditingId] = useState(null)
    const [showSecret, setShowSecret] = useState(null)
    const [newSecret, setNewSecret] = useState('')

    const [form, setForm] = useState({
        url: '',
        events: ['job_completed', 'job_failed', 'cost_alert'],
        description: '',
        secret: '',
    })

    const [editForm, setEditForm] = useState({
        url: '',
        events: ['job_completed', 'job_failed', 'cost_alert'],
        description: '',
    })

    const getToken = () => localStorage.getItem('orquanta_token') || ''

    const setMsg = useCallback((text, type = 'info') => {
        setMessage({ text, type })
        setTimeout(() => setMessage({ text: '', type: 'info' }), 6000)
    }, [])

    const fetchWebhooks = useCallback(async () => {
        setLoading(true)
        try {
            const r = await fetch(API_BASE, {
                headers: { Authorization: `Bearer ${getToken()}` },
            })
            if (r.ok) {
                const data = await r.json()
                setWebhooks(data || [])
            } else {
                setMsg('Failed to load webhooks.', 'error')
            }
        } catch (err) {
            setMsg('Failed to load webhooks. Is the backend running?', 'error')
        } finally {
            setLoading(false)
        }
    }, [])

    useEffect(() => {
        fetchWebhooks()
    }, [fetchWebhooks])

    const handleCreate = async (e) => {
        e.preventDefault()
        setSaving(true)
        try {
            const body = {
                url: form.url,
                events: form.events,
                description: form.description,
            }
            if (form.secret) body.secret = form.secret
            const r = await fetch(API_BASE, {
                method: 'POST',
                headers: {
                    Authorization: `Bearer ${getToken()}`,
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(body),
            })
            const data = await r.json()
            if (!r.ok) {
                setMsg(data.detail || data.error || 'Failed to create webhook.', 'error')
                return
            }
            // Secret is only returned at creation time
            if (data.signing_secret) {
                setNewSecret(data.signing_secret)
                setShowSecret(data.id)
            }
            setCreating(false)
            setForm({ url: '', events: ['job_completed', 'job_failed', 'cost_alert'], description: '', secret: '' })
            setMsg('Webhook created. Copy the signing secret now — it will not be shown again.', 'success')
            fetchWebhooks()
        } catch (err) {
            setMsg('Create request failed.', 'error')
        } finally {
            setSaving(false)
        }
    }

    const handleUpdate = async (id) => {
        setSaving(true)
        try {
            const r = await fetch(`${API_BASE}/${id}`, {
                method: 'PATCH',
                headers: {
                    Authorization: `Bearer ${getToken()}`,
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify(editForm),
            })
            if (!r.ok) {
                const data = await r.json().catch(() => ({}))
                setMsg(data.detail || 'Failed to update webhook.', 'error')
                return
            }
            setEditingId(null)
            setMsg('Webhook updated.', 'success')
            fetchWebhooks()
        } catch (err) {
            setMsg('Update request failed.', 'error')
        } finally {
            setSaving(false)
        }
    }

    const handleDelete = async (id) => {
        if (!window.confirm('Delete this webhook? This cannot be undone.')) return
        setDeleting(id)
        try {
            const r = await fetch(`${API_BASE}/${id}`, {
                method: 'DELETE',
                headers: { Authorization: `Bearer ${getToken()}` },
            })
            if (!r.ok) {
                setMsg('Failed to delete webhook.', 'error')
            } else {
                setMsg('Webhook deleted.', 'success')
                fetchWebhooks()
            }
        } catch (err) {
            setMsg('Delete request failed.', 'error')
        } finally {
            setDeleting(null)
        }
    }

    const handleToggle = async (id, currentlyDisabled) => {
        try {
            const r = await fetch(`${API_BASE}/${id}/${currentlyDisabled ? 'enable' : 'disable'}`, {
                method: 'POST',
                headers: { Authorization: `Bearer ${getToken()}` },
            })
            if (!r.ok) {
                setMsg('Failed to update webhook status.', 'error')
            } else {
                setMsg(currentlyDisabled ? 'Webhook enabled.' : 'Webhook disabled.', 'success')
                fetchWebhooks()
            }
        } catch (err) {
            setMsg('Toggle request failed.', 'error')
        }
    }

    const handleTest = async (id) => {
        try {
            const r = await fetch(`${API_BASE}/${id}/test`, {
                method: 'POST',
                headers: { Authorization: `Bearer ${getToken()}` },
            })
            const data = await r.json()
            if (!r.ok) {
                setMsg(data.detail || 'Test failed.', 'error')
            } else {
                setMsg(data.success ? 'Test webhook delivered.' : `Test failed (HTTP ${data.http_status}).`, data.success ? 'success' : 'error')
            }
        } catch (err) {
            setMsg('Test request failed.', 'error')
        }
    }

    const copySecret = async (secret) => {
        try {
            await navigator.clipboard.writeText(secret)
            setMsg('Signing secret copied to clipboard.', 'success')
        } catch {
            setMsg('Could not copy to clipboard.', 'error')
        }
    }

    const eventOptions = [
        'job_completed', 'job_failed', 'cost_alert',
        'goal_submitted', 'agent_started', 'agent_stopped',
    ]

    return (
        <div style={{ padding: '2rem', maxWidth: '1200px', margin: '0 auto' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem' }}>
                <div>
                    <h1 style={{ fontSize: '1.75rem', fontWeight: 800, margin: 0, color: '#f1f5f9' }}>Webhooks</h1>
                    <p style={{ color: '#94a3b8', marginTop: '0.25rem' }}>
                        Connect OrQuanta to external systems. Receive event notifications via HTTP callbacks.
                    </p>
                </div>
                <button
                    onClick={() => setCreating(!creating)}
                    disabled={saving}
                    style={{
                        padding: '0.625rem 1rem',
                        borderRadius: '8px',
                        border: 'none',
                        background: 'linear-gradient(135deg,#6366f1,#a855f7)',
                        color: '#fff',
                        fontWeight: 600,
                        cursor: saving ? 'not-allowed' : 'pointer',
                        opacity: saving ? 0.7 : 1,
                    }}
                >
                    {saving ? <Loader2 size={16} style={{ animation: 'spin 0.8s linear infinite', marginRight: '0.5rem' }} /> : ''}
                    {creating ? 'Cancel' : 'Add Webhook'}
                </button>
            </div>

            {message.text && (
                <div style={{
                    padding: '1rem 1.25rem',
                    borderRadius: '10px',
                    marginBottom: '1.5rem',
                    background: message.type === 'error'
                        ? 'rgba(239, 68, 68, 0.15)'
                        : message.type === 'success'
                        ? 'rgba(16, 185, 129, 0.15)'
                        : 'rgba(99, 102, 241, 0.15)',
                    border: `1px solid ${message.type === 'error' ? 'rgba(239, 68, 68, 0.4)' : message.type === 'success' ? 'rgba(16, 185, 129, 0.4)' : 'rgba(99, 102, 241, 0.4)'}`,
                    color: message.type === 'error' ? '#fca5a5' : message.type === 'success' ? '#86efac' : '#a5b4fc',
                    fontSize: '0.9rem',
                    display: 'flex',
                    alignItems: 'center',
                    gap: '0.75rem',
                }}>
                    {message.type === 'error' ? <AlertCircle size={18} /> : message.type === 'success' ? <CheckCircle size={18} /> : <ShieldAlert size={18} />}
                    {message.text}
                </div>
            )}

            {creating && (
                <div style={{
                    background: 'rgba(15, 23, 42, 0.6)',
                    border: '1px solid rgba(255,255,255,0.08)',
                    borderRadius: '12px',
                    padding: '1.5rem',
                    marginBottom: '1.5rem',
                }}>
                    <h3 style={{ marginTop: 0, color: '#f1f5f9', fontSize: '1.1rem' }}>Create Webhook</h3>
                    <form onSubmit={handleCreate} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem', alignItems: 'end' }}>
                        <div>
                            <label style={{ display: 'block', fontSize: '0.85rem', color: '#94a3b8', marginBottom: '0.4rem' }}>Destination URL *</label>
                            <input
                                type="url"
                                value={form.url}
                                onChange={e => setForm({ ...form, url: e.target.value })}
                                placeholder="https://hooks.example.com/orquanta"
                                required
                                style={{ width: '100%', padding: '0.6rem', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.05)', color: '#f1f5f9' }}
                            />
                        </div>
                        <div style={{ gridColumn: 'span 2' }}>
                            <label style={{ display: 'block', fontSize: '0.85rem', color: '#94a3b8', marginBottom: '0.4rem' }}>Events</label>
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.5rem' }}>
                                {eventOptions.map(ev => (
                                    <label key={ev} style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', cursor: 'pointer', fontSize: '0.85rem', color: '#cbd5e1', whiteSpace: 'nowrap' }}>
                                        <input
                                            type="checkbox"
                                            checked={form.events.includes(ev)}
                                            onChange={(e) => {
                                                if (e.target.checked) {
                                                    setForm({ ...form, events: [...form.events, ev] })
                                                } else {
                                                    setForm({ ...form, events: form.events.filter(x => x !== ev) })
                                                }
                                            }}
                                            style={{ width: 16, height: 16, accentColor: '#6366f1' }}
                                        />
                                        {ev}
                                    </label>
                                ))}
                            </div>
                        </div>
                        <div>
                            <label style={{ display: 'block', fontSize: '0.85rem', color: '#94a3b8', marginBottom: '0.4rem' }}>Description</label>
                            <input
                                type="text"
                                value={form.description}
                                onChange={e => setForm({ ...form, description: e.target.value })}
                                placeholder="e.g. CI/CD pipeline notifications"
                                style={{ width: '100%', padding: '0.6rem', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.05)', color: '#f1f5f9' }}
                            />
                        </div>
                        <div>
                            <label style={{ display: 'block', fontSize: '0.85rem', color: '#94a3b8', marginBottom: '0.4rem' }}>Signing Secret (optional)</label>
                            <input
                                type="text"
                                value={form.secret}
                                onChange={e => setForm({ ...form, secret: e.target.value })}
                                placeholder="Leave blank to auto-generate"
                                style={{ width: '100%', padding: '0.6rem', borderRadius: '8px', border: '1px solid rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.05)', color: '#f1f5f9' }}
                            />
                            <p style={{ fontSize: '0.75rem', color: '#94a3b8', marginTop: '0.25rem' }}>
                                If provided, this secret is used to verify HMAC signatures. Leave blank to auto-generate.
                            </p>
                        </div>
                        <div style={{ gridColumn: 'span 2', display: 'flex', gap: '0.75rem' }}>
                            <button type="submit" disabled={saving || !form.url} style={{
                                padding: '0.625rem 1.25rem',
                                borderRadius: '8px',
                                border: 'none',
                                background: !form.url ? 'rgba(99,102,241,0.3)' : 'linear-gradient(135deg,#6366f1,#a855f7)',
                                color: '#fff',
                                fontWeight: 600,
                                cursor: (!form.url || saving) ? 'not-allowed' : 'pointer',
                            }}>
                                {saving ? 'Creating...' : 'Create Webhook'}
                            </button>
                            <button type="button" onClick={() => setCreating(false)} style={{
                                padding: '0.625rem 1.25rem',
                                borderRadius: '8px',
                                border: '1px solid rgba(255,255,255,0.12)',
                                background: 'transparent',
                                color: '#94a3b8',
                                fontWeight: 600,
                                cursor: 'pointer',
                            }}>
                                Cancel
                            </button>
                        </div>
                    </form>
                </div>
            )}

            {loading ? (
                <div style={{ display: 'flex', justifyContent: 'center', padding: '3rem' }}>
                    <Loader2 size={24} style={{ animation: 'spin 0.8s linear infinite', color: '#94a3b8' }} />
                </div>
            ) : webhooks.length === 0 ? (
                <div style={{
                    display: 'flex', flexDirection: 'column', alignItems: 'center',
                    padding: '4rem', textAlign: 'center',
                    background: 'rgba(15, 23, 42, 0.4)',
                    borderRadius: '16px',
                    border: '1px dashed rgba(255,255,255,0.1)',
                }}>
                    <GlobeIcon size={48} style={{ color: '#64748b', marginBottom: '1rem' }} />
                    <h3 style={{ color: '#f1f5f9', marginBottom: '0.5rem' }}>No webhooks configured</h3>
                    <p style={{ color: '#94a3b8', maxWidth: '400px' }}>
                        Create your first webhook to receive event notifications when jobs complete, fail, or cost alerts fire.
                    </p>
                </div>
            ) : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(420px, 1fr))', gap: '1.5rem' }}>
                    {webhooks.map((wh) => (
                        <div key={wh.id} style={{
                            background: 'rgba(15, 23, 42, 0.6)',
                            border: '1px solid rgba(255,255,255,0.08)',
                            borderRadius: '12px',
                            padding: '1.25rem',
                        }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '0.75rem' }}>
                                <div>
                                    <h4 style={{ margin: 0, color: '#f1f5f9', fontSize: '1rem' }}>{wh.description || 'Webhook'}</h4>
                                    <p style={{ color: '#94a3b8', fontSize: '0.8rem', marginTop: '0.2rem', wordBreak: 'break-all' }}>{wh.url}</p>
                                </div>
                                <span style={{
                                    padding: '0.2rem 0.6rem',
                                    borderRadius: '6px',
                                    fontSize: '0.7rem',
                                    fontWeight: 700,
                                    background: wh.disabled ? 'rgba(239, 68, 68, 0.2)' : 'rgba(16, 185, 129, 0.2)',
                                    color: wh.disabled ? '#fca5a5' : '#86efac',
                                    border: `1px solid ${wh.disabled ? 'rgba(239, 68, 68, 0.4)' : 'rgba(16, 185, 129, 0.4)'}`,
                                }}>
                                    {wh.disabled ? 'Disabled' : 'Active'}
                                </span>
                            </div>

                            <div style={{ display: 'flex', gap: '0.5rem', marginBottom: '0.75rem', flexWrap: 'wrap' }}>
                                {wh.events.map((ev) => (
                                    <span key={ev} style={{
                                        padding: '0.2rem 0.5rem',
                                        borderRadius: '6px',
                                        fontSize: '0.7rem',
                                        background: 'rgba(99,102,241,0.15)',
                                        color: '#a5b4fc',
                                        border: '1px solid rgba(99,102,241,0.3)',
                                    }}>
                                        {ev}
                                    </span>
                                ))}
                            </div>

                            <div style={{ marginBottom: '0.75rem', fontSize: '0.8rem', color: '#94a3b8' }}>
                                <span style={{ fontWeight: 600, color: '#cbd5e1' }}>Created:</span> {new Date(wh.created_at).toLocaleString()}{' | '}
                                <span style={{ fontWeight: 600, color: '#cbd5e1' }}>Deliveries:</span> {wh.delivery_count}
                                {wh.last_delivery && (
                                    <> <span style={{ fontWeight: 600, color: '#cbd5e1' }}>Last:</span> {new Date(wh.last_delivery).toLocaleString()} </>
                                )}
                            </div>

                            {showSecret === wh.id && newSecret && (
                                <div style={{
                                    background: 'rgba(16, 185, 129, 0.1)',
                                    border: '1px solid rgba(16, 185, 129, 0.3)',
                                    borderRadius: '8px',
                                    padding: '0.75rem',
                                    marginBottom: '0.75rem',
                                }}>
                                    <p style={{ margin: '0 0 0.5rem 0', fontSize: '0.8rem', color: '#86efac', fontWeight: 600 }}>
                                        Signing Secret (shown once — copy now)
                                    </p>
                                    <div style={{ display: 'flex', gap: '0.5rem', alignItems: 'center' }}>
                                        <code style={{
                                            flex: 1,
                                            background: 'rgba(0,0,0,0.3)',
                                            padding: '0.4rem',
                                            borderRadius: '6px',
                                            fontSize: '0.8rem',
                                            color: '#f1f5f9',
                                            wordBreak: 'break-all',
                                        }}>{newSecret}</code>
                                        <button onClick={() => copySecret(newSecret)} style={{
                                            padding: '0.4rem 0.8rem',
                                            borderRadius: '6px',
                                            border: '1px solid rgba(255,255,255,0.2)',
                                            background: 'transparent',
                                            color: '#f1f5f9',
                                            cursor: 'pointer',
                                            fontSize: '0.8rem',
                                        }}>
                                            Copy
                                        </button>
                                    </div>
                                </div>
                            )}

                            {editingId === wh.id ? (
                                <div style={{
                                    background: 'rgba(99,102,241,0.08)',
                                    border: '1px solid rgba(99,102,241,0.3)',
                                    borderRadius: '8px',
                                    padding: '1rem',
                                    marginBottom: '0.75rem',
                                }}>
                                    <form onSubmit={(e) => { e.preventDefault(); handleUpdate(wh.id) }} style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', alignItems: 'end' }}>
                                        <div>
                                            <label style={{ display: 'block', fontSize: '0.8rem', color: '#94a3b8', marginBottom: '0.3rem' }}>URL</label>
                                            <input
                                                type="url"
                                                value={editForm.url}
                                                onChange={e => setEditForm({ ...editForm, url: e.target.value })}
                                                style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.05)', color: '#f1f5f9' }}
                                            />
                                        </div>
                                        <div>
                                            <label style={{ display: 'block', fontSize: '0.8rem', color: '#94a3b8', marginBottom: '0.3rem' }}>Description</label>
                                            <input
                                                type="text"
                                                value={editForm.description}
                                                onChange={e => setEditForm({ ...editForm, description: e.target.value })}
                                                style={{ width: '100%', padding: '0.5rem', borderRadius: '6px', border: '1px solid rgba(255,255,255,0.12)', background: 'rgba(255,255,255,0.05)', color: '#f1f5f9' }}
                                            />
                                        </div>
                                        <div style={{ gridColumn: 'span 2', display: 'flex', gap: '0.5rem' }}>
                                            <button type="submit" disabled={saving} style={{
                                                padding: '0.5rem 1rem',
                                                borderRadius: '6px',
                                                border: 'none',
                                                background: 'linear-gradient(135deg,#6366f1,#a855f7)',
                                                color: '#fff',
                                                fontWeight: 600,
                                cursor: saving ? 'not-allowed' : 'pointer',
                                            }}>
                                                {saving ? 'Saving...' : 'Save Changes'}
                                            </button>
                                            <button type="button" onClick={() => setEditingId(null)} style={{
                                                padding: '0.5rem 1rem',
                                                borderRadius: '6px',
                                                border: '1px solid rgba(255,255,255,0.12)',
                                                background: 'transparent',
                                color: '#94a3b8',
                                cursor: 'pointer',
                                            }}>
                                                Cancel
                                            </button>
                                        </div>
                                    </form>
                                </div>
                            ) : null}

                            <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                                <button
                                    onClick={() => handleTest(wh.id)}
                                    disabled={wh.disabled || saving}
                                    style={{
                                        padding: '0.5rem 0.8rem',
                                        borderRadius: '6px',
                                        border: '1px solid rgba(99,102,241,0.3)',
                                        background: 'transparent',
                                        color: '#a5b4fc',
                                        fontSize: '0.8rem',
                                        cursor: (wh.disabled || saving) ? 'not-allowed' : 'pointer',
                                    }}
                                >
                                    Test
                                </button>
                                <button
                                    onClick={() => setEditingId(wh.id)}
                                    disabled={wh.disabled || saving}
                                    style={{
                                        padding: '0.5rem 0.8rem',
                                        borderRadius: '6px',
                                        border: '1px solid rgba(99,102,241,0.3)',
                                        background: 'transparent',
                                        color: '#a5b4fc',
                                        fontSize: '0.8rem',
                                        cursor: (wh.disabled || saving) ? 'not-allowed' : 'pointer',
                                    }}
                                >
                                    Edit
                                </button>
                                <button
                                    onClick={() => handleToggle(wh.id, wh.disabled)}
                                    disabled={saving}
                                    style={{
                                        padding: '0.5rem 0.8rem',
                                        borderRadius: '6px',
                                        border: 'none',
                                        background: wh.disabled ? 'rgba(16, 185, 129, 0.2)' : 'rgba(239, 68, 68, 0.2)',
                                        color: wh.disabled ? '#86efac' : '#fca5a5',
                                        fontSize: '0.8rem',
                                        fontWeight: 600,
                                        cursor: 'pointer',
                                    }}
                                >
                                    {wh.disabled ? 'Enable' : 'Disable'}
                                </button>
                                <button
                                    onClick={() => handleDelete(wh.id)}
                                    disabled={deleting === wh.id}
                                    style={{
                                        padding: '0.5rem 0.8rem',
                                        borderRadius: '6px',
                                        border: '1px solid rgba(239, 68, 68, 0.3)',
                                        background: 'transparent',
                                        color: '#fca5a5',
                                        fontSize: '0.8rem',
                                        cursor: 'pointer',
                                    }}
                                >
                                    Delete
                                </button>
                            </div>
                        </div>
                    ))}
                </div>
            )}
        </div>
    )
}
