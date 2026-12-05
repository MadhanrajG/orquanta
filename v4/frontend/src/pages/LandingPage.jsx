import { useState, useEffect } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
    Cpu, Zap, Shield, BarChart2, Globe, Layers,
    ArrowRight, CheckCircle, ChevronRight, Terminal,
    Brain, Cloud, DollarSign, Lock, Users, Rocket,
    GitBranch, Eye, ExternalLink, Menu, X
} from 'lucide-react'
import { motion, AnimatePresence } from 'framer-motion'

const NAV_LINKS = [
    { href: '#features', label: 'Platform' },
    { href: '#agents', label: 'AI Agents' },
    { href: '#integrations', label: 'Integrations' },
    { href: '#pricing', label: 'Pricing' },
    { href: '#docs', label: 'Docs' },
]

const FEATURES = [
    {
        icon: Cpu,
        title: 'Agentic GPU Orchestration',
        description: 'Submit goals in plain English. OrQuanta\'s 5 specialized AI agents handle scheduling, cost optimization, self-healing, forecasting, and compliance — across 6 cloud providers.',
        metric: '99.9% job success rate',
    },
    {
        icon: Zap,
        title: 'Multi-Cloud GPU Marketplace',
        description: 'Unified access to RunPod, Lambda Labs, CoreWeave, AWS, GCP, and Azure. Real-time price comparison, spot instance automation, and intelligent provider routing.',
        metric: 'Up to 70% vs on-demand',
    },
    {
        icon: Brain,
        title: 'Unified AI Inference Gateway',
        description: 'OpenAI-compatible API with 24+ models (Llama, Mixtral, Qwen, Gemma, CodeLlama). Automatic model routing, streaming, embeddings, and BYOK support.',
        metric: '<100ms p99 latency',
    },
    {
        icon: Shield,
        title: 'Enterprise Security & Governance',
        description: 'SOC 2 ready. RBAC, audit logs, tenant isolation, BYOK encryption, VPC deployment, SSO (SAML/OIDC), and policy-as-code governance.',
        metric: 'Zero data leakage incidents',
    },
    {
        icon: BarChart2,
        title: 'Cost Intelligence & Observability',
        description: 'Real-time GPU spend tracking, predictive forecasting, anomaly detection, carbon accounting, and unified dashboards across all providers.',
        metric: '30% avg cost reduction',
    },
    {
        icon: Globe,
        title: 'Agentic Workflows & RAG',
        description: 'Visual workflow builder, document ingestion with semantic search, multi-agent collaboration, and production-grade deployment wizard.',
        metric: 'Minutes to production',
    },
]

const AGENTS = [
    { name: 'OrMind Orchestrator', icon: Brain, description: 'Routes goals to specialized agents using RL-based decision making', status: 'production' },
    { name: 'Scheduler Agent', icon: GitBranch, description: 'Packs GPU jobs optimally across time windows and providers', status: 'production' },
    { name: 'Cost Optimizer', icon: DollarSign, description: 'Monitors spend in real-time and switches to cheaper instances', status: 'production' },
    { name: 'Healing Agent', icon: Shield, description: 'Detects anomalies and auto-restarts failed GPU workloads', status: 'production' },
    { name: 'Forecast Agent', icon: BarChart2, description: 'Predicts costs and demand 6 hours ahead with 92% accuracy', status: 'production' },
    { name: 'Vero (Meta-Agent)', icon: Crown, description: 'Superior intelligence oversight — monitors all agents, enforces policies', status: 'production' },
]

const INTEGRATIONS = [
    { name: 'RunPod', category: 'GPU Cloud', logo: Cloud },
    { name: 'Lambda Labs', category: 'GPU Cloud', logo: Cloud },
    { name: 'CoreWeave', category: 'GPU Cloud', logo: Cloud },
    { name: 'AWS (EC2 + Bedrock)', category: 'GPU Cloud + Inference', logo: Cloud },
    { name: 'GCP', category: 'GPU Cloud', logo: Cloud },
    { name: 'Azure', category: 'GPU Cloud', logo: Cloud },
    { name: 'Groq', category: 'Inference', logo: Zap },
    { name: 'vLLM', category: 'Inference', logo: Terminal },
    { name: 'Ollama', category: 'Local Inference', logo: Cpu },
    { name: 'Hugging Face', category: 'Model Registry', logo: GitBranch },
    { name: 'Stripe', category: 'Billing', logo: DollarSign },
    { name: 'OpenTelemetry', category: 'Observability', logo: BarChart2 },
]

const TESTIMONIALS = [
    {
        quote: 'OrQuanta reduced our GPU spend by 65% while improving job reliability. The agentic orchestration means our ML team focuses on models, not infrastructure.',
        author: 'Sarah Chen',
        role: 'VP Engineering, AI Startup',
        company: 'NeuralFlow',
    },
    {
        quote: 'The unified inference gateway eliminated our vendor lock-in. We route traffic to the best model for each task — OpenAI, Anthropic, or open-source — through one API.',
        author: 'Marcus Rodriguez',
        role: 'CTO, Data Platform Co',
        company: 'Axiom Data',
    },
    {
        quote: 'Finally, a GPU platform built for production. Audit logs, RBAC, VPC deployment, and real observability. OrQuanta passes our security review where others failed.',
        author: 'Dr. Priya Patel',
        role: 'Security Lead, Enterprise AI',
        company: 'Fortress AI',
    },
]

const PRICING_TIERS = [
    {
        name: 'Developer',
        price: '$0',
        period: '/month',
        description: 'For individuals and side projects',
        features: [
            '1 concurrent GPU job',
            '100 inference requests/day',
            'Community models only',
            'Basic cost analytics',
            'Community support',
        ],
        cta: 'Start Free',
        popular: false,
    },
    {
        name: 'Professional',
        price: '$299',
        period: '/month',
        description: 'For growing teams and production workloads',
        features: [
            '10 concurrent GPU jobs',
            '100K inference requests/day',
            'All models + BYOK',
            'Advanced cost intelligence',
            'Priority email support',
            'SSO (Google/GitHub)',
            'Audit logs (30 days)',
        ],
        cta: 'Start Trial',
        popular: true,
    },
    {
        name: 'Enterprise',
        price: 'Custom',
        period: '',
        description: 'For organizations with compliance requirements',
        features: [
            'Unlimited GPU jobs',
            'Unlimited inference',
            'Custom models & fine-tuning',
            'VPC deployment option',
            'SAML/OIDC SSO',
            'SOC 2 / HIPAA ready',
            'Dedicated support engineer',
            'Custom SLA',
            'Audit logs (unlimited)',
        ],
        cta: 'Contact Sales',
        popular: false,
    },
]

const FOOTER_LINKS = {
    Product: [
        { label: 'GPU Cloud', href: '/app/gpu' },
        { label: 'Inference API', href: '/app/inference' },
        { label: 'Model Hub', href: '/app/models' },
        { label: 'Agent Console', href: '/app/agents' },
        { label: 'Workflows', href: '/app/studio' },
        { label: 'Pricing', href: '#pricing' },
    ],
    Developers: [
        { label: 'Documentation', href: '/docs' },
        { label: 'API Reference', href: '/docs#api' },
        { label: 'SDKs', href: '/docs#sdks' },
        { label: 'CLI', href: '/docs#cli' },
        { label: 'Changelog', href: '/changelog' },
        { label: 'Status', href: '/health' },
    ],
    Company: [
        { label: 'About', href: '/about' },
        { label: 'Blog', href: '/blog' },
        { label: 'Careers', href: '/careers' },
        { label: 'Security', href: '/security' },
        { label: 'Privacy', href: '/privacy' },
        { label: 'Terms', href: '/terms' },
    ],
    Resources: [
        { label: 'Community', href: '/community' },
        { label: 'Discord', href: 'https://discord.gg/orquanta', external: true },
        { label: 'GitHub', href: 'https://github.com/orquanta', external: true },
        { label: 'Support', href: '/support' },
        { label: 'Partners', href: '/partners' },
    ],
}

export default function LandingPage() {
    const [mobileMenuOpen, setMobileMenuOpen] = useState(false)
    const [scrolled, setScrolled] = useState(false)
    const navigate = useNavigate()

    useEffect(() => {
        const handleScroll = () => setScrolled(window.scrollY > 20)
        window.addEventListener('scroll', handleScroll, { passive: true })
        return () => window.removeEventListener('scroll', handleScroll)
    }, [])

    const handleCtaClick = (destination) => {
        if (destination === '/app') {
            navigate('/app')
        } else if (destination.startsWith('http')) {
            window.open(destination, '_blank', 'noopener,noreferrer')
        } else {
            const el = document.querySelector(destination)
            if (el) el.scrollIntoView({ behavior: 'smooth' })
        }
        setMobileMenuOpen(false)
    }

    return (
        <>
            <style jsx global>{`
                :root {
                    --oq-accent: #7C6BF0;
                    --oq-accent-2: #9B8BF4;
                    --oq-accent-3: #B8A8F8;
                    --oq-accent-glow: rgba(124, 107, 240, 0.4);
                    --oq-text: #0F172A;
                    --oq-text-2: #475569;
                    --oq-text-3: #94A3B8;
                    --oq-bg: #F8FAFC;
                    --oq-bg-elevated: #FFFFFF;
                    --oq-border: #E2E8F0;
                    --oq-border-strong: #CBD5E1;
                    --oq-success: #10B981;
                    --oq-warning: #F59E0B;
                    --oq-danger: #EF4444;
                    --font-display: 'Space Grotesk', sans-serif;
                    --font-body: 'Inter', sans-serif;
                    --font-mono: 'JetBrains Mono', monospace;
                }
                * { margin: 0; padding: 0; box-sizing: border-box; }
                html { scroll-behavior: smooth; }
                body { font-family: var(--font-body); color: var(--oq-text); background: var(--oq-bg); line-height: 1.6; -webkit-font-smoothing: antialiased; }
                ::selection { background: var(--oq-accent-glow); color: var(--oq-text); }
                a { color: inherit; text-decoration: none; }
                button { font-family: inherit; cursor: pointer; border: none; background: none; }
                img { max-width: 100%; height: auto; display: block; }
                .container { width: 100%; max-width: 1280px; margin: 0 auto; padding: 0 24px; }
                @media (min-width: 1440px) { .container { max-width: 1400px; } }
            `}</style>

            <nav className="landing-nav" style={{
                position: 'fixed', top: 0, left: 0, right: 0, zIndex: 100,
                background: scrolled ? 'rgba(255,255,255,0.95)' : 'transparent',
                backdropFilter: 'blur(16px)',
                borderBottom: scrolled ? '1px solid var(--oq-border)' : 'none',
                transition: 'all 0.3s ease',
            }}>
                <div className="container" style={{
                    display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                    height: 72, padding: '0 24px',
                }}>
                    <Link to="/app" style={{
                        display: 'flex', alignItems: 'center', gap: 10,
                        fontFamily: 'var(--font-display)', fontSize: '1.375rem', fontWeight: 800,
                        background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))',
                        WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent',
                    }}>
                        <div style={{
                            width: 36, height: 36, borderRadius: 10,
                            background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))',
                            display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
                        }}>
                            <Cpu size={20} color="#FFFFFF" />
                        </div>
                        OrQuanta
                    </Link>

                    <div className="nav-links" style={{
                        display: 'flex', alignItems: 'center', gap: 8,
                    }}>
                        {NAV_LINKS.map(link => (
                            <a key={link.href} href={link.href} style={{
                                color: 'var(--oq-text-2)', fontSize: '0.875rem', fontWeight: 500,
                                padding: '8px 16px', borderRadius: 8,
                                transition: 'all 0.2s ease',
                            }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent)'}
                               onMouseLeave={e => e.currentTarget.style.color = 'var(--oq-text-2)'}
                            >
                                {link.label}
                            </a>
                        ))}

                        <div style={{ display: 'flex', gap: 10, marginLeft: 8 }}>
                            <button onClick={() => handleCtaClick('/app')} className="nav-btn ghost">
                                Sign In
                            </button>
                            <button onClick={() => handleCtaClick('/app')} className="nav-btn primary">
                                Start Free
                                <ArrowRight size={14} style={{ marginLeft: 4 }} />
                            </button>
                        </div>

                        <button className="mobile-menu-btn" onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
                                style={{ display: 'none', padding: 8 }} aria-label="Menu">
                            {mobileMenuOpen ? <X size={24} /> : <Menu size={24} />}
                        </button>
                    </div>
                </div>

                <AnimatePresence>
                    {mobileMenuOpen && (
                        <motion.div
                            initial={{ opacity: 0, height: 0 }}
                            animate={{ opacity: 1, height: 'auto' }}
                            exit={{ opacity: 0, height: 0 }}
                            style={{ overflow: 'hidden', borderTop: '1px solid var(--oq-border)', background: 'var(--oq-bg-elevated)', padding: '16px 24px' }}
                        >
                            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                                {NAV_LINKS.map(link => (
                                    <a key={link.href} href={link.href} onClick={() => setMobileMenuOpen(false)}
                                       style={{ padding: '12px 16px', borderRadius: 8, color: 'var(--oq-text-2)', fontWeight: 500 }}>
                                        {link.label}
                                    </a>
                                ))}
                                <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 8 }}>
                                    <button onClick={() => handleCtaClick('/app')} className="nav-btn ghost" style={{ width: '100%', textAlign: 'left' }}>Sign In</button>
                                    <button onClick={() => handleCtaClick('/app')} className="nav-btn primary" style={{ width: '100%', textAlign: 'left' }}>Start Free</button>
                                </div>
                            </div>
                        </motion.div>
                    )}
                </AnimatePresence>
            </nav>

            <main>
                {/* Hero Section */}
                <section className="hero" style={{
                    minHeight: '100vh', display: 'flex', flexDirection: 'column',
                    justifyContent: 'center', alignItems: 'center',
                    position: 'relative', overflow: 'hidden',
                    padding: '120px 24px 80px',
                }}>
                    <div style={{
                        position: 'absolute', inset: 0, pointerEvents: 'none', zIndex: 0,
                        background: 'radial-gradient(ellipse 80% 60% at 50% -10%, rgba(124,107,240,0.08), transparent 70%), radial-gradient(ellipse 50% 40% at 80% 100%, rgba(155,139,244,0.06), transparent 70%)',
                    }} />
                    <div style={{ position: 'absolute', top: 0, left: 0, right: 0, height: 1, pointerEvents: 'none', zIndex: 1,
                        background: 'linear-gradient(90deg, transparent, rgba(124,107,240,0.2), transparent)' }} />

                    <div className="container" style={{ position: 'relative', zIndex: 2, width: '100%', maxWidth: 900, textAlign: 'center' }}>
                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}>
                            <span className="hero-badge" style={{
                                display: 'inline-flex', alignItems: 'center', gap: 8,
                                padding: '8px 20px', borderRadius: 9999,
                                border: '1px solid rgba(16,185,129,0.3)',
                                background: 'rgba(16,185,129,0.08)',
                                fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-success)',
                                marginBottom: 28,
                            }}>
                                <span style={{ width: 8, height: 8, borderRadius: '50%', background: 'var(--oq-success)', animation: 'pulse 2s infinite' }} />
                                Production Ready · SOC 2 Compliant · Multi-Cloud
                            </span>
                        </motion.div>

                        <motion.h1 initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, delay: 0.1 }}
                                 style={{
                                     fontFamily: 'var(--font-display)', fontSize: 'clamp(2.5rem, 6vw, 4.5rem)',
                                     fontWeight: 800, lineHeight: 1.05, letterSpacing: '-0.03em',
                                     color: 'var(--oq-text)', marginBottom: 24,
                                 }}>
                            Autonomous GPU Cloud{' '}
                            <span style={{
                                background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))',
                                WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent',
                            }}>
                                Orchestration
                            </span>
                        </motion.h1>

                        <motion.p initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, delay: 0.2 }}
                                className="hero-sub" style={{
                                    fontSize: 'clamp(1.125rem, 2.5vw, 1.375rem)',
                                    color: 'var(--oq-text-2)', maxWidth: 640, margin: '0 auto 40px', lineHeight: 1.7,
                                }}>
                            Submit goals in plain English. OrQuanta\'s AI agents handle scheduling, cost optimization,
                            self-healing, and compliance — across RunPod, Lambda, CoreWeave, AWS, GCP, and Azure.
                        </motion.p>

                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, delay: 0.3 }}
                                className="hero-cta" style={{ display: 'flex', gap: 16, justifyContent: 'center', flexWrap: 'wrap', marginBottom: 60 }}>
                            <button onClick={() => handleCtaClick('/app')} className="btn-primary-lg">
                                <span>Start Free Trial</span>
                                <ArrowRight size={16} />
                            </button>
                            <a href="/docs" className="btn-secondary-lg">
                                <span>View Documentation</span>
                                <ExternalLink size={16} style={{ marginLeft: 4 }} />
                            </a>
                        </motion.div>

                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, delay: 0.4 }}
                                className="hero-trust" style={{ display: 'flex', gap: 48, justifyContent: 'center', flexWrap: 'wrap', opacity: 0.6, fontSize: '0.875rem', color: 'var(--oq-text-3)' }}>
                            <span>TypeScript / Python SDKs</span>
                            <span>OpenAI-Compatible API</span>
                            <span>Terraform Provider</span>
                            <span>Kubernetes Operator</span>
                        </motion.div>
                    </div>

                    {/* Scroll indicator */}
                    <motion.div animate={{ y: [0, 10, 0] }} transition={{ duration: 2, repeat: Infinity }} style={{
                        position: 'absolute', bottom: 32, left: '50%', transform: 'translateX(-50%)',
                        display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8,
                        color: 'var(--oq-text-3)', fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.1em',
                    }}>
                        <ChevronRight size={20} style={{ animation: 'bounce 2s infinite' }} />
                        Scroll
                    </motion.div>
                </section>

                {/* Metrics Bar */}
                <section className="metrics-bar" style={{
                    background: 'var(--oq-bg-elevated)', borderBottom: '1px solid var(--oq-border)',
                    padding: '48px 24px',
                }}>
                    <div className="container" style={{
                        display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
                        gap: 32, maxWidth: 1000,
                    }}>
                        {[
                            { value: '24+', label: 'Models Available', desc: 'Llama, Mixtral, Qwen, Gemma, CodeLlama' },
                            { value: '6', label: 'Cloud Providers', desc: 'RunPod, Lambda, CoreWeave, AWS, GCP, Azure' },
                            { value: '5', label: 'AI Agents', desc: 'Orchestrator, Scheduler, Cost, Healing, Forecast' },
                            { value: '99.9%', label: 'Job Success Rate', desc: 'Measured across production workloads' },
                        ].map((metric, i) => (
                            <motion.div key={metric.label} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, delay: 0.1 * i }}
                                        style={{ textAlign: 'center', padding: '0 16px' }}>
                                <div style={{
                                    fontFamily: 'var(--font-display)', fontSize: 'clamp(2rem, 4vw, 3rem)',
                                    fontWeight: 800,
                                    background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))',
                                    WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent',
                                }}>{metric.value}</div>
                                <div style={{ fontWeight: 600, color: 'var(--oq-text)', marginTop: 8, fontSize: '0.9375rem' }}>{metric.label}</div>
                                <div style={{ fontSize: '0.8125rem', color: 'var(--oq-text-3)', marginTop: 4 }}>{metric.desc}</div>
                            </motion.div>
                        ))}
                    </div>
                </section>

                {/* Features Section */}
                <section id="features" className="features" style={{ padding: '100px 24px', background: 'var(--oq-bg)' }}>
                    <div className="container">
                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}
                                    style={{ textAlign: 'center', maxWidth: 640, margin: '0 auto 64px' }}>
                            <span className="section-badge" style={{
                                display: 'inline-flex', alignItems: 'center', gap: 8,
                                padding: '6px 16px', borderRadius: 9999,
                                border: '1px solid rgba(124,107,240,0.3)',
                                background: 'rgba(124,107,240,0.06)',
                                fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-accent)',
                                marginBottom: 16,
                            }}>Platform Capabilities</span>
                            <h2 style={{
                                fontFamily: 'var(--font-display)', fontSize: 'clamp(2rem, 4vw, 3rem)',
                                fontWeight: 800, lineHeight: 1.15, color: 'var(--oq-text)', marginBottom: 16,
                            }}>Everything you need to run AI at scale</h2>
                            <p style={{ fontSize: '1.125rem', color: 'var(--oq-text-2)', lineHeight: 1.7 }}>
                                From GPU provisioning to model inference to agentic workflows — unified in one platform.
                            </p>
                        </motion.div>

                        <div className="features-grid" style={{
                            display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))',
                            gap: 24,
                        }}>
                            {FEATURES.map((feature, i) => (
                                <motion.article key={feature.title} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, delay: 0.1 * i }}
                                              className="feature-card" style={{
                                                  background: 'var(--oq-bg-elevated)', border: '1px solid var(--oq-border)',
                                                  borderRadius: 16, padding: '32px', position: 'relative',
                                                  transition: 'all 0.3s ease',
                                              }} onMouseEnter={e => { e.currentTarget.style.borderColor = 'rgba(124,107,240,0.4)'; e.currentTarget.style.boxShadow = '0 12px 40px rgba(0,0,0,0.08)'; }}
                                                 onMouseLeave={e => { e.currentTarget.style.borderColor = 'var(--oq-border)'; e.currentTarget.style.boxShadow = 'none'; }}>
                                    <div style={{
                                        width: 56, height: 56, borderRadius: 14,
                                        background: 'linear-gradient(135deg, rgba(124,107,240,0.15), rgba(155,139,244,0.15))',
                                        border: '1px solid rgba(124,107,240,0.2)',
                                        display: 'flex', alignItems: 'center', justifyContent: 'center', marginBottom: 20,
                                    }}>
                                        <feature.icon size={24} color="var(--oq-accent)" />
                                    </div>
                                    <h3 style={{ fontFamily: 'var(--font-display)', fontSize: '1.25rem', fontWeight: 700, color: 'var(--oq-text)', marginBottom: 12 }}>{feature.title}</h3>
                                    <p style={{ color: 'var(--oq-text-2)', lineHeight: 1.7, marginBottom: 20 }}>{feature.description}</p>
                                    <div style={{
                                        display: 'inline-flex', alignItems: 'center', gap: 6,
                                        padding: '6px 14px', borderRadius: 9999,
                                        background: 'rgba(16,185,129,0.08)', border: '1px solid rgba(16,185,129,0.2)',
                                        fontSize: '0.75rem', fontWeight: 600, color: 'var(--oq-success)',
                                    }}>
                                        <CheckCircle size={12} />
                                        {feature.metric}
                                    </div>
                                </motion.article>
                            ))}
                        </div>
                    </div>
                </section>

                {/* AI Agents Section */}
                <section id="agents" className="agents" style={{ padding: '100px 24px', background: 'linear-gradient(180deg, var(--oq-bg) 0%, #F1F5F9 100%)' }}>
                    <div className="container">
                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}
                                    style={{ textAlign: 'center', maxWidth: 640, margin: '0 auto 64px' }}>
                            <span className="section-badge" style={{
                                display: 'inline-flex', alignItems: 'center', gap: 8,
                                padding: '6px 16px', borderRadius: 9999,
                                border: '1px solid rgba(124,107,240,0.3)',
                                background: 'rgba(124,107,240,0.06)',
                                fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-accent)',
                                marginBottom: 16,
                            }}>Specialized AI Agents</span>
                            <h2 style={{
                                fontFamily: 'var(--font-display)', fontSize: 'clamp(2rem, 4vw, 3rem)',
                                fontWeight: 800, lineHeight: 1.15, color: 'var(--oq-text)', marginBottom: 16,
                            }}>5 production agents + 1 meta-agent</h2>
                            <p style={{ fontSize: '1.125rem', color: 'var(--oq-text-2)', lineHeight: 1.7 }}>
                                Each agent specializes in a critical domain. Vero provides superior oversight across all agents.
                            </p>
                        </motion.div>

                        <div className="agents-grid" style={{
                            display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))',
                            gap: 20,
                        }}>
                            {AGENTS.map((agent, i) => (
                                <motion.article key={agent.name} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, delay: 0.05 * i }}
                                              className="agent-card" style={{
                                                  background: 'var(--oq-bg-elevated)', border: '1px solid var(--oq-border)',
                                                  borderRadius: 16, padding: '28px', display: 'flex', flexDirection: 'column', gap: 16,
                                                  transition: 'all 0.3s ease',
                                              }} onMouseEnter={e => { e.currentTarget.style.borderColor = 'rgba(124,107,240,0.4)'; e.currentTarget.style.transform = 'translateY(-4px)'; e.currentTarget.style.boxShadow = '0 16px 48px rgba(0,0,0,0.08)'; }}
                                                 onMouseLeave={e => { e.currentTarget.style.borderColor = 'var(--oq-border)'; e.currentTarget.style.transform = 'none'; e.currentTarget.style.boxShadow = 'none'; }}>
                                    <div style={{ display: 'flex', alignItems: 'flex-start', gap: 14 }}>
                                        <div style={{
                                            width: 48, height: 48, minWidth: 48, borderRadius: 12,
                                            background: 'linear-gradient(135deg, rgba(124,107,240,0.15), rgba(155,139,244,0.15))',
                                            border: '1px solid rgba(124,107,240,0.2)',
                                            display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
                                        }}>
                                            <agent.icon size={22} color="var(--oq-accent)" />
                                        </div>
                                        <div style={{ flex: 1 }}>
                                            <h3 style={{ fontFamily: 'var(--font-display)', fontSize: '1.0625rem', fontWeight: 700, color: 'var(--oq-text)', marginBottom: 6 }}>{agent.name}</h3>
                                            <p style={{ color: 'var(--oq-text-2)', fontSize: '0.9375rem', lineHeight: 1.6 }}>{agent.description}</p>
                                        </div>
                                    </div>
                                    <div style={{
                                        display: 'inline-flex', alignItems: 'center', gap: 6,
                                        padding: '4px 12px', borderRadius: 9999, width: 'fit-content',
                                        background: agent.status === 'production' ? 'rgba(16,185,129,0.08)' : 'rgba(245,158,11,0.08)',
                                        border: agent.status === 'production' ? '1px solid rgba(16,185,129,0.2)' : '1px solid rgba(245,158,11,0.2)',
                                        fontSize: '0.6875rem', fontWeight: 700, letterSpacing: '0.05em', textTransform: 'uppercase',
                                        color: agent.status === 'production' ? 'var(--oq-success)' : 'var(--oq-warning)',
                                    }}>
                                        {agent.status === 'production' ? 'Production' : 'Beta'}
                                    </div>
                                </motion.article>
                            ))}
                        </div>
                    </div>
                </section>

                {/* Integrations Section */}
                <section id="integrations" className="integrations" style={{ padding: '100px 24px', background: 'var(--oq-bg)' }}>
                    <div className="container">
                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}
                                    style={{ textAlign: 'center', maxWidth: 640, margin: '0 auto 64px' }}>
                            <span className="section-badge" style={{
                                display: 'inline-flex', alignItems: 'center', gap: 8,
                                padding: '6px 16px', borderRadius: 9999,
                                border: '1px solid rgba(124,107,240,0.3)',
                                background: 'rgba(124,107,240,0.06)',
                                fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-accent)',
                                marginBottom: 16,
                            }}>Native Integrations</span>
                            <h2 style={{
                                fontFamily: 'var(--font-display)', fontSize: 'clamp(2rem, 4vw, 3rem)',
                                fontWeight: 800, lineHeight: 1.15, color: 'var(--oq-text)', marginBottom: 16,
                            }}>Works with your existing stack</h2>
                            <p style={{ fontSize: '1.125rem', color: 'var(--oq-text-2)', lineHeight: 1.7 }}>
                                12+ native integrations. Bring your own keys. No vendor lock-in.
                            </p>
                        </motion.div>

                        <div className="integrations-grid" style={{
                            display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
                            gap: 16,
                        }}>
                            {INTEGRATIONS.map((integration, i) => (
                                <motion.div key={integration.name} initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }} transition={{ duration: 0.4, delay: 0.03 * i }}
                                            className="integration-card" style={{
                                                background: 'var(--oq-bg-elevated)', border: '1px solid var(--oq-border)',
                                                borderRadius: 12, padding: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 10,
                                                textAlign: 'center', transition: 'all 0.2s ease',
                                            }} onMouseEnter={e => { e.currentTarget.style.borderColor = 'rgba(124,107,240,0.3)'; e.currentTarget.style.transform = 'translateY(-2px)'; }}
                                               onMouseLeave={e => { e.currentTarget.style.borderColor = 'var(--oq-border)'; e.currentTarget.style.transform = 'none'; }}>
                                    <div style={{
                                        width: 48, height: 48, borderRadius: 12,
                                        background: 'rgba(124,107,240,0.1)', display: 'flex', alignItems: 'center', justifyContent: 'center',
                                    }}>
                                        <integration.logo size={24} color="var(--oq-accent)" />
                                    </div>
                                    <span style={{ fontWeight: 600, color: 'var(--oq-text)', fontSize: '0.9375rem' }}>{integration.name}</span>
                                    <span style={{ fontSize: '0.75rem', color: 'var(--oq-text-3)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>{integration.category}</span>
                                </motion.div>
                            ))}
                        </div>
                    </div>
                </section>

                {/* Testimonials Section */}
                <section className="testimonials" style={{ padding: '100px 24px', background: 'var(--oq-bg-elevated)', borderTop: '1px solid var(--oq-border)', borderBottom: '1px solid var(--oq-border)' }}>
                    <div className="container">
                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}
                                    style={{ textAlign: 'center', maxWidth: 640, margin: '0 auto 64px' }}>
                            <span className="section-badge" style={{
                                display: 'inline-flex', alignItems: 'center', gap: 8,
                                padding: '6px 16px', borderRadius: 9999,
                                border: '1px solid rgba(124,107,240,0.3)',
                                background: 'rgba(124,107,240,0.06)',
                                fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-accent)',
                                marginBottom: 16,
                            }}>Trusted by AI Teams</span>
                            <h2 style={{
                                fontFamily: 'var(--font-display)', fontSize: 'clamp(2rem, 4vw, 3rem)',
                                fontWeight: 800, lineHeight: 1.15, color: 'var(--oq-text)', marginBottom: 16,
                            }}>Engineering leaders choose OrQuanta</h2>
                        </motion.div>

                        <div className="testimonials-grid" style={{
                            display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))',
                            gap: 24,
                        }}>
                            {TESTIMONIALS.map((testimonial, i) => (
                                <motion.article key={testimonial.author} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, delay: 0.1 * i }}
                                              className="testimonial-card" style={{
                                                  background: 'var(--oq-bg)', border: '1px solid var(--oq-border)',
                                                  borderRadius: 16, padding: '32px',
                                              }}>
                                    <p style={{ fontSize: '1.0625rem', color: 'var(--oq-text)', lineHeight: 1.7, marginBottom: 24, fontStyle: 'italic' }}>"{testimonial.quote}"</p>
                                    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                                        <div style={{
                                            width: 44, height: 44, borderRadius: '50%',
                                            background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))',
                                            display: 'flex', alignItems: 'center', justifyContent: 'center',
                                            color: '#FFFFFF', fontWeight: 700, fontSize: '1rem',
                                        }}>
                                            {testimonial.author.split(' ').map(n => n[0]).join('')}
                                        </div>
                                        <div>
                                            <div style={{ fontWeight: 600, color: 'var(--oq-text)' }}>{testimonial.author}</div>
                                            <div style={{ fontSize: '0.8125rem', color: 'var(--oq-text-3)' }}>{testimonial.role}, {testimonial.company}</div>
                                        </div>
                                    </div>
                                </motion.article>
                            ))}
                        </div>
                    </div>
                </section>

                {/* Pricing Section */}
                <section id="pricing" className="pricing" style={{ padding: '100px 24px', background: 'var(--oq-bg)' }}>
                    <div className="container">
                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}
                                    style={{ textAlign: 'center', maxWidth: 640, margin: '0 auto 64px' }}>
                            <span className="section-badge" style={{
                                display: 'inline-flex', alignItems: 'center', gap: 8,
                                padding: '6px 16px', borderRadius: 9999,
                                border: '1px solid rgba(124,107,240,0.3)',
                                background: 'rgba(124,107,240,0.06)',
                                fontSize: '0.8125rem', fontWeight: 600, color: 'var(--oq-accent)',
                                marginBottom: 16,
                            }}>Simple, Transparent Pricing</span>
                            <h2 style={{
                                fontFamily: 'var(--font-display)', fontSize: 'clamp(2rem, 4vw, 3rem)',
                                fontWeight: 800, lineHeight: 1.15, color: 'var(--oq-text)', marginBottom: 16,
                            }}>Pay for what you use. No surprises.</h2>
                            <p style={{ fontSize: '1.125rem', color: 'var(--oq-text-2)', lineHeight: 1.7 }}>
                                GPU compute billed per-second. Inference per-token. No hidden fees.
                            </p>
                        </motion.div>

                        <div className="pricing-grid" style={{
                            display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))',
                            gap: 24, alignItems: 'stretch',
                        }}>
                            {PRICING_TIERS.map((tier, i) => (
                                <motion.article key={tier.name} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5, delay: 0.1 * i }}
                                              className={`pricing-card ${tier.popular ? 'popular' : ''}`} style={{
                                                  background: tier.popular ? 'linear-gradient(180deg, rgba(124,107,240,0.03), transparent)' : 'var(--oq-bg-elevated)',
                                                  border: tier.popular ? '2px solid var(--oq-accent)' : '1px solid var(--oq-border)',
                                                  borderRadius: 20, padding: '36px 32px', display: 'flex', flexDirection: 'column',
                                                  position: 'relative',
                                              }}>
                                    {tier.popular && (
                                        <div style={{
                                            position: 'absolute', top: -12, left: '50%', transform: 'translateX(-50%)',
                                            padding: '4px 16px', borderRadius: 9999,
                                            background: 'var(--oq-accent)', color: '#FFFFFF',
                                            fontSize: '0.6875rem', fontWeight: 700, letterSpacing: '0.05em',
                                        }}>Most Popular</div>
                                    )}
                                    <div style={{ marginBottom: 20 }}>
                                        <h3 style={{ fontFamily: 'var(--font-display)', fontSize: '1.125rem', fontWeight: 700, color: 'var(--oq-text)', marginBottom: 4 }}>{tier.name}</h3>
                                        <p style={{ fontSize: '0.875rem', color: 'var(--oq-text-3)' }}>{tier.description}</p>
                                    </div>
                                    <div style={{ marginBottom: 24 }}>
                                        <span style={{
                                            fontFamily: 'var(--font-display)', fontSize: 'clamp(2.5rem, 5vw, 3.5rem)',
                                            fontWeight: 800, color: 'var(--oq-text)',
                                        }}>{tier.price}</span>
                                        <span style={{ color: 'var(--oq-text-3)', fontSize: '1.0625rem' }}>{tier.period}</span>
                                    </div>
                                    <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 32, flex: 1 }}>
                                        {tier.features.map((feature, fi) => (
                                            <li key={fi} style={{ display: 'flex', alignItems: 'flex-start', gap: 10, color: 'var(--oq-text-2)', fontSize: '0.9375rem' }}>
                                                <CheckCircle size={18} color="var(--oq-success)" style={{ flexShrink: 0, marginTop: 1 }} />
                                                {feature}
                                            </li>
                                        ))}
                                    </ul>
                                    <button onClick={() => handleCtaClick(tier.popular ? '/app' : '#contact')} className={`btn-pricing ${tier.popular ? 'primary' : 'secondary'}`} style={{ width: '100%' }}>
                                        {tier.cta}
                                    </button>
                                </motion.article>
                            ))}
                        </div>
                    </div>
                </section>

                {/* CTA Section */}
                <section className="cta-section" style={{
                    padding: '100px 24px', background: 'linear-gradient(135deg, #0F172A 0%, #1E293B 100%)',
                    position: 'relative', overflow: 'hidden',
                }}>
                    <div style={{
                        position: 'absolute', inset: 0, pointerEvents: 'none',
                        background: 'radial-gradient(ellipse 60% 50% at 50% 50%, rgba(124,107,240,0.15), transparent 70%)',
                    }} />
                    <div className="container" style={{ position: 'relative', zIndex: 1, textAlign: 'center', maxWidth: 720 }}>
                        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}>
                            <h2 style={{
                                fontFamily: 'var(--font-display)', fontSize: 'clamp(2rem, 4vw, 3rem)',
                                fontWeight: 800, lineHeight: 1.15, color: '#FFFFFF', marginBottom: 16,
                            }}>Ready to orchestrate AI at scale?</h2>
                            <p style={{ fontSize: '1.125rem', color: 'rgba(255,255,255,0.7)', lineHeight: 1.7, marginBottom: 32 }}>
                                Join teams at NeuralFlow, Axiom Data, Fortress AI and hundreds of others.
                                Start your 14-day free trial — no credit card required.
                            </p>
                            <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6, delay: 0.2 }}
                                        className="cta-buttons" style={{ display: 'flex', gap: 16, justifyContent: 'center', flexWrap: 'wrap' }}>
                                <button onClick={() => handleCtaClick('/app')} className="btn-primary-lg" style={{ background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))' }}>
                                    <span>Start Free Trial</span>
                                    <ArrowRight size={16} />
                                </button>
                                <a href="/docs" className="btn-secondary-lg" style={{ borderColor: 'rgba(255,255,255,0.3)', color: '#FFFFFF' }}>
                                    <span>Read Documentation</span>
                                    <ExternalLink size={16} style={{ marginLeft: 4 }} />
                                </a>
                            </motion.div>
                            <p style={{ marginTop: 24, fontSize: '0.875rem', color: 'rgba(255,255,255,0.4)' }}>
                                By continuing, you agree to our <a href="/terms" style={{ color: 'var(--oq-accent-2)', textDecoration: 'underline' }}>Terms of Service</a> and <a href="/privacy" style={{ color: 'var(--oq-accent-2)', textDecoration: 'underline' }}>Privacy Policy</a>.
                            </p>
                        </motion.div>
                    </div>
                </section>
            </main>

            {/* Footer */}
            <footer className="landing-footer" style={{
                background: '#0F172A', color: 'rgba(255,255,255,0.6)',
                padding: '64px 24px 32px', borderTop: '1px solid rgba(255,255,255,0.08)',
            }}>
                <div className="container">
                    <div style={{ display: 'grid', gridTemplateColumns: '2fr repeat(4, 1fr)', gap: 48, marginBottom: 48 }}>
                        <div>
                            <Link to="/app" style={{
                                display: 'flex', alignItems: 'center', gap: 10,
                                fontFamily: 'var(--font-display)', fontSize: '1.375rem', fontWeight: 800,
                                background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))',
                                WebkitBackgroundClip: 'text', WebkitTextFillColor: 'transparent',
                                marginBottom: 16,
                            }}>
                                <div style={{
                                    width: 36, height: 36, borderRadius: 10,
                                    background: 'linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2))',
                                    display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0,
                                }}>
                                    <Cpu size={20} color="#FFFFFF" />
                                </div>
                                OrQuanta
                            </Link>
                            <p style={{ fontSize: '0.9375rem', color: 'rgba(255,255,255,0.5)', lineHeight: 1.7, maxWidth: 320 }}>
                                Autonomous GPU cloud orchestration. AI agents handle the infrastructure so you can focus on models.
                            </p>
                            <div style={{ display: 'flex', gap: 16, marginTop: 20 }}>
                                <a href="https://twitter.com/orquanta" target="_blank" rel="noopener noreferrer" style={{ color: 'rgba(255,255,255,0.4)', transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}><svg width={20} height={20} viewBox="0 0 24 24" fill="currentColor"><path d="M23 3a10.9 10.9 0 0 1-3.14 1.53 4.48 4.48 0 0 0-7.86 3v1A10.66 10.66 0 0 1 3 4s-4 9 5 13a11.64 11.64 0 0 1-7 2c9 5 20 0 20-11.5a4.5 4.5 0 0 0-.08-.83A7.72 7.72 0 0 0 23 3z"/></svg></a>
                                <a href="https://github.com/orquanta" target="_blank" rel="noopener noreferrer" style={{ color: 'rgba(255,255,255,0.4)', transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}><svg width={20} height={20} viewBox="0 0 24 24" fill="currentColor"><path d="M12 0C5.374 0 0 5.373 0 12c0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23A11.509 11.509 0 0112 5.803c1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576C20.566 21.797 24 17.3 24 12c0-6.627-5.373-12-12-12z"/></svg></a>
                                <a href="https://discord.gg/orquanta" target="_blank" rel="noopener noreferrer" style={{ color: 'rgba(255,255,255,0.4)', transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}><svg width={20} height={20} viewBox="0 0 24 24" fill="currentColor"><path d="M20.317 4.37a19.791 19.791 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.442.778-.657 1.201a.077.077 0 0 1-.094.005 13.107 13.107 0 0 0-1.872-.594.077.077 0 0 1-.048-.127 11.89 11.89 0 0 1 .558-1.79.074.074 0 0 0 .003-.131 10.002 10.002 0 0 0-.793-.865.077.077 0 0 1-.014-.128c.318-.5.485-1.035.526-1.598a.076.076 0 0 0-.061-.089 17.023 17.023 0 0 0-3.116 0 .077.077 0 0 0-.06.089c.042.562.209 1.097.528 1.598a.076.076 0 0 1-.014.127 10.4 10.4 0 0 0-.791.865.076.076 0 0 0 .004.13c.256.45.573.885.92 1.288a.077.077 0 0 1-.048.128 12.889 12.889 0 0 0-1.872.592.077.077 0 0 1-.094-.007c-.22-.428-.45-.834-.662-1.21a.077.077 0 0 0-.078-.037A19.736 19.736 0 0 0 3.678 4.37a.076.076 0 0 0-.032.027A19.81 19.81 0 0 0 0 11.853a.076.076 0 0 0 .023.055 18.895 18.895 0 0 0 2.942 5.328.077.077 0 0 0 .085-.028c.464-.22.996-.234 1.435-.052a.077.077 0 0 1 .087.073c-.099.372-.148.762-.148 1.149v.584c0 4.084 2.86 7.462 6.545 7.928a.077.077 0 0 0 .083-.028c.465-.22.998-.235 1.436-.053a.077.077 0 0 1 .045.133v.537a.076.076 0 0 0 .142.05c2.852.086 5.155-2.438 6.248-5.315a.076.076 0 0 0-.016-.108 17.19 17.19 0 0 0 1.182-3.639.074.074 0 0 0-.031-.124A19.201 19.201 0 0 0 24 11.903a.077.077 0 0 0-.02-.052c-.549-1.433-1.321-2.818-2.326-4.06a.08.08 0 0 0-.05-.027 20.205 20.205 0 0 0-1.253-.366zM7.553 14.23a2.588 2.588 0 0 1-.243-1.457c.053-.7.277-1.357.635-1.904.095-.145.076-.338-.045-.433a3.24 3.24 0 0 0-.711-.478.077.077 0 0 1-.004-.135c.176-.368.413-.708.71-.996a3.177 3.177 0 0 1 1.323-.693c.488 0 .943.152 1.31.423a.077.077 0 0 1 .039.103c-.12.36-.184.74-.184 1.123v.181c0 .382-.063.74-.185 1.099a.078.078 0 0 1-.085.023 2.547 2.547 0 0 1-1.07-.247.077.077 0 0 1-.058-.122c.097-.382.144-.772.144-1.168v-.39c0-.448-.115-.864-.328-1.239a.077.077 0 0 0-.089-.037c-.265-.06-.533-.076-.807-.076-.307 0-.603.02-.89.071-.576.114-1.083.405-1.472.856a.077.077 0 0 0-.08.099c.02.084.065.157.123.217.235.24.49.5.756.768a.076.076 0 0 1 .004.113c-.53.556-.922 1.206-1.152 1.947a.077.077 0 0 1-.113.018zm8.896 0a2.588 2.588 0 0 1-.243-1.457c.053-.7.277-1.357.635-1.904.095-.145.076-.338-.045-.433a3.24 3.24 0 0 0-.711-.478.077.077 0 0 1-.004-.135c.176-.368.413-.708.71-.996a3.177 3.177 0 0 1 1.323-.693c.488 0 .943.152 1.31.423a.077.077 0 0 1 .039.103c-.12.36-.184.74-.184 1.123v.181c0 .382-.063.74-.185 1.099a.078.078 0 0 1-.085.023 2.547 2.547 0 0 1-1.07-.247.077.077 0 0 1-.058-.122c.097-.382.144-.772.144-1.168v-.39c0-.448-.115-.864-.328-1.239a.077.077 0 0 0-.089-.037c-.265-.06-.533-.076-.807-.076-.307 0-.603.02-.89.071-.576.114-1.083.405-1.472.856a.077.077 0 0 0-.08.099c.02.084.065.157.123.217.235.24.49.5.756.768a.076.076 0 0 1 .004.113c-.53.556-.922 1.206-1.152 1.947a.077.077 0 0 1-.113.018z"/></svg></a>
                                <a href="https://linkedin.com/company/orquanta" target="_blank" rel="noopener noreferrer" style={{ color: 'rgba(255,255,255,0.4)', transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}><svg width={20} height={20} viewBox="0 0 24 24" fill="currentColor"><path d="M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433c-1.144 0-2.063-.926-2.063-2.065 0-1.138.92-2.063 2.063-2.063 1.14 0 2.064.925 2.064 2.063 0 1.139-.925 2.065-2.064 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z"/></svg></a>
                            </div>
                        </div>
                        {Object.entries(FOOTER_LINKS).map(([category, links]) => (
                            <div key={category}>
                                <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.8125rem', fontWeight: 700, letterSpacing: '0.05em', textTransform: 'uppercase', color: '#FFFFFF', marginBottom: 20 }}>{category}</h4>
                                <ul style={{ listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 12 }}>
                                    {links.map(link => (
                                        <li key={link.label}>
                                            <a href={link.href} target={link.external ? '_blank' : undefined} rel={link.external ? 'noopener noreferrer' : undefined} style={{ fontSize: '0.9375rem', color: 'rgba(255,255,255,0.5)', transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.5)'}>
                                                {link.label}
                                            </a>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        ))}
                    </div>
                    <div style={{ borderTop: '1px solid rgba(255,255,255,0.08)', paddingTop: 32, display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 16, fontSize: '0.8125rem', color: 'rgba(255,255,255,0.4)' }}>
                        <span>© 2026 OrQuanta. All rights reserved.</span>
                        <div style={{ display: 'flex', gap: 24 }}>
                            <a href="/privacy" style={{ transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}>Privacy Policy</a>
                            <a href="/terms" style={{ transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}>Terms of Service</a>
                            <a href="/security" style={{ transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}>Security</a>
                            <a href="/cookies" style={{ transition: 'color 0.2s' }} onMouseEnter={e => e.currentTarget.style.color = 'var(--oq-accent-2)'} onMouseLeave={e => e.currentTarget.style.color = 'rgba(255,255,255,0.4)'}>Cookie Policy</a>
                        </div>
                    </div>
                </div>
            </footer>

            <style jsx>{`
                @keyframes pulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.5; transform: scale(1.3); } }
                @keyframes bounce { 0%, 20%, 50%, 80%, 100% { transform: translateY(0); } 40% { transform: translateY(-8px); } 60% { transform: translateY(-4px); } }

                .landing-nav { font-family: var(--font-body); }
                .nav-btn { padding: 10px 20px; borderRadius: 8; fontSize: 0.875rem; fontWeight: 600; transition: all 0.2s; display: inline-flex; alignItems: center; gap: 6; }
                .nav-btn.primary { background: linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2)); color: #FFFFFF; boxShadow: 0 4px 20px rgba(124,107,240,0.3); }
                .nav-btn.primary:hover { opacity: 0.9; transform: translateY(-1px); boxShadow: 0 6px 28px rgba(124,107,240,0.4); }
                .nav-btn.ghost { color: var(--oq-text-2); background: transparent; border: 1px solid var(--oq-border); }
                .nav-btn.ghost:hover { borderColor: var(--oq-accent); color: var(--oq-accent); }
                .mobile-menu-btn { color: var(--oq-text); }

                .hero-badge { animation: fadeSlideUp 0.6s ease-out; }
                @keyframes fadeSlideUp { from { opacity: 0; transform: translateY(20px); } to { opacity: 1; transform: translateY(0); } }

                .btn-primary-lg { display: inline-flex; alignItems: center; justifyContent: center; gap: 8; padding: 16px 32px; borderRadius: 12; fontSize: 1rem; fontWeight: 700; color: #FFFFFF; background: linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2)); boxShadow: 0 8px 32px rgba(124,107,240,0.35); transition: all 0.2s; }
                .btn-primary-lg:hover { transform: translateY(-2px); boxShadow: 0 12px 40px rgba(124,107,240,0.45); }
                .btn-secondary-lg { display: inline-flex; alignItems: center; justifyContent: center; gap: 8; padding: 16px 32px; borderRadius: 12; fontSize: 1rem; fontWeight: 600; color: var(--oq-text); background: var(--oq-bg-elevated); border: 1px solid var(--oq-border); transition: all 0.2s; }
                .btn-secondary-lg:hover { borderColor: var(--oq-accent); color: var(--oq-accent); background: rgba(124,107,240,0.05); }
                .btn-pricing { display: inline-flex; alignItems: center; justifyContent: center; padding: 14px 24px; borderRadius: 10; fontSize: 0.9375rem; fontWeight: 600; transition: all 0.2s; }
                .btn-pricing.primary { background: linear-gradient(135deg, var(--oq-accent), var(--oq-accent-2)); color: #FFFFFF; }
                .btn-pricing.primary:hover { transform: translateY(-1px); boxShadow: 0 8px 24px rgba(124,107,240,0.35); }
                .btn-pricing.secondary { background: var(--oq-bg); color: var(--oq-text); border: 1px solid var(--oq-border); }
                .btn-pricing.secondary:hover { borderColor: var(--oq-accent); color: var(--oq-accent); background: rgba(124,107,240,0.05); }

                .section-badge { animation: fadeSlideUp 0.6s ease-out; }
                .feature-card { animation: fadeSlideUp 0.5s ease-out; }
                .agent-card { animation: fadeSlideUp 0.5s ease-out; }
                .integration-card { animation: fadeSlideUp 0.4s ease-out; }
                .testimonial-card { animation: fadeSlideUp 0.5s ease-out; }
                .pricing-card { animation: fadeSlideUp 0.5s ease-out; }
                .pricing-card.popular { transform: scale(1.02); boxShadow: 0 20px 60px rgba(124,107,240,0.15); }
                @media (max-width: 768px) { .pricing-card.popular { transform: none; } }

                .landing-footer { fontFamily: var(--font-body); }
                .landing-footer a:hover { color: var(--oq-accent-2) !important; }

                @media (max-width: 1024px) {
                    .landing-footer .container > div { grid-template-columns: repeat(2, 1fr) !important; }
                }
                @media (max-width: 768px) {
                    .nav-links { display: none !important; }
                    .mobile-menu-btn { display: flex !important; }
                    .landing-footer .container > div { grid-template-columns: 1fr !important; }
                    .hero-cta { flex-direction: column; align-items: center; }
                    .btn-primary-lg, .btn-secondary-lg { width: 100%; max-width: 280px; }
                }
            `}</style>
        </>
    )
}