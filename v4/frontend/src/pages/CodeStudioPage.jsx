/**
 * OrQuanta — AI Code Studio (real inference gateway integration)
 * Supports code generation, review, refactoring, explanation, and test authoring
 * via GET /v1/models and POST /v1/chat/completions.
 */
import { useState, useEffect, useCallback } from 'react'
import { Code2, Play, Copy, Check, Loader2 } from 'lucide-react'
import { PageHeader, Card, Button, Badge, ErrorState, FadeIn } from '../components/ui.jsx'
import { API, authHeader } from '../api.js'
import { useAuth } from '../App.jsx'

const TASKS = [
  { id: 'generate', label: 'Generate Code', instruction: 'Write clean, production-ready code for the following specification:' },
  { id: 'review', label: 'Code Review', instruction: 'Review this code for bugs, security risks, and performance issues:' },
  { id: 'refactor', label: 'Refactor', instruction: 'Refactor this code for clarity, modularity, and maintainability:' },
  { id: 'tests', label: 'Write Tests', instruction: 'Write comprehensive unit tests for this code:' },
  { id: 'explain', label: 'Explain', instruction: 'Explain step by step what this code does:' },
]

const LANGUAGES = ['Python', 'TypeScript', 'JavaScript', 'SQL', 'Bash', 'Rust', 'Go']

export default function CodeStudioPage() {
  const { token } = useAuth()
  const [models, setModels] = useState([])
  const [loadingModels, setLoadingModels] = useState(true)
  const [modelsError, setModelsError] = useState(null)
  const [model, setModel] = useState('')
  const [task, setTask] = useState('generate')
  const [language, setLanguage] = useState('Python')
  const [source, setSource] = useState('')
  const [running, setRunning] = useState(false)
  const [output, setOutput] = useState(null)
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(false)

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
      const list = (data.data || [])
        .filter((m) => m.orquanta?.task !== 'embeddings')
        .map((m) => ({
          id: m.id,
          is_real: m.orquanta?.is_real ?? false,
          in_routing: m.orquanta?.in_routing_table ?? false,
          task: m.orquanta?.task || null,
          chat_generation_capable: m.orquanta?.chat_generation_capable ?? true,
        }))
      setModels(list)
      if (list.length && !model) {
        const preferred =
          list.find((m) => m.is_real && m.chat_generation_capable) ||
          list.find((m) => m.in_routing && m.chat_generation_capable) ||
          list[0]
        setModel(preferred.id)
      }
    } catch (e) {
      setModelsError(e.message || 'Failed to load models')
    } finally {
      setLoadingModels(false)
    }
  }, [token, model])

  useEffect(() => { loadModels() }, [loadModels])

  const selectedModel = models.find((m) => m.id === model)
  const activeTask = TASKS.find((t) => t.id === task) || TASKS[0]

  const runTask = async (e) => {
    e.preventDefault()
    if (!source.trim() || !model) return
    setRunning(true)
    setError(null)
    setOutput(null)
    try {
      const res = await fetch(`${API}/v1/chat/completions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeader(token) },
        body: JSON.stringify({
          model,
          messages: [
            { role: 'system', content: `You are a senior ${language} software engineer. Respond concisely with accurate code and explanations.` },
            { role: 'user', content: `${activeTask.instruction}\n\nLanguage: ${language}\n\n${source.trim()}` },
          ],
          temperature: 0.2,
          max_tokens: 1536,
          stream: false,
        }),
        signal: AbortSignal.timeout(60000),
      })
      if (!res.ok) {
        const err = await res.json().catch(() => ({}))
        throw new Error(err.detail || `HTTP ${res.status}`)
      }
      const data = await res.json()
      setOutput({
        content: data.choices?.[0]?.message?.content ?? '(no content)',
        usage: data.usage || {},
        provider: data.x_orquanta?.provider || 'gateway',
      })
    } catch (e) {
      setError(e.message || 'Code request failed')
    } finally {
      setRunning(false)
    }
  }

  const copyOut = async () => {
    if (!output?.content) return
    try {
      await navigator.clipboard.writeText(output.content)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch { /* clipboard unavailable */ }
  }

  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow="Platform"
        title="AI Code Studio"
        sub="Code generation, review, refactoring, and test authoring via the OrQuanta inference gateway."
        actions={selectedModel && <Badge tone={selectedModel.is_real ? 'success' : 'warning'}>{selectedModel.is_real ? 'Real' : 'Mock'}</Badge>}
      />

      <Card style={{ padding: 18, marginBottom: 18 }}>
        {loadingModels ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--oq-text-3)' }}>
            <Loader2 size={16} style={{ animation: 'spin .8s linear infinite' }} /> Loading models…
          </div>
        ) : modelsError ? (
          <ErrorState message={modelsError} onRetry={loadModels} />
        ) : (
          <form onSubmit={runTask} style={{ display: 'grid', gap: 14 }}>
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              <div style={{ flex: 1, minWidth: 220 }}>
                <label className="oq-label" htmlFor="code-model">Model</label>
                <select id="code-model" className="oq-input" value={model} onChange={(e) => setModel(e.target.value)}>
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.id}{!m.chat_generation_capable ? ` (${m.task || 'non-generative'})` : m.is_real ? '' : ' (mock)'}
                    </option>
                  ))}
                </select>
                {selectedModel && !selectedModel.chat_generation_capable && (
                  <p style={{ margin: '6px 0 0', fontSize: '0.75rem', color: '#F59E0B' }}>
                    Note: {selectedModel.id} is a {selectedModel.task || 'classification'} model, not a generative code model. Pull an Ollama coding model or enable remote inference keys for code generation.
                  </p>
                )}
              </div>
              <div style={{ width: 170 }}>
                <label className="oq-label" htmlFor="code-task">Task</label>
                <select id="code-task" className="oq-input" value={task} onChange={(e) => setTask(e.target.value)}>
                  {TASKS.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                </select>
              </div>
              <div style={{ width: 160 }}>
                <label className="oq-label" htmlFor="code-lang">Language</label>
                <select id="code-lang" className="oq-input" value={language} onChange={(e) => setLanguage(e.target.value)}>
                  {LANGUAGES.map((l) => <option key={l} value={l}>{l}</option>)}
                </select>
              </div>
            </div>

            <div>
              <label className="oq-label" htmlFor="code-input">
                {task === 'generate' ? 'Specification / Prompt' : 'Source Code'}
              </label>
              <textarea
                id="code-input"
                className="oq-input"
                rows={8}
                value={source}
                onChange={(e) => setSource(e.target.value)}
                placeholder={task === 'generate' ? 'Describe the function, API, or module to generate…' : 'Paste code to analyze…'}
                style={{ fontFamily: 'monospace', fontSize: '0.85rem', resize: 'vertical' }}
              />
            </div>

            <div>
              <Button type="submit" variant="primary" icon={Play} loading={running} disabled={!source.trim() || !model}>
                {activeTask.label}
              </Button>
            </div>
          </form>
        )}
      </Card>

      {error && (
        <Card style={{ padding: 14, marginBottom: 18, border: '1px solid var(--oq-danger)' }}>
          <span style={{ color: 'var(--oq-danger)', fontSize: '0.875rem' }}>{error}</span>
        </Card>
      )}

      {output && (
        <FadeIn>
          <Card style={{ padding: 20 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Code2 size={18} style={{ color: 'var(--oq-accent)' }} />
                <strong style={{ color: 'var(--oq-text)' }}>Output</strong>
                <Badge>{output.provider}</Badge>
              </div>
              <Button size="sm" variant="ghost" icon={copied ? Check : Copy} onClick={copyOut}>
                {copied ? 'Copied' : 'Copy'}
              </Button>
            </div>
            <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontFamily: 'monospace', fontSize: '0.85rem', lineHeight: 1.55, color: 'var(--oq-text)' }}>
              {output.content}
            </pre>
            {output.usage?.total_tokens != null && (
              <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--oq-border)', fontSize: '0.75rem', color: 'var(--oq-text-3)', display: 'flex', gap: 16 }}>
                <span>Prompt: {output.usage.prompt_tokens ?? '—'}</span>
                <span>Completion: {output.usage.completion_tokens ?? '—'}</span>
                <span>Total tokens: {output.usage.total_tokens}</span>
              </div>
            )}
          </Card>
        </FadeIn>
      )}
    </div>
  )
}
