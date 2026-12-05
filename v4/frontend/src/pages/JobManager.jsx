import { useState, useEffect, useCallback } from 'react'
import { Plus, RefreshCw, X, Check, Trash2 } from 'lucide-react'
import { useAuth } from '../App.jsx'
import { API } from '../api.js'
import { Card, Button, Badge, Stat, PageHeader, EmptyState } from '../components/ui.jsx'

const STATUS_TONE = {
  queued: 'warning', pending_approval: 'warning', pending: 'warning', running: 'success',
  completed: 'accent', failed: 'danger', cancelled: 'default',
}

export default function JobManager() {
  const { token, user } = useAuth()
  const [jobs, setJobs] = useState([])
  const [queueStatus, setQueueStatus] = useState({})
  const [loading, setLoading] = useState(true)
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState({ intent: '', gpu_type: 'CPU', gpu_count: 1, provider: 'local', script: '', required_vram_gb: 16, max_cost_usd: 50, max_runtime_minutes: 120 })
  const [submitting, setSubmitting] = useState(false)
  const [statusFilter, setStatusFilter] = useState('')
  const [error, setError] = useState(null)
  const [selectedJob, setSelectedJob] = useState(null)
  const [confirm, setConfirm] = useState(null) // { action: 'cancel'|'retry', id }

  const headers = { Authorization: `Bearer ${token}` }

  const fetchJobs = useCallback(async () => {
    try {
      const url = `${API}/api/v1/jobs${statusFilter ? `?status=${statusFilter}` : ''}`
      const res = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
      if (res.ok) {
        const d = await res.json()
        setJobs(d.jobs || [])
        setQueueStatus(d.queue_status || {})
        setError(null)
      } else {
        const err = await res.json().catch(() => ({}))
        setError(err.detail || `Failed to load jobs (${res.status})`)
      }
    } catch (err) {
      setError(err.message || 'Network error while fetching jobs')
    } finally {
      setLoading(false)
    }
  }, [token, statusFilter])

  useEffect(() => {
    fetchJobs()
    const t = setInterval(fetchJobs, 5000)
    return () => clearInterval(t)
  }, [fetchJobs])

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSubmitting(true)
    setError(null)
    try {
      const res = await fetch(`${API}/api/v1/jobs`, {
        method: 'POST',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify(form),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setError(data.detail || `Failed to submit job (${res.status})`)
      } else {
        setShowForm(false)
        fetchJobs()
      }
    } catch (err) {
      setError(err.message || 'Network error while submitting job')
    } finally {
      setSubmitting(false)
    }
  }

  const cancelJob = async (id) => {
    setError(null)
    try {
      const res = await fetch(`${API}/api/v1/jobs/${id}`, { method: 'DELETE', headers })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        setError(err.detail || `Failed to cancel job (${res.status})`)
      } else {
        fetchJobs()
      }
    } catch (err) {
      setError(err.message || 'Network error while cancelling job')
    }
  }

  const approveJob = async (id) => {
    setError(null)
    try {
      const res = await fetch(`${API}/api/v1/jobs/${id}/approve`, { method: 'POST', headers })
      const err = await res.json().catch(() => ({}))
      if (!res.ok) setError(err.detail || `Failed to approve job (${res.status})`)
      else fetchJobs()
    } catch (err) {
      setError(err.message || 'Network error while approving job')
    }
  }

  const retryJob = async (id) => {
    setError(null)
    try {
      const res = await fetch(`${API}/api/v1/jobs/${id}/retry`, { method: 'POST', headers })
      const err = await res.json().catch(() => ({}))
      if (!res.ok) setError(err.detail || `Failed to retry job (${res.status})`)
      else fetchJobs()
    } catch (err) {
      setError(err.message || 'Network error while retrying job')
    }
  }

  const runConfirmed = async () => {
    const c = confirm
    setConfirm(null)
    if (!c) return
    if (c.action === 'cancel') await cancelJob(c.id)
    else if (c.action === 'retry') await retryJob(c.id)
  }

  const inspectJob = async (job) => {
    setSelectedJob(job)
    try {
      const res = await fetch(`${API}/api/v1/jobs/${job.job_id}`, { headers })
      if (res.ok) setSelectedJob(await res.json())
    } catch {
      // keep summary snapshot
    }
  }

  const asText = (v) => (v == null ? '' : typeof v === 'object' ? (Array.isArray(v) ? v.join(', ') : JSON.stringify(v)) : String(v))
  const num = (v) => (v == null ? 0 : typeof v === 'object' ? (Array.isArray(v) ? v.length : Number(v.total ?? 0) || 0) : v)

  return (
    <div>
      <PageHeader
        eyebrow="Workloads"
        title="Job Manager"
        sub={`GPU job queue · ${num(queueStatus.queued_jobs)} queued`}
        actions={
          <>
            <Button size="sm" icon={RefreshCw} onClick={fetchJobs} disabled={loading}>Refresh</Button>
            <Button size="sm" variant="primary" icon={Plus} onClick={() => setShowForm(true)}>New job</Button>
          </>
        }
      />

      {error && (
        <Card style={{ marginBottom: 16, padding: '12px 16px', borderColor: 'rgba(248,113,113,0.30)', background: 'var(--oq-danger-soft)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span style={{ color: 'var(--oq-danger)', fontSize: '0.875rem' }}>{error}</span>
          <Button size="sm" variant="ghost" onClick={() => setError(null)}>Dismiss</Button>
        </Card>
      )}

      {/* Queue stats */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: 12, marginBottom: 16 }}>
        <Stat label="Total Jobs" value={num(queueStatus.total_jobs ?? jobs.length)} />
        <Stat label="Queued" value={num(queueStatus.queued_jobs)} />
        <Stat label="Active Bins" value={num(queueStatus.active_bins)} />
        <Stat label="Running" value={jobs.filter(j => j.status === 'running').length} />
      </div>

      {/* Filters */}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 16 }}>
        {['', 'queued', 'pending_approval', 'running', 'completed', 'failed', 'cancelled'].map(s => (
          <Button
            key={s || 'all'}
            size="sm"
            variant={statusFilter === s ? 'primary' : 'secondary'}
            onClick={() => setStatusFilter(s)}
          >
            {s ? s.replace('_', ' ') : 'All'}
          </Button>
        ))}
      </div>

      {/* Job table */}
      <Card style={{ overflow: 'hidden' }}>
        <div style={{ overflowX: 'auto' }}>
          <table className="oq-table">
            <thead>
              <tr>
                {['Job ID', 'Intent', 'GPU', 'Provider', 'Priority', 'Status', 'Actions'].map(h => (
                  <th key={h} scope="col">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading ? (
                Array.from({ length: 5 }).map((_, i) => (
                  <tr key={i}>
                    {Array.from({ length: 7 }).map((__, c) => (
                      <td key={c}><div className="oq-skeleton" style={{ height: 12, width: `${60 + ((c * 11) % 30)}%` }} /></td>
                    ))}
                  </tr>
                ))
              ) : jobs.length === 0 ? (
                <tr><td colSpan={7}><EmptyState title="No jobs found" message="Create a job to begin provisioning GPU compute." /></td></tr>
              ) : jobs.map(job => {
                const gpuType = asText(job.gpu_type)
                return (
                  <tr
                    key={job.job_id}
                    tabIndex={0}
                    role="button"
                    aria-label={`Inspect job ${job.job_id}`}
                    onClick={() => inspectJob(job)}
                    onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); inspectJob(job) } }}
                    style={{ cursor: 'pointer' }}
                  >
                    <td className="oq-mono" style={{ fontSize: '0.75rem' }}>{asText(job.job_id)}</td>
                    <td style={{ maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{asText(job.intent)}</td>
                    <td style={{ fontWeight: 600, fontSize: '0.75rem' }}>{asText(job.gpu_count)}×{gpuType}</td>
                    <td style={{ fontSize: '0.75rem' }}>
                      <div>{asText(job.provider)}</div>
                      {job.metadata?.execution_mode && <div className="oq-mono" style={{ fontSize: 10, color: 'var(--oq-text-3)' }}>{job.metadata.execution_mode}</div>}
                    </td>
                    <td>
                      <div style={{ width: 64, height: 4, background: 'var(--oq-surface-2)', borderRadius: 999, overflow: 'hidden' }}>
                        <div style={{ height: '100%', background: 'var(--oq-accent)', borderRadius: 999, width: `${(job.priority || 0.5) * 100}%` }} />
                      </div>
                    </td>
                    <td><Badge tone={STATUS_TONE[job.status] || 'default'}>{asText(job.status)}</Badge></td>
                    <td onClick={e => e.stopPropagation()}>
                      <div style={{ display: 'flex', gap: 6 }}>
                        {job.status === 'pending_approval' && user?.role === 'admin' && (
                          <Button size="sm" variant="primary" icon={Check} onClick={() => approveJob(job.job_id)} aria-label={`Approve job ${job.job_id}`}>Approve</Button>
                        )}
                        {['failed', 'cancelled'].includes(job.status) && (
                          <Button size="sm" icon={RefreshCw} onClick={() => setConfirm({ action: 'retry', id: job.job_id })} aria-label={`Retry job ${job.job_id}`}>Retry</Button>
                        )}
                        {['queued', 'pending_approval', 'running', 'pending'].includes(job.status) && (
                          <Button size="sm" variant="danger" icon={Trash2} onClick={() => setConfirm({ action: 'cancel', id: job.job_id })} aria-label={`Cancel job ${job.job_id}`}>Cancel</Button>
                        )}
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </Card>

      {/* New job modal */}
      {showForm && (
        <div className="oq-scrim" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }} onClick={() => setShowForm(false)}>
          <Card style={{ width: '100%', maxWidth: 520, padding: 24, background: 'var(--oq-surface)' }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 18 }}>
              <h3 style={{ margin: 0, fontSize: '1rem', fontWeight: 600 }}>Create GPU Job</h3>
              <Button size="sm" variant="ghost" onClick={() => setShowForm(false)} aria-label="Close"><X size={18} /></Button>
            </div>
            <form id="job-form" onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div>
                <label className="oq-label" htmlFor="job-intent">Intent / Description</label>
                <textarea id="job-intent" className="oq-input" style={{ minHeight: 80, padding: '10px 13px', height: 'auto' }} placeholder="e.g. Train ResNet-50 on ImageNet"
                  value={form.intent} onChange={e => setForm(f => ({ ...f, intent: e.target.value }))} required />
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                {[
                  { label: 'GPU Type', field: 'gpu_type', type: 'select', options: ['CPU', 'H100', 'A100', 'A10G', 'RTX 4090', 'T4', 'L40S'] },
                  { label: 'Provider', field: 'provider', type: 'select', options: ['local', '', 'runpod', 'lambda', 'aws', 'gcp', 'azure', 'coreweave'] },
                  { label: 'GPU Count', field: 'gpu_count', type: 'number', min: 1, max: 64 },
                  { label: 'VRAM (GB)', field: 'required_vram_gb', type: 'number', min: 1 },
                  { label: 'Max Cost ($)', field: 'max_cost_usd', type: 'number', min: 0 },
                  { label: 'Runtime (min)', field: 'max_runtime_minutes', type: 'number', min: 1 },
                ].map(({ label, field, type, options, min, max }) => (
                  <div key={field}>
                    <label className="oq-label" htmlFor={`job-${field}`}>{label}</label>
                    {type === 'select' ? (
                      <select id={`job-${field}`} className="oq-input" value={form[field]} onChange={e => setForm(f => ({ ...f, [field]: e.target.value }))}>
                        {options.map(o => <option key={o} value={o}>{o || '(auto)'}</option>)}
                      </select>
                    ) : (
                      <input id={`job-${field}`} className="oq-input" type="number" min={min} max={max}
                        value={form[field]} onChange={e => setForm(f => ({ ...f, [field]: parseFloat(e.target.value) }))} />
                    )}
                  </div>
                ))}
              </div>
              <div>
                <label className="oq-label" htmlFor="job-script">Optional Script (Python / Bash)</label>
                <textarea id="job-script" className="oq-input oq-mono" style={{ minHeight: 64, padding: '10px 13px', height: 'auto', fontSize: '0.75rem' }} placeholder="print('OrQuanta job running')"
                  value={form.script} onChange={e => setForm(f => ({ ...f, script: e.target.value }))} />
              </div>
              <div style={{ display: 'flex', gap: 10, paddingTop: 4 }}>
                <Button type="button" block onClick={() => setShowForm(false)}>Cancel</Button>
                <Button type="submit" block variant="primary" loading={submitting} disabled={submitting}>
                  {submitting ? 'Scheduling…' : 'Schedule Job'}
                </Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {/* Confirm destructive action */}
      {confirm && (
        <div className="oq-scrim" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }} onClick={() => setConfirm(null)}>
          <Card style={{ width: '100%', maxWidth: 420, padding: 24, background: 'var(--oq-surface)' }} onClick={e => e.stopPropagation()}>
            <h3 style={{ margin: '0 0 8px', fontSize: '1rem', fontWeight: 600 }}>
              {confirm.action === 'cancel' ? 'Cancel this job?' : 'Retry this job?'}
            </h3>
            <p style={{ margin: '0 0 18px', fontSize: '0.875rem', color: 'var(--oq-text-2)' }}>
              {confirm.action === 'cancel'
                ? 'This will terminate the running workload and stop billing for it. This cannot be undone.'
                : 'This will re-queue the job for execution. It may incur additional compute cost.'}
            </p>
            <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end' }}>
              <Button onClick={() => setConfirm(null)}>Keep job</Button>
              <Button variant={confirm.action === 'cancel' ? 'danger' : 'primary'} onClick={runConfirmed}>
                {confirm.action === 'cancel' ? 'Cancel job' : 'Retry job'}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* Job detail modal */}
      {selectedJob && (
        <div className="oq-scrim" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }} onClick={() => setSelectedJob(null)}>
          <Card style={{ width: '100%', maxWidth: 520, padding: 24, background: 'var(--oq-surface)' }} onClick={e => e.stopPropagation()}>
            <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', marginBottom: 14 }}>
              <div>
                <h3 className="oq-mono" style={{ margin: 0, fontSize: '0.9375rem', fontWeight: 600 }}>{selectedJob.job_id}</h3>
                <div style={{ marginTop: 6 }}><Badge tone={STATUS_TONE[selectedJob.status] || 'default'}>{selectedJob.status}</Badge> {selectedJob.provider ? `· ${selectedJob.provider}` : ''}</div>
              </div>
              <Button size="sm" variant="ghost" onClick={() => setSelectedJob(null)} aria-label="Close"><X size={18} /></Button>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: '0.8125rem', color: 'var(--oq-text-2)' }}>
              <div><strong style={{ color: 'var(--oq-text)' }}>Intent:</strong> {selectedJob.intent || '—'}</div>
              <div><strong style={{ color: 'var(--oq-text)' }}>Execution Mode:</strong> <span className="oq-mono">{selectedJob.metadata?.execution_mode || '—'}</span></div>
              <div><strong style={{ color: 'var(--oq-text)' }}>GPU:</strong> {selectedJob.gpu_count || 0}× {selectedJob.gpu_type || '—'}</div>
              <div><strong style={{ color: 'var(--oq-text)' }}>Cost USD:</strong> ${Number(selectedJob.cost_usd || 0).toFixed(4)}</div>
              <div><strong style={{ color: 'var(--oq-text)' }}>Instance ID:</strong> <span className="oq-mono">{selectedJob.instance_id || 'Unassigned'}</span></div>
              {(selectedJob.error || selectedJob.error_message) && (
                <div style={{ padding: 8, borderRadius: 8, background: 'var(--oq-danger-soft)', color: 'var(--oq-danger)' }}>{selectedJob.error || selectedJob.error_message}</div>
              )}
              {Array.isArray(selectedJob.log_lines) && selectedJob.log_lines.length > 0 && (
                <pre className="oq-mono" style={{ padding: 10, borderRadius: 8, background: 'var(--oq-bg)', color: 'var(--oq-text-2)', fontSize: 11, maxHeight: 176, overflowY: 'auto', whiteSpace: 'pre-wrap' }}>
                  {selectedJob.log_lines.join('\n')}
                </pre>
              )}
            </div>
          </Card>
        </div>
      )}
    </div>
  )
}