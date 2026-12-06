import { useState, useEffect, useCallback } from 'react'
import { useAuth } from '../App.jsx'
import { API } from '../api.js'
import {
  Package, Cpu, Wrench, GitBranch, Shield, User, Download,
  CheckCircle, XCircle, Clock, AlertTriangle, ChevronRight,
  Star, Globe, RefreshCw,
} from 'lucide-react'
import { Card, Button, Badge, PageHeader, EmptyState, Modal, Tabs, SearchInput } from '../components/ui.jsx'

const TABS = [
  { id: 'home',      label: 'Discover',  icon: Globe },
  { id: 'models',    label: 'Models',    icon: Cpu },
  { id: 'agents',    label: 'Agents',    icon: Package },
  { id: 'tools',     label: 'MCP Tools', icon: Wrench },
  { id: 'workflows', label: 'Workflows', icon: GitBranch },
  { id: 'installed', label: 'Installed', icon: Download },
  { id: 'publish',   label: 'Publish',   icon: User },
]

const TRUST = {
  SECURITY_REVIEWED: { label: 'Security Reviewed', tone: 'success', icon: CheckCircle },
  METADATA_VERIFIED: { label: 'Verified',          tone: 'accent',  icon: Shield },
  PENDING_REVIEW:    { label: 'Pending Review',     tone: 'warning', icon: Clock },
  RESTRICTED:        { label: 'Restricted',         tone: 'warning', icon: AlertTriangle },
  REJECTED:          { label: 'Rejected',           tone: 'danger',  icon: XCircle },
  REVOKED:           { label: 'Revoked',            tone: 'default', icon: XCircle },
}

function TrustBadge({ status }) {
  const cfg = TRUST[status] || TRUST.PENDING_REVIEW
  const Icon = cfg.icon
  return <Badge tone={cfg.tone}><Icon size={11} /> {cfg.label}</Badge>
}

function LicenceBadge({ licence }) {
  const risk = {
    'apache-2.0': 'success', 'mit': 'success', 'openrail': 'success',
    'llama2': 'warning', 'llama3': 'warning', 'gemma': 'warning',
    'cc-by-nc-4.0': 'danger', 'other': 'default', 'unknown': 'default',
  }
  return <Badge tone={risk[licence?.toLowerCase()] || 'default'}>{licence || 'UNKNOWN'}</Badge>
}

function DemoBadge() {
  return <Badge tone="accent">DEMO</Badge>
}

function AssetCard({ asset, onInstall, onDetail }) {
  const a = asset.asset || asset
  const trust = a.security?.trust_status || 'PENDING_REVIEW'
  return (
    <Card
      hover
      role="button"
      tabIndex={0}
      aria-label={`View ${a.name}`}
      onClick={() => onDetail && onDetail(a)}
      onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onDetail && onDetail(a) } }}
      style={{ padding: 20, cursor: 'pointer', display: 'flex', flexDirection: 'column', gap: 10 }}
    >
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div style={{ fontWeight: 700, fontSize: '0.9375rem', color: 'var(--oq-text)' }}>{a.name}</div>
          <div style={{ color: 'var(--oq-text-3)', fontSize: '0.75rem', marginTop: 2 }}>v{a.version}</div>
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 4 }}>
          {a.is_demo && <DemoBadge />}
          {a.is_featured && <span style={{ color: 'var(--oq-warning)', fontSize: 10, display: 'inline-flex', alignItems: 'center', gap: 3 }}><Star size={10} /> Featured</span>}
        </div>
      </div>
      <div style={{ color: 'var(--oq-text-2)', fontSize: '0.8125rem', lineHeight: 1.5, minHeight: 40 }}>
        {a.description?.slice(0, 120)}{a.description?.length > 120 ? '…' : ''}
      </div>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        <TrustBadge status={trust} />
        <LicenceBadge licence={a.licence} />
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 'auto' }}>
        <div style={{ color: 'var(--oq-text-3)', fontSize: '0.75rem' }}>{a.install_count || 0} installs</div>
        <Button
          size="sm"
          variant="primary"
          icon={Download}
          onClick={e => { e.stopPropagation(); onInstall && onInstall(a) }}
          aria-label={`Install ${a.name}`}
        >Install</Button>
      </div>
    </Card>
  )
}

function AssetGrid({ items, onInstall, onDetail, loading, emptyMsg = 'No assets found.' }) {
  if (loading) return (
    <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}>
      <RefreshCw size={24} style={{ color: 'var(--oq-accent)', animation: 'spin 1s linear infinite' }} />
    </div>
  )
  if (!items?.length) return <EmptyState title="Nothing here yet" message={emptyMsg} />
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(300px, 1fr))', gap: 16 }}>
      {items.map((item, i) => (
        <AssetCard key={i} asset={item} onInstall={onInstall} onDetail={onDetail} />
      ))}
    </div>
  )
}

function InstallWizard({ asset, onClose, token }) {
  const [step, setStep] = useState('prepare')
  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  const prepare = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const r = await fetch(`${API}/api/v1/marketplace/install/prepare`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ asset_id: asset.asset_id, tenant_id: 'default' }),
        signal: AbortSignal.timeout(15000),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(data.detail || 'Prepare failed')
      setSession(data)
      setStep('review')
    } catch (e) { setError(e.message) } finally { setLoading(false) }
  }, [asset, token])

  const confirm = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const r = await fetch(`${API}/api/v1/marketplace/install/confirm`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({
          session_id: session.session_id,
          accepted_permissions: session.plan?.required_permissions || [],
        }),
        signal: AbortSignal.timeout(15000),
      })
      const data = await r.json()
      if (!r.ok) throw new Error(data.detail || 'Confirm failed')
      setSession(data)
      setStep('complete')
    } catch (e) { setError(e.message) } finally { setLoading(false) }
  }, [session, token])

  useEffect(() => { prepare() }, [prepare])

  const plan = session?.plan

  return (
    <Modal
      open
      onClose={loading ? undefined : onClose}
      title={
        <div>
          <div style={{ fontWeight: 700, fontSize: '1.0625rem', color: 'var(--oq-text)' }}>Install: {asset.name}</div>
          <div style={{ color: 'var(--oq-text-3)', fontSize: '0.8125rem' }}>v{asset.version}</div>
        </div>
      }
    >
      {loading && <div style={{ color: 'var(--oq-text-2)', textAlign: 'center', padding: 20 }}>Preparing installation…</div>}
      {error && (
        <div style={{ background: 'var(--oq-danger-soft)', border: '1px solid rgba(248,113,113,0.30)', borderRadius: 8, padding: 12, color: 'var(--oq-danger)', fontSize: '0.8125rem', marginBottom: 16 }}>
          {error}
        </div>
      )}

      {step === 'review' && plan && (
        <div>
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontWeight: 600, fontSize: '0.8125rem', color: 'var(--oq-text-2)', marginBottom: 8 }}>Installation Plan</div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              {[
                ['Licence', plan.licence],
                ['Licence Risk', plan.licence_risk],
                ['Trust Status', plan.trust_status],
                ['Integrity Verified', plan.integrity_verified ? 'Yes' : 'No (no manifest)'],
              ].map(([k, v]) => (
                <div key={k} style={{ background: 'var(--oq-surface-2)', borderRadius: 8, padding: '8px 12px' }}>
                  <div style={{ color: 'var(--oq-text-3)', fontSize: 10, marginBottom: 2 }}>{k}</div>
                  <div style={{ fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-text)' }}>{v}</div>
                </div>
              ))}
            </div>
          </div>

          {plan.required_permissions?.length > 0 && (
            <div style={{ marginBottom: 16 }}>
              <div style={{ fontWeight: 600, fontSize: '0.8125rem', color: 'var(--oq-text-2)', marginBottom: 6 }}>Permissions Required</div>
              {plan.required_permissions.map(p => (
                <div key={p} style={{ background: 'var(--oq-warning-soft)', border: '1px solid rgba(251,191,36,0.30)', borderRadius: 6, padding: '4px 10px', fontSize: '0.75rem', color: 'var(--oq-warning)', marginBottom: 4 }}>{p}</div>
              ))}
              <div style={{ fontSize: '0.6875rem', color: 'var(--oq-text-3)', marginTop: 4 }}>
                These permissions will be granted under YOUR identity — not the publisher's.
              </div>
            </div>
          )}

          {plan.warnings?.length > 0 && (
            <div style={{ marginBottom: 16 }}>
              {plan.warnings.map((w, i) => (
                <div key={i} style={{ background: 'var(--oq-warning-soft)', border: '1px solid rgba(251,191,36,0.30)', borderRadius: 6, padding: '6px 10px', fontSize: '0.75rem', color: 'var(--oq-warning)', marginBottom: 4, display: 'flex', gap: 6, alignItems: 'flex-start' }}>
                  <AlertTriangle size={12} style={{ marginTop: 1, flexShrink: 0 }} /> {w}
                </div>
              ))}
            </div>
          )}

          <div style={{ display: 'flex', gap: 10, marginTop: 20 }}>
            <Button block onClick={onClose}>Cancel</Button>
            <Button block variant="primary" onClick={confirm} disabled={!plan.can_proceed}>
              {plan.can_proceed ? 'Approve and Install' : `Blocked: ${plan.policy_decision}`}
            </Button>
          </div>
        </div>
      )}

      {step === 'complete' && (
        <div style={{ textAlign: 'center', padding: 20 }}>
          <CheckCircle size={48} style={{ color: 'var(--oq-success)', marginBottom: 12 }} />
          <div style={{ fontWeight: 700, fontSize: '1.0625rem', color: 'var(--oq-text)', marginBottom: 8 }}>Installation Complete</div>
          <div style={{ color: 'var(--oq-text-2)', fontSize: '0.8125rem' }}>
            {asset.name} has been installed. Monitor it from the Installed tab.
          </div>
          <div style={{ marginTop: 20 }}><Button variant="primary" onClick={onClose}>Done</Button></div>
        </div>
      )}
    </Modal>
  )
}

export default function MarketplacePage() {
  const { token } = useAuth()
  const [tab, setTab] = useState('home')
  const [query, setQuery] = useState('')
  const [overview, setOverview] = useState(null)
  const [assets, setAssets] = useState([])
  const [loading, setLoading] = useState(false)
  const [installations, setInstallations] = useState([])
  const [installing, setInstalling] = useState(null)
  const [detail, setDetail] = useState(null)

  const authHdr = { Authorization: `Bearer ${token}` }

  const fetchOverview = useCallback(async () => {
    if (!token) return
    try {
      const r = await fetch(`${API}/api/v1/marketplace/overview`, { headers: authHdr, signal: AbortSignal.timeout(10000) })
      if (r.ok) setOverview(await r.json())
    } catch {}
  }, [token])

  const fetchAssets = useCallback(async (assetType, q = '') => {
    if (!token) return
    setLoading(true)
    try {
      const endpoint = {
        models: '/api/v1/marketplace/models',
        agents: '/api/v1/marketplace/agents',
        tools: '/api/v1/marketplace/tools',
        workflows: '/api/v1/marketplace/workflows',
      }[assetType] || '/api/v1/marketplace/assets'
      const r = await fetch(`${API}${endpoint}?q=${encodeURIComponent(q)}&limit=48`, {
        headers: authHdr, signal: AbortSignal.timeout(10000),
      })
      if (r.ok) {
        const data = await r.json()
        setAssets(data.models || data.agents || data.tools || data.workflows || data.assets || [])
      }
    } catch {} finally { setLoading(false) }
  }, [token])

  const fetchInstallations = useCallback(async () => {
    if (!token) return
    try {
      const r = await fetch(`${API}/api/v1/marketplace/installations`, { headers: authHdr, signal: AbortSignal.timeout(10000) })
      if (r.ok) {
        const data = await r.json()
        setInstallations(data.installations || [])
      }
    } catch {}
  }, [token])

  useEffect(() => { fetchOverview() }, [fetchOverview])

  useEffect(() => {
    if (tab === 'home') { setAssets([]); return }
    if (tab === 'installed') { fetchInstallations(); return }
    fetchAssets(tab, query)
  }, [tab, fetchAssets, fetchInstallations, query])

  const handleInstall = (asset) => setInstalling(asset)
  const changeTab = (id) => { setTab(id); setQuery('') }

  return (
    <div style={{ maxWidth: 1400, margin: '0 auto' }}>
      <PageHeader
        eyebrow="Marketplace"
        title="AI Marketplace"
        sub="Discover, install and publish AI models, agents, MCP tools and workflows."
      />

      <Tabs tabs={TABS} value={tab} onChange={changeTab} ariaLabel="Marketplace sections" />

      {tab === 'home' && (
        <div>
          {overview && (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 16, marginBottom: 32 }}>
              {[
                { label: 'Models', count: overview.models, icon: Cpu, tab: 'models' },
                { label: 'Agents', count: overview.agents, icon: Package, tab: 'agents' },
                { label: 'MCP Tools', count: overview.tools, icon: Wrench, tab: 'tools' },
                { label: 'Workflows', count: overview.workflows, icon: GitBranch, tab: 'workflows' },
              ].map(c => {
                const Icon = c.icon
                return (
                  <Card
                    key={c.label}
                    hover
                    role="button"
                    tabIndex={0}
                    onClick={() => changeTab(c.tab)}
                    onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); changeTab(c.tab) } }}
                    style={{ padding: 20, cursor: 'pointer', textAlign: 'center' }}
                  >
                    <Icon size={28} style={{ color: 'var(--oq-accent)', marginBottom: 8 }} />
                    <div style={{ fontSize: '1.5rem', fontWeight: 700, color: 'var(--oq-text)' }}>{c.count}</div>
                    <div style={{ color: 'var(--oq-text-3)', fontSize: '0.8125rem' }}>{c.label}</div>
                  </Card>
                )
              })}
            </div>
          )}

          <div style={{ marginBottom: 16, fontWeight: 600, fontSize: '1rem', color: 'var(--oq-text)' }}>Featured Assets</div>
          {overview?.demo_data_note && (
            <Card style={{ background: 'var(--oq-warning-soft)', borderColor: 'rgba(251,191,36,0.30)', borderRadius: 8, padding: '8px 14px', fontSize: '0.75rem', color: 'var(--oq-warning)', marginBottom: 16, display: 'flex', alignItems: 'center', gap: 6 }}>
              <AlertTriangle size={13} /> {overview.demo_data_note}
            </Card>
          )}
          <AssetGrid items={overview?.featured || []} onInstall={handleInstall} onDetail={setDetail} loading={!overview} emptyMsg="No featured assets." />
        </div>
      )}

      {['models', 'agents', 'tools', 'workflows'].includes(tab) && (
        <div>
          <div style={{ marginBottom: 20 }}>
            <SearchInput value={query} onChange={q => { setQuery(q); fetchAssets(tab, q) }} placeholder={`Search ${tab}…`} ariaLabel={`Search ${tab}`} />
          </div>
          <AssetGrid items={assets} onInstall={handleInstall} onDetail={setDetail} loading={loading} />
        </div>
      )}

      {tab === 'installed' && (
        <div>
          <div style={{ fontWeight: 600, fontSize: '0.9375rem', color: 'var(--oq-text)', marginBottom: 16 }}>Installed Assets</div>
          {installations.length === 0 ? (
            <EmptyState title="No installs yet" message="Browse the marketplace to install your first asset." />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {installations.map(r => (
                <Card key={r.installation_id} style={{ padding: '14px 20px', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div>
                    <div style={{ fontWeight: 600, color: 'var(--oq-text)' }}>{r.asset_id}</div>
                    <div style={{ color: 'var(--oq-text-3)', fontSize: '0.75rem' }}>v{r.asset_version} · Installed by {r.installed_by}</div>
                  </div>
                  <Badge tone={r.status === 'ACTIVE' ? 'success' : 'default'}>{r.status}</Badge>
                </Card>
              ))}
            </div>
          )}
        </div>
      )}

      {tab === 'publish' && (
        <div style={{ maxWidth: 600 }}>
          <div style={{ fontWeight: 700, fontSize: '1.0625rem', color: 'var(--oq-text)', marginBottom: 8 }}>Publisher Portal</div>
          <div style={{ color: 'var(--oq-text-2)', fontSize: '0.875rem', marginBottom: 24, lineHeight: 1.6 }}>
            Publish AI models, agents, MCP tools and workflows to the OrQuanta Marketplace.
            All assets go through a trust and security review before publication.
          </div>
          {[
            { label: 'Register as Publisher', icon: User },
            { label: 'Submit a Model', icon: Cpu },
            { label: 'Submit an Agent', icon: Package },
            { label: 'Register an MCP Tool', icon: Wrench },
            { label: 'Submit a Workflow', icon: GitBranch },
          ].map(item => {
            const Icon = item.icon
            return (
              <Card key={item.label} style={{ padding: '16px 20px', marginBottom: 10, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                  <Icon size={18} style={{ color: 'var(--oq-accent)' }} />
                  <span style={{ fontWeight: 600, color: 'var(--oq-text)' }}>{item.label}</span>
                </div>
                <ChevronRight size={16} style={{ color: 'var(--oq-text-3)' }} />
              </Card>
            )
          })}
          <Card style={{ background: 'var(--oq-warning-soft)', borderColor: 'rgba(251,191,36,0.30)', borderRadius: 8, padding: '12px 16px', fontSize: '0.75rem', color: 'var(--oq-warning)', marginTop: 16 }}>
            Monetisation accounting is available but real payouts require additional
            verification, fraud prevention, tax and legal review.
          </Card>
        </div>
      )}

      {installing && (
        <InstallWizard
          asset={installing}
          token={token}
          onClose={() => { setInstalling(null); if (tab === 'installed') fetchInstallations() }}
        />
      )}

      <Modal open={!!detail} onClose={() => setDetail(null)} title={detail ? <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600 }}>{detail.name}</h3> : null}>
        {detail && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: '0.875rem', color: 'var(--oq-text-2)' }}>
            <div>v{detail.version} · {detail.install_count || 0} installs</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <TrustBadge status={detail.security?.trust_status || 'PENDING_REVIEW'} />
              <LicenceBadge licence={detail.licence} />
            </div>
            <div style={{ lineHeight: 1.6 }}>{detail.description || 'No description provided.'}</div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 8 }}>
              <Button variant="primary" icon={Download} onClick={() => { setDetail(null); handleInstall(detail) }}>Install</Button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}