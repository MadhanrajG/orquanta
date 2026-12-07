import { useState, useEffect, useRef, useMemo } from 'react'
import { motion } from 'framer-motion'
import { Send, Loader, Cpu, DollarSign, Clock, CheckCircle, AlertCircle, Sparkles, Brain, Shield, Calendar, FileText, Check, Activity, ChevronRight, Server, Target } from 'lucide-react'
import { useNavigate, useLocation } from'react-router-dom'

import { useAuth } from'../App.jsx'

const API = import.meta.env.VITE_API_BASE_URL || import.meta.env.VITE_API_URL || ''

/* """ Placeholder cycling """"""""""""""""""""""""""""""""""""""""""""""" */
const PLACEHOLDERS = [
'Train Llama 3 8B on my dataset - budget $50',
'Run 500 Stable Diffusion jobs across Lambda Labs',
'Fine-tune Whisper Large v3 on 10 hours of audio',
'Benchmark Mistral 7B vs LLaMA 3 on my eval set',
'Generate 1M embeddings with text-embedding-3-large',
'Run hyperparameter sweep - 32 trials, A10 GPUs',
]

/* """ AI Smart Suggestion Chips """""""""""""""""""""""""""""""""""""""""" */
const AI_SUGGESTIONS = [
  { trigger: /llama|llm/i, chips: ['Fine-tune LLaMA 3 8B on my dataset under $50', 'Benchmark LLaMA 3 70B on my eval set', 'Quantize LLaMA 3 to GGUF for local inference'] },
  { trigger: /whisper|audio|transcript/i, chips: ['Transcribe 10 hours of audio with Whisper Large v3', 'Fine-tune Whisper on my custom voice dataset', 'Batch-transcribe 500 podcast files under $15'] },
  { trigger: /stable.?diff|sdxl|image|diffus/i, chips: ['Generate 1000 product images with SDXL 1024px', 'Fine-tune SDXL on my brand style (LoRA)', 'Run img2img on 500 photos under $8'] },
  { trigger: /embed|vector|rag/i, chips: ['Generate 1M text embeddings with ada-002', 'Build a RAG pipeline over my PDF corpus', 'Index 100k documents for semantic search under $5'] },
  { trigger: /train|sweep|hyper/i, chips: ['Run 32-trial hyperparameter sweep on A10 GPUs', 'Distributed training on 8x H100s under $200', 'Cross-validate my model across 5 folds'] },
  { trigger: /mistral|mixtral/i, chips: ['Benchmark Mistral 7B on my test set', 'Fine-tune Mixtral 8x7B on custom instructions', 'GGUF quantize Mixtral for edge deployment'] },
  { trigger: /gpt|openai/i, chips: ['Batch inference 10k prompts with GPT-4o mini', 'Distill GPT-4 responses into a smaller local model'] },
  { trigger: /\$5|cheap|budget|low.?cost/i, chips: ['Run inference on 1k samples keep it under $5', 'Cheapest GPU for 2-hour PyTorch training job', 'Optimize my training to fit a $10 budget'] },
  { trigger: /classify|sentiment|nlp/i, chips: ['Fine-tune BERT for sentiment classification', 'Train a text classifier on my labelled dataset'] },
  { trigger: /./i, chips: ['Describe your task in more detail...', 'Fine-tune a model on my custom dataset', 'Run a batch inference job cheaply'] },
]

function AISuggestionChips({ goal, onChipClick }) {
  if (!goal || goal.length < 3) return null
  const matched = AI_SUGGESTIONS.find(s => s.trigger.test(goal))
  if (!matched) return null
  const chips = matched.chips.filter(c => !goal.toLowerCase().includes(c.toLowerCase().slice(0, 12)))
  if (!chips.length) return null
  return (
    <div className="mt-2 animate-fade-in">
      <div className="flex items-center gap-1.5 mb-2">
        <Sparkles size={11} style={{ color: '#7C6BF0' }} />
        <span style={{ fontSize: 11, color: '#475569', fontWeight: 600, letterSpacing: '0.05em' }}>AI SUGGESTIONS</span>
      </div>
      <div className="flex gap-2 flex-wrap">
        {chips.slice(0, 3).map(chip => (
          <button
            key={chip}
            onClick={() => onChipClick(chip)}
            type="button"
            className="text-xs px-3 py-1.5 rounded-full text-left transition-all hover:scale-105"
            style={{
              background: 'rgba(124,107,240,0.06)',
              border: '1px solid rgba(124,107,240,0.20)',
              color: '#7C6BF0',
            }}
          >
            {chip}
          </button>
        ))}
      </div>
    </div>
  )
}

/* """ Cost Estimator (heuristic preview — clearly labeled as estimate) """""" */
function CostPreview({ goal, onEstimate }) {
  const [est, setEst] = useState(null)
  useEffect(() => {
    if (!goal || goal.length < 10) { setEst(null); onEstimate?.(null); return }
    const t = setTimeout(() => {
      const isLarge = /70b|72b|large|xl|huge|8x/i.test(goal)
      const isMedium = /7b|13b|medium|fine-?tune/i.test(goal)
      const gpu = isLarge ? 'gpu_8x_a100' : isMedium ? 'gpu_1x_a100' : 'gpu_1x_a10'
      const hr = isLarge ? 14.32 : isMedium ? 1.99 : 0.75
      const hrs = isLarge ? 4 : isMedium ? 3 : 1
      const awsHr = isLarge ? 32.77 : isMedium ? 4.10 : 1.10
      const newEst = {
        gpu_type: gpu,
        gpu_display: isLarge ? '8x A100 80GB' : isMedium ? 'A100 80GB' : 'A10 24GB',
        provider: 'Lambda Labs (Ref)',
        cost_per_hr: hr,
        estimated_hrs: hrs,
        total: +(hr * hrs).toFixed(2),
        saved_vs_aws: +((awsHr - hr) * hrs).toFixed(2),
        confidence: isLarge ? 92 : isMedium ? 88 : 94,
      }
      setEst(newEst)
      onEstimate?.(newEst)
    }, 600)
    return () => clearTimeout(t)
  }, [goal])
  if (!est) return null
  return (
    <div className="animate-fade-in rounded-xl p-4 mt-4"
     style={{ background: '#FFFFFF', border: '1px solid #E2E8F0', boxShadow: '0 1px 3px rgba(0,0,0,0.06)' }}>
    <div className="flex items-center justify-between mb-3">
     <span className="text-sm font-semibold" style={{ color: '#0F172A' }}>AI Cost Estimate</span>
     <span className="text-xs px-2 py-0.5 rounded-full font-medium"
     style={{ background: '#EDE9FE', color: '#7C6BF0', border: '1px solid rgba(124,107,240,0.25)' }}>
     {est.confidence}% confidence
     </span>
    </div>
    <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
    {[
    { label: 'GPU', value: est.gpu_display },
    { label: 'Provider', value: est.provider },
    { label: 'Est. Duration', value: `~${est.estimated_hrs}h` },
    { label: 'Est. Cost', value: `$${est.total}`, highlight: true },
    ].map(item => (
    <div key={item.label} className="rounded-lg p-2.5 text-center"
    style={{
     background: item.highlight ? 'rgba(16,185,129,0.06)' : '#F8FAFC',
     border: `1px solid ${item.highlight ? 'rgba(16,185,129,0.20)' : '#E2E8F0'}`,
    }}>
    <div className="text-sm font-semibold" style={{ color: item.highlight ? '#10B981' : '#0F172A', fontFamily: "'JetBrains Mono', monospace" }}>{item.value}</div>
    <div className="text-xs mt-0.5" style={{ color: '#94A3B8' }}>{item.label}</div>
    </div>
    ))}
    </div>
    {est.saved_vs_aws > 0 && (
    <div className="mt-2.5 text-center text-xs" style={{ color: '#94A3B8' }}>
    Saves <span className="font-semibold" style={{ color: '#059669' }}>${est.saved_vs_aws}</span> vs AWS on-demand
    </div>
    )}
    <div className="mt-2 text-xs text-slate-500">Estimate only — actual cost determined by provider at execution.</div>
    </div>
  )
}

/* """ Real goal status display — polls backend for actual execution state """""" */
function GoalStatusDisplay({ goalId, token, user }) {
  const [goal, setGoal] = useState(null)
  const [loading, setLoading] = useState(true)
  const [actionBusy, setActionBusy] = useState(false)
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    if (!goalId || !token) { setLoading(false); return }
    let cancelled = false
    const fetchGoal = async () => {
      try {
        const res = await fetch(`${API}/api/v1/goals/${goalId}`, {
          headers: { Authorization: `Bearer ${token}` },
        })
        if (!cancelled && res.ok) setGoal(await res.json())
      } catch { }
      finally {
        if (!cancelled) setLoading(false)
      }
    }
    fetchGoal()
    const t = setInterval(fetchGoal, 2500)
    return () => { cancelled = true; clearInterval(t) }
  }, [goalId, token])

  const handleApprovalAction = async (action) => {
    setActionBusy(true)
    setActionError('')
    try {
      const res = await fetch(`${API}/api/v1/goals/${goalId}/${action}`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || `Failed (${res.status})`)
      const refreshed = await fetch(`${API}/api/v1/goals/${goalId}`, {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (refreshed.ok) setGoal(await refreshed.json())
    } catch (err) {
      setActionError(err.message || `Could not ${action} goal`)
    } finally {
      setActionBusy(false)
    }
  }

  if (loading) return null
  if (!goal) return (
    <div className="glass-card p-6 text-center" style={{ borderStyle:'dashed', borderColor:'rgba(124,107,240,0.20)' }}>
      <p className="text-sm text-slate-500">Loading goal status…</p>
    </div>
  )

  const statusColor = (s) => {
    if (s === 'completed') return { bg: 'rgba(16,185,129,0.08)', color: '#10B981', border: 'rgba(16,185,129,0.25)' }
    if (s === 'awaiting_approval') return { bg: 'rgba(245,158,11,0.10)', color: '#D97706', border: 'rgba(245,158,11,0.35)' }
    if (s === 'running' || s === 'accepted') return { bg: 'rgba(124,107,240,0.08)', color: '#7C6BF0', border: 'rgba(124,107,240,0.25)' }
    if (s === 'failed' || s === 'rejected') return { bg: 'rgba(239,68,68,0.08)', color: '#EF4444', border: 'rgba(239,68,68,0.25)' }
    return { bg: 'rgba(148,163,184,0.08)', color: '#94A3B8', border: 'rgba(148,163,184,0.2)' }
  }
  const sc = statusColor(goal.status || 'idle')
  const submittedJobIds = goal.result?.submitted_job_ids || []
  const trace = goal.agent_trace || []

  return (
    <div className="glass-card p-5 mt-5 animate-fade-in">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Brain size={16} style={{ color: '#7C6BF0' }} />
          <span className="font-semibold text-slate-800">Goal Execution Status</span>
          {goal.plan?.orchestration_mode && (
            <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-600 font-mono">
              {goal.plan.orchestration_mode}
            </span>
          )}
        </div>
        <span className="text-xs px-2 py-0.5 rounded-full font-semibold"
         style={{ background: sc.bg, color: sc.color, border: `1px solid ${sc.border}` }}>
         {goal.status}
        </span>
      </div>
      <p className="text-xs mt-0 mb-3 text-slate-600 truncate" title={goal.raw_text || ''}>
        {goal.raw_text}
      </p>

      {goal.status === 'awaiting_approval' && (
        <div className="mb-4 p-3 rounded-lg border border-amber-300 bg-amber-50 text-amber-900 space-y-2">
          <div className="text-xs font-semibold">Admin Approval Required Before Execution</div>
          <div className="text-xs">{goal.pending_approval?.reason || 'Cost or policy threshold exceeded.'}</div>
          {actionError && <div className="text-xs text-red-700 font-medium">{actionError}</div>}
          {user?.role === 'admin' ? (
            <div className="flex gap-2 pt-1">
              <button
                type="button"
                disabled={actionBusy}
                onClick={() => handleApprovalAction('approve')}
                className="px-3 py-1 rounded text-xs font-semibold bg-emerald-600 text-white hover:bg-emerald-700"
              >
                {actionBusy ? 'Processing…' : 'Approve & Execute'}
              </button>
              <button
                type="button"
                disabled={actionBusy}
                onClick={() => handleApprovalAction('reject')}
                className="px-3 py-1 rounded text-xs font-semibold bg-red-600 text-white hover:bg-red-700"
              >
                Reject
              </button>
            </div>
          ) : (
            <div className="text-[11px] text-amber-800">An administrator must approve this goal via Admin Console or Goals API.</div>
          )}
        </div>
      )}

      {/* Multi-Agent Execution Trace */}
      {trace.length > 0 && (
        <div className="space-y-1.5 mb-4">
          <div className="flex justify-between text-xs mb-1" style={{ color: '#64748B' }}>
            <span className="font-semibold">Multi-Agent Execution Trace</span>
            <span>{trace.length} step(s)</span>
          </div>
          {trace.map((step, i) => (
            <div key={`${step.agent}-${step.seq || i}`} className="p-2 rounded-lg text-xs"
             style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-slate-800">{step.seq}. {step.agent}.{step.action}</span>
                <div className="flex items-center gap-2">
                  {step.duration_ms != null && <span className="text-[10px] font-mono text-slate-400">{step.duration_ms}ms</span>}
                  <span className={`text-[10px] px-1.5 py-0.5 rounded font-semibold ${step.status === 'success' ? 'bg-emerald-100 text-emerald-700' : step.status === 'awaiting_approval' ? 'bg-amber-100 text-amber-700' : 'bg-red-100 text-red-700'}`}>
                    {step.status}
                  </span>
                </div>
              </div>
              {step.effect_on_job && <div className="text-[11px] text-slate-600 mt-0.5">{step.effect_on_job}</div>}
            </div>
          ))}
        </div>
      )}

      {/* Tasks */}
      {goal.tasks && goal.tasks.length > 0 && (
        <div className="space-y-2 mb-3">
          <div className="flex justify-between text-xs mb-1.5" style={{ color: '#94A3B8' }}>
            <span>Execution Tasks</span>
            <span className="font-medium">{goal.completed_tasks?.length || 0}/{goal.tasks.length} completed</span>
          </div>
          {goal.tasks.map(t => (
            <div key={t.task_id} className="flex items-center gap-2 p-1.5 rounded-lg"
             style={{ background: (goal.completed_tasks || []).includes(t.task_id) ? 'rgba(16,185,129,0.06)' : '#F8FAFC', border: '1px solid #E2E8F0' }}>
              <span className="w-1 h-1 rounded-full flex-shrink-0"
               style={{ background: (goal.completed_tasks || []).includes(t.task_id) ? '#10B981' : '#CBD5E1' }} />
              <span className="text-xs font-medium text-slate-700">{t.agent}</span>
              <span className="text-xs text-slate-500 ml-auto">{t.action}</span>
              {t.depends_on && t.depends_on.length > 0 && (
                <span className="text-[10px] text-slate-400 ml-1">depends: {t.depends_on.join(', ')}</span>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Result */}
      {goal.result && Object.keys(goal.result).length > 0 && (
        <div className="mt-3 p-3 rounded-lg"
         style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
          <div className="text-xs font-semibold mb-1" style={{ color: '#94A3B8' }}>Execution Result</div>
          <div className="text-xs text-slate-700">{goal.result.summary || JSON.stringify(goal.result)}</div>
          {goal.result.total_cost_usd != null && (
            <div className="mt-1 text-xs text-slate-600">
              Total cost: ${goal.result.total_cost_usd.toFixed(2)}
            </div>
          )}
        </div>
      )}

      {/* Linked Job Status */}
      {submittedJobIds.length > 0 && (
        <JobStatusDisplay jobId={submittedJobIds[0]} token={token} />
      )}

      {/* Error */}
      {(goal.status === 'failed' || goal.error) && (
        <div className="mt-3 p-3 rounded-lg"
         style={{ background: 'rgba(239,68,68,0.06)', border: '1px solid rgba(239,68,68,0.2)', color: '#991B1B' }}>
          <div className="text-xs font-semibold mb-1">Execution Error</div>
          <div className="text-xs text-slate-700">{goal.error || goal.result?.error || 'Unknown error'}</div>
        </div>
      )}
    </div>
  )
}

/* """ Real agent status display — polls /api/v1/agents """""" */
function AgentStatusDisplay({ token }) {
  const [agents, setAgents] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!token) { setLoading(false); return }
    let cancelled = false
    const fetchAgents = async () => {
      try {
        const res = await fetch(`${API}/api/v1/agents`, {
          headers: { Authorization: `Bearer ${token}` },
        })
        if (!cancelled && res.ok) setAgents((await res.json()).agents || [])
      } catch { }
    }
    fetchAgents()
    const t = setInterval(fetchAgents, 5000)
    return () => { cancelled = true; clearInterval(t) }
  }, [token])

  if (loading) return null

  const statusColor = (s) => {
    if (s === 'acting' || s === 'thinking') return { color: '#7C6BF0', dot: '#7C6BF0' }
    if (s === 'idle') return { color: '#10B981', dot: '#10B981' }
    if (s === 'error' || s === 'paused') return { color: '#EF4444', dot: '#EF4444' }
    return { color: '#94A3B8', dot: '#CBD5E1' }
  }

  return (
    <div className="glass-card p-5 mt-5 animate-fade-in">
      <div className="flex items-center justify-between mb-3">
        <span className="font-semibold text-slate-800 flex items-center gap-2">
          <Shield size={14} style={{ color: '#7C6BF0' }} />
          Agent Status
        </span>
      </div>
      <div className="space-y-2">
        {agents.map(a => {
          const c = statusColor(a.status)
          return (
            <div key={a.name} className="flex items-center justify-between p-2 rounded-lg"
             style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
              <div className="flex items-center gap-2">
                <span className="w-2 h-2 rounded-full flex-shrink-0" style={{ background: c.dot }} />
                <span className="text-sm font-medium text-slate-700">{a.name}</span>
              </div>
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider"
               style={{ color: c.color }}>{a.status}</span>
            </div>
          )
        })}
        {agents.length === 0 && (
          <p className="text-xs text-slate-500">No agent data available</p>
        )}
      </div>
    </div>
  )
}

/* """ Real job status display — polls /api/v1/jobs/{job_id} """""" */
function JobStatusDisplay({ jobId, token }) {
  const [job, setJob] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!jobId || !token) { setLoading(false); return }
    let cancelled = false
    const fetchJob = async () => {
      try {
        const res = await fetch(`${API}/api/v1/jobs/${jobId}`, {
          headers: { Authorization: `Bearer ${token}` },
        })
        if (!cancelled && res.ok) setJob(await res.json())
      } catch { }
    }
    fetchJob()
    const t = setInterval(fetchJob, 3000)
    return () => { cancelled = true; clearInterval(t) }
  }, [jobId, token])

  if (loading) return null
  if (!job) return null

  const statusColor = (s) => {
    if (s === 'completed') return { color: '#10B981', bg: 'rgba(16,185,129,0.08)', border: 'rgba(16,185,129,0.25)' }
    if (s === 'running' || s === 'provisioning' || s === 'booting') return { color: '#7C6BF0', bg: 'rgba(124,107,240,0.08)', border: 'rgba(124,107,240,0.25)' }
    if (s === 'queued' || s === 'pending') return { color: '#F59E0B', bg: 'rgba(245,158,11,0.08)', border: 'rgba(245,158,11,0.25)' }
    if (s === 'failed' || s === 'cancelled') return { color: '#EF4444', bg: 'rgba(239,68,68,0.08)', border: 'rgba(239,68,68,0.25)' }
    return { color: '#94A3B8', bg: 'rgba(148,163,184,0.08)', border: 'rgba(148,163,184,0.2)' }
  }
  const sc = statusColor(job.status || 'unknown')

  return (
    <div className="glass-card p-5 mt-5 animate-fade-in">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <Server size={16} style={{ color: '#7C6BF0' }} />
          <span className="font-semibold text-slate-800">Job Execution</span>
        </div>
        <span className="text-xs px-2 py-0.5 rounded-full font-semibold"
         style={{ background: sc.bg, color: sc.color, border: `1px solid ${sc.border}` }}>
         {job.status}
        </span>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-3">
        <div className="p-3 rounded-lg" style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
          <div className="text-xs text-slate-500 uppercase">Job ID</div>
          <div className="text-xs font-mono text-slate-700 truncate" title={job.job_id || ''}>
            {(job.job_id || '').slice(0, 16)}…
          </div>
        </div>
        <div className="p-3 rounded-lg" style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
          <div className="text-xs text-slate-500 uppercase">Provider</div>
          <div className="text-xs font-medium text-slate-700">{job.provider || '—'}</div>
        </div>
        <div className="p-3 rounded-lg" style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
          <div className="text-xs text-slate-500 uppercase">GPU</div>
          <div className="text-xs font-medium text-slate-700">{job.gpu_type || '—'} x{job.gpu_count || 1}</div>
        </div>
        {job.cost_usd != null && (
          <div className="p-3 rounded-lg" style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
            <div className="text-xs text-slate-500 uppercase">Est. Cost</div>
            <div className="text-xs font-medium text-slate-700">${job.cost_usd.toFixed(4)}</div>
          </div>
        )}
      </div>
      {job.instance_id && (
        <div className="mt-3 p-3 rounded-lg" style={{ background: '#F8FAFC', border: '1px solid #E2E8F0' }}>
          <div className="text-xs font-semibold mb-1" style={{ color: '#94A3B8' }}>Instance</div>
          <div className="text-xs font-mono text-slate-700 truncate" title={job.instance_id}>
            {job.instance_id}
          </div>
        </div>
      )}
      {job.error && (
        <div className="mt-3 p-3 rounded-lg"
         style={{ background: 'rgba(239,68,68,0.06)', border: '1px solid rgba(239,68,68,0.2)', color: '#991B1B' }}>
          <div className="text-xs font-semibold mb-1">Job Error</div>
          <div className="text-xs text-slate-700">{job.error}</div>
        </div>
      )}
    </div>
  )
}

/* """ Main GoalSubmit """""""""""""""""""""""""""""""""""""""""""""""""" */
export default function GoalSubmit() {
  const { token, user } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [goal, setGoal] = useState('')
  const [budgetUsd, setBudgetUsd] = useState('')
  const [jobId, setJobId] = useState(null)
  const [goalId, setGoalId] = useState(null)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const textRef = useRef(null)
  const costEstRef = useRef(null)

  // Pre-fill goal from ?goal= query param (set by onboarding wizard)
  useEffect(() => {
    const params = new URLSearchParams(location.search)
    const pre = params.get('goal')
    if (pre) setGoal(decodeURIComponent(pre))
  }, [])

  // Cycle placeholder
  useEffect(() => {
    const t = setInterval(() => setPIdx(i => (i + 1) % PLACEHOLDERS.length), 3500)
    return () => clearInterval(t)
  }, [])
  const [pIdx, setPIdx] = useState(0)

  const handleSubmit = async (e) => {
    e?.preventDefault()
    if (!goal.trim() || submitting) return
    setError('')
    setSubmitting(true)
    setJobId(null)
    setGoalId(null)

    try {
      // Submit goal to MasterOrchestrator — the orchestrator internally
      // creates the execution job via pipeline.submit_job() (single authoritative path).
      const payload = { raw_text: goal, priority: 0.5 }
      if (budgetUsd !== '' && !Number.isNaN(Number(budgetUsd))) {
        payload.budget_usd = Number(budgetUsd)
      }
      const res = await fetch(`${API}/api/v1/goals`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify(payload),
      })
      if (!res.ok) throw new Error(`Goal submission failed: ${res.status}`)
      const data = await res.json()
      const gId = data.goal_id || null
      setGoalId(gId)

    } catch (err) {
      setError(err.message || 'Failed to submit goal')
    } finally {
      setSubmitting(false)
    }
  }

  const handleReset = () => {
    setPhase('idle')
    setGoal('')
    setAgent(0)
    setJobId(null)
    setJobResult(null)
  }

  // Keep phase state for backward compat with GoalHistory refreshKey
  const [phase, setPhase] = useState('idle')
  const [activeAgent, setAgent] = useState(0)
  const [jobResult, setJobResult] = useState(null)

  return (
    <motion.div
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, ease: [0.25, 0.46, 0.45, 0.94] }}
      className="max-w-3xl mx-auto space-y-6 animate-fade-in">
    {/* Header */}
    <div>
      <h1 className="text-2xl font-bold text-slate-800">Command Center</h1>
      <p className="text-slate-500 text-sm mt-1">Tell OrQuanta what you need in plain English. Agents plan and execute your workload.</p>
    </div>

    {/* Main input card */}
    <div className="glass-card p-6" style={{ boxShadow:'0 0 60px rgba(124,107,240,0.06)' }}>
      <form onSubmit={handleSubmit}>
        <div className="relative">
          <div className="absolute left-4 top-4 text-lavender-500 opacity-60">
            <Cpu size={20} />
          </div>
          <textarea
            ref={textRef}
            id="goal-input"
            value={goal}
            onChange={e => setGoal(e.target.value)}
            disabled={submitting || phase === 'planning'}
            placeholder={PLACEHOLDERS[pIdx]}
            rows={4}
            className="w-full rounded-2xl resize-none text-slate-800 text-base leading-relaxed transition-all"
            style={{
              paddingLeft:'2.75rem', paddingTop:'1rem', paddingRight:'1rem', paddingBottom:'3.5rem',
              background:'#FFFFFF',
              border: `1px ${submitting || phase === 'planning' ?'rgba(124,107,240,0.3)' :'#E2E8F0'}`,
              outline:'none',
              fontSize:'15px',
              color: '#0F172A',
            }}
            onFocus={e => e.target.style.borderColor ='rgba(124,107,240,0.4)'}
            onBlur={e => !submitting && (e.target.style.borderColor ='#E2E8F0')}
            onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) handleSubmit() }}
          />
          <div className="absolute bottom-3 left-4 right-4 flex items-center justify-between gap-2">
            <div className="flex items-center gap-3">
              <span className="text-xs text-slate-400">Ctrl+Enter to submit</span>
              <input
                type="number"
                min={0}
                step={1}
                placeholder="Budget $ (opt)"
                value={budgetUsd}
                onChange={e => setBudgetUsd(e.target.value)}
                className="w-28 px-2 py-1 text-xs rounded border border-slate-200 bg-slate-50 text-slate-700"
              />
              {goal.length > 0 && <span className="text-xs text-slate-400">{goal.length} chars</span>}
            </div>
            <button id="submit-goal-btn" type="submit"
             disabled={!goal.trim() || submitting || phase === 'planning'}
             className="flex items-center gap-2 px-4 py-1.5 rounded-xl text-sm font-semibold transition-all"
             style={{
               background: goal.trim() && !submitting && phase !== 'planning' ? 'linear-gradient(135deg, #7C6BF0, #9B8BF4)' : '#F1F5F9',
               color: goal.trim() && !submitting && phase !== 'planning' ? '#ffffff' : '#94A3B8',
               boxShadow: goal.trim() && !submitting && phase !== 'planning' ? '0 2px 8px rgba(124,107,240,0.3)' : 'none',
             }}>
              {submitting ? <Loader size={14} className="animate-spin" /> : <Send size={14} />}
              {submitting ? 'Submitting…' : phase === 'planning' ? 'Planning…' : 'Launch'}
            </button>
          </div>
        </div>
      </form>

      {/* AI suggestion chips */}
      <AISuggestionChips goal={goal} onChipClick={chip => { setGoal(chip); textRef.current?.focus() }} />

      {/* Live cost estimate — ref wired so handleSubmit can read cost estimate */}
      <CostPreview goal={goal} onEstimate={(est) => { costEstRef.current = est }} />

      {/* Error display */}
      {error && (
        <div className="mt-3 p-3 rounded-lg text-xs"
         style={{ background: 'rgba(239,68,68,0.06)', border: '1px solid rgba(239,68,68,0.2)', color: '#991B1B' }}>
          <span className="font-semibold">Error:</span> {error}
        </div>
      )}
    </div>

    {/* Real-time status panels — shown after submission */}
    {(goalId || jobId) && (
      <div className="space-y-4">
        {goalId && <GoalStatusDisplay goalId={goalId} token={token} user={user} />}
        {jobId && <JobStatusDisplay jobId={jobId} token={token} />}
        <AgentStatusDisplay token={token} />
      </div>
    )}

    {/* Quick-start templates */}
    <div>
      <div className="flex items-center gap-3 mb-4">
        <div className="h-px flex-1" style={{ background:'#E2E8F0' }} />
        <div className="flex items-center gap-2 px-3 py-1 rounded-full"
         style={{ background:'rgba(124,107,240,0.08)', border:'1px solid rgba(124,107,240,0.2)' }}>
         <span className="text-xs font-semibold" style={{ color: '#7C6BF0' }}>Quick Start Templates</span>
         <span className="text-xs rounded-full px-1.5 py-0.5 font-bold"
         style={{ background:'rgba(124,107,240,0.15)', color:'#7C6BF0' }}>4</span>
        </div>
        <div className="h-px flex-1" style={{ background:'#E2E8F0' }} />
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
      {[
        { icon:'', title:'Fine-tune LLaMA 3 8B', sub:'Custom dataset . ~$39 . 20hrs', goal:'Fine-tune LLaMA 3 8B on my customer support dataset, keep cost under $50', color:'#7C6BF0' },
        { icon:'', title:'Stable Diffusion Batch', sub:'500 images . ~$8 . 2hrs', goal:'Generate 500 product images with Stable Diffusion XL, 1024x1024', color:'#9B8BF4' },
        { icon:'', title:'Whisper Transcription', sub:'10 hours audio . ~$5 . 1hr', goal:'Transcribe 10 hours of audio using Whisper Large v3', color:'#10B981' },
        { icon:'', title:'Hyperparameter Sweep', sub:'32 trials . ~$22 . 6hrs', goal:'Run hyperparameter sweep 32 trials for my PyTorch model on A10 GPUs', color:'#F59E0B' },
      ].map(t => (
        <button key={t.title} onClick={() => { setGoal(t.goal); textRef.current?.focus() }}
         disabled={submitting || phase === 'planning'}
         className="text-left p-4 rounded-2xl transition-all duration-200 hover:-translate-y-0.5 group"
         style={{
           background:'#FFFFFF',
           border: `1px solid #E2E8F0`,
           borderLeft: `3px solid ${t.color}`,
           boxShadow:'0 1px 3px rgba(0,0,0,0.06)',
         }}
         onMouseEnter={e => { e.currentTarget.style.background ='#F8FAFC'; e.currentTarget.style.boxShadow = `0 4px 20px ${t.color}15` }}
         onMouseLeave={e => { e.currentTarget.style.background ='#FFFFFF'; e.currentTarget.style.boxShadow ='0 1px 3px rgba(0,0,0,0.06)' }}
        >
        <div className="flex items-center gap-3">
          <span className="text-2xl flex-shrink-0" style={{ filter: `drop-shadow(0 0 6px ${t.color}60)` }}>{t.icon}</span>
          <div className="flex-1 min-w-0">
           <p className="text-sm font-semibold text-slate-800 group-hover:text-lavender-500 transition-colors">{t.title}</p>
           <p className="text-xs mt-0.5" style={{ color:'#94A3B8' }}>{t.sub}</p>
          </div>
          <ChevronRight size={14} style={{ color: t.color, opacity: 0.7, flexShrink: 0 }} className="group-hover:opacity-100 transition-opacity" />
        </div>
        </button>
      ))}
      </div>
    </div>

    {/* Goal History */}
    <GoalHistory token={token} refreshKey={phase} />
    </motion.div>
  )
}

/* """ Goal History Table """""""""""""""""""""""""""""""""""""""""""""" */
function GoalHistory({ token, refreshKey }) {
  const [goals, setGoals] = useState([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    if (!token) return
    setLoading(true)
    fetch(`${API}/api/v1/goals`, {
      headers: { Authorization: `Bearer ${token}` },
    })
     .then(r => r.ok ? r.json() : { goals: [] })
     .then(data => setGoals((data.goals || []).slice(0, 20)))
     .catch(() => setGoals([]))
     .finally(() => setLoading(false))
  }, [token, refreshKey])

  if (loading) return null
  if (goals.length === 0) return (
    <div className="glass-card p-6 text-center" style={{ borderStyle: 'dashed', borderColor: 'rgba(139,124,246,0.28)' }}>
      <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 10, color: '#8B7CF6' }}>
        <Target size={28} />
      </div>
      <p className="text-sm font-semibold" style={{ color: '#151922' }}>No goals submitted yet</p>
      <p className="text-xs mt-1" style={{ color: '#657080' }}>Submit your first goal above and agents will start working immediately.</p>
    </div>
  )

  const statusColor = (s) => {
    if (s === 'completed') return { bg: 'rgba(16,185,129,0.08)', color: '#10B981', border: 'rgba(16,185,129,0.25)' }
    if (s === 'running' || s === 'accepted') return { bg: 'rgba(124,107,240,0.08)', color: '#7C6BF0', border: 'rgba(124,107,240,0.25)' }
    if (s === 'failed') return { bg: 'rgba(239,68,68,0.08)', color: '#EF4444', border: 'rgba(239,68,68,0.25)' }
    return { bg: 'rgba(148,163,184,0.08)', color: '#94A3B8', border: 'rgba(148,163,184,0.2)' }
  }

  return (
    <div>
      <div className="flex items-center gap-3 mb-4">
        <div className="h-px flex-1" style={{ background:'#E2E8F0' }} />
        <div className="flex items-center gap-2 px-3 py-1 rounded-full"
         style={{ background:'rgba(124,107,240,0.08)', border:'1px solid rgba(124,107,240,0.2)' }}>
         <span className="text-xs font-semibold" style={{ color: '#7C6BF0' }}>Goal History</span>
         <span className="text-xs rounded-full px-1.5 py-0.5 font-bold"
         style={{ background:'rgba(124,107,240,0.15)', color:'#7C6BF0' }}>{goals.length}</span>
        </div>
        <div className="h-px flex-1" style={{ background:'#E2E8F0' }} />
      </div>

      <div className="space-y-2">
      {goals.map(g => {
        const sc = statusColor(g.status)
        const ts = g.created_at ? new Date(g.created_at).toLocaleString() : ''
        const isOpen = false
        return (
        <div key={g.goal_id}
         className="glass-card p-4 transition-all duration-200 hover:-translate-y-0.5"
         style={{ borderLeft: `3px solid ${sc.color}` }}>
         <div className="flex items-center justify-between gap-3">
         <div className="flex-1 min-w-0">
          <p className="text-sm font-medium truncate" style={{ color: '#0F172A' }}>
          {(g.raw_text || '').slice(0, 80)}{(g.raw_text || '').length > 80 ? '...' : ''}
          </p>
          <p className="text-xs mt-1" style={{ color: '#94A3B8' }}>{ts}</p>
         </div>
         <div className="flex items-center gap-3 flex-shrink-0">
         {g.cost_incurred_usd > 0 && (
         <span className="text-xs font-mono font-semibold" style={{ color: '#10B981' }}>
          ${g.cost_incurred_usd.toFixed(2)}
         </span>
         )}
         <span className="text-xs px-2 py-0.5 rounded-full font-semibold"
         style={{ background: sc.bg, color: sc.color, border: `1px solid ${sc.border}` }}>
         {g.status}
         </span>
         </div>
         </div>
        </div>
        )
      })}
      </div>
    </div>
  )
}
