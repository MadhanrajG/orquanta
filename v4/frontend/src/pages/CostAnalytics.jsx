import { useState, useEffect, useCallback } from 'react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'
import { RefreshCw } from 'lucide-react'
import { API } from '../api.js'
import { PageHeader, Card, Button, Stat, EmptyState, ErrorState, FadeIn } from '../components/ui.jsx'

export default function CostAnalytics() {
  const [usage, setUsage] = useState(null)
  const [jobs, setJobs] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const loadAnalytics = useCallback(async () => {
    const token = localStorage.getItem('orquanta_token') || ''
    const headers = token ? { Authorization: `Bearer ${token}` } : {}
    setLoading(true)
    try {
      const [uRes, jRes] = await Promise.all([
        fetch(`${API}/api/v1/usage/summary`, { headers }),
        fetch(`${API}/api/v1/jobs?limit=50`, { headers }),
      ])
      if (!uRes.ok && uRes.status === 401) {
        setError('Sign in to view real usage and cost analytics.')
        setLoading(false)
        return
      }
      if (uRes.ok) setUsage(await uRes.json())
      if (jRes.ok) {
        const jData = await jRes.json()
        setJobs(Array.isArray(jData) ? jData : (jData.jobs || []))
      }
      setError(null)
    } catch (err) {
      setError(err.message || 'Unable to load cost telemetry.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { loadAnalytics() }, [loadAnalytics])

  const byProvider = jobs.reduce((acc, j) => {
    const key = j.provider || j.gpu_type || 'unspecified'
    acc[key] = (acc[key] || 0) + Number(j.cost_usd || 0)
    return acc
  }, {})

  const chartData = Object.entries(byProvider).map(([name, cost]) => ({ name, cost: Number(cost.toFixed(4)) }))

  const totalCost = Number(usage?.total_cost_usd ?? jobs.reduce((s, j) => s + Number(j.cost_usd || 0), 0))
  const totalGpuHours = Number(usage?.total_gpu_hours ?? 0)
  const totalJobs = usage?.total_jobs ?? jobs.length
  const avgCostPerJob = totalJobs > 0 ? totalCost / totalJobs : 0
  const pending = loading && !usage

  return (
    <FadeIn style={{ padding: '24px 28px', maxWidth: 1280, margin: '0 auto' }}>
      <PageHeader
        eyebrow="Cost"
        title="Cost & Spend Analytics"
        sub="Real billing ledger from recorded GPU jobs and usage summaries"
        actions={<Button size="sm" variant="secondary" icon={RefreshCw} onClick={loadAnalytics}>Refresh Ledger</Button>}
      />

      {error && <div style={{ marginBottom: 18 }}><ErrorState message={error} onRetry={loadAnalytics} /></div>}

      <div className="grid grid-cols-1 gap-3 md:grid-cols-3" style={{ marginBottom: 22 }}>
        <Stat label="Total Recorded Spend" value={pending ? '—' : `$${totalCost.toFixed(2)}`} sub={`${totalJobs} tracked jobs`} />
        <Stat label="GPU Compute Hours" value={pending ? '—' : totalGpuHours.toFixed(2)} sub="Reported by /api/v1/usage/summary" />
        <Stat label="Average Cost / Job" value={pending ? '—' : `$${avgCostPerJob.toFixed(3)}`} sub="Computed from ledger" />
      </div>

      <Card style={{ marginBottom: 22 }}>
        <h2 className="text-sm font-semibold" style={{ margin: '0 0 14px', color: 'var(--oq-text)' }}>Spend Breakdown by Provider / GPU</h2>
        {chartData.length === 0 ? (
          <EmptyState
            title="No cost records yet"
            message="No job cost records available yet. Run a GPU workload to populate real cost analytics."
          />
        ) : (
          <div style={{ height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--oq-border)" />
                <XAxis dataKey="name" stroke="var(--oq-text-3)" fontSize={11} />
                <YAxis stroke="var(--oq-text-3)" fontSize={11} />
                <Tooltip contentStyle={{ background: 'var(--oq-surface-2)', border: '1px solid var(--oq-border)', borderRadius: 8, color: 'var(--oq-text)' }} />
                <Bar dataKey="cost" name="Spend ($)" fill="var(--oq-accent)" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>

      <Card>
        <h2 className="text-sm font-semibold" style={{ margin: '0 0 12px', color: 'var(--oq-text)' }}>Job Cost Ledger</h2>
        {jobs.length === 0 ? (
          <div style={{ color: 'var(--oq-text-3)', fontSize: 13, padding: '16px 0' }}>No jobs recorded yet.</div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ textAlign: 'left', color: 'var(--oq-text-3)', borderBottom: '1px solid var(--oq-border)' }}>
                <th style={{ padding: '8px 6px' }}>Job ID</th>
                <th style={{ padding: '8px 6px' }}>GPU</th>
                <th style={{ padding: '8px 6px' }}>Provider</th>
                <th style={{ padding: '8px 6px' }}>Status</th>
                <th style={{ padding: '8px 6px', textAlign: 'right' }}>Cost (USD)</th>
              </tr>
            </thead>
            <tbody>
              {jobs.slice(0, 20).map((j, idx) => (
                <tr key={j.job_id || idx} style={{ borderBottom: '1px solid var(--oq-border)' }}>
                  <td style={{ padding: '8px 6px', fontFamily: "'JetBrains Mono', monospace", color: 'var(--oq-text-2)' }}>{j.job_id}</td>
                  <td style={{ padding: '8px 6px', color: 'var(--oq-text-2)' }}>{j.gpu_type || '—'}</td>
                  <td style={{ padding: '8px 6px', color: 'var(--oq-text-2)' }}>{j.provider || '—'}</td>
                  <td style={{ padding: '8px 6px', color: 'var(--oq-text-2)' }}>{j.status || '—'}</td>
                  <td style={{ padding: '8px 6px', textAlign: 'right', fontFamily: "'JetBrains Mono', monospace", color: 'var(--oq-text)' }}>
                    ${Number(j.cost_usd || 0).toFixed(4)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </FadeIn>
  )
}