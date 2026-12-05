import { useCallback, useEffect, useState } from 'react'
import { API, authHeader } from '../api.js'
import {
  Bot, Play, Square, CheckCircle, XCircle, ShieldAlert,
  Clock, Terminal, Cpu, Wrench, GitBranch, DollarSign
} from 'lucide-react'

const AGENT_BADGES = {
  software_engineering: { tag: 'Agent A · Engineering', accent: '#7C6BF0' },
  devops_infrastructure: { tag: 'Agent B · DevOps & Infra', accent: '#06B6D4' },
  gpu_operations: { tag: 'Agent C · GPU Ops', accent: '#10B981' },
  workflow_automation: { tag: 'Agent D · Workflows', accent: '#F59E0B' },
}

const ERGO_MODELS = [
  { id: 'amazon-ergo-1.0', label: 'Amazon Ergo 1.0 (Bedrock Default)' },
  { id: 'bedrock/global.amazon.ergo-1.0', label: 'Bedrock Global Cross-Region (global.amazon.ergo-1.0)' },
  { id: 'bedrock/us.amazon.ergo-1.0', label: 'Bedrock US Cross-Region (us.amazon.ergo-1.0)' },
  { id: 'ergo/self-hosted', label: 'Self-Hosted Open Weights (ergo/self-hosted)' },
]

export default function ErgoStudioPanel({ token }) {
  const [profiles, setProfiles] = useState([])
  const [selectedAgent, setSelectedAgent] = useState('software_engineering')
  const [modelId, setModelId] = useState('amazon-ergo-1.0')
  const [goal, setGoal] = useState('')
  const [maxSteps, setMaxSteps] = useState(6)
  const [maxCostUsd, setMaxCostUsd] = useState(2.5)
  const [allowOffline, setAllowOffline] = useState(true)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState(null)
  const [activeExec, setActiveExec] = useState(null)
  const [history, setHistory] = useState([])
  const [acting, setActing] = useState(false)

  const loadProfilesAndHistory = useCallback(async () => {
    if (!token) return
    try {
      const [pRes, hRes] = await Promise.all([
        fetch(`${API}/api/v1/agents/ergo/profiles`, { headers: authHeader(token) }),
        fetch(`${API}/api/v1/agents/ergo/executions?limit=15`, { headers: authHeader(token) }),
      ])
      if (pRes.ok) {
        const pd = await pRes.json()
        setProfiles(pd.profiles || [])
      }
      if (hRes.ok) {
        const hd = await hRes.json()
        const rows = hd.executions || []
        setHistory(rows)
        if (!activeExec && rows.length > 0) setActiveExec(rows[0])
      }
    } catch { /* ignore transient network error */ }
  }, [token, activeExec])

  useEffect(() => {
    loadProfilesAndHistory()
  }, [loadProfilesAndHistory])

  const executeAgent = async (e) => {
    e.preventDefault()
    if (!goal.trim() || !token) return
    setRunning(true)
    setError(null)
    try {
      const r = await fetch(`${API}/api/v1/agents/ergo/execute`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({
          agent_id: selectedAgent,
          goal: goal.trim(),
          model_id: modelId,
          max_steps: Number(maxSteps),
          max_cost_usd: Number(maxCostUsd),
          allow_offline_fallback: allowOffline,
        }),
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(data.detail || `Execution failed (${r.status})`)
      setActiveExec(data)
      setHistory(prev => [data, ...prev.filter(x => x.execution_id !== data.execution_id)])
    } catch (err) {
      setError(err.message)
    } finally {
      setRunning(false)
    }
  }

  const execAction = async (actionPath, method = 'POST', body = undefined) => {
    if (!activeExec || !token) return
    setActing(true)
    setError(null)
    try {
      const r = await fetch(`${API}/api/v1/agents/ergo/executions/${activeExec.execution_id}/${actionPath}`, {
        method,
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: body ? JSON.stringify(body) : undefined,
      })
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(data.detail || `Action failed (${r.status})`)
      setActiveExec(data)
      setHistory(prev => prev.map(x => (x.execution_id === data.execution_id ? data : x)))
    } catch (err) {
      setError(err.message)
    } finally {
      setActing(false)
    }
  }

  const currentProfile = profiles.find(p => p.agent_id === selectedAgent)

  return (
    <div className="space-y-5">
      {/* Header banner */}
      <div className="glass-card p-5" style={{ borderColor: 'rgba(124,107,240,0.28)' }}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Bot size={18} color="#7C6BF0" />
              <h2 className="text-lg font-bold text-slate-800">Amazon Ergo 1.0 Agent Studio</h2>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Policy-governed agentic execution with explicit tool allowlists, loop detection, prompt-injection redaction, and human approval gates.
            </p>
          </div>
          <span className="text-xs font-semibold px-3 py-1 rounded-full bg-lavender-50 text-lavender-700 border border-lavender-200">
            Model: {modelId}
          </span>
        </div>

        {/* Agent Selector Cards */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 mt-4">
          {profiles.map(p => {
            const meta = AGENT_BADGES[p.agent_id] || { tag: p.agent_id, accent: '#7C6BF0' }
            const selected = selectedAgent === p.agent_id
            return (
              <button
                key={p.agent_id}
                type="button"
                onClick={() => setSelectedAgent(p.agent_id)}
                className="text-left rounded-xl p-3.5 transition-all"
                style={{
                  background: selected ? 'rgba(124,107,240,0.08)' : '#FFFFFF',
                  border: `1.5px solid ${selected ? meta.accent : '#E2E8F0'}`,
                }}
              >
                <div className="text-[11px] font-bold uppercase tracking-wider" style={{ color: meta.accent }}>
                  {meta.tag}
                </div>
                <div className="text-sm font-semibold text-slate-800 mt-1">{p.display_name}</div>
                <div className="text-xs text-slate-500 mt-1 line-clamp-2">{p.role}</div>
                <div className="flex flex-wrap gap-1 mt-2">
                  {(p.tools || []).slice(0, 3).map(t => (
                    <span key={t.name} className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-mono">
                      {t.name}
                    </span>
                  ))}
                </div>
              </button>
            )
          })}
        </div>

        {/* Execution Form */}
        <form onSubmit={executeAgent} className="mt-4 space-y-3">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <label className="md:col-span-2 text-xs text-slate-600">
              Runtime Model Route
              <select
                value={modelId}
                onChange={e => setModelId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800"
              >
                {ERGO_MODELS.map(m => <option key={m.id} value={m.id}>{m.label}</option>)}
              </select>
            </label>
            <label className="text-xs text-slate-600">
              Max Steps
              <input
                type="number" min={1} max={16} value={maxSteps}
                onChange={e => setMaxSteps(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800"
              />
            </label>
            <label className="text-xs text-slate-600">
              Budget Cap (USD)
              <input
                type="number" min={0.1} max={50} step={0.1} value={maxCostUsd}
                onChange={e => setMaxCostUsd(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800"
              />
            </label>
          </div>

          <div className="flex flex-col md:flex-row gap-2">
            <input
              value={goal}
              onChange={e => setGoal(e.target.value)}
              placeholder={`Describe task for ${currentProfile?.display_name || 'Amazon Ergo agent'}...`}
              className="flex-1 rounded-lg border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-800"
            />
            <button
              type="submit"
              disabled={running || !goal.trim()}
              className="inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50"
              style={{ background: 'linear-gradient(135deg,#7C6BF0,#5B50D6)' }}
            >
              <Play size={14} /> {running ? 'Running...' : 'Execute Run'}
            </button>
          </div>

          <label className="inline-flex items-center gap-2 text-xs text-slate-500 cursor-pointer">
            <input type="checkbox" checked={allowOffline} onChange={e => setAllowOffline(e.target.checked)} />
            Allow truthful read-only offline diagnostics if real Bedrock/self-hosted inference is disabled
          </label>
        </form>

        {error && (
          <div className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}
      </div>

      {/* Execution Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 glass-card p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-slate-800">Agent Execution Workspace</h3>
            {activeExec && (
              <div className="flex items-center gap-2">
                <span className="text-xs font-mono text-slate-500">{activeExec.execution_id}</span>
                <span className="text-xs font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 text-slate-700 capitalize">
                  {activeExec.status} · {activeExec.execution_mode}
                </span>
                {['running', 'awaiting_approval'].includes(activeExec.status) && (
                  <button
                    type="button"
                    disabled={acting}
                    onClick={() => execAction('cancel')}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2 py-1 text-xs text-slate-600 hover:bg-slate-50"
                  >
                    <Square size={11} /> Cancel
                  </button>
                )}
              </div>
            )}
          </div>

          {!activeExec ? (
            <div className="text-xs text-slate-500 py-8 text-center">
              Select an Amazon Ergo specialist agent and submit an objective to inspect live steps, tool logs, approvals, and cost usage.
            </div>
          ) : (
            <>
              {/* Pending Human Approval Gate */}
              {activeExec.status === 'awaiting_approval' && activeExec.pending_approval && (
                <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 space-y-2">
                  <div className="flex items-center gap-2 text-amber-800 font-semibold text-xs">
                    <ShieldAlert size={15} /> Human Approval Required Before High-Impact Action
                  </div>
                  <div className="text-xs text-amber-900">{activeExec.pending_approval.reason}</div>
                  <pre className="text-[11px] bg-white border border-amber-200 rounded p-2 overflow-x-auto text-slate-700">
                    {JSON.stringify(activeExec.pending_approval.arguments, null, 2)}
                  </pre>
                  <div className="flex gap-2 pt-1">
                    <button
                      type="button"
                      disabled={acting}
                      onClick={() => execAction('approve')}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                    >
                      <CheckCircle size={13} /> Approve &amp; Resume
                    </button>
                    <button
                      type="button"
                      disabled={acting}
                      onClick={() => execAction('reject', 'POST', { reason: 'Rejected in Ergo Studio.' })}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700"
                    >
                      <XCircle size={13} /> Reject
                    </button>
                  </div>
                </div>
              )}

              {/* Metrics strip */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                  <div className="text-[11px] text-slate-500">Model Turns</div>
                  <div className="text-sm font-bold text-slate-800">{activeExec.usage?.model_calls ?? 0}</div>
                </div>
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                  <div className="text-[11px] text-slate-500">Tool Calls</div>
                  <div className="text-sm font-bold text-slate-800">{activeExec.usage?.tool_calls ?? 0}</div>
                </div>
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                  <div className="text-[11px] text-slate-500">Total Tokens</div>
                  <div className="text-sm font-bold text-slate-800">{(activeExec.usage?.total_tokens ?? 0).toLocaleString()}</div>
                </div>
                <div className="rounded-lg bg-slate-50 border border-slate-200 p-2.5">
                  <div className="text-[11px] text-slate-500">Run Cost</div>
                  <div className="text-sm font-bold text-slate-800">${Number(activeExec.usage?.cost_usd || 0).toFixed(5)}</div>
                </div>
              </div>

              {/* Execution Timeline */}
              <div>
                <div className="text-xs font-semibold text-slate-600 uppercase tracking-wider mb-2">Step Timeline</div>
                <div className="space-y-1.5 max-h-56 overflow-y-auto">
                  {(activeExec.steps || []).map(st => (
                    <div key={st.step_index} className="flex items-start gap-2 rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs">
                      <span className="font-mono text-[11px] text-lavender-700 font-semibold">#{st.step_index} [{st.phase}]</span>
                      <span className="flex-1 text-slate-700">{st.summary}</span>
                      <span className="text-[11px] text-slate-400">{st.latency_ms}ms</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Tool Logs & Final Report */}
              {activeExec.tool_logs?.length > 0 && (
                <div>
                  <div className="text-xs font-semibold text-slate-600 uppercase tracking-wider mb-2">Redacted Tool Logs</div>
                  <div className="space-y-1.5 max-h-44 overflow-y-auto">
                    {activeExec.tool_logs.map((tl, i) => (
                      <div key={i} className="rounded-lg border border-slate-200 bg-white p-2.5 text-xs">
                        <div className="flex items-center justify-between font-mono text-slate-700 font-semibold">
                          <span><Wrench size={11} className="inline mr-1" />{tl.tool_name}</span>
                          <span className="text-[11px] text-slate-400">{tl.status} · {tl.duration_ms}ms</span>
                        </div>
                        {tl.output_preview && (
                          <pre className="mt-1 text-[11px] text-slate-600 overflow-x-auto max-h-24">{tl.output_preview}</pre>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {activeExec.final_report && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                  <div className="text-xs font-semibold text-slate-700 mb-1">Final Summary &amp; Output</div>
                  <div className="text-xs text-slate-700 whitespace-pre-wrap">{activeExec.final_report.summary}</div>
                </div>
              )}
              {activeExec.error && (
                <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-700">
                  Error: {activeExec.error}
                </div>
              )}
            </>
          )}
        </div>

        {/* Execution History */}
        <div className="glass-card p-5">
          <div className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-3">Recent Ergo Runs</div>
          {history.length === 0 ? (
            <p className="text-xs text-slate-400">No executions recorded yet.</p>
          ) : (
            <div className="space-y-2 max-h-96 overflow-y-auto">
              {history.map(item => (
                <button
                  key={item.execution_id}
                  type="button"
                  onClick={() => setActiveExec(item)}
                  className="w-full text-left rounded-lg border px-3 py-2 text-xs transition-all"
                  style={{
                    borderColor: activeExec?.execution_id === item.execution_id ? '#7C6BF0' : '#E2E8F0',
                    background: activeExec?.execution_id === item.execution_id ? 'rgba(124,107,240,0.06)' : '#FFFFFF',
                  }}
                >
                  <div className="flex items-center justify-between font-semibold text-slate-700">
                    <span>{item.agent_id}</span>
                    <span className="text-[11px] capitalize text-slate-500">{item.status}</span>
                  </div>
                  <div className="text-[11px] text-slate-500 truncate mt-0.5">{item.goal}</div>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
