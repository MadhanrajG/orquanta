import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'
import { Activity, Cpu, DollarSign, Target, RefreshCw, Plus, ShieldAlert } from 'lucide-react'
import { API } from '../api.js'
import { Card, Button, Badge, Stat, PageHeader, EmptyState } from '../components/ui.jsx'

function getToken() {
  return localStorage.getItem('orquanta_token') || ''
}

const STATUS_TONE = {
  running: 'success', completed: 'accent', queued: 'warning', pending: 'warning',
  failed: 'danger', cancelled: 'default', terminated: 'default', idle: 'default',
}
function StatusBadge({ status }) {
  const s = (status || 'unknown').toLowerCase()
  return <Badge tone={STATUS_TONE[s] || 'default'}>{s}</Badge>
}

export default function Dashboard() {
  const navigate = useNavigate()
  const [metrics, setMetrics] = useState(null)
  const [jobs, setJobs] = useState([])
  const [goals, setGoals] = useState([])
  const [agents, setAgents] = useState(null)
  const [capabilities, setCapabilities] = useState(null)
  const [usage, setUsage] = useState(null)
  const [auditEntries, setAuditEntries] = useState([])
  const [telemetryHistory, setTelemetryHistory] = useState([])
  const [wsConnected, setWsConnected] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [goalInput, setGoalInput] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitFeedback, setSubmitFeedback] = useState(null)

  const fetchDashboardData = useCallback(async () => {
    const token = getToken()
    const headers = token ? { Authorization: `Bearer ${token}` } : {}
    try {
      const [mRes, jRes, gRes, aRes, uRes, auRes, cRes] = await Promise.all([
        fetch(`${API}/api/v1/metrics`, { headers }),
        fetch(`${API}/api/v1/jobs?limit=20`, { headers }),
        fetch(`${API}/api/v1/goals?limit=10`, { headers }),
        fetch(`${API}/api/v1/agents`, { headers }),
        fetch(`${API}/api/v1/usage/summary`, { headers }),
        fetch(`${API}/api/v1/audit?limit=12`, { headers }),
        fetch(`${API}/api/v1/system/capabilities`, { headers }),
      ])

      const nowLabel = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

      if (mRes.ok) {
        const m = await mRes.json()
        setMetrics(m)
        setTelemetryHistory(prev => {
          const point = {
            time: nowLabel,
            activeJobs: m.active_jobs ?? m.total_active_jobs ?? 0,
            runningInstances: m.running_instances ?? 0,
            spendUsd: Number(m.total_spend_usd ?? m.daily_spend_usd ?? 0),
          }
          return [...prev.slice(-19), point]
        })
      } else if (mRes.status === 401) {
        window.dispatchEvent(new CustomEvent('orquanta:auth-expired'))
        setError('Session expired — please sign in again to view live cluster telemetry.')
      }

      if (jRes.ok) {
        const jData = await jRes.json()
        setJobs(Array.isArray(jData) ? jData : (jData.jobs || []))
      }
      if (gRes.ok) {
        const gData = await gRes.json()
        setGoals(Array.isArray(gData) ? gData : (gData.goals || []))
      }
      if (aRes.ok) {
        setAgents(await aRes.json())
      }
      if (uRes.ok) {
        setUsage(await uRes.json())
      }
      if (auRes.ok) {
        const auData = await auRes.json()
        setAuditEntries(Array.isArray(auData) ? auData : (auData.entries || auData.logs || []))
      }
      if (cRes.ok) {
        setCapabilities(await cRes.json())
      }
      if (mRes.ok) setError(null)
    } catch (err) {
      setError(err.message || 'Failed to connect to OrQuanta API (offline or unreachable)')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchDashboardData()
    const timer = setInterval(fetchDashboardData, 10000)
    return () => clearInterval(timer)
  }, [fetchDashboardData])

  useEffect(() => {
    const token = getToken()
    if (!token) return
    let ws = null
    let reconnectTimer = null
    let stopped = false
    const connect = () => {
      if (stopped) return
      try {
        const wsBase = (API || window.location.origin).replace(/^http/, 'ws')
        ws = new WebSocket(`${wsBase}/ws/agent-stream`, [`bearer.${token}`])
        ws.onopen = () => setWsConnected(true)
        ws.onclose = () => {
          setWsConnected(false)
          if (!stopped) reconnectTimer = setTimeout(connect, 3000)
        }
        ws.onerror = () => setWsConnected(false)
        ws.onmessage = (evt) => {
          try {
            const msg = JSON.parse(evt.data)
            if (msg && msg.agent) {
              setAuditEntries(prev => [{
                agent: msg.agent,
                action: msg.action || msg.event || 'stream_event',
                reasoning: msg.thought || msg.message || JSON.stringify(msg),
                timestamp: msg.timestamp || new Date().toISOString(),
              }, ...prev.slice(0, 14)])
            }
          } catch {
            // ignore malformed event frames
          }
        }
      } catch {
        setWsConnected(false)
        if (!stopped) reconnectTimer = setTimeout(connect, 3000)
      }
    }
    connect()
    return () => {
      stopped = true
      if (reconnectTimer) clearTimeout(reconnectTimer)
      if (ws && ws.readyState < 2) ws.close()
    }
  }, [])

  const handleQuickGoal = async (e) => {
    e.preventDefault()
    if (!goalInput.trim() || submitting) return
    setSubmitting(true)
    setSubmitFeedback(null)
    try {
      const res = await fetch(`${API}/api/v1/goals`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${getToken()}`,
        },
        body: JSON.stringify({ raw_text: goalInput.trim(), budget_usd: 50 }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setSubmitFeedback({ ok: false, text: data.detail || `Error ${res.status}` })
      } else {
        setSubmitFeedback({ ok: true, text: `Goal queued (${data.goal_id || 'submitted'}).` })
        setGoalInput('')
        fetchDashboardData()
      }
    } catch (err) {
      setSubmitFeedback({ ok: false, text: err.message || 'Network error' })
    } finally {
      setSubmitting(false)
    }
  }

  const runningJobs = jobs.filter(j => (j.status || '').toLowerCase() === 'running')
  const queuedJobs = jobs.filter(j => ['queued', 'pending'].includes((j.status || '').toLowerCase()))
  const totalSpend = usage?.total_cost_usd ?? metrics?.total_spend_usd ?? 0
  const runningInstances = metrics?.running_instances ?? 0
  const agentList = Array.isArray(agents?.agents)
    ? agents.agents.map(a => [a.name, a])
    : (agents?.agents ? Object.entries(agents.agents) : [])

  const kpis = [
    { label: 'Active Jobs', value: metrics?.active_jobs ?? runningJobs.length, sub: `${queuedJobs.length} queued`, icon: Activity },
    { label: 'Running GPUs', value: runningInstances, sub: metrics?.provider_mode || 'Live API telemetry', icon: Cpu },
    { label: 'Total Spend', value: `$${Number(totalSpend).toFixed(2)}`, sub: `${usage?.total_gpu_hours ?? 0} GPU hrs logged`, icon: DollarSign },
    { label: 'Goals Tracked', value: goals.length, sub: `${goals.filter(g => g.status === 'completed').length} completed`, icon: Target },
  ]

  return (
    <div style={{ maxWidth: 1360, margin: '0 auto' }}>
      <PageHeader
        eyebrow="Mission Control"
        title="Overview"
        sub="Live telemetry from the OrQuanta orchestrator, job queue, and billing ledger."
        actions={
          <>
            <Badge tone={wsConnected ? 'success' : 'default'}>
              <span className={`oq-dot ${wsConnected ? 'oq-dot-live' : ''}`} style={!wsConnected ? { background: 'var(--oq-text-3)' } : undefined} />
              {wsConnected ? 'Live stream' : 'Polling · 10s'}
            </Badge>
            <Button size="sm" icon={RefreshCw} onClick={fetchDashboardData} disabled={loading}>Refresh</Button>
            <Button size="sm" variant="primary" icon={Plus} onClick={() => navigate('/goals')}>New goal</Button>
          </>
        }
      />

      {error && (
        <Card style={{ marginBottom: 16, padding: '12px 16px', borderColor: 'rgba(248,113,113,0.30)', background: 'var(--oq-danger-soft)' }}>
          <span style={{ color: 'var(--oq-danger)', fontSize: '0.875rem' }}>{error}</span>
        </Card>
      )}

      {agents?.emergency_stop_active && (
        <Card style={{ marginBottom: 16, padding: '12px 16px', borderColor: 'rgba(248,113,113,0.45)', background: 'var(--oq-danger-soft)', display: 'flex', alignItems: 'center', gap: 10 }}>
          <ShieldAlert size={18} style={{ color: 'var(--oq-danger)' }} />
          <span style={{ color: 'var(--oq-danger)', fontSize: '0.875rem', fontWeight: 600 }}>
            Emergency Stop is ACTIVE — new autonomous provisioning is halted until cleared.
          </span>
        </Card>
      )}

      {/* KPI cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14, marginBottom: 16 }}>
        {kpis.map(k => (
          <Stat
            key={k.label}
            label={k.label}
            icon={k.icon}
            value={loading && metrics === null ? '—' : k.value}
            sub={k.sub}
          />
        ))}
      </div>

      {/* Runtime capabilities strip */}
      {capabilities && (
        <Card style={{ marginBottom: 20, padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <span style={{ fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-text)' }}>
              Runtime Capabilities · Inference: {capabilities.inference_status?.replace(/_/g, ' ')}
            </span>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', fontSize: '0.75rem', color: 'var(--oq-text-2)' }}>
              <span>DB: {capabilities.dependencies?.database?.healthy ? capabilities.dependencies.database.backend : 'error'}</span>
              <span>Redis: {capabilities.dependencies?.redis?.healthy ? 'ok' : 'unavailable'}</span>
              <span>Local Compute: {capabilities.local_hardware?.cuda_execution_ready
                ? `${capabilities.local_hardware.gpu_count}x CUDA Ready`
                : capabilities.local_hardware?.nvidia_driver_detected
                  ? `CPU (${capabilities.local_hardware?.cpu_cores || 1} cores · CUDA PyTorch missing)`
                  : `CPU (${capabilities.local_hardware?.cpu_cores || 1} cores)`}</span>
              <span>Ollama models: {capabilities.local_inference?.ollama?.model_count ?? 0}</span>
            </div>
          </div>
          {capabilities.inference_summary && (
            <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>{capabilities.inference_summary}</div>
          )}
        </Card>
      )}

      {/* Quick goal submission */}
      <form onSubmit={handleQuickGoal} style={{ display: 'flex', gap: 10, marginBottom: 22 }}>
        <input
          className="oq-input"
          value={goalInput}
          onChange={e => setGoalInput(e.target.value)}
          placeholder="Submit an AI infrastructure goal (e.g. Fine-tune Llama-3-8B on a custom dataset within a $40 budget)…"
          aria-label="New infrastructure goal"
          style={{ flex: 1 }}
        />
        <Button type="submit" variant="primary" loading={submitting} disabled={!goalInput.trim()}>
          {submitting ? 'Submitting…' : 'Execute goal'}
        </Button>
      </form>

      {submitFeedback && (
        <Card style={{ marginBottom: 18, padding: '10px 14px', borderColor: submitFeedback.ok ? 'rgba(52,211,153,0.30)' : 'rgba(248,113,113,0.30)', background: submitFeedback.ok ? 'var(--oq-success-soft)' : 'var(--oq-danger-soft)' }}>
          <span style={{ fontSize: '0.8125rem', color: submitFeedback.ok ? 'var(--oq-success)' : 'var(--oq-danger)' }}>{submitFeedback.text}</span>
        </Card>
      )}

      {/* Telemetry + agent health */}
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 2fr) minmax(0, 1fr)', gap: 16, marginBottom: 22 }}>
        <Card style={{ padding: 18 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: '0.9375rem', fontWeight: 600, margin: 0 }}>Live Session Telemetry</h2>
            <span style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>Observed API snapshots ({telemetryHistory.length})</span>
          </div>
          <div style={{ height: 220 }}>
            {telemetryHistory.length === 0 ? (
              <EmptyState title="Waiting for telemetry" message="The first API snapshot will appear here within ~10 seconds." />
            ) : (
              <>
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={telemetryHistory} role="img" aria-label="Active jobs and running GPUs over the current session">
                    <defs>
                      <linearGradient id="activeJobsFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="var(--oq-accent)" stopOpacity={0.3} />
                        <stop offset="95%" stopColor="var(--oq-accent)" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--oq-border)" />
                    <XAxis dataKey="time" stroke="var(--oq-text-3)" fontSize={10} />
                    <YAxis stroke="var(--oq-text-3)" fontSize={10} allowDecimals={false} />
                    <Tooltip contentStyle={{ background: 'var(--oq-surface)', border: '1px solid var(--oq-border)', borderRadius: 8, fontSize: 12, color: 'var(--oq-text)' }} />
                    <Area type="monotone" dataKey="activeJobs" name="Active Jobs" stroke="var(--oq-accent)" fillOpacity={1} fill="url(#activeJobsFill)" />
                    <Area type="monotone" dataKey="runningInstances" name="Running GPUs" stroke="var(--oq-success)" fillOpacity={0.15} fill="var(--oq-success)" />
                  </AreaChart>
                </ResponsiveContainer>
                {/* Accessible tabular alternative for the chart (wrapped so the wide table is clipped and never widens the page) */}
                <div style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)', whiteSpace: 'nowrap' }}>
                  <table>
                    <caption>Active jobs and running GPUs over the current session</caption>
                    <thead><tr><th scope="col">Time</th><th scope="col">Active Jobs</th><th scope="col">Running GPUs</th></tr></thead>
                    <tbody>
                      {telemetryHistory.map((p, i) => (
                        <tr key={i}><td>{p.time}</td><td>{p.activeJobs}</td><td>{p.runningInstances}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        </Card>

        <Card style={{ padding: 18 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: '0.9375rem', fontWeight: 600, margin: 0 }}>Agent Swarm Status</h2>
            <Button size="sm" variant="ghost" onClick={() => navigate('/agents')}>Inspect</Button>
          </div>
          {agentList.length === 0 ? (
            <EmptyState title="No agents reporting" message="Agent heartbeats will appear here when the orchestrator is active." />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {agentList.map(([name, info]) => (
                <div key={name} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 10px', borderRadius: 8, background: 'var(--oq-surface-2)' }}>
                  <div>
                    <div style={{ fontSize: '0.8125rem', fontWeight: 600, textTransform: 'capitalize' }}>{name.replace(/_/g, ' ')}</div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>{info?.current_action || info?.last_action || 'Idle / ready'}</div>
                  </div>
                  <StatusBadge status={info?.status || 'idle'} />
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Recent jobs + audit stream */}
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 16 }}>
        <Card style={{ padding: 18 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: '0.9375rem', fontWeight: 600, margin: 0 }}>Recent Jobs</h2>
            <Button size="sm" variant="ghost" onClick={() => navigate('/jobs')}>View all ({jobs.length})</Button>
          </div>
          {jobs.length === 0 ? (
            <EmptyState title="No jobs yet" message="Submit a job or goal to begin provisioning GPU compute." />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {jobs.slice(0, 6).map((j, idx) => (
                <div key={j.job_id || idx} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '9px 12px', borderRadius: 8, background: 'var(--oq-surface-2)' }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: '0.8125rem', fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {j.command || j.goal_text || j.job_id}
                    </div>
                    <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>
                      {j.gpu_type || 'GPU'} {j.cost_usd != null ? `• $${Number(j.cost_usd).toFixed(3)}` : ''}
                    </div>
                  </div>
                  <StatusBadge status={j.status} />
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card style={{ padding: 18 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: '0.9375rem', fontWeight: 600, margin: 0 }}>Decision &amp; Audit Stream</h2>
            <Button size="sm" variant="ghost" onClick={() => navigate('/audit')}>Full audit log</Button>
          </div>
          {auditEntries.length === 0 ? (
            <EmptyState title="No decisions recorded" message="Agent decisions and orchestrator actions will stream here." />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {auditEntries.slice(0, 6).map((entry, idx) => (
                <div key={entry.entry_id || idx} style={{ padding: '8px 10px', borderRadius: 8, background: 'var(--oq-surface-2)' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.75rem', marginBottom: 2 }}>
                    <span style={{ color: 'var(--oq-accent)', fontWeight: 600 }}>{entry.agent || entry.agent_name || 'system'}</span>
                    <span style={{ color: 'var(--oq-text-3)' }}>{entry.action || 'event'}</span>
                  </div>
                  <div style={{ fontSize: '0.8125rem', color: 'var(--oq-text-2)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {entry.reasoning || entry.details || 'Action recorded'}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>
    </div>
  )
}