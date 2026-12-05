/**
 * Knowledge (RAG) — ingest text documents, manage them, and ask grounded
 * questions. Retrieval is keyword (lexical) ranking over your organisation's
 * own documents; answers cite the chunks they were given.
 */
import { useCallback, useEffect, useState } from 'react'
import { BookOpen, FileText, Search, Trash2, Upload } from 'lucide-react'
import { useAuth } from '../App.jsx'
import { apiFetch } from '../api'
import { Badge, Button, Card, EmptyState, ErrorState, PageHeader, Skeleton } from '../components/ui.jsx'

const MAX_BYTES = 1_000_000
const TEXT_TYPES = ['text/plain', 'text/markdown', 'text/csv', 'application/json', '']

async function errorText(res) {
  try {
    const body = await res.json()
    const d = body.detail
    return typeof d === 'string' ? d : body.error || `Request failed (${res.status})`
  } catch {
    return `Request failed (${res.status})`
  }
}

export default function KnowledgePage() {
  const { token } = useAuth()
  const [docs, setDocs] = useState(null)
  const [error, setError] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [question, setQuestion] = useState('')
  const [searchMode, setSearchMode] = useState('auto')
  const [asking, setAsking] = useState(false)
  const [searching, setSearching] = useState(false)
  const [answer, setAnswer] = useState(null)
  const [searchResults, setSearchResults] = useState(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const res = await apiFetch('/api/v1/rag/documents', token)
      if (!res.ok) throw new Error(await errorText(res))
      setDocs(await res.json())
    } catch (e) {
      setError(e.message)
    }
  }, [token])

  useEffect(() => { load() }, [load])

  const onFile = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (!TEXT_TYPES.includes(file.type) && !/\.(txt|md|csv|json)$/i.test(file.name)) {
      setError('Only plain-text files (.txt, .md, .csv, .json) are supported.')
      return
    }
    if (file.size > MAX_BYTES) {
      setError('File is larger than 1 MB.')
      return
    }
    setUploading(true)
    setError(null)
    try {
      const content = await file.text()
      const res = await apiFetch('/api/v1/rag/documents', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename: file.name, content, content_type: file.type || 'text/plain' }),
      }, 60_000)
      if (!res.ok) throw new Error(await errorText(res))
      await load()
    } catch (err) {
      setError(err.message)
    } finally {
      setUploading(false)
    }
  }

  const remove = async (id) => {
    const res = await apiFetch(`/api/v1/rag/documents/${id}`, token, { method: 'DELETE' })
    if (!res.ok && res.status !== 204) setError(await errorText(res))
    await load()
  }

  const searchDocs = async () => {
    if (!question.trim()) return
    setSearching(true)
    setError(null)
    try {
      const res = await apiFetch('/api/v1/rag/search', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: question, mode: searchMode, n_results: 5 }),
      }, 30_000)
      if (!res.ok) throw new Error(await errorText(res))
      setSearchResults(await res.json())
    } catch (err) {
      setError(err.message)
    } finally {
      setSearching(false)
    }
  }

  const ask = async (e) => {
    e.preventDefault()
    if (!question.trim()) return
    setAsking(true)
    setAnswer(null)
    setError(null)
    try {
      const res = await apiFetch('/api/v1/rag/query', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: question }),
      }, 60_000)
      if (!res.ok) throw new Error(await errorText(res))
      setAnswer(await res.json())
    } catch (err) {
      setError(err.message)
    } finally {
      setAsking(false)
    }
  }

  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow="Platform"
        title="Knowledge"
        sub="Upload text documents, run local ONNX semantic vector or lexical search, and ask grounded questions."
        actions={
          <label className="oq-btn oq-btn-primary" style={{ cursor: uploading ? 'wait' : 'pointer' }}>
            <Upload size={16} /> {uploading ? 'Uploading…' : 'Upload document'}
            <input type="file" accept=".txt,.md,.csv,.json,text/plain" hidden onChange={onFile} disabled={uploading} />
          </label>
        }
      />

      {error && <div style={{ marginBottom: 16 }}><ErrorState message={error} onRetry={load} /></div>}

      <Card style={{ padding: 20, marginBottom: 20 }}>
        <form onSubmit={ask} style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <input className="oq-input" style={{ flex: 1, minWidth: 220 }} placeholder="Search passages or ask a question about your documents"
            value={question} onChange={e => setQuestion(e.target.value)} maxLength={2000} />
          <select className="oq-input" style={{ width: 150 }} value={searchMode} onChange={e => setSearchMode(e.target.value)} aria-label="Search mode">
            <option value="auto">Auto (ONNX/Lex)</option>
            <option value="semantic">Semantic (ONNX)</option>
            <option value="lexical">Lexical</option>
          </select>
          <Button variant="secondary" type="button" icon={Search} loading={searching} disabled={!docs?.length} onClick={searchDocs}>Search</Button>
          <Button variant="primary" type="submit" icon={BookOpen} loading={asking} disabled={!docs?.length}>Ask LLM</Button>
        </form>
        {searchResults && (
          <div style={{ marginTop: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8 }}>
              <Badge tone={searchResults.retrieval_mode === 'semantic_local_onnx' ? 'success' : 'accent'}>
                {searchResults.retrieval_mode}
              </Badge>
              <span style={{ fontSize: 12, color: 'var(--oq-text-3)' }}>{searchResults.results.length} matching chunk(s)</span>
            </div>
            <div style={{ display: 'grid', gap: 8 }}>
              {searchResults.results.map(r => (
                <div key={r.chunk_id} style={{ padding: 10, borderRadius: 8, background: 'var(--oq-surface-2)', border: '1px solid var(--oq-border)', fontSize: 13 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4, fontSize: 11, color: 'var(--oq-text-3)' }}>
                    <span>{r.document_filename} · chunk {r.chunk_index}</span>
                    <span>score {r.relevance_score}</span>
                  </div>
                  <div>{r.content}</div>
                </div>
              ))}
            </div>
          </div>
        )}
        {answer && (
          <div style={{ marginTop: 16 }}>
            <p style={{ whiteSpace: 'pre-wrap' }}>{answer.answer}</p>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 10 }}>
              <Badge>{answer.provider}</Badge>
              {answer.sources.map(s => (
                <Badge key={s.chunk_id} tone="accent">{s.document_filename || 'document'} · chunk {s.chunk_index}</Badge>
              ))}
              {answer.sources.length === 0 && <Badge tone="warning">No matching passages</Badge>}
            </div>
          </div>
        )}
      </Card>

      {docs === null && !error && <Card style={{ padding: 20 }}><Skeleton height={18} /><Skeleton height={18} style={{ marginTop: 10 }} /></Card>}
      {docs?.length === 0 && (
        <EmptyState icon={BookOpen} title="No documents yet" message="Upload a .txt or .md file to build your knowledge base." />
      )}
      {docs?.length > 0 && (
        <Card style={{ padding: 0, overflowX: 'auto' }}>
          <table className="oq-table" style={{ width: '100%' }}>
            <thead><tr><th>Document</th><th>Size</th><th>Chunks</th><th>Added</th><th /></tr></thead>
            <tbody>
              {docs.map(d => (
                <tr key={d.id}>
                  <td><FileText size={14} style={{ verticalAlign: -2, marginRight: 6 }} />{d.filename}</td>
                  <td>{(d.size_bytes / 1024).toFixed(1)} KB</td>
                  <td>{d.chunk_count}</td>
                  <td>{new Date(d.created_at).toLocaleDateString()}</td>
                  <td style={{ textAlign: 'right' }}>
                    <Button size="sm" variant="danger" icon={Trash2} onClick={() => remove(d.id)}>Delete</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}
