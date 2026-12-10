import { useState, useEffect, useCallback, useRef } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { API } from '../api.js'
import { notify } from './toast.jsx'

/* """ Command Palette + Keyboard Shortcuts """""""""""""""""""""""""""""
 - Cmd/Ctrl+K open command palette
 - ? show keyboard shortcuts help
 - G D go to Dashboard
 - G J go to Jobs
 - G A go to Agents
 - G C go to Costs
 - Escape close any overlay
"""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""""" */

const COMMANDS = [
  { id: 'dash', label: 'Go to Dashboard', icon: '', shortcut: 'G D', action: 'nav://dashboard' },
  { id: 'goals', label: 'Submit New Goal', icon: '', shortcut: 'N', action: 'nav://goals' },
  { id: 'jobs', label: 'View All Jobs', icon: '', shortcut: 'G J', action: 'nav://jobs' },
  { id: 'agents', label: 'Agent Monitor', icon: '', shortcut: 'G A', action: 'nav://agents' },
  { id: 'costs', label: 'Cost Analytics', icon: '', shortcut: 'G C', action: 'nav://costs' },
  { id: 'audit', label: 'Audit Log', icon: '', shortcut: 'G L', action: 'nav://audit' },
  { id: 'assistant', label: 'Open AI Assistant', icon: '', shortcut: 'A', action: 'assistant' },
  { id: 'estop', label: 'Emergency Stop ALL', icon: '', shortcut: '!', action: 'estop', danger: true },
  { id: 'prices', label: 'Compare GPU Prices', icon: '', shortcut: 'P', action: 'prices' },
  { id: 'help', label: 'Keyboard Shortcuts', icon: '', shortcut: '?', action: 'help' },
  { id: 'refresh', label: 'Refresh Dashboard', icon: '', shortcut: 'R', action: 'refresh' },
  { id: 'theme', label: 'Toggle Compact Mode', icon: '', shortcut: 'T', action: 'theme' },
]

const SHORTCUT_HELP = [
  {
    group: 'Navigation', items: [
      { keys: ['Cmd', 'K'], desc: 'Open command palette' },
      { keys: ['?'], desc: 'Show keyboard shortcuts' },
      { keys: ['G', 'D'], desc: 'Go to Dashboard' },
      { keys: ['G', 'J'], desc: 'Go to Jobs' },
      { keys: ['G', 'A'], desc: 'Go to Agents' },
      { keys: ['G', 'C'], desc: 'Go to Cost Analytics' },
      { keys: ['G', 'L'], desc: 'Go to Audit Log' },
    ]
  },
  {
    group: 'Actions', items: [
      { keys: ['N'], desc: 'New goal submission' },
      { keys: ['A'], desc: 'Open AI assistant' },
      { keys: ['P'], desc: 'Compare GPU prices' },
      { keys: ['R'], desc: 'Refresh current view' },
      { keys: ['T'], desc: 'Toggle compact mode' },
    ]
  },
  {
    group: 'Emergency', items: [
      { keys: ['!'], desc: 'Emergency stop all instances', danger: true },
    ]
  },
  {
    group: 'Global', items: [
      { keys: ['Esc'], desc: 'Close overlays / cancel' },
      { keys: ['↑', '↓'], desc: 'Navigate palette results' },
      { keys: ['Enter'], desc: 'Execute selected command' },
    ]
  },
]

function Kbd({ children }) {
  return (
    <kbd className="inline-flex items-center px-2 py-0.5 rounded text-xs font-mono"
      style={{ background: 'var(--oq-surface-2)', border: '1px solid var(--oq-border)', color: 'var(--oq-text-2)' }}>
      {children}
    </kbd>
  )
}

/* """ Keyboard Shortcuts Modal """"""""""""""""""""""""""""""""""""""""""" */
function ShortcutsModal({ onClose }) {
  return (
    <motion.div className="fixed inset-0 z-[100] flex items-center justify-center p-4" onClick={onClose}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}>
      <div className="absolute inset-0" style={{ background: 'rgba(23,25,35,0.35)', backdropFilter: 'blur(8px)' }} />
      <motion.div className="relative w-full max-w-xl rounded-2xl overflow-hidden"
        initial={{ opacity: 0, scale: 0.95, y: 10 }} animate={{ opacity: 1, scale: 1, y: 0 }} exit={{ opacity: 0, scale: 0.95, y: 10 }}
        transition={{ duration: 0.25, ease: [0.25, 0.46, 0.45, 0.94] }}
        style={{ background: 'var(--oq-surface)', border: '1px solid var(--oq-border)', boxShadow: 'var(--oq-shadow-lg)' }}
        onClick={e => e.stopPropagation()}>
        <div className="px-6 py-4 border-b flex items-center justify-between" style={{ borderColor: 'var(--oq-border)' }}>
          <div className="flex items-center gap-2">
            <span className="text-lg"></span>
            <h3 className="font-semibold" style={{ color: 'var(--oq-text)' }}>Keyboard Shortcuts</h3>
          </div>
          <button onClick={onClose} aria-label="Close keyboard shortcuts" className="text-xs"><Kbd>Esc</Kbd></button>
        </div>
        <div className="p-6 grid grid-cols-2 gap-6 max-h-96 overflow-y-auto">
          {SHORTCUT_HELP.map(group => (
            <div key={group.group}>
              <div className="text-xs font-semibold uppercase tracking-wider mb-3" style={{ color: 'var(--oq-text-3)' }}>{group.group}</div>
              <div className="space-y-2">
                {group.items.map((item, i) => (
                  <div key={i} className="flex items-center justify-between gap-4">
                    <span className="text-xs flex-1" style={{ color: item.danger ? 'var(--oq-danger)' : 'var(--oq-text-2)' }}>{item.desc}</span>
                    <div className="flex gap-1 shrink-0">
                      {item.keys.map((k, j) => <Kbd key={j}>{k}</Kbd>)}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </motion.div>
    </motion.div>
  )
}

/* """ Cmd+K Command Palette """""""""""""""""""""""""""""""""""""""""""""" */
function CommandPalette({ onClose, onNavigate }) {
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState(0)
  const inputRef = useRef(null)

  const filtered = COMMANDS.filter(c =>
    c.label.toLowerCase().includes(query.toLowerCase()) ||
    c.id.includes(query.toLowerCase())
  )

  useEffect(() => { setTimeout(() => inputRef.current?.focus(), 50) }, [])
  useEffect(() => { setSelected(0) }, [query])

  const execute = useCallback(async (cmd) => {
    onClose()
    if (cmd.action.startsWith('nav://')) {
      const raw = cmd.action.replace('nav://', '').replace(/^\/+/, '')
      onNavigate(raw ? `/${raw}` : '/')
    } else if (cmd.action === 'assistant') {
      document.getElementById('assistant-toggle')?.click()
    } else if (cmd.action === 'prices') {
      onNavigate('/pricing')
    } else if (cmd.action === 'theme') {
      document.documentElement.classList.toggle('oq-compact')
    } else if (cmd.action === 'refresh') {
      window.location.reload()
    } else if (cmd.action === 'estop') {
      if (window.confirm('Emergency stop ALL instances? This will terminate all running GPU jobs.')) {
        try {
          const token = localStorage.getItem('orquanta_token') || ''
          const res = await fetch(`${API}/api/v1/agents/emergency-stop?reason=Command%20palette%20emergency%20stop`, {
            method: 'POST',
            headers: token ? { Authorization: `Bearer ${token}` } : {},
          })
          if (res.ok) {
            notify('Emergency stop activated. All autonomous provisioning halted.', 'success')
          } else {
            const err = await res.json().catch(() => ({}))
            notify(`Emergency stop failed (${res.status}): ${err.detail || 'Unauthorized or server error'}`, 'error', 7000)
          }
 } catch {
  notify('Failed to reach OrQuanta API for emergency stop.', 'error', 7000)
 }
 }
 }
 }, [onClose, onNavigate])

 const handleKey = (e) => {
 if (e.key ==='ArrowDown') { e.preventDefault(); setSelected(s => Math.min(s + 1, filtered.length - 1)) }
 if (e.key ==='ArrowUp') { e.preventDefault(); setSelected(s => Math.max(s - 1, 0)) }
 if (e.key ==='Enter' && filtered[selected]) execute(filtered[selected])
 if (e.key ==='Escape') onClose()
 }

          return (
            <motion.div className="fixed inset-0 z-[100] flex items-start justify-center pt-24 px-4" onClick={onClose}
              initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.2 }}>
              <div className="absolute inset-0" style={{ background: 'rgba(23,25,35,0.35)', backdropFilter: 'blur(8px)' }} />
              <motion.div className="relative w-full max-w-lg rounded-2xl overflow-hidden"
                initial={{ opacity: 0, y: -20, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -20, scale: 0.96 }}
                transition={{ duration: 0.25, ease: [0.25, 0.46, 0.45, 0.94] }}
                style={{ background: 'var(--oq-surface)', border: '1px solid var(--oq-border)', boxShadow: 'var(--oq-shadow-lg)' }}
                onClick={e => e.stopPropagation()}>
                {/* Input */}
                <div className="flex items-center gap-3 px-4 py-3.5 border-b" style={{ borderColor: 'var(--oq-border)' }}>
                  <span style={{ color: 'var(--oq-text-3)' }}></span>
                  <input ref={inputRef} id="palette-input" aria-label="Search commands, pages, actions"
                    value={query} onChange={e => setQuery(e.target.value)} onKeyDown={handleKey}
                    placeholder="Search commands, pages, actions..."
                    className="flex-1 bg-transparent text-sm outline-none"
                    style={{ color: 'var(--oq-text)' }}
                  />
                  {query && <button onClick={() => setQuery('')} className="text-xs" style={{ color: 'var(--oq-text-2)' }}>Clear</button>}
                </div>

                {/* Results */}
                <motion.div className="max-h-80 overflow-y-auto py-2"
                  initial="hidden" animate="visible" variants={{ visible: { transition: { staggerChildren: 0.03 } } }}>
                  {filtered.length === 0 ? (
                    <div className="text-center py-8 text-sm" style={{ color: 'var(--oq-text-3)' }}>No commands found</div>
                  ) : (
                    filtered.map((cmd, i) => (
                      <motion.button key={cmd.id} id={`palette-cmd-${cmd.id}`}
                        variants={{ hidden: { opacity: 0, x: -8 }, visible: { opacity: 1, x: 0 } }}
                        className="w-full flex items-center gap-3 px-4 py-2.5 text-left transition-all"
                        style={{
                          background: i === selected ? 'var(--oq-accent-soft)' : 'transparent',
                          borderLeft: i === selected ? '2px solid var(--oq-accent)' : '2px solid transparent',
                        }}
                        onClick={() => execute(cmd)}
                        onMouseEnter={() => setSelected(i)}>
                        <span className="text-base w-6 text-center">{cmd.icon}</span>
                        <span className="flex-1 text-sm" style={{ color: cmd.danger ? 'var(--oq-danger)' : i === selected ? 'var(--oq-text)' : 'var(--oq-text-2)' }}>
                          {cmd.label}
                        </span>
                        <div className="flex gap-1 shrink-0">
                          {cmd.shortcut.split(' ').map((k, j) => <Kbd key={j}>{k}</Kbd>)}
                        </div>
                      </motion.button>
                    ))
                  )}
                </motion.div>
                <div className="px-4 py-2.5 border-t flex items-center gap-4 text-xs" style={{ borderColor: 'var(--oq-border)', color: 'var(--oq-text-3)' }}>
                  <span><Kbd>↑</Kbd> <Kbd>↓</Kbd> navigate</span>
                  <span><Kbd>Enter</Kbd> run</span>
                  <span><Kbd>Esc</Kbd> close</span>
                </div>
              </motion.div>
            </motion.div>
          )
        }

/* """ Main Hook + Provider """""""""""""""""""""""""""""""""""""""""""""" */

export function useCommandPalette(navigate) {
          const [paletteOpen, setPaletteOpen] = useState(false)
          const [shortcutsOpen, setShortcutsOpen] = useState(false)
          const gBuffer = useRef('')

          useEffect(() => {
            const handler = (e) => {
              const tag = document.activeElement?.tagName
              const isInput = ['INPUT', 'TEXTAREA', 'SELECT'].includes(tag)

              // Cmd/Ctrl+K
              if ((e.metaKey || e.ctrlKey) && (e.key || '').toLowerCase() === 'k') {
                e.preventDefault(); setPaletteOpen(p => !p); return
              }
              if (isInput) return

              // Escape
              if (e.key === 'Escape') { setPaletteOpen(false); setShortcutsOpen(false); return }
              // ?
              if (e.key === '?') { setShortcutsOpen(p => !p); return }
              // N - new goal
              if (e.key === 'n' || e.key === 'N') { navigate?.('/goals'); return }
              // A - assistant
              if (e.key === 'a' || e.key === 'A') { document.getElementById('assistant-toggle')?.click(); return }

              // G-prefixed two-key shortcuts
              if (e.key === 'g' || e.key === 'G') { gBuffer.current = 'g'; return }
              if (gBuffer.current === 'g') {
                gBuffer.current = ''
                if (e.key === 'd' || e.key === 'D') navigate?.('/dashboard')
                else if (e.key === 'j' || e.key === 'J') navigate?.('/jobs')
                else if (e.key === 'a' || e.key === 'A') navigate?.('/agents')
                else if (e.key === 'c' || e.key === 'C') navigate?.('/costs')
                else if (e.key === 'l' || e.key === 'L') navigate?.('/audit')
              }
            }
            window.addEventListener('keydown', handler)
            return () => window.removeEventListener('keydown', handler)
          }, [navigate])

          return { paletteOpen, setPaletteOpen, shortcutsOpen, setShortcutsOpen }
        }

        export { CommandPalette, ShortcutsModal, Kbd }


