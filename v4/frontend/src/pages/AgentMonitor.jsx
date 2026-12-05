import { useState, useEffect, useContext } from 'react'
import { motion } from 'framer-motion'
import { useAuth } from '../App.jsx'
import { AuthContext } from '../App.jsx'
import AgentHealthCard from '../components/AgentHealthCard.jsx'
import ErgoStudioPanel from '../components/ErgoStudioPanel.jsx'

const API = import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_API_URL || ''

/* ─── Local API hook ──────────────────────────────────────────── */
function useApi(endpoint) {
  const { token } = useContext(AuthContext)
  const [data, setData] = useState(null)
  useEffect(() => {
    const go = async () => {
      try {
        const r = await fetch(`${API}${endpoint}`, { headers: { Authorization: `Bearer ${token}` } })
        if (r.ok) setData(await r.json())
      } catch { }
    }
    go()
    const t = setInterval(go, 8000)
    return () => clearInterval(t)
  }, [endpoint, token])
  return data
}

/* """ Agent node positions (SVG viewBox 0 0 600 400) """"""""""""""""""" */
const AGENT_NODES = [
  { key: 'master_orchestrator', label: 'OrMind', sub: 'Orchestrator', x: 300, y: 180, icon: 'OQ', color: '#7C6BF0', size: 46 },
  { key: 'scheduler_agent', label: 'Scheduler', sub: 'EDF Queue', x: 140, y: 100, icon: 'SC', color: '#8b5cf6', size: 36 },
  { key: 'cost_optimizer_agent', label: 'Cost AI', sub: 'Optimizer', x: 460, y: 100, icon: 'CO', color: '#f59e0b', size: 36 },
  { key: 'healing_agent', label: 'Healing', sub: 'Self-Repair', x: 120, y: 290, icon: 'HL', color: '#10b981', size: 36 },
  { key: 'forecast_agent', label: 'Forecast', sub: 'Demand AI', x: 480, y: 290, icon: 'FC', color: '#ec4899', size: 36 },
]

const EDGES = [
  ['master_orchestrator', 'scheduler_agent'],
  ['master_orchestrator', 'cost_optimizer_agent'],
  ['master_orchestrator', 'healing_agent'],
  ['master_orchestrator', 'forecast_agent'],
]

/* """ Pulse line component """""""""""""""""""""""""""""""""""""""""""""" */
/* ─── Pulse line — correct SVG animateMotion with href ────────── */
function PulseLine({ x1, y1, x2, y2, color, active }) {
  const pathId = `pl-${x1}-${y1}-${x2}-${y2}`.replace(/\./g, '_')
  return (
    <g>
      <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={`${color}20`} strokeWidth={active ? 2 : 1} />
      {active && (
        <>
          <defs>
            <path id={pathId} d={`M${x1},${y1} L${x2},${y2}`} />
          </defs>
          <circle r={3} fill={color} style={{ filter: `drop-shadow(0 0 4px ${color})` }}>
            <animateMotion dur="1.2s" repeatCount="indefinite" path={`M${x1},${y1} L${x2},${y2}`} />
          </circle>
        </>
      )}
    </g>
  )
}

/* """ Agent thought stream (live audit telemetry) """"""""""""""""""""""" */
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
        if (!cancelled) {
          setEntries((filtered.length > 0 ? filtered : all).slice(0, 6))
        }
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
    return <p className="text-xs text-slate-400">Loading live audit trace...</p>
  }

  if (entries.length === 0) {
    return (
      <p className="text-xs text-slate-400 italic">
        No audit decisions recorded yet. Submit a goal to observe live agent reasoning.
      </p>
    )
  }

  return (
    <div className="space-y-1.5 max-h-40 overflow-y-auto">
      {entries.map((entry, i) => (
        <div key={entry.entry_id || entry.id || i} className="flex items-start gap-2 transition-all duration-300"
          style={{ opacity: Math.max(0.35, 1 - i * 0.14) }}>
          <div style={{ width: 4, height: 4, borderRadius: '50%', background: color, marginTop: 5, flexShrink: 0 }} />
          <p className="text-xs text-slate-600 leading-relaxed">
            <span className="font-semibold text-slate-700">{entry.action || 'decision'}: </span>
            {entry.reasoning || entry.details || entry.agent_name || 'Logged event'}
          </p>
        </div>
      ))}
    </div>
  )
}

/* """ Main Agent Monitor """""""""""""""""""""""""""""""""""""""""""""""""" */
export default function AgentMonitor() {
  const { token } = useAuth()
  const [activeNode, setActiveNode] = useState('master_orchestrator')
  const agents = useApi('/api/v1/agents')
  const agentCaps = useApi('/api/v1/agents/capabilities')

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
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, ease: [0.25, 0.46, 0.45, 0.94] }}
      className="space-y-5 animate-fade-in">
      <AgentHealthCard />
      {agents?.emergency_stop_active && (
        <div className="p-3 rounded-xl border border-red-300 bg-red-50 text-red-700 text-xs font-semibold">
          Emergency Stop is ACTIVE — agent orchestration is halted.
        </div>
      )}
      <div>
        <h1 className="text-xl font-bold text-slate-800">Agent Monitor</h1>
        <p className="text-slate-500 text-sm mt-1">Live orchestrator status and audit trace across OrQuanta agents</p>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        {/* "" Neural Network SVG "" */}
        <div className="xl:col-span-2 glass-card p-5">
          <div className="flex items-center justify-between mb-4">
            <span className="text-sm font-semibold text-slate-800">Agent Network</span>
            <div className="flex items-center gap-2">
              <span className={`w-2 h-2 rounded-full ${agents ? 'bg-green-400 animate-pulse' : 'bg-slate-400'}`} />
              <span className="text-xs text-emerald-600">
                {agents ? `${activeCount} agents online (${actingCount} acting)` : 'Connecting to /api/v1/agents...'}
              </span>
            </div>
          </div>
          <div className="relative" style={{ paddingBottom: '65%' }}>
            <svg viewBox="0 0 600 400" className="absolute inset-0 w-full h-full">
              {/* Background grid */}
              <defs>
                <pattern id="grid" width="30" height="30" patternUnits="userSpaceOnUse">
                  <path d="M 30 0 L 0 0 0 30" fill="none" stroke="rgba(12,26,58,0.05)" strokeWidth="1" />
                </pattern>
              </defs>
              <rect width="600" height="400" fill="url(#grid)" />

              {/* Edges */}
              {EDGES.map(([from, to]) => {
                const a = AGENT_NODES.find(n => n.key === from)
                const b = AGENT_NODES.find(n => n.key === to)
                const targetStatus = (agentMap[to]?.status || '').toLowerCase()
                const isActive = ['acting', 'running', 'busy'].includes(targetStatus) || to === activeNode
                return <PulseLine key={`${from}-${to}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                  color={a.color} active={isActive} />
              })}

              {/* Agent nodes */}
              {AGENT_NODES.map(node => {
                const isSelected = node.key === activeNode
                return (
                  <g key={node.key} onClick={() => setActiveNode(node.key)}
                    className="cursor-pointer" style={{ transition: 'all 0.3s' }}>
                    {/* Outer glow ring */}
                    {isSelected && (
                      <circle cx={node.x} cy={node.y} r={node.size + 10}
                        fill="none" stroke={node.color} strokeWidth={1.5} opacity={0.4}>
                        <animate attributeName="r" values={`${node.size + 8};${node.size + 14};${node.size + 8}`} dur="2s" repeatCount="indefinite" />
                        <animate attributeName="opacity" values="0.4;0.1;0.4" dur="2s" repeatCount="indefinite" />
                      </circle>
                    )}
                    {/* Main circle */}
                    <circle cx={node.x} cy={node.y} r={node.size}
                      fill={`${node.color}12`}
                      stroke={isSelected ? node.color : `${node.color}40`}
                      strokeWidth={isSelected ? 2 : 1}
                      style={{ filter: isSelected ? `drop-shadow(0 0 12px ${node.color})` : 'none' }} />
                    {/* Icon */}
                    <text x={node.x} y={node.y - 4} textAnchor="middle" dominantBaseline="middle"
                      fontSize={node.key === 'master_orchestrator' ? 22 : 18}>
                      {node.icon}
                    </text>
                    {/* Label */}
                    <text x={node.x} y={node.y + node.size + 14} textAnchor="middle"
                      fill={isSelected ? node.color : '#475569'} fontSize={10} fontWeight={isSelected ? 600 : 400}
                      fontFamily="Inter, sans-serif">
                      {node.label}
                    </text>
                    <text x={node.x} y={node.y + node.size + 26} textAnchor="middle"
                      fill="#94A3B8" fontSize={8.5} fontFamily="Inter, sans-serif">
                      {node.sub}
                    </text>
                    {/* Pulse dot */}
                    <circle cx={node.x + node.size - 6} cy={node.y - node.size + 6} r={4} fill="#10B981">
                      <animate attributeName="opacity" values="1;0.3;1" dur="2s" repeatCount="indefinite" />
                    </circle>
                  </g>
                )
              })}
            </svg>
          </div>
          <p className="text-xs text-center mt-2" style={{ color: '#94A3B8' }}>Click any agent node to see live reasoning</p>
        </div>

        {/* "" Agent detail panel "" */}
        <div className="flex flex-col gap-4">
          {selectedNode && (
            <div className="glass-card p-5 flex-1"
              style={{ border: `1px solid ${selectedNode.color}20` }}>
              <div className="flex items-center gap-3 mb-4">
                <div className="w-10 h-10 rounded-xl flex items-center justify-center text-xl"
                  style={{ background: `${selectedNode.color}12`, border: `1px solid ${selectedNode.color}30` }}>
                  {selectedNode.icon}
                </div>
                <div>
                  <div className="font-semibold text-slate-800">{selectedNode.label}</div>
                  <div className="text-xs capitalize" style={{ color: selectedNode.color }}>
                    {selectedNode.sub} . {selectedState.status || 'idle'}
                  </div>
                </div>
              </div>
              <div className="mb-3">
                <div className="text-xs text-slate-500 uppercase tracking-wider mb-2">Live Reasoning</div>
                <ThoughtStream agentKey={activeNode} color={selectedNode.color} token={token} />
              </div>
              <div className="grid grid-cols-2 gap-2 mt-4">
                {[
                  { label: 'Status', value: (selectedState.status || 'idle').toUpperCase() },
                  { label: 'Goals Tracked', value: String(agents?.total_goals_processed ?? agents?.active_goals ?? 0) },
                  { label: 'Decisions', value: String(selectedState.decisions_made ?? selectedState.actions_count ?? 0) },
                  { label: 'Safety', value: agents?.emergency_stop_active ? 'HALTED' : 'NOMINAL' },
                ].map(stat => (
                  <div key={stat.label} className="rounded-lg p-2.5 text-center"
                    style={{ background: `${selectedNode.color}08`, border: `1px solid ${selectedNode.color}20` }}>
                    <div className="text-sm font-bold text-slate-800" style={{ fontFamily: "'JetBrains Mono', monospace", fontVariantNumeric: 'tabular-nums' }}>{stat.value}</div>
                    <div className="text-xs" style={{ color: '#475569' }}>{stat.label}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* All agents strip */}
          <div className="glass-card p-4">
            <div className="text-xs text-slate-500 uppercase tracking-wider mb-3">All Agents</div>
            <div className="space-y-2">
              {AGENT_NODES.map(node => {
                const st = (agentMap[node.key]?.status || 'idle').toLowerCase()
                return (
                <button key={node.key} onClick={() => setActiveNode(node.key)}
                  className="w-full flex items-center gap-3 px-3 py-2 rounded-xl text-left transition-all hover:bg-slate-50"
                  style={{
                    background: activeNode === node.key ? `${node.color}0A` : 'transparent',
                    border: `1px solid ${activeNode === node.key ? node.color + '20' : 'transparent'}`,
                  }}>
                  <span className="text-sm">{node.icon}</span>
                  <span className="text-xs font-medium flex-1"
                    style={{ color: activeNode === node.key ? '#0F172A' : '#475569' }}>{node.label}</span>
                  <div className="flex items-center gap-1">
                    <span className="w-1.5 h-1.5 rounded-full" style={{ background: node.color, boxShadow: `0 0 4px ${node.color}` }} />
                    <span className="text-xs capitalize" style={{ color: node.color }}>{st}</span>
                  </div>
                </button>
                )
              })}
            </div>
          </div>
        </div>
      </div>

      {/* Amazon Ergo 1.0 Governed Agent Studio & Execution Workspace */}
      <ErgoStudioPanel token={token} />

      {/* Offline & LLM Capability Registry */}
      {agentCaps?.agents && (
        <div className="glass-card p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-800">Agent Capability &amp; Offline Readiness Matrix</h2>
              <p className="text-xs text-slate-500">{agentCaps.inference_summary}</p>
            </div>
            <span className="text-xs font-semibold px-2.5 py-1 rounded-full bg-lavender-50 text-lavender-700 border border-lavender-200">
              {agentCaps.offline_agents_ready}/{agentCaps.total_agents} Agents Ready Now
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500 border-b border-slate-200">
                  <th className="py-2 pr-3">Agent</th>
                  <th className="py-2 pr-3">Offline Capable</th>
                  <th className="py-2 pr-3">LLM Req</th>
                  <th className="py-2 pr-3">Execution Mode</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Deterministic Capabilities</th>
                </tr>
              </thead>
              <tbody>
                {agentCaps.agents.map(item => (
                  <tr key={item.agent} className="border-b border-slate-100">
                    <td className="py-2 pr-3 font-semibold text-slate-700">{item.display_name}</td>
                    <td className="py-2 pr-3">{item.offline_capable ? 'Yes' : 'No'}</td>
                    <td className="py-2 pr-3 capitalize">{item.requires_llm}</td>
                    <td className="py-2 pr-3 font-mono text-slate-600">{item.execution_mode}</td>
                    <td className="py-2 pr-3 capitalize">{item.live_status}</td>
                    <td className="py-2 text-slate-500">{(item.deterministic_capabilities || []).join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </motion.div>
  )
}

