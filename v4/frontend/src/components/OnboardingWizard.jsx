import { useState } from 'react'
import { motion } from 'framer-motion'
import { useNavigate } from 'react-router-dom'
import {
  Cpu, Zap, DollarSign, Shield, ArrowRight, ArrowLeft,
  Check, X, Sparkles, Target, Server, BarChart2
} from 'lucide-react'
import OrQuantaLogo from './OrQuantaLogo.jsx'

const GOAL_TEMPLATES = [
  {
    id: 'llama',
    Icon: Sparkles,
    title: 'Fine-tune Llama 3',
    desc: 'Custom dataset, capped spend',
    goal: 'Fine-tune Llama 3 8B on my custom dataset using A100 GPUs, keep cost under $50',
  },
  {
    id: 'whisper',
    Icon: Server,
    title: 'Batch Transcription',
    desc: 'Whisper Large v3 workload',
    goal: 'Transcribe 10 hours of audio files using Whisper Large v3, optimize for cost',
  },
  {
    id: 'sdxl',
    Icon: Cpu,
    title: 'Image Generation',
    desc: 'SDXL batch pipeline',
    goal: 'Generate product images at 1024px using SDXL within a $15 budget',
  },
  {
    id: 'embeddings',
    Icon: Target,
    title: 'Embedding Pipeline',
    desc: 'Vector embeddings at scale',
    goal: 'Generate text embeddings for semantic search using cost-optimized GPU instances',
  },
  {
    id: 'sweep',
    Icon: BarChart2,
    title: 'Hyperparameter Sweep',
    desc: 'Parallel evaluation trials',
    goal: 'Run a hyperparameter sweep across multi-provider GPU nodes within budget limits',
  },
  {
    id: 'custom',
    Icon: Zap,
    title: 'Custom Goal',
    desc: 'Describe your own task',
    goal: '',
  },
]

const STEPS = ['Welcome', 'First Goal', 'Budget']

function ProgressDots({ step }) {
  return (
    <div style={{ display: 'flex', gap: 8, justifyContent: 'center', marginBottom: 24 }}>
      {STEPS.map((label, i) => (
        <div
          key={label}
          style={{
            width: i <= step ? 28 : 8,
            height: 8,
            borderRadius: 99,
            transition: 'all 0.25s ease',
            background: i <= step
              ? 'linear-gradient(90deg, #8B7CF6, #7665E8)'
              : '#E4E7EC',
          }}
        />
      ))}
    </div>
  )
}

function Step1Welcome({ onNext, onSkip }) {
  const VALUE_PROPS = [
    { icon: DollarSign, color: '#159B65', title: 'Multi-provider comparison', desc: 'Compare live and reference rates across configured GPU adapters' },
    { icon: Zap, color: '#5B4AD1', title: 'Autonomous orchestration', desc: 'Scheduler, Cost Optimizer, Healing & Audit agent loops' },
    { icon: BarChart2, color: '#8B7CF6', title: 'Natural language goals', desc: 'Describe your workload objective and let agents build the plan' },
    { icon: Shield, color: '#159B65', title: 'Safety Governor & audit', desc: 'Enforced daily spend limits and tenant-scoped audit trail' },
  ]

  return (
    <div>
      <div style={{ textAlign: 'center', marginBottom: 24 }}>
        <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
          <OrQuantaLogo variant="emblem" size={56} />
        </div>
        <h2 style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.45rem', fontWeight: 700, color: '#151922', marginBottom: 8 }}>
          Welcome to OrQuanta
        </h2>
        <p style={{ color: '#657080', fontSize: 13.5, lineHeight: 1.6, maxWidth: 380, margin: '0 auto' }}>
          Submit GPU goals in plain English — autonomous agents evaluate providers, schedule workloads, and log every action.
        </p>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 24 }}>
        {VALUE_PROPS.map(({ icon: Icon, color, title, desc }) => (
          <div
            key={title}
            style={{
              background: '#F7F8FA',
              border: '1px solid #E4E7EC',
              borderRadius: 12,
              padding: '13px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 5 }}>
              <Icon size={15} color={color} />
              <span style={{ fontSize: 12.5, fontWeight: 600, color: '#151922' }}>{title}</span>
            </div>
            <p style={{ fontSize: 11.5, color: '#657080', lineHeight: 1.5, margin: 0 }}>{desc}</p>
          </div>
        ))}
      </div>

      <button
        type="button"
        onClick={onNext}
        className="oq-btn oq-btn-primary oq-btn-lg oq-btn-block"
      >
        Get Started <ArrowRight size={16} />
      </button>
      <button
        type="button"
        onClick={onSkip}
        style={{
          width: '100%',
          marginTop: 10,
          background: 'none',
          border: 'none',
          color: '#657080',
          fontSize: 13,
          fontWeight: 500,
          cursor: 'pointer',
          padding: '6px 0',
        }}
      >
        Skip for now
      </button>
    </div>
  )
}

function Step2Goal({ onNext, onBack }) {
  const [selected, setSelected] = useState(null)
  const [customText, setCustomText] = useState('')

  const handleNext = () => {
    if (!selected) return
    const goal = selected.id === 'custom' ? customText.trim() : selected.goal
    if (!goal || goal.length < 10) return
    onNext(goal)
  }

  const isReady = selected && (selected.id !== 'custom' || customText.trim().length >= 10)

  return (
    <div>
      <div style={{ textAlign: 'center', marginBottom: 20 }}>
        <h2 style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.35rem', fontWeight: 700, color: '#151922', marginBottom: 6 }}>
          What do you want to run?
        </h2>
        <p style={{ color: '#657080', fontSize: 13 }}>
          Choose a template or enter a custom objective
        </p>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, marginBottom: 16 }}>
        {GOAL_TEMPLATES.map((t) => {
          const Icon = t.Icon
          const isSel = selected?.id === t.id
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setSelected(t)}
              style={{
                background: isSel ? '#F1EDFF' : '#F7F8FA',
                border: isSel ? '1px solid #8B7CF6' : '1px solid #E4E7EC',
                borderRadius: 11,
                padding: '12px',
                cursor: 'pointer',
                textAlign: 'left',
                transition: 'all 0.15s ease',
                position: 'relative',
              }}
            >
              {isSel && (
                <div
                  style={{
                    position: 'absolute',
                    top: 8,
                    right: 8,
                    width: 18,
                    height: 18,
                    borderRadius: '50%',
                    background: '#8B7CF6',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  <Check size={11} color="#FFFFFF" />
                </div>
              )}
              <div style={{ marginBottom: 6, color: isSel ? '#5B4AD1' : '#657080' }}>
                <Icon size={17} />
              </div>
              <div style={{ fontSize: 13, fontWeight: 600, color: '#151922', marginBottom: 2 }}>{t.title}</div>
              <div style={{ fontSize: 11.5, color: '#657080' }}>{t.desc}</div>
            </button>
          )
        })}
      </div>

      {selected?.id === 'custom' && (
        <textarea
          value={customText}
          onChange={(e) => setCustomText(e.target.value)}
          placeholder="Describe your GPU task in plain English... (min 10 chars)"
          autoFocus
          style={{
            width: '100%',
            minHeight: 80,
            padding: '10px 12px',
            background: '#FFFFFF',
            border: '1px solid #CFD5DF',
            borderRadius: 10,
            color: '#151922',
            fontSize: 13,
            resize: 'vertical',
            outline: 'none',
            boxSizing: 'border-box',
            marginBottom: 12,
          }}
        />
      )}

      <div style={{ display: 'flex', gap: 10 }}>
        <button type="button" onClick={onBack} className="oq-btn oq-btn-secondary">
          <ArrowLeft size={15} /> Back
        </button>
        <button type="button" onClick={handleNext} disabled={!isReady} className="oq-btn oq-btn-primary" style={{ flex: 1 }}>
          Continue <ArrowRight size={15} />
        </button>
      </div>
    </div>
  )
}

function Step3Budget({ goal, onFinish, onBack }) {
  const [budget, setBudget] = useState(50)
  const [notify, setNotify] = useState(true)
  const [loading, setLoading] = useState(false)
  const PRESETS = [10, 25, 50, 100, 250]

  const handleFinish = async () => {
    setLoading(true)
    await new Promise((r) => setTimeout(r, 300))
    onFinish(goal, budget, notify)
  }

  return (
    <div>
      <div style={{ textAlign: 'center', marginBottom: 20 }}>
        <h2 style={{ fontFamily: 'var(--oq-font-display)', fontSize: '1.35rem', fontWeight: 700, color: '#151922', marginBottom: 6 }}>
          Set your spending limit
        </h2>
        <p style={{ color: '#657080', fontSize: 13 }}>
          Safety Governor will halt the workload if this budget ceiling is reached
        </p>
      </div>

      <div style={{ marginBottom: 20 }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 4, justifyContent: 'center', marginBottom: 12 }}>
          <span style={{ fontSize: 38, fontWeight: 700, color: '#151922', fontFamily: 'var(--oq-font-mono)' }}>${budget}</span>
          <span style={{ color: '#657080', fontSize: 13.5 }}>max spend</span>
        </div>

        <input
          type="range"
          aria-label="Maximum spend limit in USD"
          min={5}
          max={500}
          step={5}
          value={budget}
          onChange={(e) => setBudget(Number(e.target.value))}
          style={{ width: '100%', accentColor: '#8B7CF6', marginBottom: 12 }}
        />

        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
          {PRESETS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => setBudget(p)}
              style={{
                padding: '5px 14px',
                borderRadius: 99,
                border: '1px solid',
                fontSize: 12,
                fontWeight: 600,
                cursor: 'pointer',
                borderColor: budget === p ? '#8B7CF6' : '#E4E7EC',
                background: budget === p ? '#F1EDFF' : '#FFFFFF',
                color: budget === p ? '#5B4AD1' : '#657080',
              }}
            >
              ${p}
            </button>
          ))}
        </div>
      </div>

      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '12px 14px',
          borderRadius: 10,
          marginBottom: 22,
          background: '#F7F8FA',
          border: '1px solid #E4E7EC',
        }}
      >
        <div>
          <div style={{ fontSize: 13, fontWeight: 600, color: '#151922', marginBottom: 2 }}>Alerts at 80% spend</div>
          <div style={{ fontSize: 12, color: '#657080' }}>Surface warnings before reaching your budget limit</div>
        </div>
        <button
          type="button"
          aria-label="Toggle 80% spend alert"
          aria-pressed={notify}
          onClick={() => setNotify((n) => !n)}
          style={{
            width: 44,
            height: 24,
            borderRadius: 99,
            border: 'none',
            cursor: 'pointer',
            background: notify ? '#8B7CF6' : '#CFD5DF',
            position: 'relative',
          }}
        >
          <div
            style={{
              width: 18,
              height: 18,
              borderRadius: '50%',
              background: '#FFFFFF',
              position: 'absolute',
              top: 3,
              left: notify ? 23 : 3,
              transition: 'left 0.2s',
            }}
          />
        </button>
      </div>

      <div style={{ display: 'flex', gap: 10 }}>
        <button type="button" onClick={onBack} className="oq-btn oq-btn-secondary">
          <ArrowLeft size={15} /> Back
        </button>
        <button type="button" onClick={handleFinish} disabled={loading} className="oq-btn oq-btn-primary" style={{ flex: 1 }}>
          <Sparkles size={15} /> {loading ? 'Opening Goal Studio...' : 'Continue to Goal Studio'}
        </button>
      </div>
    </div>
  )
}

export default function OnboardingWizard() {
  const navigate = useNavigate()
  const [visible, setVisible] = useState(() => !localStorage.getItem('orq_onboarded'))
  const [step, setStep] = useState(0)
  const [selectedGoal, setSelectedGoal] = useState('')

  const dismiss = () => {
    localStorage.setItem('orq_onboarded', '1')
    setVisible(false)
  }

  const handleStep1Next = () => setStep(1)
  const handleStep2Next = (goal) => { setSelectedGoal(goal); setStep(2) }
  const handleStep3Finish = (goal, budget, notify) => {
    localStorage.setItem('orq_onboarded', '1')
    localStorage.setItem('orq_default_budget', String(budget))
    localStorage.setItem('orq_notify_spend', notify ? '1' : '0')
    setVisible(false)
    navigate(`/goals?goal=${encodeURIComponent(goal)}`)
  }

  if (!visible) return null

  return (
    <motion.div
      role="dialog"
      aria-modal="true"
      aria-label="OrQuanta workspace onboarding"
      style={{
        position: 'fixed',
        inset: 0,
        zIndex: 200,
        background: 'rgba(21, 25, 34, 0.36)',
        backdropFilter: 'blur(6px)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 20,
      }}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.2 }}
    >
      <div
        style={{
          width: '100%',
          maxWidth: 480,
          background: '#FFFFFF',
          border: '1px solid #E4E7EC',
          borderRadius: 20,
          padding: '28px 28px 24px',
          position: 'relative',
          boxShadow: '0 24px 64px rgba(21, 25, 34, 0.16)',
        }}
      >
        <button
          type="button"
          onClick={dismiss}
          aria-label="Close onboarding wizard"
          style={{
            position: 'absolute',
            top: 16,
            right: 16,
            background: '#F7F8FA',
            border: '1px solid #E4E7EC',
            borderRadius: 8,
            width: 30,
            height: 30,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#657080',
            cursor: 'pointer',
          }}
        >
          <X size={15} />
        </button>

        <ProgressDots step={step} />

        {step === 0 && <Step1Welcome onNext={handleStep1Next} onSkip={dismiss} />}
        {step === 1 && <Step2Goal onNext={handleStep2Next} onBack={() => setStep(0)} />}
        {step === 2 && <Step3Budget goal={selectedGoal} onFinish={handleStep3Finish} onBack={() => setStep(1)} />}
      </div>
    </motion.div>
  )
}
