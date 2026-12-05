/**
 * OrQuanta Phase 1 — AI Studio Workspace
 * Main chat interface for AI Studio.
 * Enterprise-grade AI SaaS design: lavender accent, neutral backgrounds, no emojis.
 */
import { useState, useEffect, useRef, useCallback } from 'react'
import { useAuth } from '../App.jsx'
import { API, authHeader, apiFetch } from '../api'
import {
  Send, Loader2, Menu, X, Plus, Clock, Copy, Trash2,
  Settings, Brain, ArrowLeft, ChevronRight, LogOut
} from 'lucide-react'

export default function Workspace() {
  const { token, user, logout, isAuth } = useAuth()


  const [projects, setProjects] = useState([])
  const [conversations, setConversations] = useState([])
  const [messages, setMessages] = useState([])
  const [models, setModels] = useState([])
  const [selectedProjectId, setSelectedProjectId] = useState(null)
  const [selectedConversationId, setSelectedConversationId] = useState(null)
  const [selectedModel, setSelectedModel] = useState(null)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [inferenceMode, setInferenceMode] = useState('mock') // 'mock' | 'real'
  const [streaming, setStreaming] = useState(false)
  const [streamedContent, setStreamedContent] = useState('')
  const [creatingProject, setCreatingProject] = useState(false)
  const [creatingConversation, setCreatingConversation] = useState(false)
  const [newProjectName, setNewProjectName] = useState('')
  const [newConversationTitle, setNewConversationTitle] = useState('')
  const [usage, setUsage] = useState(null)
  const [usageLoading, setUsageLoading] = useState(false)
  const messagesEndRef = useRef(null)
  const streamControllerRef = useRef(null)

  useEffect(() => {
    loadProjects()
    loadModels()
    loadUsage()
  }, [token])

  // Auto-scroll to bottom of messages
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // Abort in-flight stream on unmount
  useEffect(() => {
    return () => {
      if (streamControllerRef.current) {
        streamControllerRef.current.abort()
      }
    }
  }, [])

  const loadProjects = async () => {
    try {
      const res = await apiFetch('/api/v1/projects', token)
      if (res.ok) setProjects(await res.json())
    } catch (e) {
      setError('Failed to load projects')
    }
  }

  const loadModels = async () => {
    try {
      const res = await fetch(`${API}/v1/models`, { headers: authHeader(token) })
      if (res.ok) {
        const data = await res.json()
        const nonEmbed = (data.data || []).filter(m => m.orquanta?.task !== 'embeddings')
        const realModels = nonEmbed.filter(m => m.orquanta?.is_real && m.orquanta?.chat_generation_capable !== false)
        const anyReal = nonEmbed.filter(m => m.orquanta?.is_real)
        const hasReal = anyReal.length > 0
        setInferenceMode(realModels.length > 0 ? 'real' : hasReal ? 'real' : 'mock')
        setModels(hasReal ? anyReal : nonEmbed)
        if (!selectedModel) {
          setSelectedModel(realModels[0]?.id || anyReal[0]?.id || nonEmbed[0]?.id)
        }
      }
    } catch (e) {
      // Models may not be available without real inference config
    }
  }

  const loadUsage = async () => {
    setUsageLoading(true)
    try {
      const res = await apiFetch('/api/v1/usage/summary', token)
      if (res.ok) {
        const data = await res.json()
        setUsage(data)
      }
    } catch (e) {
      // Usage summary may not be available yet
    } finally {
      setUsageLoading(false)
    }
  }

  const loadConversations = async (projectId) => {
    try {
      const res = await apiFetch(`/api/v1/conversations?project_id=${projectId}`, token)
      if (res.ok) setConversations(await res.json())
    } catch (e) {
      setError('Failed to load conversations')
    }
  }

  const loadMessages = async (conversationId) => {
    try {
      const res = await apiFetch(`/api/v1/messages?conversation_id=${conversationId}`, token)
      if (res.ok) setMessages(await res.json())
    } catch (e) {
      setError('Failed to load messages')
    }
  }

  const handleSelectProject = (projectId) => {
    setSelectedProjectId(projectId)
    setSelectedConversationId(null)
    setMessages([])
    loadConversations(projectId)
  }

  const handleSelectConversation = async (conversationId) => {
    setSelectedConversationId(conversationId)
    const conv = conversations.find(c => c.id === conversationId)
    if (conv) {
      setSelectedProjectId(conv.project_id)
    }
    loadMessages(conversationId)
  }

  const handleCreateProject = async (e) => {
    e.preventDefault()
    if (!newProjectName.trim()) return
    setCreatingProject(true)
    try {
      const res = await apiFetch('/api/v1/projects', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: newProjectName }),
      })
      if (res.ok) {
        const project = await res.json()
        setProjects([project, ...projects])
        setSelectedProjectId(project.id)
        setNewProjectName('')
        loadConversations(project.id)
      } else {
        const err = await res.json()
        setError(err.detail || 'Failed to create project')
      }
    } catch (e) {
      setError('Failed to create project')
    } finally {
      setCreatingProject(false)
    }
  }

  const handleCreateConversation = async (e) => {
    e.preventDefault()
    if (!selectedProjectId) {
      setError('Please select or create a project first')
      return
    }
    if (!newConversationTitle.trim()) setNewConversationTitle('New Conversation')
    setCreatingConversation(true)
    try {
      const res = await apiFetch('/api/v1/conversations', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          project_id: selectedProjectId,
          title: newConversationTitle || 'New Conversation',
        }),
      })
      if (res.ok) {
        const conversation = await res.json()
        setConversations([conversation, ...conversations])
        setSelectedConversationId(conversation.id)
        setNewConversationTitle('')
        setMessages([])
      } else {
        const err = await res.json()
        setError(err.detail || 'Failed to create conversation')
      }
    } catch (e) {
      setError('Failed to create conversation')
    } finally {
      setCreatingConversation(false)
    }
  }

  const handleSendMessage = async (e) => {
    e.preventDefault()
    if (!input.trim()) return
    if (!selectedConversationId) {
      setError('Please select or create a conversation first')
      return
    }
    if (!selectedModel) {
      setError('Please select a model')
      return
    }

    const userMessage = input
    setInput('')
    setError(null)
    setLoading(true)
    setStreaming(false)
    setStreamedContent('')

    // Save user message
    try {
      await apiFetch('/api/v1/messages', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          conversation_id: selectedConversationId,
          role: 'user',
          content: userMessage,
          model: selectedModel,
        }),
      })
    } catch (e) {
      setError('Failed to save message')
      setLoading(false)
      return
    }

    // Build conversation history for inference
    const history = [
      ...messages.map(m => ({ role: m.role, content: m.content })),
      { role: 'user', content: userMessage },
    ]

    const useStream = inferenceMode === 'real'
    let assistantContent = ''
    let streamMeta = null

    try {
      if (useStream) {
        // SSE streaming path
        const controller = new AbortController()
        streamControllerRef.current = controller
        const res = await fetch(`${API}/v1/chat/completions/stream`, {
          method: 'POST',
          headers: { ...authHeader(token), 'Content-Type': 'application/json' },
          body: JSON.stringify({
            model: selectedModel,
            messages: history,
            max_tokens: 2048,
            temperature: 0.7,
            stream: true,
          }),
          signal: controller.signal,
        })

        if (!res.ok || !res.body) {
          const err = await res.json().catch(() => ({}))
          throw new Error(err.detail || err.error || 'Streaming inference failed')
        }

        setStreaming(true)
        const reader = res.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''

        try {
          while (true) {
            const { value, done } = await reader.read()
            if (done) break
            buffer += decoder.decode(value, { stream: true })
            const lines = buffer.split('\n\n')
            buffer = lines.pop() || '' // keep incomplete last line

            for (const line of lines) {
              if (!line.startsWith('data: ')) continue
              const data = line.slice(6)
              if (data === '[DONE]') continue
              try {
                const parsed = JSON.parse(data)
                if (parsed.error) throw new Error(parsed.error)
                const delta = parsed.choices?.[0]?.delta?.content
                if (delta) {
                  assistantContent += delta
                  setStreamedContent(assistantContent)
                }
                // Capture usage metadata from final chunk
                if (parsed.x_orquanta) {
                  streamMeta = parsed.x_orquanta
                }
              } catch (innerErr) {
                if (data.includes('"error"') && innerErr?.message) throw innerErr
              }
            }
          }
        } finally {
          streamControllerRef.current = null
          setStreaming(false)
        }

        if (!assistantContent) {
          throw new Error('No response received from streaming inference.')
        }
      } else {
        // Non-streaming path (mock mode or real mode non-streaming)
        const res = await fetch(`${API}/v1/chat/completions`, {
          method: 'POST',
          headers: { ...authHeader(token), 'Content-Type': 'application/json' },
          body: JSON.stringify({
            model: selectedModel,
            messages: history,
            max_tokens: 2048,
            temperature: 0.7,
            stream: false,
          }),
        })
        if (!res.ok) {
          const err = await res.json()
          throw new Error(err.detail || err.error || 'Inference failed')
        }
        const data = await res.json()
        assistantContent = data.choices?.[0]?.message?.content || 'No response received.'

        // Detect mock response
        const isMock = data.x_orquanta?.provider === 'mock' || assistantContent.includes('[MOCK')
        if (isMock) {
          setError('Running in mock mode — responses are simulated. Set GROQ_API_KEY and USE_REAL_INFERENCE=true for real AI inference.')
        }

        // Save assistant message (non-streaming)
        await apiFetch('/api/v1/messages', token, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            conversation_id: selectedConversationId,
            role: 'assistant',
            content: assistantContent,
            model: selectedModel,
            provider: data.x_orquanta?.provider,
            input_tokens: data.usage?.prompt_tokens,
            output_tokens: data.usage?.completion_tokens,
            total_tokens: data.usage?.total_tokens,
            cost_usd: data.x_orquanta?.cost_usd,
          }),
        })
      }

      // For streaming, save the assistant message after completion with captured stream metadata
      if (useStream) {
        const streamUsage = streamMeta?.usage || {}
        await apiFetch('/api/v1/messages', token, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            conversation_id: selectedConversationId,
            role: 'assistant',
            content: assistantContent,
            model: selectedModel,
            provider: streamMeta?.provider || (inferenceMode === 'real' ? 'gateway' : 'mock'),
            input_tokens: streamUsage.prompt_tokens,
            output_tokens: streamUsage.completion_tokens,
            total_tokens: streamUsage.total_tokens,
            cost_usd: streamMeta?.cost_usd || 0,
          }),
        })
      }

      // Reload messages to reflect saved state
      loadMessages(selectedConversationId)
      // Refresh usage after inference
      loadUsage()
    } catch (e) {
      if (e.name === 'AbortError') {
        setError('Streaming was cancelled.')
      } else {
        setError(e.message || 'Inference failed')
      }
    } finally {
      setLoading(false)
      setStreaming(false)
    }
  }

  const handleDeleteConversation = async (id) => {
    if (!window.confirm('Delete this conversation?')) return
    try {
      const res = await apiFetch(`/api/v1/conversations/${id}`, token, { method: 'DELETE' })
      if (res.ok) {
        setConversations(conversations.filter(c => c.id !== id))
        if (selectedConversationId === id) {
          setSelectedConversationId(null)
          setMessages([])
        }
      }
    } catch (e) {
      setError('Failed to delete conversation')
    }
  }

  const handleDeleteProject = async (id) => {
    if (!window.confirm('Delete this project and all its conversations?')) return
    try {
      const res = await apiFetch(`/api/v1/projects/${id}`, token, { method: 'DELETE' })
      if (res.ok) {
        setProjects(projects.filter(p => p.id !== id))
        if (selectedProjectId === id) {
          setSelectedProjectId(null)
          setSelectedConversationId(null)
          setConversations([])
          setMessages([])
        }
      }
    } catch (e) {
      setError('Failed to delete project')
    }
  }

  if (!isAuth) return null  // after all hooks (rules of hooks)

  return (
    <div className="oq-app" style={{ display: 'flex', height: '100vh', overflow: 'hidden' }}>
      {/* Sidebar */}
      <aside style={{
        width: 280,
        background: 'var(--oq-bg-elev)',
        borderRight: '1px solid var(--oq-border)',
        display: 'flex',
        flexDirection: 'column',
      }}>
        <div style={{
          height: 60,
          padding: '0 18px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: '1px solid var(--oq-border)',
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <div style={{
              width: 30, height: 30, borderRadius: 8,
              background: 'linear-gradient(135deg, var(--oq-accent), #6C5CE7)',
              display: 'flex', alignItems: 'center', justifyContent: 'center',
            }}>
              <Brain size={16} style={{ color: 'var(--oq-text-inverse)' }} />
            </div>
            <div style={{ fontWeight: 800, fontSize: 14, letterSpacing: '-0.02em', color: 'var(--oq-text)' }}>OrQuanta</div>
          </div>
          <button onClick={logout} style={{
            background: 'none', border: 'none', color: 'var(--oq-text-3)',
            cursor: 'pointer', padding: 6, borderRadius: 6,
          }}>
            <LogOut size={16} />
          </button>
        </div>

        <div style={{ flex: 1, overflowY: 'auto', padding: 16 }}>
          {/* Projects section */}
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: '0.6875rem', fontWeight: 600, letterSpacing: '0.12em', textTransform: 'uppercase', color: 'var(--oq-text-3)', marginBottom: 10 }}>Projects</div>
            {projects.length === 0 ? (
              <div style={{ color: 'var(--oq-text-3)', fontSize: '0.85rem', padding: '8px 0' }}>No projects</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                {projects.map(p => (
                  <button
                    key={p.id}
                    onClick={() => handleSelectProject(p.id)}
                    style={{
                      display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                      padding: '8px 12px', borderRadius: 8,
                      background: selectedProjectId === p.id ? 'var(--oq-accent-soft)' : 'transparent',
                      border: 'none', color: 'var(--oq-text)', cursor: 'pointer',
                      fontSize: '0.875rem', textAlign: 'left',
                    }}
                  >
                    <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.name}</span>
                    <button onClick={(e) => { e.stopPropagation(); handleDeleteProject(p.id) }} style={{
                      background: 'none', border: 'none', color: 'var(--oq-text-3)',
                      cursor: 'pointer', padding: 2, borderRadius: 4,
                    }}>
                      <Trash2 size={12} />
                    </button>
                  </button>
                ))}
              </div>
            )}
            <div style={{ marginTop: 12 }}>
              {creatingProject ? (
                <form onSubmit={handleCreateProject} style={{ display: 'flex', gap: 6 }}>
                  <input
                    value={newProjectName}
                    onChange={e => setNewProjectName(e.target.value)}
                    placeholder="Project name"
                    style={{
                      flex: 1, height: 32, padding: '0 10px',
                      background: 'var(--oq-bg-elev)', border: '1px solid var(--oq-border)',
                      borderRadius: 6, color: 'var(--oq-text)', fontSize: '0.85rem',
                    }}
                  />
                  <button type="submit" style={{
                    background: 'var(--oq-accent)', color: 'var(--oq-text-inverse)',
                    border: 'none', borderRadius: 6, padding: '0 12px', cursor: 'pointer',
                    fontSize: '0.85rem', fontWeight: 600,
                  }}>Create</button>
                </form>
              ) : (
                <button onClick={() => setCreatingProject(true)} style={{
                  width: '100%', height: 32, background: 'transparent',
                  border: '1px solid var(--oq-border)', borderRadius: 6,
                  color: 'var(--oq-text-2)', cursor: 'pointer', fontSize: '0.85rem',
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                }}>
                  <Plus size={14} /> New project
                </button>
              )}
            </div>
          </div>

          {/* Conversations section */}
          <div style={{ marginBottom: 16 }}>
            <div style={{ fontSize: '0.6875rem', fontWeight: 600, letterSpacing: '0.12em', textTransform: 'uppercase', color: 'var(--oq-text-3)', marginBottom: 10 }}>Conversations</div>
            {selectedProjectId && conversations.length === 0 ? (
              <div style={{ color: 'var(--oq-text-3)', fontSize: '0.85rem', padding: '8px 0' }}>No conversations</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
                {conversations.map(c => (
                  <button
                    key={c.id}
                    onClick={() => handleSelectConversation(c.id)}
                    style={{
                      display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                      padding: '8px 12px', borderRadius: 8,
                      background: selectedConversationId === c.id ? 'var(--oq-accent-soft)' : 'transparent',
                      border: 'none', color: 'var(--oq-text)', cursor: 'pointer',
                      fontSize: '0.85rem', textAlign: 'left',
                    }}
                  >
                    <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.title}</span>
                    <button onClick={(e) => { e.stopPropagation(); handleDeleteConversation(c.id) }} style={{
                      background: 'none', border: 'none', color: 'var(--oq-text-3)',
                      cursor: 'pointer', padding: 2, borderRadius: 4,
                    }}>
                      <Trash2 size={12} />
                    </button>
                  </button>
                ))}
              </div>
            )}
            {!selectedProjectId && (
              <div style={{ color: 'var(--oq-text-3)', fontSize: '0.85rem', padding: '8px 0' }}>Select a project</div>
            )}
            <div style={{ marginTop: 12 }}>
              {creatingConversation ? (
                <form onSubmit={handleCreateConversation} style={{ display: 'flex', gap: 6 }}>
                  <input
                    value={newConversationTitle}
                    onChange={e => setNewConversationTitle(e.target.value)}
                    placeholder="Conversation title"
                    style={{
                      flex: 1, height: 32, padding: '0 10px',
                      background: 'var(--oq-bg-elev)', border: '1px solid var(--oq-border)',
                      borderRadius: 6, color: 'var(--oq-text)', fontSize: '0.85rem',
                    }}
                  />
                  <button type="submit" style={{
                    background: 'var(--oq-accent)', color: 'var(--oq-text-inverse)',
                    border: 'none', borderRadius: 6, padding: '0 12px', cursor: 'pointer',
                    fontSize: '0.85rem', fontWeight: 600,
                  }}>Create</button>
                </form>
              ) : (
                <button onClick={() => setCreatingConversation(true)} disabled={!selectedProjectId} style={{
                  width: '100%', height: 32, background: 'transparent',
                  border: '1px solid var(--oq-border)', borderRadius: 6,
                  color: !selectedProjectId ? 'var(--oq-text-3)' : 'var(--oq-text-2)',
                  cursor: !selectedProjectId ? 'not-allowed' : 'pointer', fontSize: '0.85rem',
                  display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
                }}>
                  <Plus size={14} /> New conversation
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Usage transparency card */}
        <div style={{ padding: 16, borderTop: '1px solid var(--oq-border)' }}>
          <div style={{ fontSize: '0.6875rem', fontWeight: 600, letterSpacing: '0.12em', textTransform: 'uppercase', color: 'var(--oq-text-3)', marginBottom: 10 }}>Usage (this month)</div>
          {usageLoading ? (
            <div style={{ color: 'var(--oq-text-3)', fontSize: '0.85rem', padding: '8px 0' }}>Loading usage…</div>
          ) : usage ? (
            <div style={{ display: 'flex', gap: 12, padding: '10px 12px', background: 'var(--oq-bg-elev)', borderRadius: 8, border: '1px solid var(--oq-border)' }}>
              <div style={{ flex: 1, textAlign: 'center' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)', marginBottom: 2 }}>Total Tokens</div>
                <div style={{ fontSize: '1.1rem', fontWeight: 700, color: 'var(--oq-text)' }}>{usage.total_tokens?.toLocaleString() ?? 0}</div>
              </div>
              <div style={{ flex: 1, textAlign: 'center', borderLeft: '1px solid var(--oq-border)', paddingLeft: 12 }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)', marginBottom: 2 }}>Estimated Cost</div>
                <div style={{ fontSize: '1.1rem', fontWeight: 700, color: 'var(--oq-text)' }}>${(usage.total_cost_usd ?? 0).toFixed(2)}</div>
              </div>
              <div style={{ flex: 1, textAlign: 'center', borderLeft: '1px solid var(--oq-border)', paddingLeft: 12 }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)', marginBottom: 2 }}>Records</div>
                <div style={{ fontSize: '1.1rem', fontWeight: 700, color: 'var(--oq-text)' }}>{usage.record_count?.toLocaleString() ?? 0}</div>
              </div>
            </div>
          ) : (
            <div style={{ color: 'var(--oq-text-3)', fontSize: '0.85rem', padding: '8px 0' }}>No usage recorded yet.</div>
          )}
        </div>
      </aside>

      {/* Main chat area */}
      <main style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--oq-bg)' }}>
        {!selectedConversationId ? (
          <div style={{
            flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center',
            justifyContent: 'center', padding: 40,
          }}>
            <div style={{
              textAlign: 'center', color: 'var(--oq-text-2)', maxWidth: 420,
            }}>
              <Brain size={48} style={{ color: 'var(--oq-text-3)', marginBottom: 16 }} />
              <h1 style={{ fontSize: '1.75rem', fontWeight: 700, color: 'var(--oq-text)', marginBottom: 8, fontFamily: "'Space Grotesk', sans-serif" }}>
                AI Studio
              </h1>
              <p style={{ color: 'var(--oq-text-2)', lineHeight: 1.6, marginBottom: 24 }}>
                Select or create a project, then start a conversation.
              </p>
              {error && (
                <div style={{
                  background: 'var(--oq-danger-soft)', border: '1px solid var(--oq-danger)',
                  borderRadius: 8, padding: 12, color: 'var(--oq-danger)',
                  fontSize: '0.875rem', marginBottom: 16,
                }}>
                  {error}
                </div>
              )}
            </div>
          </div>
        ) : (
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column' }}>
            {/* Header */}
            <div style={{
              height: 60, padding: '0 24px', display: 'flex', alignItems: 'center',
              justifyContent: 'space-between', borderBottom: '1px solid var(--oq-border)',
              background: 'var(--oq-bg-elev)',
            }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                <button onClick={() => setSelectedConversationId(null)} style={{
                  background: 'none', border: 'none', color: 'var(--oq-text-3)',
                  cursor: 'pointer', padding: 6, borderRadius: 6,
                }}>
                  <ArrowLeft size={16} />
                </button>
                <div>
                  <div style={{ fontWeight: 600, fontSize: 14, color: 'var(--oq-text)' }}>
                    {conversations.find(c => c.id === selectedConversationId)?.title || 'Conversation'}
                  </div>
                </div>
              </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <select
                    value={selectedModel || ''}
                    onChange={e => setSelectedModel(e.target.value)}
                    style={{
                      height: 34, padding: '0 12px', background: 'var(--oq-surface)',
                      border: '1px solid var(--oq-border)', borderRadius: 6,
                      color: 'var(--oq-text)', fontSize: '0.875rem',
                    }}
                  >
                    {models.map(m => {
                      const isReal = m.orquanta?.is_real
                      return (
                        <option key={m.id} value={m.id}>
                          {m.id} {isReal ? '● real' : '○ mock'}
                        </option>
                      )
                    })}
                  </select>
                  <div style={{
                    display: 'flex', alignItems: 'center', gap: 6,
                    fontSize: '0.8125rem', color: 'var(--oq-text-3)',
                    padding: '2px 8px', background: 'var(--oq-surface)',
                    border: '1px solid var(--oq-border)', borderRadius: 6,
                  }}>
                    <span style={{ width: 6, height: 6, borderRadius: '50%',
                      background: inferenceMode === 'real' ? '#10B981' : '#94A3B8',
                      display: 'inline-block' }} />
                    {inferenceMode === 'real' ? 'Real inference' : 'Mock inference'}
                  </div>
                </div>
            </div>

            {/* Messages */}
            <div style={{ flex: 1, overflowY: 'auto', padding: 24, display: 'flex', flexDirection: 'column', gap: 16 }}>
              {messages.map(m => (
                <div
                  key={m.id}
                  style={{
                    display: 'flex', flexDirection: 'column', gap: 4,
                    maxWidth: m.role === 'user' ? '70%' : '85%',
                    alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start',
                  }}
                >
                  <div style={{
                    padding: '10px 14px', borderRadius: 12,
                    background: m.role === 'user' ? 'var(--oq-accent-soft)' : 'var(--oq-surface)',
                    color: m.role === 'user' ? 'var(--oq-text-inverse)' : 'var(--oq-text)',
                    border: m.role === 'user' ? 'none' : '1px solid var(--oq-border)',
                    fontSize: '0.9rem', lineHeight: 1.5,
                    whiteSpace: 'pre-wrap',
                  }}>
                    {m.content}
                  </div>
                  <div style={{
                    fontSize: '0.75rem', color: 'var(--oq-text-3)',
                    marginTop: 2,
                    alignSelf: m.role === 'user' ? 'flex-end' : 'flex-start',
                  }}>
                    {m.role === 'user' ? 'You' : `Assistant ${m.provider ? `• ${m.provider}` : ''}`}
                  </div>
                </div>
              ))}
              {loading && !streaming && (
                <div style={{ alignSelf: 'flex-start', padding: '10px 14px', color: 'var(--oq-text-2)', fontSize: '0.9rem', fontStyle: 'italic' }}>
                  <Loader2 size={16} style={{ animation: 'spin 0.8s linear infinite', marginRight: 6 }} />
                  Thinking…
                </div>
              )}
              {streaming && (
                <div style={{ alignSelf: 'flex-start', padding: '10px 14px', background: 'var(--oq-surface)', border: '1px solid var(--oq-border)', borderRadius: 12, color: 'var(--oq-text)', fontSize: '0.9rem', lineHeight: 1.5, whiteSpace: 'pre-wrap', maxWidth: '85%' }}>
                  {streamedContent}
                  <span style={{ animation: 'pulse 1s infinite', display: 'inline-block', width: 8, height: 8, background: 'var(--oq-accent)', borderRadius: '50%', marginLeft: 4 }} />
                </div>
              )}
              {streaming && (
                <button
                  onClick={() => { if (streamControllerRef.current) streamControllerRef.current.abort() }}
                  style={{
                    alignSelf: 'flex-start',
                    background: 'var(--oq-danger-soft)',
                    border: '1px solid var(--oq-danger)',
                    color: 'var(--oq-danger)',
                    borderRadius: 6,
                    padding: '6px 12px',
                    fontSize: '0.8rem',
                    cursor: 'pointer',
                    marginTop: 8,
                  }}
                >
                  Stop streaming
                </button>
              )}
              <div ref={messagesEndRef} />
            </div>

            {/* Composer */}
            <div style={{
              padding: '16px 24px', borderTop: '1px solid var(--oq-border)',
              background: 'var(--oq-bg-elev)',
            }}>
              {error && (
                <div style={{
                  background: 'var(--oq-danger-soft)', border: '1px solid var(--oq-danger)',
                  borderRadius: 8, padding: 10, color: 'var(--oq-danger)',
                  fontSize: '0.875rem', marginBottom: 12,
                }}>
                  {error}
                </div>
              )}
              <form onSubmit={handleSendMessage} style={{ display: 'flex', gap: 10 }}>
                <textarea
                  value={input}
                  onChange={e => setInput(e.target.value)}
                  placeholder="Type a message…"
                  rows={1}
                  style={{
                    flex: 1, minHeight: 44, maxHeight: 120, padding: '10px 14px',
                    background: 'var(--oq-surface)', border: '1px solid var(--oq-border)',
                    borderRadius: 10, color: 'var(--oq-text)', fontSize: '0.9rem',
                    resize: 'vertical', fontFamily: 'inherit',
                  }}
                />
                <button
                  type="submit"
                  disabled={loading || !input.trim() || !selectedConversationId || !selectedModel}
                  style={{
                    background: 'var(--oq-accent)', color: 'var(--oq-text-inverse)',
                    border: 'none', borderRadius: 10, padding: '0 20px',
                    cursor: loading || !input.trim() || !selectedConversationId || !selectedModel ? 'not-allowed' : 'pointer',
                    fontWeight: 600, fontSize: '0.9rem',
                    opacity: (loading || !input.trim() || !selectedConversationId || !selectedModel) ? 0.5 : 1,
                  }}
                >
                  {loading ? <Loader2 size={16} style={{ animation: 'spin 0.8s linear infinite' }} /> : <Send size={16} />}
                </button>
              </form>
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
