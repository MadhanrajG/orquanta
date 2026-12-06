import { useState, useEffect, useContext } from 'react'
import { useAuth, AuthContext } from '../App.jsx'
import { API } from '../api.js'
import { ShieldAlert } from 'lucide-react'
import { Card, Badge, PageHeader } from '../components/ui.jsx'
import AgentHealthCard from '../components/AgentHealthCard.jsx'
import ErgoStudioPanel from '../components/ErgoStudioPanel.jsx'

function useApi(endpoint) {
  const { token } = useContext(AuthContext)
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    let cancelled = false
    const go = async () => {
      try {
        const r = await fetch(`${API}${endpoint}`, { headers: { Authorization: `Bearer ${token}` } })
        if (!r.ok) throw new Error(`HTTP ${r.status}`)
        const json = await r.json()
        if (!cancelled) { setData(json); setError(null) }
      } catch (e) {
        if (!cancelled) setError(e?.message || 'Network error')
      }
    }
    go()
    const t = setInterval(go, 8000)
    return () => { cancelled = true; clearInterval(t) }
  }, [endpoint, token])
  return [data, error]
}

const AGENT_NODES = [
  { key: 'master_orchestrator', label: 'OrMind', sub: 'Orchestrator', x: 300, y: 180, icon: 'OQ', color: '#8B7CF6', size: 46 },
  { key: 'scheduler_agent', label: 'Scheduler', sub: 'EDF Queue', x: 140, y: 100, icon: 'SC', color: '#8b5cf6', size: 36 },
  { key: 'cost_optimizer_agent', label: 'Cost AI', sub: 'Optimizer', x: 460, y: 100, icon: 'CO', color: '#f59e0b', size: 36 },
  { key: 'healing_agent', label: 'Healing', sub: 'Self-Repair', x: 120, y: 290, icon: 'HL', color: '#34D399', size: 36 },
  { key: 'forecast_agent', label: 'Forecast', sub: 'Demand AI', x: 480, y: 290, icon: 'FC', color: '#ec4899', size: 36 },
]

const EDGES = [
  ['master_orchestrator', 'scheduler_agent'],
  ['master_orchestrator', 'cost_optimizer_agent'],
  ['master_orchestrator', 'healing_agent'],
  ['master_orchestrator', 'forecast_agent'],
]

function PulseLine({ x1, y1, x2, y2, color, active }) {
  return (
    <g>
      <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={`${color}33`} strokeWidth={active ? 2 : 1} />
      {active && (
        <circle r={3} fill={color} style={{ filter: `drop-shadow(0 0 4px ${color})` }}>
          <animateMotion dur="1.2s" repeatCount="indefinite" path={`M${x1},${y1} L${x2},${y2}`} />
        </circle>
      )}
    </g>
  )
}

function ThoughtStream({ agentKey, color, token }) {
  const [entries, setEntries] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let cancelled = false
    const load = async () => {
      try {
        const res = await fetch(`${API}/api/v1/audit?limit=30`, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
        })
        if (!res.ok) return
        const data = await res.json()
        const all = Array.isArray(data) ? data : (data.entries || data.logs || [])
        const shortKey = agentKey.replace(/_agent$/, '')
        const filtered = all.filter(item => {
          const a = String(item.agent || item.agent_name || '').toLowerCase()
          return a === agentKey || a.includes(shortKey)
        })
        if (!cancelled) setEntries((filtered.length > 0 ? filtered : all).slice(0, 6))
      } catch {
        // leave empty on failure
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()
    const t = setInterval(load, 6000)
    return () => { cancelled = true; clearInterval(t) }
  }, [agentKey, token])

  if (loading && entries.length === 0) {
    return <p style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>Loading live audit trace…</p>
  }
  if (entries.length === 0) {
    return (
      <p style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)', fontStyle: 'italic' }}>
        No audit decisions recorded yet. Submit a goal to observe live agent reasoning.
      </p>
    )
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 160, overflowY: 'auto' }}>
      {entries.map((entry, i) => (
        <div key={entry.entry_id || entry.id || i} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, opacity: Math.max(0.35, 1 - i * 0.14) }}>
          <div style={{ width: 4, height: 4, borderRadius: '50%', background: color, marginTop: 5, flexShrink: 0 }} />
          <p style={{ fontSize: '0.75rem', color: 'var(--oq-text-2)', lineHeight: 1.6 }}>
            <span style={{ fontWeight: 600, color: 'var(--oq-text)' }}>{entry.action || 'decision'}: </span>
            {entry.reasoning || entry.details || entry.agent_name || 'Logged event'}
          </p>
        </div>
      ))}
    </div>
  )
}

export default function AgentMonitor() {
  const { token } = useAuth()
  const [activeNode, setActiveNode] = useState('master_orchestrator')
  const [agents, agentsError] = useApi('/api/v1/agents')
  const [agentCaps] = useApi('/api/v1/agents/capabilities')

  const rawAgents = agents?.agents
  const agentMap = Array.isArray(rawAgents)
    ? Object.fromEntries(rawAgents.map(a => [a.name, a]))
    : (rawAgents || {})
  const activeCount = AGENT_NODES.filter(n => {
    const st = (agentMap[n.key]?.status || '').toLowerCase()
    return ['acting', 'running', 'idle', 'active', 'ready'].includes(st)
  }).length
  const actingCount = AGENT_NODES.filter(n => {
    const st = (agentMap[n.key]?.status || '').toLowerCase()
    return ['acting', 'running', 'busy'].includes(st)
  }).length

  const selectedNode = AGENT_NODES.find(n => n.key === activeNode)
  const selectedState = agentMap[activeNode] || {}

  return (
    <div>
      <PageHeader
        eyebrow="Orchestration"
        title="Agent Monitor"
        sub="Live orchestrator status and audit trace across OrQuanta agents."
      />

      <div style={{ marginBottom: 16 }}><AgentHealthCard /></div>
      {agentsError && !agents && (
        <Card style={{ marginBottom: 16, padding: '12px 16px', borderColor: 'rgba(217,119,6,0.45)', background: 'rgba(217,119,6,0.10)', display: 'flex', alignItems: 'center', gap: 10 }}>
          <ShieldAlert size={18} style={{ color: '#d97706' }} />
          <span style={{ color: '#d97706', fontSize: '0.8125rem', fontWeight: 600 }}>
            Agent API unreachable ({agentsError}). Showing an empty/last-known state — retrying every 8s.
          </span>
        </Card>
      )}
      {agents?.emergency_stop_active && (
        <Card style={{ marginBottom: 16, padding: '12px 16px', borderColor: 'rgba(248,113,113,0.45)', background: 'var(--oq-danger-soft)', display: 'flex', alignItems: 'center', gap: 10 }}>
          <ShieldAlert size={18} style={{ color: 'var(--oq-danger)' }} />
          <span style={{ color: 'var(--oq-danger)', fontSize: '0.8125rem', fontWeight: 600 }}>Emergency Stop is ACTIVE — agent orchestration is halted.</span>
        </Card>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 3fr) minmax(0, 1fr)', gap: 16 }}>
        {/* Agent network */}
        <Card style={{ padding: 20 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
            <span style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--oq-text)' }}>Agent Network</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span className={`oq-dot ${agents ? 'oq-dot-live' : ''}`} style={!agents ? { background: 'var(--oq-text-3)' } : undefined} />
              <span style={{ fontSize: '0.75rem', color: 'var(--oq-text-2)' }}>
                {agents ? `${activeCount} agents online (${actingCount} acting)` : 'Connecting to /api/v1/agents…'}
              </span>
            </div>
          </div>
          <div style={{ position: 'relative', paddingBottom: '65%' }}>
            <svg viewBox="0 0 600 400" role="img" aria-label="Agent network topology" style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}>
              <defs>
                <pattern id="grid" width="30" height="30" patternUnits="userSpaceOnUse">
                  <path d="M 30 0 L 0 0 0 30" fill="none" stroke="var(--oq-border)" strokeWidth="1" />
                </pattern>
              </defs>
              <rect width="600" height="400" fill="url(#grid)" />

              {EDGES.map(([from, to]) => {
                const a = AGENT_NODES.find(n => n.key === from)
                const b = AGENT_NODES.find(n => n.key === to)
                const targetStatus = (agentMap[to]?.status || '').toLowerCase()
                const isActive = ['acting', 'running', 'busy'].includes(targetStatus) || to === activeNode
                return <PulseLine key={`${from}-${to}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} color={a.color} active={isActive} />
              })}

              {AGENT_NODES.map(node => {
                const isSelected = node.key === activeNode
                return (
                  <g key={node.key} onClick={() => setActiveNode(node.key)} role="button" tabIndex={0}
                    aria-label={`Select ${node.label}`}
                    onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setActiveNode(node.key) } }}
                    style={{ cursor: 'pointer' }}>
                    {isSelected && (
                      <circle cx={node.x} cy={node.y} r={node.size + 10} fill="none" stroke={node.color} strokeWidth={1.5} opacity={0.4}>
                        <animate attributeName="r" values={`${node.size + 8};${node.size + 14};${node.size + 8}`} dur="2s" repeatCount="indefinite" />
                        <animate attributeName="opacity" values="0.4;0.1;0.4" dur="2s" repeatCount="indefinite" />
                      </circle>
                    )}
                    <circle cx={node.x} cy={node.y} r={node.size} fill={`${node.color}1A`} stroke={isSelected ? node.color : `${node.color}55`} strokeWidth={isSelected ? 2 : 1}
                      style={{ filter: isSelected ? `drop-shadow(0 0 12px ${node.color})` : 'none' }} />
                    <text x={node.x} y={node.y - 4} textAnchor="middle" dominantBaseline="middle" fill="var(--oq-text)" fontSize={node.key === 'master_orchestrator' ? 22 : 18}>{node.icon}</text>
                    <text x={node.x} y={node.y + node.size + 14} textAnchor="middle" fill={isSelected ? node.color : 'var(--oq-text-2)'} fontSize={10} fontWeight={isSelected ? 600 : 400}>{node.label}</text>
                    <text x={node.x} y={node.y + node.size + 26} textAnchor="middle" fill="var(--oq-text-3)" fontSize={8.5}>{node.sub}</text>
                    <circle cx={node.x + node.size - 6} cy={node.y - node.size + 6} r={4} fill="#34D399">
                      <animate attributeName="opacity" values="1;0.3;1" dur="2s" repeatCount="indefinite" />
                    </circle>
                  </g>
                )
              })}
            </svg>
          </div>
          <p style={{ fontSize: '0.75rem', textAlign: 'center', marginTop: 8, color: 'var(--oq-text-3)' }}>Click any agent node to see live reasoning</p>
        </Card>

        {/* Detail + all agents */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {selectedNode && (
            <Card style={{ padding: 20, flex: 1, borderColor: `${selectedNode.color}33` }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 16 }}>
                <div style={{ width: 40, height: 40, borderRadius: 12, display: 'flex', alignItems: 'center', justifyContent: 'center', background: `${selectedNode.color}1A`, border: `1px solid ${selectedNode.color}44`, color: 'var(--oq-text)' }}>{selectedNode.icon}</div>
                <div>
                  <div style={{ fontWeight: 600, color: 'var(--oq-text)' }}>{selectedNode.label}</div>
                  <div style={{ fontSize: '0.75rem', textTransform: 'capitalize', color: selectedNode.color }}>{selectedNode.sub} · {selectedState.status || 'idle'}</div>
                </div>
              </div>
              <div style={{ marginBottom: 12 }}>
                <div style={{ fontSize: '0.6875rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--oq-text-3)', marginBottom: 8 }}>Live Reasoning</div>
                <ThoughtStream agentKey={activeNode} color={selectedNode.color} token={token} />
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginTop: 16 }}>
                {[
                  { label: 'Status', value: (selectedState.status || 'idle').toUpperCase() },
                  { label: 'Goals Tracked', value: String(agents?.total_goals_processed ?? agents?.active_goals ?? 0) },
                  { label: 'Decisions', value: String(selectedState.decisions_made ?? selectedState.actions_count ?? 0) },
                  { label: 'Safety', value: agents?.emergency_stop_active ? 'HALTED' : 'NOMINAL' },
                ].map(stat => (
                  <div key={stat.label} style={{ borderRadius: 8, padding: '10px', textAlign: 'center', background: `${selectedNode.color}0F`, border: `1px solid ${selectedNode.color}22` }}>
                    <div className="oq-mono" style={{ fontSize: '0.875rem', fontWeight: 700, color: 'var(--oq-text)' }}>{stat.value}</div>
                    <div style={{ fontSize: '0.6875rem', color: 'var(--oq-text-3)' }}>{stat.label}</div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          <Card style={{ padding: 16 }}>
            <div style={{ fontSize: '0.6875rem', textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--oq-text-3)', marginBottom: 12 }}>All Agents</div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {AGENT_NODES.map(node => {
                const st = (agentMap[node.key]?.status || 'idle').toLowerCase()
                const active = activeNode === node.key
                return (
                  <button key={node.key} onClick={() => setActiveNode(node.key)}
                    style={{ width: '100%', display: 'flex', alignItems: 'center', gap: 12, padding: '8px 12px', borderRadius: 12, textAlign: 'left', cursor: 'pointer', background: active ? `${node.color}14` : 'transparent', border: `1px solid ${active ? node.color + '33' : 'transparent'}` }}>
                    <span style={{ fontSize: '0.875rem' }}>{node.icon}</span>
                    <span style={{ fontSize: '0.75rem', fontWeight: 500, flex: 1, color: 'var(--oq-text)' }}>{node.label}</span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                      <span className="oq-dot" style={{ background: node.color }} />
                      <span style={{ fontSize: '0.75rem', textTransform: 'capitalize', color: node.color }}>{st}</span>
                    </div>
                  </button>
                )
              })}
            </div>
          </Card>
        </div>
      </div>

      <div style={{ marginTop: 16 }}><ErgoStudioPanel token={token} /></div>

      {agentCaps?.agents && (
        <Card style={{ marginTop: 16, padding: 20 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 12 }}>
            <div>
              <h2 style={{ fontSize: '0.875rem', fontWeight: 600, color: 'var(--oq-text)', margin: 0 }}>Agent Capability &amp; Offline Readiness Matrix</h2>
              <p style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)', margin: 0 }}>{agentCaps.inference_summary}</p>
            </div>
            <Badge tone="accent">{agentCaps.offline_agents_ready}/{agentCaps.total_agents} Agents Ready Now</Badge>
          </div>
          <div style={{ overflowX: 'auto' }}>
            <table className="oq-table" style={{ fontSize: '0.75rem' }}>
              <thead>
                <tr>
                  {['Agent', 'Offline Capable', 'LLM Req', 'Execution Mode', 'Status', 'Deterministic Capabilities'].map(h => <th key={h} scope="col">{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {agentCaps.agents.map(item => (
                  <tr key={item.agent}>
                    <td style={{ fontWeight: 600, color: 'var(--oq-text)' }}>{item.display_name}</td>
                    <td>{item.offline_capable ? 'Yes' : 'No'}</td>
                    <td style={{ textTransform: 'capitalize' }}>{item.requires_llm}</td>
                    <td className="oq-mono">{item.execution_mode}</td>
                    <td style={{ textTransform: 'capitalize' }}>{item.live_status}</td>
                    <td style={{ color: 'var(--oq-text-3)' }}>{(item.deterministic_capabilities || []).join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  )
}