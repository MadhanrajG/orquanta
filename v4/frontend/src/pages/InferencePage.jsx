/**
 * OrQuanta — Inference Cloud (real backend integration)
 * =====================================================
 * OpenAI-compatible inference playground. Lists live models from GET /v1/models
 * and runs chat completions via POST /v1/chat/completions. Shows mock-vs-real
 * labelling from the backend, token usage and estimated cost. No fabricated data.
 */
import { useState, useEffect, useCallback, useRef } from 'react'
import { Cpu, Send, Loader2, AlertTriangle, Sparkles } from 'lucide-react'
import { PageHeader, Card, Button, Badge, EmptyState, ErrorState, FadeIn } from '../components/ui.jsx'
import { API, authHeader } from '../api.js'
import { useAuth } from '../App.jsx'

export default function InferencePage() {
  const { token } = useAuth()
  const [models, setModels] = useState([])
  const [loadingModels, setLoadingModels] = useState(true)
  const [modelsError, setModelsError] = useState(null)
  const [model, setModel] = useState('')
  const [prompt, setPrompt] = useState('')
  const [temperature, setTemperature] = useState(0.7)
  const [maxTokens, setMaxTokens] = useState(512)
  const [sending, setSending] = useState(false)
  const [result, setResult] = useState(null)
  const [sendError, setSendError] = useState(null)
  const scrollRef = useRef(null)

  const loadModels = useCallback(async () => {
    setLoadingModels(true)
    setModelsError(null)
    try {
      const res = await fetch(`${API}/v1/models`, {
        headers: { ...authHeader(token) },
        signal: AbortSignal.timeout(10000),
      })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      const list = (data.data || []).map((m) => ({
        id: m.id,
        owned_by: m.owned_by,
        is_real: m.orquanta?.is_real ?? false,
        in_routing: m.orquanta?.in_routing_table ?? false,
      }))
      setModels(list)
      if (list.length && !model) setModel(list[0].id)
    } catch (e) {
      setModelsError(e.message || 'Failed to load models')
    } finally {
      setLoadingModels(false)
    }
  }, [token, model])

  useEffect(() => { loadModels() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const selected = models.find((m) => m.id === model)

  const send = async (e) => {
    e.preventDefault()
    if (!prompt.trim() || !model) return
    setSending(true)
    setSendError(null)
    setResult(null)
    try {
      const res = await fetch(`${API}/v1/chat/completions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({
          model,
          messages: [{ role: 'user', content: prompt.trim() }],
          temperature,
          max_tokens: maxTokens,
          stream: false,
        }),
        signal: AbortSignal.timeout(60000),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || err.error?.message || `HTTP ${res.status}`)
      }
      const data = await res.json()
      setResult({
        content: data.choices?.[0]?.message?.content ?? '(no content)',
        usage: data.usage || {},
        model: data.model || model,
      })
      setPrompt('')
    } catch (e) {
      setSendError(e.message || 'Inference failed')
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow="Inference Cloud"
        title="Inference Playground"
        sub="OpenAI-compatible inference across hosted open models. Mock mode is labelled per model."
        actions={selected && <Badge tone={selected.is_real ? 'success' : 'warning'}>{selected.is_real ? 'Real' : 'Mock'}</Badge>}
      />

      <Card style={{ padding: 18, marginBottom: 18 }}>
        {loadingModels ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, color: 'var(--oq-text-3)' }}>
            <Loader2 size={18} className="oq-spin" style={{ animation: 'spin .8s linear infinite' }} /> Loading models…
          </div>
        ) : modelsError ? (
          <ErrorState message={modelsError} onRetry={loadModels} />
        ) : models.length === 0 ? (
          <EmptyState icon={Cpu} title="No models available" message="The inference gateway returned no models." />
        ) : (
          <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', alignItems: 'flex-end' }}>
            <div style={{ flex: 1, minWidth: 240 }}>
              <label className="oq-label" htmlFor="model-select">Model</label>
              <select id="model-select" className="oq-input" value={model} onChange={(e) => setModel(e.target.value)}>
                {models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.id}{m.is_real ? '' : ' (mock)'}
                  </option>
                ))}
              </select>
            </div>
            <div style={{ width: 130 }}>
              <label className="oq-label" htmlFor="temp">Temperature</label>
              <input id="temp" type="number" className="oq-input" min={0} max={2} step={0.1} value={temperature} onChange={(e) => setTemperature(parseFloat(e.target.value) || 0)} />
            </div>
            <div style={{ width: 130 }}>
              <label className="oq-label" htmlFor="maxtok">Max tokens</label>
              <input id="maxtok" type="number" className="oq-input" min={1} max={32768} value={maxTokens} onChange={(e) => setMaxTokens(parseInt(e.target.value, 10) || 1)} />
            </div>
          </div>
        )}
      </Card>

      <Card style={{ padding: 18, marginBottom: 18 }}>
        <form onSubmit={send}>
          <label className="oq-label" htmlFor="prompt">Prompt</label>
          <textarea
            id="prompt"
            className="oq-input"
            rows={4}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Ask anything…"
            style={{ resize: 'vertical', fontFamily: 'inherit' }}
          />
          <div style={{ marginTop: 12, display: 'flex', alignItems: 'center', gap: 12 }}>
            <Button type="submit" variant="primary" icon={Send} loading={sending} disabled={!prompt.trim() || !model}>
              Run inference
            </Button>
            {selected && !selected.in_routing && (
              <span style={{ fontSize: '0.75rem', color: 'var(--oq-warning)' }}>Model not in routing table</span>
            )}
          </div>
        </form>
      </Card>

      {sendError && (
        <Card style={{ padding: 12, marginBottom: 18, border: '1px solid var(--oq-danger)' }}>
          <span style={{ color: 'var(--oq-danger)', fontSize: '0.875rem' }}>{sendError}</span>
        </Card>
      )}

      {result && (
        <FadeIn>
          <Card style={{ padding: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
              <Sparkles size={18} style={{ color: 'var(--oq-accent)' }} />
              <strong style={{ color: 'var(--oq-text)' }}>Response</strong>
              <Badge>{result.model}</Badge>
            </div>
            <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', color: 'var(--oq-text)', lineHeight: 1.6, margin: 0 }}>{result.content}</pre>
            {result.usage && Object.keys(result.usage).length > 0 && (
              <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--oq-border)', display: 'flex', gap: 18, fontSize: '0.75rem', color: 'var(--oq-text-3)' }}>
                <span>Prompt tokens: {result.usage.prompt_tokens ?? '—'}</span>
                <span>Completion tokens: {result.usage.completion_tokens ?? '—'}</span>
                <span>Total: {result.usage.total_tokens ?? '—'}</span>
              </div>
            )}
          </Card>
        </FadeIn>
      )}
    </div>
  )
}