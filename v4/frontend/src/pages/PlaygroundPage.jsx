/**
 * OrQuanta — AI Playground (real multi-turn inference + SSE streaming + DB persistence)
 * Connects to GET /v1/models, POST /v1/chat/completions(/stream), and /api/v1/conversations + /api/v1/messages.
 */
import { useState, useEffect, useCallback, useRef } from 'react'
import { Sparkles, Send, Trash2, Copy, Check, Loader2, Square, Cpu, Plus, AlertTriangle } from 'lucide-react'
import { PageHeader, Card, Button, Badge, EmptyState, ErrorState } from '../components/ui.jsx'
import { API, authHeader } from '../api.js'
import { useAuth } from '../App.jsx'

export default function PlaygroundPage() {
  const { token } = useAuth()
  const [models, setModels] = useState([])
  const [loadingModels, setLoadingModels] = useState(true)
  const [modelsError, setModelsError] = useState(null)
  const [model, setModel] = useState('')
  const [systemPrompt, setSystemPrompt] = useState('You are a helpful AI infrastructure assistant.')
  const [temperature, setTemperature] = useState(0.7)
  const [maxTokens, setMaxTokens] = useState(1024)
  const [useStream, setUseStream] = useState(true)
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState(null)
  const [lastUsage, setLastUsage] = useState(null)
  const [copiedIdx, setCopiedIdx] = useState(null)
  const [capabilities, setCapabilities] = useState(null)

  // Persistent conversation history via /api/v1/projects + /api/v1/conversations + /api/v1/messages
  const [projectId, setProjectId] = useState(null)
  const [conversations, setConversations] = useState([])
  const [conversationId, setConversationId] = useState(null)

  const abortRef = useRef(null)
  const endRef = useRef(null)

  const ensurePersistence = useCallback(async () => {
    if (!token) return
    try {
      const headers = { ...authHeader(token), 'Content-Type': 'application/json' }
      const pRes = await fetch(`${API}/api/v1/projects`, { headers: authHeader(token), signal: AbortSignal.timeout(8000) })
      if (!pRes.ok) return
      let projs = await pRes.json()
      let targetProj = projs.find((p) => p.name === 'Playground Sessions') || projs[0]
      if (!targetProj) {
        const cRes = await fetch(`${API}/api/v1/projects`, {
          method: 'POST',
          headers,
          body: JSON.stringify({ name: 'Playground Sessions', description: 'Persisted AI Playground threads' }),
        })
        if (cRes.ok) targetProj = await cRes.json()
      }
      if (!targetProj) return
      setProjectId(targetProj.id)

      const convRes = await fetch(`${API}/api/v1/conversations?project_id=${encodeURIComponent(targetProj.id)}`, {
        headers: authHeader(token),
        signal: AbortSignal.timeout(8000),
      })
      if (convRes.ok) {
        const list = await convRes.json()
        setConversations(list)
        if (list.length > 0) {
          setConversationId(list[0].id)
          const msgRes = await fetch(`${API}/api/v1/messages?conversation_id=${encodeURIComponent(list[0].id)}`, {
            headers: authHeader(token),
          })
          if (msgRes.ok) {
            const rows = await msgRes.json()
            setMessages(rows.map((r) => ({ role: r.role, content: r.content, streaming: false })))
          }
        }
      }
    } catch { /* Graceful fallback to session-only memory */ }
  }, [token])

  const loadModels = useCallback(async () => {
    setLoadingModels(true)
    setModelsError(null)
    try {
      const [res, capRes] = await Promise.all([
        fetch(`${API}/v1/models`, {
          headers: { ...authHeader(token) },
          signal: AbortSignal.timeout(10000),
        }),
        fetch(`${API}/api/v1/system/capabilities`, {
          headers: { ...authHeader(token) },
          signal: AbortSignal.timeout(10000),
        }),
      ])
      if (capRes.ok) setCapabilities(await capRes.json())
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      const list = (data.data || []).map((m) => ({
        id: m.id,
        owned_by: m.owned_by,
        is_real: m.orquanta?.is_real ?? false,
        is_local: m.orquanta?.is_local ?? false,
        in_routing: m.orquanta?.in_routing_table ?? false,
        provider: m.orquanta?.provider || null,
        task: m.orquanta?.task || null,
        loaded: m.orquanta?.loaded ?? false,
        device: m.orquanta?.device || null,
        chat_generation_capable: m.orquanta?.chat_generation_capable ?? true,
      }))
      setModels(list)
      if (list.length) {
        // Prefer genuinely generative real models over classification-only / mock entries
        const preferred =
          list.find((m) => m.is_real && m.task !== 'embeddings' && m.chat_generation_capable) ||
          list.find((m) => m.in_routing && m.task !== 'embeddings' && m.chat_generation_capable) ||
          list.find((m) => m.is_real && m.task !== 'embeddings') ||
          list[0]
        setModel((prev) => prev || preferred.id)
      }
    } catch (e) {
      setModelsError(e.message || 'Failed to load models')
    } finally {
      setLoadingModels(false)
    }
  }, [token])

  useEffect(() => { loadModels() }, [loadModels])
  useEffect(() => { ensurePersistence() }, [ensurePersistence])
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages])
  useEffect(() => () => abortRef.current?.abort(), [])

  const selected = models.find((m) => m.id === model)
  const [modelActionBusy, setModelActionBusy] = useState(false)

  const switchConversation = async (cid) => {
    setConversationId(cid)
    setLastUsage(null)
    setSendError(null)
    if (!cid) {
      setMessages([])
      return
    }
    try {
      const msgRes = await fetch(`${API}/api/v1/messages?conversation_id=${encodeURIComponent(cid)}`, {
        headers: authHeader(token),
      })
      if (msgRes.ok) {
        const rows = await msgRes.json()
        setMessages(rows.map((r) => ({ role: r.role, content: r.content, streaming: false })))
      }
    } catch { /* ignore */ }
  }

  const startNewThread = async () => {
    setMessages([])
    setLastUsage(null)
    setSendError(null)
    if (!projectId) {
      setConversationId(null)
      return
    }
    try {
      const res = await fetch(`${API}/api/v1/conversations`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({ project_id: projectId, title: `Playground ${new Date().toLocaleTimeString()}` }),
      })
      if (res.ok) {
        const conv = await res.json()
        setConversations((prev) => [conv, ...prev])
        setConversationId(conv.id)
      }
    } catch { setConversationId(null) }
  }

  const persistMessage = async (cid, role, content, meta = {}) => {
    if (!cid || !content) return
    try {
      await fetch(`${API}/api/v1/messages`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({
          conversation_id: cid,
          role,
          content,
          model: model || null,
          provider: meta.provider || null,
          input_tokens: meta.prompt_tokens ?? null,
          output_tokens: meta.completion_tokens ?? null,
          total_tokens: meta.total_tokens ?? null,
          cost_usd: meta.cost_usd ?? 0,
        }),
      })
    } catch { /* non-blocking persistence */ }
  }

  const toggleLocalModelLoad = async (shouldLoad) => {
    if (!selected) return
    setModelActionBusy(true)
    setSendError(null)
    try {
      const ep = shouldLoad ? '/api/v1/models/local/load' : '/api/v1/models/local/unload'
      const res = await fetch(`${API}${ep}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({ model_id: selected.id }),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || `Failed (${res.status})`)
      }
      await loadModels()
    } catch (err) {
      setSendError(err.message || 'Model load/unload failed')
    } finally {
      setModelActionBusy(false)
    }
  }

  const send = async (e) => {
    e?.preventDefault()
    if (!input.trim() || !model || sending) return
    const userText = input.trim()
    setInput('')
    setSendError(null)
    setSending(true)

    let activeCid = conversationId
    if (!activeCid && projectId) {
      try {
        const res = await fetch(`${API}/api/v1/conversations`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...authHeader(token) },
          body: JSON.stringify({ project_id: projectId, title: userText.slice(0, 48) }),
        })
        if (res.ok) {
          const conv = await res.json()
          activeCid = conv.id
          setConversationId(conv.id)
          setConversations((prev) => [conv, ...prev])
        }
      } catch { /* session fallback */ }
    }

    const nextHistory = [...messages, { role: 'user', content: userText }]
    setMessages([...nextHistory, { role: 'assistant', content: '', streaming: true }])
    persistMessage(activeCid, 'user', userText)

    const payloadMessages = [
      ...(systemPrompt.trim() ? [{ role: 'system', content: systemPrompt.trim() }] : []),
      ...nextHistory.map(({ role, content }) => ({ role, content })),
    ]

    try {
      if (useStream) {
        const controller = new AbortController()
        abortRef.current = controller
        const res = await fetch(`${API}/v1/chat/completions/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...authHeader(token) },
          body: JSON.stringify({
            model,
            messages: payloadMessages,
            temperature,
            max_tokens: maxTokens,
            stream: true,
          }),
          signal: controller.signal,
        })
        if (!res.ok || !res.body) {
          const err = await res.json().catch(() => ({}))
          throw new Error(err.detail || err.error || `HTTP ${res.status}`)
        }
        const reader = res.body.getReader()
        const decoder = new TextDecoder()
        let buf = ''
        let acc = ''
        let meta = null
        while (true) {
          const { value, done } = await reader.read()
          if (done) break
          buf += decoder.decode(value, { stream: true })
          const frames = buf.split('\n\n')
          buf = frames.pop() || ''
          for (const frame of frames) {
            if (!frame.startsWith('data: ')) continue
            const raw = frame.slice(6)
            if (raw === '[DONE]') continue
            try {
              const parsed = JSON.parse(raw)
              if (parsed.error) throw new Error(parsed.error)
              const delta = parsed.choices?.[0]?.delta?.content
              if (delta) {
                acc += delta
                setMessages([...nextHistory, { role: 'assistant', content: acc, streaming: true }])
              }
              if (parsed.x_orquanta) meta = parsed.x_orquanta
            } catch (err) {
              if (err.message && raw.includes('"error"')) throw err
            }
          }
        }
        const finalText = acc || '(empty response)'
        setMessages([...nextHistory, { role: 'assistant', content: finalText, streaming: false }])
        if (meta) {
          const usageMeta = {
            ...(meta.usage || {}),
            cost_usd: meta.cost_usd,
            latency_ms: meta.latency_ms,
            provider: meta.provider,
          }
          setLastUsage(usageMeta)
          persistMessage(activeCid, 'assistant', finalText, usageMeta)
        } else {
          persistMessage(activeCid, 'assistant', finalText)
        }
      } else {
        const res = await fetch(`${API}/v1/chat/completions`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', ...authHeader(token) },
          body: JSON.stringify({
            model,
            messages: payloadMessages,
            temperature,
            max_tokens: maxTokens,
            stream: false,
          }),
          signal: AbortSignal.timeout(60000),
        })
        if (!res.ok) {
          const err = await res.json().catch(() => ({}))
          throw new Error(err.detail || `HTTP ${res.status}`)
        }
        const data = await res.json()
        const content = data.choices?.[0]?.message?.content ?? '(no content)'
        setMessages([...nextHistory, { role: 'assistant', content, streaming: false }])
        const usageMeta = {
          ...(data.usage || {}),
          cost_usd: data.x_orquanta?.cost_usd,
          latency_ms: data.x_orquanta?.latency_ms,
          provider: data.x_orquanta?.provider,
        }
        setLastUsage(usageMeta)
        persistMessage(activeCid, 'assistant', content, usageMeta)
      }
    } catch (err) {
      if (err.name === 'AbortError') {
        setMessages((prev) => prev.map((m, i) => (i === prev.length - 1 ? { ...m, streaming: false } : m)))
      } else {
        setSendError(err.message || 'Playground request failed')
        setMessages(nextHistory)
      }
    } finally {
      abortRef.current = null
      setSending(false)
    }
  }

  const copyMsg = async (idx, text) => {
    try {
      await navigator.clipboard.writeText(text)
      setCopiedIdx(idx)
      setTimeout(() => setCopiedIdx(null), 1500)
    } catch { /* clipboard unavailable */ }
  }

  const selectedIsNonGenerative = selected && !selected.chat_generation_capable

  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow="Platform"
        title="AI Playground"
        sub="Multi-turn prompt workbench wired to /v1/chat/completions with SSE streaming, cancellation, and persisted conversation history."
        actions={
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            {selected && (
              <Badge tone={selected.is_real ? (selected.chat_generation_capable ? 'success' : 'accent') : 'warning'}>
                {selected.is_real
                  ? `${selected.chat_generation_capable ? 'Generative' : (selected.task || 'Task')} (${selected.provider || 'gateway'})`
                  : 'Mock mode'}
              </Badge>
            )}
            <Button variant="secondary" size="sm" icon={Plus} onClick={startNewThread}>
              New Thread
            </Button>
            <Button variant="ghost" size="sm" icon={Trash2} onClick={() => { setMessages([]); setLastUsage(null); setSendError(null) }}>
              Clear View
            </Button>
          </div>
        }
      />

      {capabilities?.inference_summary && capabilities.inference_status !== 'remote_inference_available' && (
        <Card style={{ padding: 12, marginBottom: 14, borderColor: capabilities.inference_status === 'local_inference_available' ? 'rgba(16,185,129,0.35)' : 'rgba(245,158,11,0.35)' }}>
          <div style={{ fontSize: '0.82rem', color: 'var(--oq-text-2)' }}>
            <strong>{capabilities.inference_status.replace(/_/g, ' ')}:</strong> {capabilities.inference_summary}
          </div>
        </Card>
      )}

      {selectedIsNonGenerative && (
        <Card style={{ padding: 12, marginBottom: 14, borderColor: 'rgba(245,158,11,0.4)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.82rem', color: 'var(--oq-text-2)' }}>
            <AlertTriangle size={15} color="#F59E0B" />
            <span>
              <strong>Non-generative model selected ({selected.id}):</strong> runs real local <code>{selected.task}</code> inference, not open-ended conversational chat. Install Ollama + pull a generative chat model (e.g. <code>ollama pull llama3.1:8b</code>), cache a CausalLM model, or enable remote API keys for chat generation.
            </span>
          </div>
        </Card>
      )}

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(260px, 310px) 1fr', gap: 18, alignItems: 'start' }}>
        <Card style={{ padding: 18 }}>
          {loadingModels ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--oq-text-3)', fontSize: '0.875rem' }}>
              <Loader2 size={16} style={{ animation: 'spin .8s linear infinite' }} /> Loading models…
            </div>
          ) : modelsError ? (
            <ErrorState message={modelsError} onRetry={loadModels} />
          ) : models.length === 0 ? (
            <EmptyState icon={Cpu} title="No models" message="No models registered." />
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {conversations.length > 0 && (
                <div>
                  <label className="oq-label" htmlFor="pg-thread">Saved Thread</label>
                  <select id="pg-thread" className="oq-input" value={conversationId || ''} onChange={(e) => switchConversation(e.target.value || null)}>
                    <option value="">(Unsaved / New)</option>
                    {conversations.map((c) => (
                      <option key={c.id} value={c.id}>{c.title}</option>
                    ))}
                  </select>
                </div>
              )}
              <div>
                <label className="oq-label" htmlFor="pg-model">Model</label>
                <select id="pg-model" className="oq-input" value={model} onChange={(e) => setModel(e.target.value)}>
                  {models.filter((m) => m.task !== 'embeddings').map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.id}
                      {!m.chat_generation_capable ? ` (${m.task || 'classifier'} — non-chat)` : m.is_local ? ' (local chat)' : m.is_real ? '' : ' (mock)'}
                    </option>
                  ))}
                </select>
                {selected?.provider === 'local_hf' && (
                  <div style={{ marginTop: 8, display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                    <Badge tone={selected.loaded ? 'success' : 'accent'}>
                      {selected.loaded ? `Loaded (${selected.device || 'cpu'})` : `Cached (${selected.task || 'hf'})`}
                    </Badge>
                    <Button
                      type="button"
                      size="sm"
                      variant="secondary"
                      loading={modelActionBusy}
                      onClick={() => toggleLocalModelLoad(!selected.loaded)}
                    >
                      {selected.loaded ? 'Unload' : 'Load Weights'}
                    </Button>
                  </div>
                )}
              </div>
              <div>
                <label className="oq-label" htmlFor="pg-sys">System Prompt</label>
                <textarea
                  id="pg-sys"
                  className="oq-input"
                  rows={3}
                  value={systemPrompt}
                  onChange={(e) => setSystemPrompt(e.target.value)}
                  style={{ resize: 'vertical', fontFamily: 'inherit' }}
                />
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                <div>
                  <label className="oq-label" htmlFor="pg-temp">Temperature</label>
                  <input id="pg-temp" type="number" className="oq-input" min={0} max={2} step={0.1} value={temperature} onChange={(e) => setTemperature(parseFloat(e.target.value) || 0)} />
                </div>
                <div>
                  <label className="oq-label" htmlFor="pg-max">Max tokens</label>
                  <input id="pg-max" type="number" className="oq-input" min={1} max={32768} value={maxTokens} onChange={(e) => setMaxTokens(parseInt(e.target.value, 10) || 1)} />
                </div>
              </div>
              <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: '0.8125rem', color: 'var(--oq-text-2)', cursor: 'pointer' }}>
                <input type="checkbox" checked={useStream} onChange={(e) => setUseStream(e.target.checked)} />
                Stream response (SSE)
              </label>
              {lastUsage && (
                <div style={{ paddingTop: 10, borderTop: '1px solid var(--oq-border)', fontSize: '0.75rem', color: 'var(--oq-text-3)', display: 'grid', gap: 4 }}>
                  <div>Prompt tokens: {lastUsage.prompt_tokens ?? '—'}</div>
                  <div>Completion tokens: {lastUsage.completion_tokens ?? '—'}</div>
                  <div>Total tokens: {lastUsage.total_tokens ?? '—'}</div>
                  {lastUsage.latency_ms != null && <div>Latency: {lastUsage.latency_ms} ms</div>}
                  {lastUsage.cost_usd != null && <div>Est. cost: ${Number(lastUsage.cost_usd).toFixed(6)}</div>}
                </div>
              )}
            </div>
          )}
        </Card>

        <Card style={{ padding: 18, display: 'flex', flexDirection: 'column', minHeight: 500 }}>
          <div style={{ flex: 1, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 14, maxHeight: 460 }}>
            {messages.length === 0 ? (
              <EmptyState icon={Sparkles} title="Start a Playground run" message="Select a model and enter a prompt below to test completions." />
            ) : (
              messages.map((m, i) => (
                <div
                  key={i}
                  style={{
                    alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start',
                    maxWidth: '88%',
                    padding: '12px 14px',
                    borderRadius: 12,
                    background: m.role === 'user' ? 'var(--oq-accent-soft)' : 'var(--oq-surface-2)',
                    border: '1px solid var(--oq-border)',
                    color: 'var(--oq-text)',
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 6 }}>
                    <span style={{ fontSize: '0.7rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--oq-text-3)' }}>
                      {m.role}
                    </span>
                    {m.role === 'assistant' && m.content && !m.streaming && (
                      <button
                        type="button"
                        onClick={() => copyMsg(i, m.content)}
                        style={{ background: 'none', border: 'none', color: 'var(--oq-text-3)', cursor: 'pointer', padding: 2 }}
                        title="Copy"
                      >
                        {copiedIdx === i ? <Check size={13} /> : <Copy size={13} />}
                      </button>
                    )}
                  </div>
                  <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontFamily: 'inherit', lineHeight: 1.55, fontSize: '0.875rem' }}>
                    {m.content}
                    {m.streaming && <span style={{ opacity: 0.6 }}>▍</span>}
                  </pre>
                </div>
              ))
            )}
            <div ref={endRef} />
          </div>

          {sendError && (
            <div style={{ marginBottom: 10, padding: '8px 12px', borderRadius: 8, border: '1px solid var(--oq-danger)', color: 'var(--oq-danger)', fontSize: '0.8125rem' }}>
              {sendError}
            </div>
          )}

          <form onSubmit={send} style={{ display: 'flex', gap: 10, alignItems: 'flex-end' }}>
            <textarea
              className="oq-input"
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) send() }}
              placeholder="Enter prompt… (Ctrl+Enter to run)"
              style={{ flex: 1, resize: 'vertical', fontFamily: 'inherit' }}
            />
            {sending ? (
              <Button type="button" variant="danger" icon={Square} onClick={() => abortRef.current?.abort()}>
                Stop
              </Button>
            ) : (
              <Button type="submit" variant="primary" icon={Send} disabled={!input.trim() || !model}>
                Run
              </Button>
            )}
          </form>
        </Card>
      </div>
    </div>
  )
}
