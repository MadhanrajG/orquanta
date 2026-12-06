/**
 * OrQuanta — GPU Cloud (real compute orchestration, pricing & deployments)
 * Connects to /providers/health, /api/v1/pricing, /api/v1/jobs, /api/v1/deployments.
 */
import { useState, useEffect, useCallback } from 'react'
import { Cpu, Server, RefreshCw, Play, Trash2, AlertTriangle } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeader, Card, Button, Badge, EmptyState, ErrorState } from '../components/ui.jsx'
import { API, authHeader } from '../api.js'
import { useAuth } from '../App.jsx'

export default function GpuCloudPage() {
  const { token } = useAuth()
  const [providersHealth, setProvidersHealth] = useState(null)
  const [capabilities, setCapabilities] = useState(null)
  const [listings, setListings] = useState([])
  const [jobs, setJobs] = useState([])
  const [deployments, setDeployments] = useState([])
  const [readiness, setReadiness] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [launching, setLaunching] = useState(false)
  const [launchError, setLaunchError] = useState(null)
  const [form, setForm] = useState({ intent: '', gpu_type: 'A100', gpu_count: 1, provider: '', max_cost_usd: 25 })

  const loadAll = useCallback(async () => {
    setError(null)
    try {
      const [hRes, pRes, jRes, dRes, rRes, cRes] = await Promise.all([
        fetch(`${API}/providers/health`, { signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/api/v1/pricing/?limit=12`, { signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/api/v1/jobs?limit=20`, { headers: { ...authHeader(token) }, signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/api/v1/deployments`, { headers: { ...authHeader(token) }, signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/health/readiness`, { signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/api/v1/system/capabilities`, { headers: { ...authHeader(token) }, signal: AbortSignal.timeout(10000) }),
      ])
      if (hRes.ok) setProvidersHealth(await hRes.json())
      if (pRes.ok) setListings((await pRes.json()).listings || [])
      if (jRes.ok) setJobs((await jRes.json()).jobs || [])
      if (dRes.ok) setDeployments((await dRes.json()).deployments || [])
      if (rRes.ok) setReadiness(await rRes.json())
      if (cRes.ok) setCapabilities(await cRes.json())
    } catch (e) {
      setError(e.message || 'Failed to load GPU cloud state')
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => { loadAll() }, [loadAll])

  const launchJob = async (e) => {
    e.preventDefault()
    if (!form.intent.trim()) return
    setLaunching(true)
    setLaunchError(null)
    try {
      const res = await fetch(`${API}/api/v1/jobs`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({
          intent: form.intent.trim(),
          gpu_type: form.gpu_type,
          gpu_count: Number(form.gpu_count) || 1,
          provider: form.provider || null,
          max_cost_usd: Number(form.max_cost_usd) || 25,
        }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(typeof err.detail === 'string' ? err.detail : err.error || `HTTP ${res.status}`)
      }
      setForm((f) => ({ ...f, intent: '' }))
      await loadAll()
    } catch (e) {
      setLaunchError(e.message || 'Failed to launch job')
    } finally {
      setLaunching(false)
    }
  }

  const stopDeployment = async (id) => {
    try {
      const res = await fetch(`${API}/api/v1/deployments/${id}`, { method: 'DELETE', headers: { ...authHeader(token) } })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        setLaunchError(err.detail || err.error || `Failed to stop deployment (${res.status})`)
        return
      }
      setLaunchError('')
      await loadAll()
    } catch (e) {
      setLaunchError(e.message || 'Failed to reach OrQuanta API to stop deployment')
    }
  }

  const isRealProviders = readiness?.readiness?.has_real_providers ?? false

  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow="Platform"
        title="GPU Cloud"
        sub="Provision compute workloads, inspect provider health, and manage active model deployments."
        actions={
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <Badge tone={isRealProviders ? 'success' : 'warning'}>
              {isRealProviders ? 'Real Providers' : 'Mock Provider Mode'}
            </Badge>
            <Link to="/deploy" style={{ textDecoration: 'none' }}>
              <Button variant="secondary" size="sm">Deployment Wizard</Button>
            </Link>
            <Button variant="ghost" size="sm" icon={RefreshCw} onClick={loadAll}>Refresh</Button>
          </div>
        }
      />

      {!isRealProviders && (
        <Card style={{ padding: 14, marginBottom: 18, borderColor: 'rgba(245,158,11,0.35)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: '0.85rem', color: 'var(--oq-text-2)' }}>
            <AlertTriangle size={16} color="#F59E0B" />
            <span>
              Running with <code>USE_REAL_PROVIDERS=false</code>. Jobs and deployments execute in simulated mock mode without allocating real cloud GPUs.
            </span>
          </div>
        </Card>
      )}

      {error && <div style={{ marginBottom: 18 }}><ErrorState message={error} onRetry={loadAll} /></div>}

      {/* Provider Health */}
      {providersHealth?.providers && (
        <Card style={{ padding: 18, marginBottom: 18 }}>
          <div style={{ fontWeight: 600, marginBottom: 12, color: 'var(--oq-text)' }}>Provider Connectivity</div>
          <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
            {Object.entries(providersHealth.providers).map(([name, ok]) => (
              <Badge key={name} tone={ok ? 'success' : 'warning'}>
                {name}: {ok ? 'reachable' : 'unconfigured'}
              </Badge>
            ))}
          </div>
        </Card>
      )}

      {/* Quick Launch Job */}
      <Card style={{ padding: 18, marginBottom: 18 }}>
        <div style={{ fontWeight: 600, marginBottom: 12, color: 'var(--oq-text)' }}>Launch GPU Job</div>
        <form onSubmit={launchJob} style={{ display: 'grid', gap: 12 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 10 }}>
            <div style={{ gridColumn: '1 / -1' }}>
              <label className="oq-label" htmlFor="gpu-intent">Workload Intent</label>
              <input
                id="gpu-intent"
                className="oq-input"
                value={form.intent}
                onChange={(e) => setForm({ ...form, intent: e.target.value })}
                placeholder="e.g. Fine-tune Mistral 7B on training.jsonl"
                required
              />
            </div>
            <div>
              <label className="oq-label" htmlFor="gpu-type">GPU Type</label>
              <select id="gpu-type" className="oq-input" value={form.gpu_type} onChange={(e) => setForm({ ...form, gpu_type: e.target.value })}>
                {['CPU', 'H100', 'A100', 'A10G', 'RTX 4090', 'L40S', 'T4'].map((g) => (
                  <option key={g} value={g}>{g === 'CPU' ? 'CPU (Local Offline)' : g}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="oq-label" htmlFor="gpu-count">GPUs</label>
              <input id="gpu-count" type="number" min={1} max={16} className="oq-input" value={form.gpu_count} onChange={(e) => setForm({ ...form, gpu_count: e.target.value })} />
            </div>
            <div>
              <label className="oq-label" htmlFor="gpu-prov">Provider (optional)</label>
              <select id="gpu-prov" className="oq-input" value={form.provider} onChange={(e) => setForm({ ...form, provider: e.target.value })}>
                <option value="">Auto (cheapest)</option>
                <option value="local">
                  local ({capabilities?.local_hardware?.cuda_execution_ready ? 'CUDA GPU ready' : 'CPU execution'})
                </option>
                {['runpod', 'lambda', 'coreweave', 'aws', 'gcp', 'azure'].map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </div>
            <div>
              <label className="oq-label" htmlFor="gpu-budget">Max Cost ($)</label>
              <input id="gpu-budget" type="number" min={1} className="oq-input" value={form.max_cost_usd} onChange={(e) => setForm({ ...form, max_cost_usd: e.target.value })} />
            </div>
          </div>
          {launchError && <div style={{ color: 'var(--oq-danger)', fontSize: '0.85rem' }}>{launchError}</div>}
          <div>
            <Button type="submit" variant="primary" icon={Play} loading={launching} disabled={!form.intent.trim()}>
              Submit GPU Job
            </Button>
          </div>
        </form>
      </Card>

      {/* Active Deployments + Recent Jobs */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 18, marginBottom: 18 }}>
        <Card style={{ padding: 18 }}>
          <div style={{ fontWeight: 600, marginBottom: 12, color: 'var(--oq-text)' }}>Model Deployments ({deployments.length})</div>
          {deployments.length === 0 ? (
            <EmptyState icon={Server} title="No deployments" message="Launch a model via the Deployment Wizard." />
          ) : (
            <div style={{ display: 'grid', gap: 10 }}>
              {deployments.map((d) => (
                <div key={d.deployment_id} style={{ padding: 12, borderRadius: 10, background: 'var(--oq-surface-2)', border: '1px solid var(--oq-border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
                  <div>
                    <div style={{ fontWeight: 600, fontSize: '0.875rem', color: 'var(--oq-text)' }}>{d.model_id}</div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>
                      {d.gpu_count}x {d.gpu_model} · {d.provider} · {d.status} {!d.is_real ? '(mock)' : ''}
                    </div>
                  </div>
                  {d.status !== 'stopped' && (
                    <Button size="sm" variant="danger" icon={Trash2} onClick={() => stopDeployment(d.deployment_id)}>Stop</Button>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card style={{ padding: 18 }}>
          <div style={{ fontWeight: 600, marginBottom: 12, color: 'var(--oq-text)' }}>Recent GPU Jobs ({jobs.length})</div>
          {loading ? (
            <div style={{ color: 'var(--oq-text-3)', fontSize: '0.85rem' }}>Loading jobs…</div>
          ) : jobs.length === 0 ? (
            <EmptyState icon={Cpu} title="No jobs yet" message="Submit a job above or via Submit Goal." />
          ) : (
            <div style={{ display: 'grid', gap: 8 }}>
              {jobs.slice(0, 6).map((j) => (
                <div key={j.job_id} style={{ padding: 10, borderRadius: 10, background: 'var(--oq-surface-2)', border: '1px solid var(--oq-border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontWeight: 600, fontSize: '0.85rem', color: 'var(--oq-text)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{j.intent}</div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>
                      {j.gpu_count}x {j.gpu_type} · {j.provider} · ${(j.cost_usd ?? 0).toFixed(4)}
                    </div>
                  </div>
                  <Badge tone={j.status === 'completed' ? 'success' : j.status === 'failed' ? 'danger' : 'accent'}>
                    {j.status}
                  </Badge>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Live Pricing Table */}
      <Card style={{ padding: 18 }}>
        <div style={{ fontWeight: 600, marginBottom: 12, color: 'var(--oq-text)' }}>
          {listings.some((l) => l.is_live) ? 'Live GPU Pricing' : 'Reference GPU Catalog Rates'}
        </div>
        {listings.length === 0 ? (
          <div style={{ color: 'var(--oq-text-3)', fontSize: '0.85rem' }}>No pricing listings loaded yet.</div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="oq-table" style={{ width: '100%' }}>
              <thead>
                <tr><th>Provider</th><th>GPU</th><th>VRAM</th><th>Region</th><th>Rate</th><th>Source</th></tr>
              </thead>
              <tbody>
                {listings.slice(0, 8).map((l, i) => (
                  <tr key={`${l.provider}-${l.instance_id}-${i}`}>
                    <td>{l.provider_label || l.provider}</td>
                    <td>{l.gpu_count}x {l.gpu_model}</td>
                    <td>{l.vram_gb} GB</td>
                    <td>{l.region}</td>
                    <td className="oq-mono">${Number(l.price_per_hr || 0).toFixed(3)}/hr</td>
                    <td>
                      <Badge tone={l.is_live === false ? 'warning' : 'success'}>
                        {l.is_live === false ? 'Reference' : 'Live'}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
