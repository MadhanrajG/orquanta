/**
 * OrQuanta — honest "in development" page for capabilities that are not yet
 * implemented in the backend. Renders inside the dark shell. No fake metrics.
 */
import { PageHeader, Card, Badge } from './ui.jsx'

const CAPABILITIES = {
  '/playground': {
    eyebrow: 'AI Playground',
    title: 'AI Playground',
    desc: 'Run prompts against hosted open models in the browser and compare outputs side by side.',
    status: 'In development',
    bullets: ['Model selector across hosted open models', 'Streaming responses', 'Parameter controls (temperature, top-p)', 'Save and share runs'],
  },
  '/code': {
    eyebrow: 'AI Code',
    title: 'AI Code',
    desc: 'Code generation, completion and review powered by hosted open code models.',
    status: 'In development',
    bullets: ['Code completion', 'Multi-language generation', 'Inline review and refactor'],
  },
  '/gpu': {
    eyebrow: 'GPU Cloud',
    title: 'GPU Cloud',
    desc: 'Provision and manage GPU capacity across the provider ecosystem.',
    status: 'Use Deployment Wizard',
    bullets: ['Provider routing', 'Live spot pricing', 'Lifecycle management'],
  },
  '/api-keys': {
    eyebrow: 'API Keys',
    title: 'API Keys',
    desc: 'Create and rotate programmatic access keys for the API.',
    status: 'In development',
    bullets: ['Scoped keys', 'Rotation and revocation', 'Per-key usage'],
  },
}

export default function DevPage({ section }) {
  const c = CAPABILITIES[section] || {
    eyebrow: 'OrQuanta', title: 'Page', desc: '', status: 'In development', bullets: [],
  }
  return (
    <div className="oq-fade-up">
      <PageHeader
        eyebrow={c.eyebrow}
        title={c.title}
        sub={c.desc}
        actions={<Badge tone="accent">{c.status}</Badge>}
      />
      <Card style={{ padding: 28 }}>
        <div style={{ color: 'var(--oq-text-2)', lineHeight: 1.7, marginBottom: 20 }}>
          This capability is planned and not yet available in this environment. The sections below outline the intended workflow.
        </div>
        {c.bullets?.length > 0 && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
            {c.bullets.map((b) => (
              <div key={b} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '14px 16px', background: 'var(--oq-surface-2)', borderRadius: 10, border: '1px solid var(--oq-border)' }}>
                <span className="oq-dot" style={{ background: 'var(--oq-accent)' }} />
                <span style={{ fontSize: '0.875rem', color: 'var(--oq-text)' }}>{b}</span>
              </div>
            ))}
          </div>
        )}
        <div style={{ marginTop: 24, paddingTop: 20, borderTop: '1px solid var(--oq-border)', fontSize: '0.8125rem', color: 'var(--oq-text-3)' }}>
          No live data is shown because this feature is not connected to a backend yet.
        </div>
      </Card>
    </div>
  )
}