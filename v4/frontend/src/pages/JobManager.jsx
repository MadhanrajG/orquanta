import { useState, useEffect, useCallback } from 'react'
import { motion } from 'framer-motion'
import { Plus, RefreshCw, X } from 'lucide-react'
import { useAuth } from '../App.jsx'

const API = import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_API_URL || ''

const STATUS_BADGE = {
  queued: 'badge-yellow', pending_approval: 'badge-yellow', running: 'badge-blue', completed: 'badge-green',
  failed: 'badge-red', cancelled: 'badge-gray', pending: 'badge-gray',
}

const GPU_COLORS = { H100: 'text-purple-600', A100: 'text-lavender-500', T4: 'text-emerald-400', A10G: 'text-amber-600', CPU: 'text-sky-600' }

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

  const headers = { Authorization: `Bearer ${token}` }

  // useCallback prevents infinite re-fetch loop from stale closure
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

  const inspectJob = async (job) => {
    setSelectedJob(job)
    try {
      const res = await fetch(`${API}/api/v1/jobs/${job.job_id}`, { headers })
      if (res.ok) {
        setSelectedJob(await res.json())
      }
    } catch {
      // keep summary snapshot
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, ease: [0.25, 0.46, 0.45, 0.94] }}
      className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-800">Job Manager</h1>
          <p className="text-slate-500 text-sm mt-0.5">
            GPU job queue with {typeof queueStatus.queued_jobs === 'object' ? 0 : (queueStatus.queued_jobs ?? 0)} jobs queued
          </p>
        </div>
        <button id="new-job-btn" onClick={() => setShowForm(true)} className="btn-primary flex items-center gap-2">
          <Plus size={16} />New Job
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-xl border border-red-300 bg-red-50 text-red-700 text-xs flex items-center justify-between">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="text-red-500 hover:text-red-800 ml-3">Dismiss</button>
        </div>
      )}

      {/* Queue Stats */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {[
          { label: 'Total Jobs', value: queueStatus.total_jobs ?? jobs.length },
          { label: 'Queued', value: queueStatus.queued_jobs ?? 0 },
          { label: 'Active Bins', value: queueStatus.active_bins ?? 0 },
          { label: 'Running', value: jobs.filter(j => j.status === 'running').length },
        ].map(({ label, value }) => (
          <div key={label} className="glass-card p-4 text-center">
            <p className="text-xl font-bold text-slate-800" style={{ fontFamily: "'JetBrains Mono', monospace", fontVariantNumeric: 'tabular-nums' }}>
              {value == null ? 0 : typeof value === 'object' ? (Array.isArray(value) ? value.length : Number(value.total ?? 0) || 0) : value}
            </p>
            <p className="text-xs text-slate-500 mt-0.5">{label}</p>
          </div>
        ))}
      </div>

      {/* Filters */}
      <div className="flex gap-2 flex-wrap">
        {['', 'queued', 'pending_approval', 'running', 'completed', 'failed', 'cancelled'].map(s => (
          <button key={s} onClick={() => setStatusFilter(s)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition-all duration-200 border ${statusFilter === s ? 'bg-lavender-50 text-lavender-600 border-lavender-300' : 'btn-ghost text-slate-500 border-slate-200'}`}>
            {s ? s.replace('_', ' ') : 'All'}
          </button>
        ))}
        <button onClick={fetchJobs} className="ml-auto btn-ghost flex items-center gap-1.5 text-xs">
          <RefreshCw size={13} />Refresh
        </button>
      </div>

      {/* Job Table */}
      <div className="glass-card overflow-hidden">
        <div className="overflow-x-auto -mx-0">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200" style={{ background: '#F8FAFC' }}>
                {['Job ID', 'Intent', 'GPU', 'Provider', 'Priority', 'Status', 'Actions'].map(h => (
                  <th key={h} className="px-4 py-3 text-left text-xs font-medium text-slate-500 uppercase tracking-wider">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {loading ? (
                Array(5).fill(0).map((_, i) => (
                  <tr key={i} className="border-b border-slate-100">
                    {Array(7).fill(0).map((__, c) => (
                      <td key={c} className="px-4 py-3">
                        <div style={{
                          height: 12, borderRadius: 6, width: `${60 + ((c * 11) % 30)}%`,
                          background: 'linear-gradient(90deg, rgba(0,0,0,0.04) 25%, rgba(0,0,0,0.08) 50%, rgba(0,0,0,0.04) 75%)',
                          backgroundSize: '400% 100%',
                          animation: 'shimmer 1.6s linear infinite',
                        }} />
                      </td>
                    ))}
                  </tr>
                ))
              ) : jobs.length === 0 ? (
                <tr><td colSpan={7} className="px-4 py-10 text-center text-slate-500">No jobs found. Create one above.</td></tr>
              ) : jobs.map(job => {
                const asText = (v) => (v == null ? '' : typeof v === 'object' ? (Array.isArray(v) ? v.join(', ') : JSON.stringify(v)) : String(v))
                const gpuType = asText(job.gpu_type)
                return (
                  <tr key={job.job_id} onClick={() => inspectJob(job)} className="table-row cursor-pointer hover:bg-slate-50" style={{ borderBottom: '1px solid #E2E8F0' }}>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600">{asText(job.job_id)}</td>
                    <td className="px-4 py-3 text-slate-600 max-w-[200px] truncate">{asText(job.intent)}</td>
                    <td className="px-4 py-3">
                      <span className={`font-semibold text-xs ${GPU_COLORS[gpuType] || 'text-slate-500'}`}>
                        {asText(job.gpu_count)}x{gpuType}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-slate-500 text-xs">
                      <div>{asText(job.provider)}</div>
                      {job.metadata?.execution_mode && (
                        <div className="text-[10px] font-mono text-slate-400">{job.metadata.execution_mode}</div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <div className="w-16 h-1 bg-slate-200 rounded-full overflow-hidden">
                        <div className="h-full bg-lavender-500 rounded-full" style={{ width: `${(job.priority || 0.5) * 100}%` }} />
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`badge ${STATUS_BADGE[job.status] || 'badge-gray'}`}>{asText(job.status)}</span>
                    </td>
                    <td className="px-4 py-3 space-x-2" onClick={e => e.stopPropagation()}>
                      {job.status === 'pending_approval' && user?.role === 'admin' && (
                        <button onClick={() => approveJob(job.job_id)} className="text-xs px-2 py-0.5 rounded bg-emerald-600 text-white hover:bg-emerald-700" title="Approve">
                          Approve
                        </button>
                      )}
                      {['failed', 'cancelled'].includes(job.status) && (
                        <button onClick={() => retryJob(job.job_id)} className="text-xs px-2 py-0.5 rounded bg-indigo-50 text-indigo-600 border border-indigo-200 hover:bg-indigo-100" title="Retry">
                          Retry
                        </button>
                      )}
                      {['queued', 'pending_approval', 'running', 'pending'].includes(job.status) && (
                        <button onClick={() => cancelJob(job.job_id)} className="text-slate-400 hover:text-red-500 transition-colors" title="Cancel">
                          <X size={14} />
                        </button>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* New Job Modal */}
      {showForm && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4">
          <div className="glass-card p-6 w-full max-w-lg animate-slide-up" style={{ background: '#FFFFFF', border: '1px solid #E2E8F0', boxShadow: '0 20px 60px rgba(0,0,0,0.15)' }}>
            <div className="flex items-center justify-between mb-5">
              <h3 className="font-semibold text-slate-800">Create GPU Job</h3>
              <button onClick={() => setShowForm(false)} className="text-slate-400 hover:text-slate-800"><X size={18} /></button>
            </div>
            <form id="job-form" onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-sm font-medium text-slate-600 mb-1.5">Intent / Description</label>
                <textarea className="input-field min-h-[80px] resize-none" placeholder="e.g. Train ResNet-50 on ImageNet"
                  value={form.intent} onChange={e => setForm(f => ({ ...f, intent: e.target.value }))} required />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {[
                  { label: 'GPU Type', field: 'gpu_type', type: 'select', options: ['CPU', 'H100', 'A100', 'A10G', 'RTX 4090', 'T4', 'L40S'] },
                  { label: 'Provider', field: 'provider', type: 'select', options: ['local', '', 'runpod', 'lambda', 'aws', 'gcp', 'azure', 'coreweave'] },
                  { label: 'GPU Count', field: 'gpu_count', type: 'number', min: 1, max: 64 },
                  { label: 'VRAM (GB)', field: 'required_vram_gb', type: 'number', min: 1 },
                  { label: 'Max Cost ($)', field: 'max_cost_usd', type: 'number', min: 0 },
                  { label: 'Runtime (min)', field: 'max_runtime_minutes', type: 'number', min: 1 },
                ].map(({ label, field, type, options, min, max }) => (
                  <div key={field}>
                    <label className="block text-xs font-medium text-slate-600 mb-1">{label}</label>
                    {type === 'select' ? (
                      <select className="input-field text-sm" value={form[field]} onChange={e => setForm(f => ({ ...f, [field]: e.target.value }))}>
                        {options.map(o => <option key={o}>{o}</option>)}
                      </select>
                    ) : (
                      <input className="input-field text-sm" type="number" min={min} max={max}
                        value={form[field]} onChange={e => setForm(f => ({ ...f, [field]: parseFloat(e.target.value) }))} />
                    )}
                  </div>
                ))}
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Optional Script (Python / Bash)</label>
                <textarea className="input-field min-h-[64px] font-mono text-xs resize-y" placeholder="print('OrQuanta job running')"
                  value={form.script} onChange={e => setForm(f => ({ ...f, script: e.target.value }))} />
              </div>
              <div className="flex gap-3 pt-2">
                <button type="button" onClick={() => setShowForm(false)} className="btn-ghost flex-1">Cancel</button>
                <button type="submit" className="btn-primary flex-1" disabled={submitting}>
                  {submitting ? <RefreshCw size={14} className="animate-spin mr-2 inline" /> : null}
                  {submitting ? 'Scheduling...' : 'Schedule Job'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Job Detail Modal */}
      {selectedJob && (
        <div className="fixed inset-0 bg-black/40 z-50 flex items-center justify-center p-4" onClick={() => setSelectedJob(null)}>
          <div className="glass-card p-6 w-full max-w-lg" style={{ background: '#FFFFFF', border: '1px solid #E2E8F0', boxShadow: '0 20px 60px rgba(0,0,0,0.15)' }} onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <div>
                <h3 className="font-semibold text-slate-800 font-mono text-sm">{selectedJob.job_id}</h3>
                <p className="text-xs text-slate-500">{selectedJob.status} {selectedJob.provider ? `• ${selectedJob.provider}` : ''}</p>
              </div>
              <button onClick={() => setSelectedJob(null)} className="text-slate-400 hover:text-slate-800"><X size={18} /></button>
            </div>
            <div className="space-y-2 text-xs text-slate-600">
              <div><strong>Intent:</strong> {selectedJob.intent || '—'}</div>
              <div><strong>Execution Mode:</strong> <span className="font-mono">{selectedJob.metadata?.execution_mode || '—'}</span></div>
              <div><strong>GPU:</strong> {selectedJob.gpu_count || 0}x {selectedJob.gpu_type || '—'}</div>
              <div><strong>Cost USD:</strong> ${Number(selectedJob.cost_usd || 0).toFixed(4)}</div>
              <div><strong>Instance ID:</strong> <span className="font-mono">{selectedJob.instance_id || 'Unassigned'}</span></div>
              {(selectedJob.error || selectedJob.error_message) && (
                <div className="p-2 rounded bg-red-50 border border-red-200 text-red-700">{selectedJob.error || selectedJob.error_message}</div>
              )}
              {Array.isArray(selectedJob.log_lines) && selectedJob.log_lines.length > 0 && (
                <pre className="p-2.5 rounded bg-slate-900 text-slate-100 font-mono text-[11px] max-h-44 overflow-y-auto whitespace-pre-wrap">
                  {selectedJob.log_lines.join('\n')}
                </pre>
              )}
            </div>
          </div>
        </div>
      )}
    </motion.div>
  )
}
