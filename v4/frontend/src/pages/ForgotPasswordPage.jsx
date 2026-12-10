/* ─────────────────────────────────────────────────────────────────
   ForgotPasswordPage.jsx – request + confirm password reset
   White-first enterprise card driven by ?token= URL param
   ───────────────────────────────────────────────────────────────── */
import { useState } from 'react'
import { useSearchParams, Link } from 'react-router-dom'
import { motion } from 'framer-motion'
import { Mail, Lock, ArrowLeft, CheckCircle, AlertTriangle, Loader2, Eye, EyeOff, Check, Circle } from 'lucide-react'
import OrQuantaLogo from '../components/OrQuantaLogo.jsx'
import { API, extractApiError } from '../api.js'

export default function ForgotPasswordPage() {
  const [params] = useSearchParams()
  const token = params.get('token')

  return (
    <div style={{
      minHeight: '100vh',
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      background: 'radial-gradient(900px 440px at 50% -10%, rgba(139,124,246,0.09), transparent 60%), var(--oq-background, #F7F8FA)',
      padding: '24px',
    }}>
      <motion.div
        initial={{ opacity: 0, y: 18 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.35 }}
        style={{
          width: '100%',
          maxWidth: 440,
          background: '#FFFFFF',
          border: '1px solid #E4E7EC',
          borderRadius: 18,
          padding: 36,
          boxShadow: '0 14px 36px rgba(21, 25, 34, 0.08)',
        }}
      >
        <div style={{ textAlign: 'center', marginBottom: 28 }}>
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 12 }}>
            <OrQuantaLogo variant="full" size={44} />
          </div>
          <p style={{ color: '#5B4AD1', fontSize: 11, fontWeight: 700, margin: 0, letterSpacing: '0.1em', textTransform: 'uppercase' }}>
            AI Infrastructure Platform
          </p>
        </div>

        {token ? <ResetForm token={token} /> : <RequestForm />}

        <div style={{ textAlign: 'center', marginTop: 24, paddingTop: 18, borderTop: '1px solid #E4E7EC' }}>
          <Link to="/login" style={{ color: '#5B4AD1', fontSize: 13, fontWeight: 600, textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 6 }}>
            <ArrowLeft size={14} /> Back to Sign In
          </Link>
        </div>
      </motion.div>
    </div>
  )
}

function RequestForm() {
  const [email, setEmail] = useState('')
  const [status, setStatus] = useState('idle')
  const [msg, setMsg] = useState('')

  const submit = async (e) => {
    e.preventDefault()
    if (!email.includes('@')) { setMsg('Enter a valid email address.'); setStatus('error'); return }
    setStatus('loading'); setMsg('')

    try {
      const res = await fetch(`${API}/auth/forgot-password`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: email.trim().toLowerCase() }),
        signal: AbortSignal.timeout(30000),
      })
      const data = await res.json().catch(() => ({}))
      if (res.ok) {
        setStatus('success')
        setMsg(data.message || 'If an account matches that email, a reset link has been sent.')
      } else {
        setStatus('error')
        setMsg(extractApiError(data, 'Something went wrong. Please try again.'))
      }
    } catch (err) {
      setStatus('error')
      if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
        setMsg('Authentication service timed out while waking up. Please retry in a few seconds.')
      } else {
        setMsg('We could not connect to the server. Please try again.')
      }
    }
  }

  if (status === 'success') {
    return (
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} style={{ textAlign: 'center' }}>
        <CheckCircle size={44} style={{ color: '#159B65', margin: '0 auto 14px', display: 'block' }} />
        <h2 style={{ color: '#151922', fontSize: '1.15rem', fontWeight: 700, marginBottom: 8 }}>Check your inbox</h2>
        <p style={{ color: '#657080', fontSize: 14, lineHeight: 1.6, marginBottom: 20 }}>{msg}</p>
        <p style={{ color: '#657080', fontSize: 12 }}>
          Didn&apos;t receive it? Check spam or{' '}
          <button type="button" onClick={() => setStatus('idle')} style={{ color: '#5B4AD1', fontWeight: 600, background: 'none', border: 'none', cursor: 'pointer', fontSize: 12 }}>
            try again
          </button>
        </p>
      </motion.div>
    )
  }

  return (
    <>
      <h1 style={{ color: '#151922', fontSize: '1.25rem', fontWeight: 700, marginBottom: 6, textAlign: 'center' }}>
        Reset your password
      </h1>
      <p style={{ color: '#657080', fontSize: 13.5, textAlign: 'center', marginBottom: 24, lineHeight: 1.6 }}>
        Enter your account email and we will send password recovery instructions.
      </p>

      <form onSubmit={submit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ position: 'relative' }}>
          <Mail size={16} style={{ position: 'absolute', left: 14, top: '50%', transform: 'translateY(-50%)', color: '#657080' }} />
          <input
            type="email"
            aria-label="Email address"
            value={email}
            onChange={e => setEmail(e.target.value)}
            placeholder="you@company.com"
            required
            style={inputStyle}
          />
        </div>

        {msg && status === 'error' && (
          <div role="alert" style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#C93B3B', background: 'rgba(214,69,69,0.08)', border: '1px solid rgba(214,69,69,0.2)', padding: '8px 12px', borderRadius: 8, fontSize: 13 }}>
            <AlertTriangle size={14} /> {msg}
          </div>
        )}

        <button type="submit" disabled={status === 'loading'} style={btnStyle}>
          {status === 'loading'
            ? <><Loader2 size={16} style={{ animation: 'spin 0.8s linear infinite' }} /> Sending...</>
            : 'Send Reset Link'}
        </button>
      </form>
    </>
  )
}

function ResetForm({ token }) {
  const [pw, setPw] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPw, setShowPw] = useState(false)
  const [status, setStatus] = useState('idle')
  const [msg, setMsg] = useState('')

  const submit = async (e) => {
    e.preventDefault()
    if (pw.length < 8) { setMsg('Password must be at least 8 characters.'); setStatus('error'); return }
    if (pw !== confirm) { setMsg('Passwords do not match.'); setStatus('error'); return }
    setStatus('loading'); setMsg('')

    try {
      const res = await fetch(`${API}/auth/reset-password`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, new_password: pw }),
        signal: AbortSignal.timeout(30000),
      })
      const data = await res.json().catch(() => ({}))
      if (res.ok) {
        setStatus('success')
        setMsg(data.message || 'Password updated successfully.')
      } else {
        setStatus('error')
        setMsg(extractApiError(data, 'Reset link may have expired. Request a new one.'))
      }
    } catch (err) {
      setStatus('error')
      if (err?.name === 'TimeoutError' || err?.name === 'AbortError') {
        setMsg('Authentication service timed out while waking up. Please retry in a few seconds.')
      } else {
        setMsg('We could not connect to the server. Please try again.')
      }
    }
  }

  if (status === 'success') {
    return (
      <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} style={{ textAlign: 'center' }}>
        <CheckCircle size={44} style={{ color: '#159B65', margin: '0 auto 14px', display: 'block' }} />
        <h2 style={{ color: '#151922', fontSize: '1.15rem', fontWeight: 700, marginBottom: 8 }}>Password updated</h2>
        <p style={{ color: '#657080', fontSize: 14, marginBottom: 22 }}>{msg}</p>
        <Link to="/login" style={{ ...btnStyle, display: 'inline-flex', textDecoration: 'none', justifyContent: 'center' }}>
          Sign In Now
        </Link>
      </motion.div>
    )
  }

  return (
    <>
      <h1 style={{ color: '#151922', fontSize: '1.25rem', fontWeight: 700, marginBottom: 6, textAlign: 'center' }}>
        Set new password
      </h1>
      <p style={{ color: '#657080', fontSize: 13.5, textAlign: 'center', marginBottom: 24, lineHeight: 1.6 }}>
        Choose a strong password of at least 8 characters.
      </p>

      <form onSubmit={submit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ position: 'relative' }}>
          <Lock size={16} style={{ position: 'absolute', left: 14, top: '50%', transform: 'translateY(-50%)', color: '#657080' }} />
          <input
            type={showPw ? 'text' : 'password'}
            aria-label="New password"
            value={pw}
            onChange={e => setPw(e.target.value)}
            placeholder="New password (min 8 chars)"
            required
            minLength={8}
            style={{ ...inputStyle, paddingRight: 44 }}
          />
          <button
            type="button"
            aria-label={showPw ? 'Hide password' : 'Show password'}
            onClick={() => setShowPw(v => !v)}
            style={{
              position: 'absolute', right: 14, top: '50%', transform: 'translateY(-50%)',
              background: 'none', border: 'none', cursor: 'pointer', color: '#657080', padding: 0,
            }}
          >
            {showPw ? <EyeOff size={15} /> : <Eye size={15} />}
          </button>
        </div>

        <div style={{ position: 'relative' }}>
          <Lock size={16} style={{ position: 'absolute', left: 14, top: '50%', transform: 'translateY(-50%)', color: '#657080' }} />
          <input
            type={showPw ? 'text' : 'password'}
            aria-label="Confirm new password"
            value={confirm}
            onChange={e => setConfirm(e.target.value)}
            placeholder="Confirm new password"
            required
            style={inputStyle}
          />
        </div>

        {pw.length > 0 && <PasswordStrength password={pw} />}

        {msg && status === 'error' && (
          <div role="alert" style={{ display: 'flex', alignItems: 'center', gap: 8, color: '#C93B3B', fontSize: 13 }}>
            <AlertTriangle size={14} /> {msg}
          </div>
        )}

        <button type="submit" disabled={status === 'loading'} style={btnStyle}>
          {status === 'loading'
            ? <><Loader2 size={16} style={{ animation: 'spin 0.8s linear infinite' }} /> Updating...</>
            : 'Update Password'}
        </button>
      </form>
    </>
  )
}

function PasswordStrength({ password }) {
  const checks = [
    { label: '8+ chars', pass: password.length >= 8 },
    { label: 'Uppercase', pass: /[A-Z]/.test(password) },
    { label: 'Number', pass: /\d/.test(password) },
    { label: 'Symbol', pass: /[^A-Za-z0-9]/.test(password) },
  ]
  const score = checks.filter(c => c.pass).length
  const color = score <= 1 ? '#C93B3B' : score === 2 ? '#D99018' : score === 3 ? '#8B7CF6' : '#159B65'

  return (
    <div>
      <div style={{ display: 'flex', gap: 4, marginBottom: 8 }}>
        {[1, 2, 3, 4].map(i => (
          <div key={i} style={{
            flex: 1, height: 4, borderRadius: 2,
            background: i <= score ? color : '#E4E7EC',
            transition: 'background 0.2s',
          }} />
        ))}
      </div>
      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
        {checks.map(c => (
          <span key={c.label} style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, fontWeight: 500, color: c.pass ? '#159B65' : '#657080' }}>
            {c.pass ? <Check size={12} /> : <Circle size={10} />} {c.label}
          </span>
        ))}
      </div>
    </div>
  )
}

const inputStyle = {
  width: '100%', boxSizing: 'border-box',
  paddingLeft: 42, paddingRight: 14, paddingTop: 11, paddingBottom: 11,
  background: '#FFFFFF',
  border: '1px solid #CFD5DF',
  borderRadius: 10, color: '#151922', fontSize: 14,
  outline: 'none',
  transition: 'border-color 0.2s',
}

const btnStyle = {
  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 8,
  padding: '12px 24px', borderRadius: 10, border: 'none', cursor: 'pointer',
  background: 'linear-gradient(135deg, #8B7CF6, #7665E8)',
  color: '#FFFFFF', fontWeight: 600, fontSize: 14,
  boxShadow: '0 4px 14px rgba(139,124,246,0.28)',
  transition: 'opacity 0.2s',
}
