import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from 'recharts'
import { API } from '../api.js'

function getToken() {
  return localStorage.getItem('orquanta_token') || ''
}

function StatusBadge({ status }) {
  const s = (status || 'unknown').toLowerCase()
  const palette = {
    running: { bg: 'rgba(16,185,129,0.12)', text: '#10b981', border: 'rgba(16,185,129,0.3)' },
    completed: { bg: 'rgba(59,130,246,0.12)', text: '#3b82f6', border: 'rgba(59,130,246,0.3)' },
    queued: { bg: 'rgba(245,158,11,0.12)', text: '#f59e0b', border: 'rgba(245,158,11,0.3)' },
    pending: { bg: 'rgba(245,158,11,0.12)', text: '#f59e0b', border: 'rgba(245,158,11,0.3)' },
    failed: { bg: 'rgba(239,68,68,0.12)', text: '#ef4444', border: 'rgba(239,68,68,0.3)' },
    terminated: { bg: 'rgba(100,116,139,0.14)', text: '#94a3b8', border: 'rgba(100,116,139,0.3)' },
  }[s] || { bg: 'rgba(148,163,184,0.12)', text: '#94a3b8', border: 'rgba(148,163,184,0.25)' }

  return (
    <span style={{
      fontSize: 10, fontWeight: 700, padding: '2px 8px', borderRadius: 99,
      background: palette.bg, color: palette.text, border: `1px solid ${palette.border}`,
      textTransform: 'uppercase', letterSpacing: '0.04em',
    }}>
      {s}
    </span>
  )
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
    try {
      const wsBase = (API || window.location.origin).replace(/^http/, 'ws')
      ws = new WebSocket(`${wsBase}/ws/agent-stream`, [`bearer.${token}`])
      ws.onopen = () => setWsConnected(true)
      ws.onclose = () => setWsConnected(false)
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
    }
    return () => {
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
    { label: 'Active Jobs', value: metrics?.active_jobs ?? runningJobs.length, sub: `${queuedJobs.length} queued` },
    { label: 'Running GPUs', value: runningInstances, sub: metrics?.provider_mode || 'Live API telemetry' },
    { label: 'Total Spend', value: `$${Number(totalSpend).toFixed(2)}`, sub: `${usage?.total_gpu_hours ?? 0} GPU hrs logged` },
    { label: 'Goals Tracked', value: goals.length, sub: `${goals.filter(g => g.status === 'completed').length} completed` },
  ]

  return (
    <div style={{ padding: '24px 28px', color: '#f1f5f9', maxWidth: 1360, margin: '0 auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 22, flexWrap: 'wrap', gap: 12 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0, letterSpacing: '-0.02em' }}>Mission Control</h1>
          <p style={{ fontSize: 13, color: '#94a3b8', margin: '4px 0 0' }}>
            Live telemetry from OrQuanta orchestrator, job queue, and billing ledger
          </p>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span style={{
            fontSize: 11, fontWeight: 600, padding: '5px 10px', borderRadius: 99,
            background: wsConnected ? 'rgba(16,185,129,0.12)' : 'rgba(148,163,184,0.12)',
            color: wsConnected ? '#10b981' : '#94a3b8',
            border: `1px solid ${wsConnected ? 'rgba(16,185,129,0.3)' : 'rgba(148,163,184,0.2)'}`,
          }}>
            {wsConnected ? 'WS Stream Connected' : 'HTTP Polling (10s)'}
          </span>
          <button
            onClick={() => navigate('/goals')}
            style={{
              padding: '8px 14px', borderRadius: 8, border: 'none', cursor: 'pointer',
              background: '#00d4ff', color: '#040812', fontWeight: 700, fontSize: 12,
            }}
          >
            New Autonomous Goal
          </button>
        </div>
      </div>

      {error && (
        <div style={{
          marginBottom: 18, padding: '12px 16px', borderRadius: 10,
          background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)',
          color: '#fca5a5', fontSize: 13,
        }}>
          {error}
        </div>
      )}

      {agents?.emergency_stop_active && (
        <div style={{
          marginBottom: 18, padding: '12px 16px', borderRadius: 10,
          background: 'rgba(239,68,68,0.15)', border: '1px solid rgba(239,68,68,0.45)',
          color: '#fecaca', fontSize: 13, fontWeight: 600,
        }}>
          Emergency Stop is ACTIVE — new autonomous provisioning is halted until cleared.
        </div>
      )}

      {/* KPI Cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14, marginBottom: 16 }}>
        {kpis.map(k => (
          <div key={k.label} style={{
            background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
            borderRadius: 12, padding: '16px 18px',
          }}>
            <div style={{ fontSize: 11, color: '#94a3b8', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
              {k.label}
            </div>
            <div style={{ fontSize: 28, fontWeight: 700, margin: '6px 0 4px', fontFamily: "'JetBrains Mono', monospace" }}>
              {loading && metrics === null ? '—' : k.value}
            </div>
            <div style={{ fontSize: 11, color: '#64748b' }}>{k.sub}</div>
          </div>
        ))}
      </div>

      {/* Offline & System Capabilities Strip */}
      {capabilities && (
        <div style={{
          marginBottom: 20, padding: '12px 16px', borderRadius: 12,
          background: 'rgba(124,107,240,0.06)', border: '1px solid rgba(124,107,240,0.22)',
          display: 'flex', flexDirection: 'column', gap: 8,
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
            <span style={{ fontSize: 12, fontWeight: 700, color: '#e2e8f0' }}>
              Runtime Capabilities · Inference: {capabilities.inference_status?.replace(/_/g, ' ')}
            </span>
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', fontSize: 11, color: '#cbd5e1' }}>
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
            <div style={{ fontSize: 11, color: '#94a3b8' }}>{capabilities.inference_summary}</div>
          )}
        </div>
      )}

      {/* Quick Goal Submission */}
      <form onSubmit={handleQuickGoal} style={{
        display: 'flex', gap: 10, marginBottom: 22, background: 'rgba(255,255,255,0.02)',
        border: '1px solid rgba(255,255,255,0.08)', borderRadius: 12, padding: 12,
      }}>
        <input
          value={goalInput}
          onChange={e => setGoalInput(e.target.value)}
          placeholder="Submit an AI infrastructure goal (e.g. Fine-tune Llama-3-8B on custom dataset within $40 budget)..."
          style={{
            flex: 1, background: 'transparent', border: 'none', outline: 'none',
            color: '#f1f5f9', fontSize: 13, padding: '6px 8px',
          }}
        />
        <button
          type="submit"
          disabled={submitting || !goalInput.trim()}
          style={{
            padding: '8px 16px', borderRadius: 8, border: 'none', cursor: submitting ? 'wait' : 'pointer',
            background: submitting ? '#1e293b' : '#7b2cbf', color: '#fff', fontWeight: 600, fontSize: 12,
          }}
        >
          {submitting ? 'Submitting...' : 'Execute Goal'}
        </button>
      </form>

      {submitFeedback && (
        <div style={{
          marginBottom: 18, padding: '10px 14px', borderRadius: 8, fontSize: 12,
          background: submitFeedback.ok ? 'rgba(16,185,129,0.1)' : 'rgba(239,68,68,0.1)',
          border: `1px solid ${submitFeedback.ok ? 'rgba(16,185,129,0.3)' : 'rgba(239,68,68,0.3)'}`,
          color: submitFeedback.ok ? '#6ee7b7' : '#fca5a5',
        }}>
          {submitFeedback.text}
        </div>
      )}

      {/* Telemetry & Agent Health */}
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 2fr) minmax(0, 1fr)', gap: 16, marginBottom: 22 }}>
        <div style={{
          background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
          borderRadius: 12, padding: 18,
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: 14, fontWeight: 600, margin: 0 }}>Live Session Telemetry</h2>
            <span style={{ fontSize: 11, color: '#64748b' }}>Observed API snapshots ({telemetryHistory.length})</span>
          </div>
          <div style={{ height: 220 }}>
            {telemetryHistory.length === 0 ? (
              <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#64748b', fontSize: 13 }}>
                Waiting for first telemetry sample...
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={telemetryHistory}>
                  <defs>
                    <linearGradient id="activeJobsFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#00d4ff" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#00d4ff" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.06)" />
                  <XAxis dataKey="time" stroke="#64748b" fontSize={10} />
                  <YAxis stroke="#64748b" fontSize={10} allowDecimals={false} />
                  <Tooltip
                    contentStyle={{ background: '#0f172a', border: '1px solid rgba(255,255,255,0.12)', borderRadius: 8, fontSize: 12 }}
                  />
                  <Area type="monotone" dataKey="activeJobs" name="Active Jobs" stroke="#00d4ff" fillOpacity={1} fill="url(#activeJobsFill)" />
                  <Area type="monotone" dataKey="runningInstances" name="Running GPUs" stroke="#10b981" fillOpacity={0.15} fill="#10b981" />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </div>

        <div style={{
          background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
          borderRadius: 12, padding: 18,
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: 14, fontWeight: 600, margin: 0 }}>Agent Swarm Status</h2>
            <button onClick={() => navigate('/agents')} style={{ background: 'none', border: 'none', color: '#00d4ff', fontSize: 11, cursor: 'pointer' }}>
              Inspect
            </button>
          </div>
          {agentList.length === 0 ? (
            <div style={{ color: '#64748b', fontSize: 12, padding: '20px 0' }}>No agent status reported yet.</div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {agentList.map(([name, info]) => (
                <div key={name} style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '8px 10px', borderRadius: 8, background: 'rgba(255,255,255,0.02)',
                  border: '1px solid rgba(255,255,255,0.05)',
                }}>
                  <div>
                    <div style={{ fontSize: 12, fontWeight: 600, textTransform: 'capitalize' }}>{name.replace(/_/g, ' ')}</div>
                    <div style={{ fontSize: 11, color: '#64748b' }}>
                      {info?.current_action || info?.last_action || 'Idle / ready'}
                    </div>
                  </div>
                  <StatusBadge status={info?.status || 'idle'} />
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Recent Jobs & Audit Stream */}
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1fr)', gap: 16 }}>
        <div style={{
          background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
          borderRadius: 12, padding: 18,
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: 14, fontWeight: 600, margin: 0 }}>Recent Jobs</h2>
            <button onClick={() => navigate('/jobs')} style={{ background: 'none', border: 'none', color: '#00d4ff', fontSize: 11, cursor: 'pointer' }}>
              View all ({jobs.length})
            </button>
          </div>
          {jobs.length === 0 ? (
            <div style={{ color: '#64748b', fontSize: 13, padding: '24px 0', textAlign: 'center' }}>
              No GPU jobs recorded yet. Submit a job or goal to begin.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {jobs.slice(0, 6).map((j, idx) => (
                <div key={j.job_id || idx} style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '9px 12px', borderRadius: 8, background: 'rgba(255,255,255,0.02)',
                  border: '1px solid rgba(255,255,255,0.05)',
                }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 12, fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {j.command || j.goal_text || j.job_id}
                    </div>
                    <div style={{ fontSize: 11, color: '#64748b' }}>
                      {j.gpu_type || 'GPU'} {j.cost_usd != null ? `• $${Number(j.cost_usd).toFixed(3)}` : ''}
                    </div>
                  </div>
                  <StatusBadge status={j.status} />
                </div>
              ))}
            </div>
          )}
        </div>

        <div style={{
          background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.08)',
          borderRadius: 12, padding: 18,
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <h2 style={{ fontSize: 14, fontWeight: 600, margin: 0 }}>Decision & Audit Stream</h2>
            <button onClick={() => navigate('/audit')} style={{ background: 'none', border: 'none', color: '#00d4ff', fontSize: 11, cursor: 'pointer' }}>
              Full audit log
            </button>
          </div>
          {auditEntries.length === 0 ? (
            <div style={{ color: '#64748b', fontSize: 13, padding: '24px 0', textAlign: 'center' }}>
              No recent agent decisions recorded.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {auditEntries.slice(0, 6).map((entry, idx) => (
                <div key={entry.entry_id || idx} style={{
                  padding: '8px 10px', borderRadius: 8, background: 'rgba(255,255,255,0.02)',
                  border: '1px solid rgba(255,255,255,0.05)',
                }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, marginBottom: 2 }}>
                    <span style={{ color: '#00d4ff', fontWeight: 600 }}>{entry.agent || entry.agent_name || 'system'}</span>
                    <span style={{ color: '#64748b' }}>{entry.action || 'event'}</span>
                  </div>
                  <div style={{ fontSize: 12, color: '#cbd5e1', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {entry.reasoning || entry.details || 'Action recorded'}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
