import { useState, useEffect, useCallback } from 'react'
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'
import { API } from '../api.js'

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
      if (uRes.ok) {
        setUsage(await uRes.json())
      }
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

  useEffect(() => {
    loadAnalytics()
  }, [loadAnalytics])

  // Group observed jobs by provider or GPU type for real breakdown
  const byProvider = jobs.reduce((acc, j) => {
    const key = j.provider || j.gpu_type || 'unspecified'
    acc[key] = (acc[key] || 0) + Number(j.cost_usd || 0)
    return acc
  }, {})

  const chartData = Object.entries(byProvider).map(([name, cost]) => ({
    name,
    cost: Number(cost.toFixed(4)),
  }))

  const totalCost = Number(usage?.total_cost_usd ?? jobs.reduce((s, j) => s + Number(j.cost_usd || 0), 0))
  const totalGpuHours = Number(usage?.total_gpu_hours ?? 0)
  const totalJobs = usage?.total_jobs ?? jobs.length
  const avgCostPerJob = totalJobs > 0 ? totalCost / totalJobs : 0

  return (
    <div style={{ padding: '24px 28px', color: '#f1f5f9', maxWidth: 1280, margin: '0 auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>Cost &amp; Spend Analytics</h1>
          <p style={{ fontSize: 13, color: '#94a3b8', margin: '4px 0 0' }}>
            Real billing ledger from recorded GPU jobs and usage summaries
          </p>
        </div>
        <button
          onClick={loadAnalytics}
          style={{
            padding: '8px 14px', borderRadius: 8, background: 'rgba(255,255,255,0.06)',
            border: '1px solid rgba(255,255,255,0.12)', color: '#e2e8f0', cursor: 'pointer', fontSize: 12,
          }}
        >
          Refresh Ledger
        </button>
      </div>

      {error && (
        <div style={{
          marginBottom: 18, padding: '12px 16px', borderRadius: 10,
          background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)', color: '#fca5a5', fontSize: 13,
        }}>
          {error}
        </div>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14, marginBottom: 22 }}>
        <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, padding: 18 }}>
          <div style={{ fontSize: 11, color: '#94a3b8', textTransform: 'uppercase' }}>Total Recorded Spend</div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 6, fontFamily: "'JetBrains Mono', monospace" }}>
            {loading && !usage ? '—' : `$${totalCost.toFixed(2)}`}
          </div>
          <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>{totalJobs} tracked jobs</div>
        </div>
        <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, padding: 18 }}>
          <div style={{ fontSize: 11, color: '#94a3b8', textTransform: 'uppercase' }}>GPU Compute Hours</div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 6, fontFamily: "'JetBrains Mono', monospace" }}>
            {loading && !usage ? '—' : totalGpuHours.toFixed(2)}
          </div>
          <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>Reported by /api/v1/usage/summary</div>
        </div>
        <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, padding: 18 }}>
          <div style={{ fontSize: 11, color: '#94a3b8', textTransform: 'uppercase' }}>Average Cost / Job</div>
          <div style={{ fontSize: 28, fontWeight: 700, marginTop: 6, fontFamily: "'JetBrains Mono', monospace" }}>
            {loading && !usage ? '—' : `$${avgCostPerJob.toFixed(3)}`}
          </div>
          <div style={{ fontSize: 11, color: '#64748b', marginTop: 4 }}>Computed from ledger</div>
        </div>
      </div>

      <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, padding: 20, marginBottom: 22 }}>
        <h2 style={{ fontSize: 14, fontWeight: 600, margin: '0 0 14px' }}>Spend Breakdown by Provider / GPU</h2>
        {chartData.length === 0 ? (
          <div style={{ color: '#64748b', fontSize: 13, padding: '32px 0', textAlign: 'center' }}>
            No job cost records available yet. Run a GPU workload to populate real cost analytics.
          </div>
        ) : (
          <div style={{ height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} />
                <Tooltip contentStyle={{ background: '#0f172a', border: '1px solid rgba(255,255,255,0.12)', borderRadius: 8 }} />
                <Bar dataKey="cost" name="Spend ($)" fill="#00d4ff" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, padding: 20 }}>
        <h2 style={{ fontSize: 14, fontWeight: 600, margin: '0 0 12px' }}>Job Cost Ledger</h2>
        {jobs.length === 0 ? (
          <div style={{ color: '#64748b', fontSize: 13, padding: '16px 0' }}>No jobs recorded yet.</div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ textAlign: 'left', color: '#64748b', borderBottom: '1px solid rgba(255,255,255,0.08)' }}>
                <th style={{ padding: '8px 6px' }}>Job ID</th>
                <th style={{ padding: '8px 6px' }}>GPU</th>
                <th style={{ padding: '8px 6px' }}>Provider</th>
                <th style={{ padding: '8px 6px' }}>Status</th>
                <th style={{ padding: '8px 6px', textAlign: 'right' }}>Cost (USD)</th>
              </tr>
            </thead>
            <tbody>
              {jobs.slice(0, 20).map((j, idx) => (
                <tr key={j.job_id || idx} style={{ borderBottom: '1px solid rgba(255,255,255,0.04)' }}>
                  <td style={{ padding: '8px 6px', fontFamily: "'JetBrains Mono', monospace" }}>{j.job_id}</td>
                  <td style={{ padding: '8px 6px' }}>{j.gpu_type || '—'}</td>
                  <td style={{ padding: '8px 6px' }}>{j.provider || '—'}</td>
                  <td style={{ padding: '8px 6px' }}>{j.status || '—'}</td>
                  <td style={{ padding: '8px 6px', textAlign: 'right', fontFamily: "'JetBrains Mono', monospace" }}>
                    ${Number(j.cost_usd || 0).toFixed(4)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
