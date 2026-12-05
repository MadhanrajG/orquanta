/**
 * Provider Keys (BYOK) — manage customer-owned provider credentials.
 * Keys are write-only: the plaintext is sent once over TLS, encrypted at rest,
 * and never returned. Inference uses your newest active key per provider;
 * without one, platform credentials (if enabled) apply within a budget.
 */
import { useCallback, useEffect, useState } from 'react'
import { KeyRound, Plus, Ban, Trash2 } from 'lucide-react'
import { useAuth } from '../App.jsx'
import { apiFetch } from '../api'
import { Badge, Button, Card, EmptyState, ErrorState, PageHeader, Skeleton } from '../components/ui.jsx'

const PROVIDERS = [
  { id: 'bedrock', label: 'Amazon Bedrock (AWS JSON / IAM)' },
  { id: 'ergo_self_hosted', label: 'Amazon Ergo Self-Hosted (Endpoint JSON)' },
  { id: 'groq', label: 'Groq' },
  { id: 'gemini', label: 'Google Gemini' },
  { id: 'openrouter', label: 'OpenRouter' },
  { id: 'cloudflare', label: 'Cloudflare Workers AI' },
  { id: 'ollama', label: 'Ollama' },
]

async function errorText(res) {
  try {
    const body = await res.json()
    return body.detail || body.error || `Request failed (${res.status})`
  } catch {
    return `Request failed (${res.status})`
  }
}

export default function ProviderKeysPage() {
  const { token } = useAuth()
  const [items, setItems] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [form, setForm] = useState({ provider_id: 'groq', credential_name: '', plaintext_credential: '' })
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState(null)
  const [busyId, setBusyId] = useState(null)

  const load = useCallback(async () => {
    setLoadError(null)
    try {
      const res = await apiFetch('/api/v1/byok/credentials', token)
      if (!res.ok) throw new Error(await errorText(res))
      setItems((await res.json()).credentials)
    } catch (e) {
      setLoadError(e.message)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  const submit = async (e) => {
    e.preventDefault()
    setSaving(true)
    setFormError(null)
    try {
      const res = await apiFetch('/api/v1/byok/credentials', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      })
      if (!res.ok) throw new Error(await errorText(res))
      setForm(f => ({ ...f, credential_name: '', plaintext_credential: '' }))
      await load()
    } catch (err) {
      setFormError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const act = async (id, path, method) => {
    setBusyId(id)
    try {
      const res = await apiFetch(path, token, { method })
      if (!res.ok && res.status !== 204) throw new Error(await errorText(res))
      await load()
    } catch (err) {
      setLoadError(err.message)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow="Account"
        title="Provider keys"
        sub="Bring your own provider API keys. AI Studio and the API use your newest active key for each provider."
      />

      <Card style={{ padding: 20, marginBottom: 20 }}>
        <form onSubmit={submit} style={{ display: 'grid', gap: 12, gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', alignItems: 'end' }}>
          <label>
            <span className="oq-label">Provider</span>
            <select className="oq-input" value={form.provider_id}
              onChange={e => setForm({ ...form, provider_id: e.target.value })}>
              {PROVIDERS.map(p => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
          </label>
          <label>
            <span className="oq-label">Name</span>
            <input className="oq-input" required maxLength={200} placeholder="Production key"
              value={form.credential_name} onChange={e => setForm({ ...form, credential_name: e.target.value })} />
          </label>
          <label>
            <span className="oq-label">API key</span>
            <input className="oq-input" required type="password" autoComplete="off" spellCheck={false}
              value={form.plaintext_credential} onChange={e => setForm({ ...form, plaintext_credential: e.target.value })} />
          </label>
          <Button variant="primary" type="submit" icon={Plus} loading={saving}>Add key</Button>
        </form>
        {formError && <p role="alert" style={{ color: 'var(--oq-danger, #f87171)', marginTop: 10 }}>{formError}</p>}
      </Card>

      {loadError && <ErrorState message={loadError} onRetry={load} />}
      {!loadError && items === null && <Card style={{ padding: 20 }}><Skeleton height={18} /><Skeleton height={18} style={{ marginTop: 10 }} /></Card>}
      {!loadError && items?.length === 0 && (
        <EmptyState icon={KeyRound} title="No provider keys yet"
          message="Add a key above to run inference on your own provider account." />
      )}
      {!loadError && items?.length > 0 && (
        <Card style={{ padding: 0, overflowX: 'auto' }}>
          <table className="oq-table" style={{ width: '100%' }}>
            <thead>
              <tr><th>Provider</th><th>Name</th><th>Key</th><th>Status</th><th>Added</th><th /></tr>
            </thead>
            <tbody>
              {items.map(c => (
                <tr key={c.id}>
                  <td>{PROVIDERS.find(p => p.id === c.provider_id)?.label || c.provider_id}</td>
                  <td>{c.credential_name}</td>
                  <td className="oq-mono">{c.masked}</td>
                  <td>{c.is_active ? <Badge tone="success">Active</Badge> : <Badge tone="warning">Revoked</Badge>}</td>
                  <td>{new Date(c.created_at).toLocaleDateString()}</td>
                  <td style={{ whiteSpace: 'nowrap', textAlign: 'right' }}>
                    {c.is_active && (
                      <Button size="sm" variant="ghost" icon={Ban} disabled={busyId === c.id}
                        onClick={() => act(c.id, `/api/v1/byok/credentials/${c.id}/revoke`, 'POST')}>Revoke</Button>
                    )}
                    <Button size="sm" variant="danger" icon={Trash2} disabled={busyId === c.id}
                      onClick={() => act(c.id, `/api/v1/byok/credentials/${c.id}`, 'DELETE')}>Delete</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}
