/**
 * OrQuanta — Platform home (dark). Answers "What can I do with OrQuanta?"
 * Phase 3 sections rendered inside the authenticated app at /app#/platform.
 * Honest: no fabricated live metrics or unsupported claims.
 */
import { Link } from 'react-router-dom'
import {
  Sparkles, Layers, Code2, Cloud, Cpu, Bot, ShieldCheck, Network,
  BookOpen, CreditCard, ArrowRight, Check
} from 'lucide-react'
import { Button, Card, Badge } from '../components/ui.jsx'

const ACTIONS = [
  { to: '/models', label: 'Explore AI Models', icon: Layers, primary: true },
  { to: '/playground', label: 'Open AI Playground', icon: Sparkles },
  { to: '/deploy', label: 'Deploy AI Workload', icon: Cloud },
  { to: '/gpu', label: 'Connect Infrastructure', icon: Cpu },
]

const CAPABILITIES = [
  { icon: Sparkles, title: 'AI Playground', desc: 'Run and compare hosted open models in the browser.', to: '/playground' },
  { icon: Layers, title: 'AI Models', desc: 'Discover and deploy open models from a single catalog.', to: '/models' },
  { icon: Code2, title: 'AI Code', desc: 'Generation, completion and review with open code models.', to: '/code' },
  { icon: Cloud, title: 'Inference Cloud', desc: 'OpenAI-compatible serverless inference endpoints.', to: '/inference' },
  { icon: Cpu, title: 'GPU Cloud', desc: 'Provision GPU capacity across the provider ecosystem.', to: '/gpu' },
  { icon: Bot, title: 'Agent Platform', desc: 'Monitor autonomous agents that operate your workloads.', to: '/agents' },
  { icon: ShieldCheck, title: 'AI Security & Governance', desc: 'Audit trails, trust centre and spend governance.', to: '/audit' },
  { icon: Network, title: 'Provider Ecosystem', desc: 'Route across multiple GPU and inference providers.', to: '/pricing' },
]

export default function PlatformHome() {
  return (
    <div className="oq-fade-up">
      {/* Hero */}
      <section style={{ padding: '32px 0 20px' }}>
        <div style={{ display: 'inline-flex', marginBottom: 18 }}>
          <Badge tone="accent">The Open AI Infrastructure, Security &amp; Governance Platform</Badge>
        </div>
        <h1 className="oq-display" style={{ fontSize: 'clamp(2rem, 4vw, 3rem)', lineHeight: 1.08, maxWidth: 820 }}>
          The open platform to build, run and govern AI infrastructure.
        </h1>
        <p style={{ color: 'var(--oq-text-2)', fontSize: '1.0625rem', lineHeight: 1.7, maxWidth: 640, marginTop: 16 }}>
          Discover models, deploy inference, provision GPUs and operate autonomous agents — with security and governance built in.
        </p>
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginTop: 26 }}>
          {ACTIONS.map((a) => (
            <Link key={a.to} to={a.to} style={{ textDecoration: 'none' }}>
              <Button variant={a.primary ? 'primary' : 'secondary'} size="lg" icon={a.icon}>
                {a.label}
              </Button>
            </Link>
          ))}
        </div>
      </section>

      {/* Capabilities grid */}
      <section style={{ marginTop: 40 }}>
        <div className="oq-eyebrow" style={{ marginBottom: 14 }}>Platform capabilities</div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 16 }}>
          {CAPABILITIES.map((c) => {
            const inner = (
              <Card hover style={{ padding: 20, height: '100%' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 12 }}>
                  <div style={{ width: 36, height: 36, borderRadius: 10, background: 'var(--oq-accent-soft)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                    <c.icon size={18} color="var(--oq-accent)" />
                  </div>
                  <div style={{ fontWeight: 600 }}>{c.title}</div>
                  {c.dev && <span style={{ marginLeft: 'auto' }}><Badge>Soon</Badge></span>}
                </div>
                <div style={{ color: 'var(--oq-text-2)', fontSize: '0.875rem', lineHeight: 1.6 }}>{c.desc}</div>
              </Card>
            )
            return (
              <Link key={c.title} to={c.to} style={{ textDecoration: 'none', color: 'inherit', display: 'block' }}>
                {inner}
              </Link>
            )
          })}
        </div>
      </section>

      {/* Developer onboarding */}
      <section style={{ marginTop: 40 }}>
        <Card style={{ padding: 28, display: 'flex', gap: 24, flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between' }}>
          <div style={{ maxWidth: 560 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10 }}>
              <BookOpen size={20} color="var(--oq-accent)" />
              <h2 className="oq-display" style={{ fontSize: '1.25rem' }}>Developer documentation &amp; API</h2>
            </div>
            <p style={{ color: 'var(--oq-text-2)', lineHeight: 1.7, fontSize: '0.9375rem' }}>
              Integrate OrQuanta via a REST API and an OpenAI-compatible inference surface. Explore endpoints, create API keys and follow onboarding guides.
            </p>
            <div style={{ display: 'flex', gap: 18, marginTop: 14, flexWrap: 'wrap' }}>
              {['OpenAI-compatible inference', 'REST API', 'API keys &amp; quotas'].map((f) => (
                <span key={f} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--oq-text-2)', fontSize: '0.8125rem' }}>
                  <Check size={14} color="var(--oq-success)" /> <span dangerouslySetInnerHTML={{ __html: f }} />
                </span>
              ))}
            </div>
          </div>
          <div style={{ display: 'flex', gap: 10 }}>
            <Link to="/api-keys" style={{ textDecoration: 'none' }}><Button variant="secondary" icon={Code2}>API Keys</Button></Link>
            <Link to="/models" style={{ textDecoration: 'none' }}><Button variant="primary" icon={ArrowRight}>Get started</Button></Link>
          </div>
        </Card>
      </section>

      {/* Pricing / CTA */}
      <section style={{ marginTop: 40, marginBottom: 16 }}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 16 }}>
          <Card style={{ padding: 22 }}>
            <div className="oq-eyebrow" style={{ marginBottom: 8 }}>Usage &amp; billing</div>
            <div style={{ fontSize: '1.125rem', fontWeight: 600, marginBottom: 6 }}>Pay for what you use</div>
            <p style={{ color: 'var(--oq-text-2)', fontSize: '0.875rem', lineHeight: 1.6 }}>Track spend, set budgets and manage plans from one place.</p>
            <div style={{ marginTop: 16 }}><Link to="/billing" style={{ textDecoration: 'none' }}><Button variant="secondary" size="sm" icon={CreditCard}>View billing</Button></Link></div>
          </Card>
          <Card style={{ padding: 22 }}>
            <div className="oq-eyebrow" style={{ marginBottom: 8 }}>Get started</div>
            <div style={{ fontSize: '1.125rem', fontWeight: 600, marginBottom: 6 }}>Deploy your first workload</div>
            <p style={{ color: 'var(--oq-text-2)', fontSize: '0.875rem', lineHeight: 1.6 }}>Choose a model or GPU and launch through the deployment wizard.</p>
            <div style={{ marginTop: 16 }}><Link to="/deploy" style={{ textDecoration: 'none' }}><Button variant="primary" size="sm" icon={ArrowRight}>Open wizard</Button></Link></div>
          </Card>
        </div>
      </section>

      <p style={{ color: 'var(--oq-text-3)', fontSize: '0.75rem', marginTop: 8 }}>
        All platform modules are connected to live OrQuanta APIs. Mock mode is explicitly labelled when provider credentials are unconfigured.
      </p>
    </div>
  )
}