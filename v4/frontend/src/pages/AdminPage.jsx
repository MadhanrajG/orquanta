import { useState, useEffect, useCallback } from 'react'
import { ShieldAlert, RefreshCw, Server, Users, DollarSign, Activity } from 'lucide-react'
import { PageHeader, Card, Button, Badge, EmptyState, ErrorState } from '../components/ui.jsx'
import { API, authHeader } from '../api.js'
import { useAuth } from '../App.jsx'

export default function AdminPage() {
  const { token, user } = useAuth()
  const [stats, setStats] = useState(null)
  const [customers, setCustomers] = useState([])
  const [revenue, setRevenue] = useState(null)
  const [health, setHealth] = useState(null)
  const [audit, setAudit] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [estopLoading, setEstopLoading] = useState(false)
  const [estopReason, setEstopReason] = useState('')
  const [estopFeedback, setEstopFeedback] = useState(null)

  const loadAdminData = useCallback(async () => {
    setError(null)
    try {
      const headers = authHeader(token)
      const [sRes, cRes, rRes, hRes, aRes] = await Promise.all([
        fetch(`${API}/admin/stats`, { headers, signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/admin/customers?limit=50`, { headers, signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/admin/revenue`, { headers, signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/admin/health`, { headers, signal: AbortSignal.timeout(10000) }),
        fetch(`${API}/admin/audit?limit=25`, { headers, signal: AbortSignal.timeout(10000) }),
      ])
      if (sRes.status === 403) {
        setError('Administrator privileges (role=admin) are required to view the platform admin console.')
        setLoading(false)
        return
      }
      if (!sRes.ok) {
        const err = await sRes.json().catch(() => ({}))
        throw new Error(err.detail || `HTTP ${sRes.status}`)
      }
      setStats(await sRes.json())
      if (cRes.ok) setCustomers((await cRes.json()).customers || [])
      if (rRes.ok) setRevenue(await rRes.json())
      if (hRes.ok) setHealth(await hRes.json())
      if (aRes.ok) setAudit((await aRes.json()).entries || [])
    } catch (e) {
      setError(e.message || 'Failed to load admin telemetry.')
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => { loadAdminData() }, [loadAdminData])

  const triggerEmergencyStop = async (e) => {
    e.preventDefault()
    if (!window.confirm('Trigger platform-wide Emergency Stop? All autonomous agent actions will be halted.')) return
    setEstopLoading(true)
    setEstopFeedback(null)
    try {
      const res = await fetch(`${API}/admin/emergency-stop`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({
          reason: estopReason.trim() || 'Admin console emergency stop',
          confirm: 'CONFIRM_EMERGENCY_STOP',
        }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setEstopFeedback({ ok: false, text: data.detail || `HTTP ${res.status}` })
      } else {
        setEstopFeedback({ ok: true, text: `Emergency stop initiated by ${data.triggered_by}.` })
        setEstopReason('')
        loadAdminData()
      }
    } catch (err) {
      setEstopFeedback({ ok: false, text: err.message || 'Request failed' })
    } finally {
      setEstopLoading(false)
    }
  }

  return (
    <div style={{ padding: '24px 28px', maxWidth: 1320, margin: '0 auto' }}>
      <PageHeader
        eyebrow="Administration"
        title="Platform Admin Console"
        sub={`Live multi-tenant overview, infrastructure health, billing ledger, and governor controls (${user?.email || 'signed in'})`}
        actions={
          <Button variant="ghost" size="sm" icon={RefreshCw} onClick={loadAdminData}>
            Refresh
          </Button>
        }
      />

      {error && (
        <div style={{ marginBottom: 18 }}>
          <ErrorState message={error} onRetry={loadAdminData} />
        </div>
      )}

      {!error && loading && !stats && (
        <div style={{ padding: '32px 0', color: 'var(--oq-text-3)', fontSize: 13 }}>Loading live platform admin metrics...</div>
      )}

      {stats && (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14, marginBottom: 20 }}>
            <Card style={{ padding: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--oq-text-3)', fontSize: 12 }}>
                <span>Organizations</span>
                <Users size={15} />
              </div>
              <div style={{ fontSize: 26, fontWeight: 700, marginTop: 6 }}>{stats.overview?.total_customers ?? 0}</div>
              <div style={{ fontSize: 11, color: 'var(--oq-text-3)' }}>{stats.overview?.total_users ?? 0} users · {stats.overview?.paying_customers ?? 0} paying</div>
            </Card>
            <Card style={{ padding: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--oq-text-3)', fontSize: 12 }}>
                <span>Compute Jobs</span>
                <Server size={15} />
              </div>
              <div style={{ fontSize: 26, fontWeight: 700, marginTop: 6 }}>{stats.compute?.total_jobs ?? 0}</div>
              <div style={{ fontSize: 11, color: 'var(--oq-text-3)' }}>{stats.compute?.active_jobs ?? 0} active · {stats.compute?.failed_jobs ?? 0} failed</div>
            </Card>
            <Card style={{ padding: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--oq-text-3)', fontSize: 12 }}>
                <span>MRR / Compute Spend</span>
                <DollarSign size={15} />
              </div>
              <div style={{ fontSize: 26, fontWeight: 700, marginTop: 6 }}>${Number(revenue?.current_mrr_usd ?? 0).toFixed(2)}</div>
              <div style={{ fontSize: 11, color: 'var(--oq-text-3)' }}>
                {revenue?.stripe_enabled ? 'Stripe enabled' : 'Stripe unconfigured'} · Compute ${Number(stats.compute?.total_gpu_spend_usd ?? 0).toFixed(2)}
              </div>
            </Card>
            <Card style={{ padding: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--oq-text-3)', fontSize: 12 }}>
                <span>Safety Governor</span>
                <Activity size={15} />
              </div>
              <div style={{ fontSize: 20, fontWeight: 700, marginTop: 8 }}>
                <Badge tone={stats.agents?.emergency_stop_active ? 'danger' : 'success'}>
                  {stats.agents?.emergency_stop_active ? 'EMERGENCY STOP ACTIVE' : 'Nominal'}
                </Badge>
              </div>
              <div style={{ fontSize: 11, color: 'var(--oq-text-3)', marginTop: 6 }}>{stats.agents?.total_goals ?? 0} total goals tracked</div>
            </Card>
          </div>

          {/* Service Health */}
          {health?.services && (
            <Card style={{ padding: 16, marginBottom: 18 }}>
              <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 10 }}>Backend Service Status</div>
              <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
                {Object.entries(health.services).map(([svc, info]) => {
                  let st = info?.status
                  if (!st && info && typeof info === 'object') {
                    const vals = Object.values(info)
                    const okCount = vals.filter((v) => v?.available || v?.status === 'ok' || ['idle', 'running', 'online', 'active'].includes(v?.status)).length
                    st = vals.length ? `${okCount}/${vals.length} ready` : 'unknown'
                  }
                  const isOk = st === 'ok' || st === 'healthy' || (typeof st === 'string' && st.includes('/') && !st.startsWith('0/'))
                  return (
                    <Badge key={svc} tone={isOk ? 'success' : 'warning'}>
                      {svc}: {st || 'unknown'}
                    </Badge>
                  )
                })}
              </div>
            </Card>
          )}

          {/* Customers Table */}
          <Card style={{ padding: 16, marginBottom: 18 }}>
            <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 10 }}>Registered Customers ({customers.length})</div>
            {customers.length === 0 ? (
              <EmptyState icon={Users} title="No customer organizations" message="Organizations appear here once users register." />
            ) : (
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr style={{ textAlign: 'left', color: 'var(--oq-text-3)', borderBottom: '1px solid var(--oq-border)' }}>
                      <th style={{ padding: '6px 8px' }}>Organization</th>
                      <th style={{ padding: '6px 8px' }}>Email</th>
                      <th style={{ padding: '6px 8px' }}>Plan</th>
                      <th style={{ padding: '6px 8px' }}>Users</th>
                      <th style={{ padding: '6px 8px' }}>Jobs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {customers.map((c) => (
                      <tr key={c.org_id} style={{ borderBottom: '1px solid var(--oq-border)' }}>
                        <td style={{ padding: '7px 8px', fontWeight: 600 }}>{c.name || c.org_id}</td>
                        <td style={{ padding: '7px 8px' }}>{c.email || '—'}</td>
                        <td style={{ padding: '7px 8px' }}>{c.plan || 'free'}</td>
                        <td style={{ padding: '7px 8px' }}>{c.user_count ?? 0}</td>
                        <td style={{ padding: '7px 8px' }}>{c.jobs_total ?? 0}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {/* Emergency Stop Control */}
          <Card style={{ padding: 16, marginBottom: 18, borderColor: 'rgba(239,68,68,0.35)' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 600, fontSize: 14, color: '#ef4444', marginBottom: 8 }}>
              <ShieldAlert size={16} /> Emergency Stop Gate
            </div>
            <form onSubmit={triggerEmergencyStop} style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
              <input
                value={estopReason}
                onChange={(e) => setEstopReason(e.target.value)}
                placeholder="Reason for halting all autonomous agents..."
                style={{ flex: 1, minWidth: 240, padding: '8px 10px', borderRadius: 8, border: '1px solid var(--oq-border-strong)', background: 'var(--oq-surface-2)', color: 'var(--oq-text)', fontSize: 13 }}
              />
              <Button type="submit" variant="danger" loading={estopLoading}>
                Trigger Emergency Stop
              </Button>
            </form>
            {estopFeedback && (
              <div style={{ marginTop: 8, fontSize: 12, color: estopFeedback.ok ? '#10b981' : '#ef4444' }}>
                {estopFeedback.text}
              </div>
            )}
          </Card>

          {/* Recent Audit Trail */}
          <Card style={{ padding: 16 }}>
            <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 10 }}>Recent Platform Audit Events ({audit.length})</div>
            {audit.length === 0 ? (
              <div style={{ fontSize: 12, color: 'var(--oq-text-3)' }}>No audit entries recorded yet.</div>
            ) : (
              <div style={{ display: 'grid', gap: 6, fontSize: 12 }}>
                {audit.slice(0, 12).map((a, idx) => (
                  <div key={a.id || idx} style={{ padding: '6px 8px', borderRadius: 6, background: 'var(--oq-surface-2)' }}>
                    <strong>{a.agent_name || a.agent || 'system'}</strong> · {a.action} · {a.outcome || 'recorded'}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  )
}
