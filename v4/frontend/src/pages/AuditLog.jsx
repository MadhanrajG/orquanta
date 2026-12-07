import { useState, useEffect } from 'react'
import { ScrollText, RefreshCw, Filter, CheckCircle, AlertCircle, Clock } from 'lucide-react'
import { useAuth } from '../App.jsx'
import { PageHeader, Card, Button, Badge, Stat, EmptyState, Spinner, FadeIn } from '../components/ui.jsx'

const API = import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_API_URL || ''

const AGENTS = ['', 'master_orchestrator', 'scheduler_agent', 'cost_optimizer_agent', 'healing_agent', 'forecast_agent']

const AGENT_COLORS = {
  master_orchestrator: '#C4B5FD',
  scheduler_agent: '#A78BFA',
  cost_optimizer_agent: '#6EE7B7',
  healing_agent: '#FCD34D',
  forecast_agent: '#93C5FD',
}

export default function AuditLog() {
  const { token } = useAuth()
  const [entries, setEntries] = useState([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [agentFilter, setAgentFilter] = useState('')
  const [stats, setStats] = useState(null)

  const fetchAudit = async (signal) => {
    setLoading(true)
    try {
      const qs = new URLSearchParams({ limit: '50' })
      if (agentFilter) qs.set('agent', agentFilter)
      const headers = { Authorization: `Bearer ${token}` }
      const opts = { headers, signal }
      const [auditRes, statsRes] = await Promise.all([
        fetch(`${API}/api/v1/audit?${qs}`, opts),
        fetch(`${API}/api/v1/audit/stats`, opts),
      ])
      if (auditRes.ok) { const d = await auditRes.json(); setEntries(d.entries || []); setTotal(d.total ?? 0) }
      if (statsRes.ok) setStats(await statsRes.json())
    } catch (e) {
      if (e.name !== 'AbortError') { /* keep stale data visible on transient errors */ }
    } finally { setLoading(false) }
  }

  useEffect(() => {
    const controller = new AbortController()
    fetchAudit(controller.signal)
    const t = setInterval(() => fetchAudit(controller.signal), 10000)
    return () => { clearInterval(t); controller.abort() }
  }, [agentFilter, token])

  const refresh = () => fetchAudit(new AbortController().signal)

  const outcomeIcon = (o) => o === 'success'
    ? <CheckCircle size={15} style={{ color: 'var(--oq-success)' }} />
    : o?.startsWith('error')
      ? <AlertCircle size={15} style={{ color: 'var(--oq-danger)' }} />
      : <Clock size={15} style={{ color: 'var(--oq-warning)' }} />

  const outcomeTone = (o) => o === 'success' ? 'success' : o?.startsWith('error') ? 'danger' : o === 'pending' ? 'default' : 'warning'

  const statCards = [
    { label: 'Total Actions', value: stats?.total_actions_logged ?? 0 },
    { label: 'Successful', value: stats?.successful_actions ?? 0, accent: 'var(--oq-success)' },
    { label: 'Failed', value: stats?.failed_actions ?? 0, accent: 'var(--oq-danger)' },
    { label: 'Today Spend', value: `$${(stats?.daily_spend_usd ?? 0).toFixed(2)}` },
  ]

  return (
    <FadeIn className="space-y-6">
      <PageHeader
        eyebrow="Observability"
        title="Audit Log"
        sub="Complete decision trail — every agent action logged"
        actions={<Button size="sm" variant="ghost" icon={RefreshCw} onClick={refresh}>Refresh</Button>}
      />

      {stats && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {statCards.map(({ label, value, accent }) => <Stat key={label} label={label} value={value} accent={accent} />)}
        </div>
      )}

      <div className="flex items-center gap-3" style={{ flexWrap: 'wrap' }}>
        <Filter size={15} style={{ color: 'var(--oq-text-3)' }} />
        <div className="flex gap-2" style={{ flexWrap: 'wrap' }}>
          {AGENTS.map((a) => (
            <Button
              key={a}
              size="sm"
              variant={agentFilter === a ? 'primary' : 'secondary'}
              onClick={() => setAgentFilter(a)}
            >
              {a || 'All Agents'}
            </Button>
          ))}
        </div>
      </div>

      <Card className="overflow-hidden" style={{ padding: 0 }}>
        <div
          className="flex items-center justify-between px-5 py-3"
          style={{ borderBottom: '1px solid var(--oq-border)' }}
        >
          <span className="text-sm" style={{ color: 'var(--oq-text-2)' }}>
            {total > 0 ? `${entries.length} of ${total} entries` : 'No entries yet'}
          </span>
          <span className="text-xs" style={{ color: 'var(--oq-text-3)' }}>Latest first</span>
        </div>

        {loading ? (
          <div className="py-12 flex items-center justify-center gap-2" style={{ color: 'var(--oq-text-2)' }}>
            <Spinner size={16} /> Loading audit trail...
          </div>
        ) : entries.length === 0 ? (
          <EmptyState
            icon={ScrollText}
            title="No audit entries yet."
            message="Agent actions will appear here once you submit a goal."
          />
        ) : (
          <div>
            {entries.map((entry, i) => (
              <div
                key={entry.id || i}
                className="px-5 py-3.5 transition-colors"
                style={{ borderBottom: '1px solid var(--oq-border)' }}
              >
                <div className="flex items-start gap-3">
                  <div style={{ marginTop: 2 }}>{outcomeIcon(entry.outcome)}</div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div className="flex items-center gap-2 mb-1" style={{ flexWrap: 'wrap' }}>
                      <span className="text-sm font-semibold" style={{ color: AGENT_COLORS[entry.agent_name] || 'var(--oq-text-2)' }}>
                        {entry.agent_name}
                      </span>
                      <span className="text-sm font-medium" style={{ color: 'var(--oq-text)' }}>{entry.action}</span>
                      {entry.cost_impact > 0 && <Badge tone="warning" className="ml-auto">${entry.cost_impact.toFixed(4)}</Badge>}
                    </div>
                    {entry.reasoning && (
                      <p
                        className="text-xs mb-1"
                        style={{ color: 'var(--oq-text-2)', lineHeight: 1.6, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}
                      >{entry.reasoning}</p>
                    )}
                    <div className="flex items-center gap-3">
                      <Badge tone={outcomeTone(entry.outcome)}>{entry.outcome}</Badge>
                      <span className="text-xs" style={{ color: 'var(--oq-text-2)' }}>{entry.created_at ? new Date(entry.created_at).toLocaleString() : ''}</span>
                      <span className="text-xs" style={{ color: 'var(--oq-text-3)', fontFamily: "'JetBrains Mono', monospace" }}>{entry.id?.slice(0, 8)}</span>
                    </div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </FadeIn>
  )
}