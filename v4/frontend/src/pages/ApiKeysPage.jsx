/**
 * OrQuanta — API Keys (real backend integration)
 * ==============================================
 * Create, list and revoke programmatic access keys via /api/v1/api-keys.
 * The full key is shown exactly once on creation (the backend stores only a
 * SHA-256 hash). No fabricated data; every row comes from the live API.
 */
import { useState, useEffect, useCallback } from 'react'
import { KeyRound, Plus, Trash2, Copy, Check, Shield, Clock, AlertTriangle } from 'lucide-react'
import { PageHeader, Card, Button, Badge, EmptyState, ErrorState, FadeIn } from '../components/ui.jsx'
import { API, authHeader } from '../api.js'
import { useAuth } from '../App.jsx'

const SCOPES = ['read', 'write', 'inference', 'gpu', 'admin']

function formatDate(value) {
  if (!value) return 'Never'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString()
}

export default function ApiKeysPage() {
  const { token } = useAuth()
  const [keys, setKeys] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [creating, setCreating] = useState(false)
  const [newName, setNewName] = useState('')
  const [newScopes, setNewScopes] = useState(['read'])
  const [createdKey, setCreatedKey] = useState(null)
  const [copied, setCopied] = useState(false)
  const [actionError, setActionError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await fetch(`${API}/api/v1/api-keys`, {
        headers: { ...authHeader(token) },
        signal: AbortSignal.timeout(10000),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      setKeys(Array.isArray(data) ? data : [])
    } catch (e) {
      setError(e.message || 'Failed to load API keys')
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  const toggleScope = (scope) => {
    setNewScopes((prev) => prev.includes(scope) ? prev.filter((s) => s !== scope) : [...prev, scope])
  }

  const createKey = async (e) => {
    e.preventDefault()
    if (!newName.trim()) return
    setCreating(true)
    setActionError(null)
    setCreatedKey(null)
    try {
      const res = await fetch(`${API}/api/v1/api-keys`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({ name: newName.trim(), scopes: newScopes.length ? newScopes : ['read'] }),
        signal: AbortSignal.timeout(10000),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || `HTTP ${res.status}`)
      }
      const data = await res.json()
      setCreatedKey(data.key)
      setNewName('')
      setNewScopes(['read'])
      await load()
    } catch (e) {
      setActionError(e.message || 'Failed to create key')
    } finally {
      setCreating(false)
    }
  }

  const revokeKey = async (keyId) => {
    setActionError(null)
    try {
      const res = await fetch(`${API}/api/v1/api-keys/${keyId}`, {
        method: 'DELETE',
        headers: { ...authHeader(token) },
        signal: AbortSignal.timeout(10000),
      })
      if (!res.ok && res.status !== 204) throw new Error(`HTTP ${res.status}`)
      await load()
    } catch (e) {
      setActionError(e.message || 'Failed to revoke key')
    }
  }

  const copyKey = async () => {
    try {
      await navigator.clipboard.writeText(createdKey)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch { /* clipboard unavailable */ }
  }

  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow="Account"
        title="API Keys"
        sub="Programmatic access to the OrQuanta API. Keys are shown once and stored as a hash."
        actions={<Badge tone="accent">{keys.length}/10 active</Badge>}
      />

      {createdKey && (
        <FadeIn>
          <Card style={{ padding: 20, marginBottom: 18, border: '1px solid var(--oq-success)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
              <Check size={18} style={{ color: 'var(--oq-success)' }} />
              <strong style={{ color: 'var(--oq-text)' }}>Key created — copy it now, it will not be shown again</strong>
            </div>
            <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
              <code style={{ flex: 1, minWidth: 240, padding: '10px 12px', background: 'var(--oq-surface-2)', borderRadius: 8, fontSize: '0.8125rem', wordBreak: 'break-all' }}>{createdKey}</code>
              <Button size="sm" icon={copied ? Check : Copy} onClick={copyKey}>{copied ? 'Copied' : 'Copy'}</Button>
            </div>
          </Card>
        </FadeIn>
      )}

      {actionError && (
        <Card style={{ padding: 12, marginBottom: 18, border: '1px solid var(--oq-danger)' }}>
          <span style={{ color: 'var(--oq-danger)', fontSize: '0.875rem' }}>{actionError}</span>
        </Card>
      )}

      <Card style={{ padding: 22, marginBottom: 18 }}>
        <form onSubmit={createKey}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14 }}>
            <Plus size={18} style={{ color: 'var(--oq-accent)' }} />
            <strong style={{ color: 'var(--oq-text)' }}>Create a new key</strong>
          </div>
          <div style={{ marginBottom: 14 }}>
            <label className="oq-label" htmlFor="key-name">Name</label>
            <input id="key-name" className="oq-input" value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="e.g. CI pipeline" maxLength={80} required />
          </div>
          <div style={{ marginBottom: 16 }}>
            <span className="oq-label">Scopes</span>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 6 }}>
              {SCOPES.map((scope) => (
                <button
                  key={scope}
                  type="button"
                  onClick={() => toggleScope(scope)}
                  className={`oq-badge ${newScopes.includes(scope) ? 'oq-badge-accent' : ''}`}
                  style={{ cursor: 'pointer', padding: '6px 12px' }}
                >{scope}</button>
              ))}
            </div>
          </div>
          <Button type="submit" variant="primary" icon={Plus} loading={creating} disabled={!newName.trim()}>
            Create key
          </Button>
        </form>
      </Card>

      {loading ? (
        <Card style={{ padding: 22, color: 'var(--oq-text-3)' }}>Loading keys…</Card>
      ) : error ? (
        <Card style={{ padding: 22 }}><ErrorState message={error} onRetry={load} /></Card>
      ) : keys.length === 0 ? (
        <Card style={{ padding: 22 }}>
          <EmptyState
            icon={KeyRound}
            title="No API keys yet"
            message="Create your first key above to call the OrQuanta API programmatically."
          />
        </Card>
      ) : (
        <div style={{ display: 'grid', gap: 12 }}>
          {keys.map((k) => (
            <FadeIn key={k.id}>
              <Card hover style={{ padding: 16, display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
                <div style={{ width: 38, height: 38, borderRadius: 10, background: 'var(--oq-accent-soft)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                  <KeyRound size={18} style={{ color: 'var(--oq-accent)' }} />
                </div>
                <div style={{ flex: 1, minWidth: 200 }}>
                  <div style={{ fontWeight: 600, color: 'var(--oq-text)' }}>{k.name}</div>
                  <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)', fontFamily: 'monospace' }}>{k.key_prefix}…</div>
                </div>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {(k.scopes || []).map((s) => <Badge key={s}>{s}</Badge>)}
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', fontSize: '0.6875rem', color: 'var(--oq-text-3)', minWidth: 130 }}>
                  <span style={{ display: 'flex', alignItems: 'center', gap: 4 }}><Clock size={11} /> {formatDate(k.created_at)}</span>
                  <span>Last used: {formatDate(k.last_used_at)}</span>
                </div>
                <Button size="sm" variant="ghost" icon={Trash2} onClick={() => revokeKey(k.id)}>Revoke</Button>
              </Card>
            </FadeIn>
          ))}
        </div>
      )}

      <div style={{ marginTop: 18, fontSize: '0.75rem', color: 'var(--oq-text-3)', display: 'flex', alignItems: 'center', gap: 6 }}>
        <Shield size={13} /> Keys are hashed (SHA-256) at rest. The plaintext is only available at creation.
      </div>
    </div>
  )
}