// OrQuanta — White-first public homepage renderer (prepared worker template).
// Fixes io.observe TypeError, .hero-glow mobile overflow, theme-color, and
// aligns styling and brand identity with OrQuanta 2.0 white-first design.

const SCRIPT = `
  (function () {
    var reveals = document.querySelectorAll('.reveal');
    if ('IntersectionObserver' in window) {
      var observer = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add('in');
            observer.unobserve(entry.target);
          }
        });
      }, { threshold: 0.12 });
      reveals.forEach(function (el) { observer.observe(el); });
    } else {
      reveals.forEach(function (el) { el.classList.add('in'); });
    }
    var btn = document.getElementById('navToggle');
    var menu = document.getElementById('mobileMenu');
    if (btn && menu) {
      btn.addEventListener('click', function () {
        var isOpen = menu.classList.toggle('open');
        btn.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
      });
    }
  })();
`;

const BRAND_MARK_SVG = `<svg width="28" height="28" viewBox="0 0 64 64" fill="none" aria-hidden="true">
  <polygon points="32,4 40,24 60,32 40,40 32,60 24,40 4,32 24,24" stroke="#B9C1CB" stroke-width="2.5" fill="#F7F8FA" />
  <rect x="14" y="14" width="36" height="36" stroke="#B9C1CB" stroke-width="2" fill="none" />
  <circle cx="32" cy="32" r="12" stroke="#159B65" stroke-width="1.6" fill="#FFFFFF" />
  <polygon points="32,21 41,32 32,43 23,32" stroke="#159B65" stroke-width="1.3" fill="none" />
  <circle cx="32" cy="32" r="4" stroke="#159B65" stroke-width="1.3" fill="none" />
</svg>`;

export function landingPageRedesign(env) {
  const appUrl = ((env && env.APP_URL) || "/app").replace(/\/+$/, "");
  const loginUrl = `${appUrl}/login`;
  const dashboardUrl = `${appUrl}/dashboard`;
  const docsUrl = (env && env.DOCS_URL) || "/docs";
  const healthUrl = "/api/health";
  return new Response(`<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
<title>OrQuanta — The Intelligence Infrastructure for the AI Era</title>
<meta name="description" content="Enterprise GPU Cloud Infrastructure, AI Model Inference, and Governed Autonomous Agents — white-first orchestration for the AI era." />
<meta name="theme-color" content="#FFFFFF" />
<meta property="og:title" content="OrQuanta — The Intelligence Infrastructure for the AI Era" />
<meta property="og:description" content="Unify GPU cloud capacity, OpenAI-compatible inference, and governed autonomous AI agents." />
<meta property="og:type" content="website" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap" rel="stylesheet" />
<style>
*{margin:0;padding:0;box-sizing:border-box}
:root{
  --white:#FFFFFF;--bg:#F7F8FA;--surface:#FFFFFF;--surface-2:#F1F3F6;--border:#E4E7EC;
  --text:#151922;--text-2:#657080;--text-3:#7C8798;
  --accent:#8B7CF6;--accent-hover:#7665E8;--accent-soft:#F1EDFF;
  --emerald:#159B65;--silver:#B9C1CB;--radius:14px;--max:1200px;
}
html{scroll-behavior:smooth;overflow-x:clip}
body{background:var(--white);color:var(--text);font-family:'Inter',system-ui,sans-serif;-webkit-font-smoothing:antialiased;overflow-x:clip;line-height:1.55}
a{color:inherit;text-decoration:none}
.wrap{max-width:var(--max);margin:0 auto;padding:0 24px}
.display{font-family:'Space Grotesk','Inter',sans-serif;letter-spacing:-.025em}
.eyebrow{font-size:.75rem;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:#5B4AD1}

header.nav{position:sticky;top:0;z-index:50;background:rgba(255,255,255,.94);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border-bottom:1px solid var(--border)}
.nav-inner{height:68px;display:flex;align-items:center;gap:24px}
.brand{display:flex;align-items:center;gap:10px;font-family:'Space Grotesk',sans-serif;font-weight:700;letter-spacing:.06em;font-size:1rem;color:var(--text)}
.nav-links{display:flex;gap:24px;margin-left:12px}
.nav-links a{font-size:.875rem;font-weight:500;color:var(--text-2);transition:color .15s}
.nav-links a:hover{color:var(--text)}
.nav-cta{margin-left:auto;display:flex;gap:10px;align-items:center}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:40px;padding:0 16px;border-radius:9px;font-size:.875rem;font-weight:600;border:1px solid transparent;transition:all .15s;white-space:nowrap}
.btn-primary{background:linear-gradient(135deg,var(--accent),var(--accent-hover));color:#FFFFFF;box-shadow:0 4px 14px rgba(139,124,246,.25)}
.btn-primary:hover{transform:translateY(-1px);box-shadow:0 8px 20px rgba(139,124,246,.32)}
.btn-secondary{background:var(--white);color:var(--text);border-color:var(--border)}
.btn-secondary:hover{border-color:var(--accent);color:#5B4AD1;background:var(--accent-soft)}
.btn-lg{height:48px;padding:0 22px;font-size:.9375rem}
.nav-toggle{display:none;align-items:center;justify-content:center;width:40px;height:40px;border-radius:8px;background:var(--white);border:1px solid var(--border);color:var(--text);cursor:pointer}
#mobileMenu{display:none;flex-direction:column;gap:4px;padding:12px 24px 18px;background:var(--white);border-top:1px solid var(--border)}
#mobileMenu.open{display:flex}
#mobileMenu a{padding:10px 0;color:var(--text-2);font-size:.9375rem;font-weight:500}

.hero{padding:80px 0 64px;position:relative;overflow:hidden;background:radial-gradient(60% 50% at 50% 0%,rgba(139,124,246,.08),transparent 70%),var(--white);border-bottom:1px solid var(--border)}
.hero .eyebrow{margin-bottom:16px;display:inline-flex;align-items:center;gap:8px;padding:6px 12px;border-radius:999px;background:var(--bg);border:1px solid var(--border)}
.hero h1{font-size:clamp(2.2rem,5vw,3.6rem);line-height:1.06;max-width:840px;color:var(--text)}
.hero p{color:var(--text-2);font-size:1.0625rem;line-height:1.7;max-width:640px;margin-top:18px}
.hero-actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:30px}
.hero-glow{position:absolute;top:-120px;left:50%;transform:translateX(-50%);width:min(900px,100%);height:440px;background:radial-gradient(ellipse,rgba(139,124,246,.12),transparent 62%);pointer-events:none;z-index:0}
.hero .wrap{position:relative;z-index:1}

section{padding:72px 0}
section.tinted{background:var(--bg);border-top:1px solid var(--border);border-bottom:1px solid var(--border)}
.sec-head{margin-bottom:32px}
.sec-head h2{font-size:clamp(1.6rem,3vw,2.2rem);margin-top:8px;color:var(--text)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:18px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:24px;box-shadow:0 2px 8px rgba(21,25,34,.03);transition:border-color .18s,box-shadow .18s,transform .18s}
.card:hover{border-color:#C7D0FE;box-shadow:0 10px 26px rgba(21,25,34,.06);transform:translateY(-2px)}
.card h3{font-size:1.05rem;font-weight:700;margin-bottom:8px;color:var(--text)}
.card p{color:var(--text-2);font-size:.9rem;line-height:1.6}
.pill-tag{display:inline-block;margin-bottom:12px;font-size:.6875rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#5B4AD1;background:var(--accent-soft);border-radius:6px;padding:3px 9px}

footer{background:var(--bg);border-top:1px solid var(--border);padding:48px 0}
.foot-grid{display:flex;justify-content:space-between;gap:24px;flex-wrap:wrap}
.foot-grid a{color:var(--text-2);font-size:.875rem;display:block;padding:4px 0}
.foot-grid a:hover{color:var(--text)}
.foot-note{color:var(--text-2);font-size:.75rem;margin-top:28px}

.reveal{opacity:0;transform:translateY(10px);transition:opacity .45s ease,transform .45s ease}
.reveal.in{opacity:1;transform:none}

@media(prefers-reduced-motion:reduce){
  .reveal{opacity:1;transform:none;transition:none}
}
@media(max-width:820px){
  .nav-links{display:none}
  .nav-toggle{display:inline-flex}
  .nav-cta .btn-secondary{display:none}
  .hero{padding:52px 0 44px}
}
</style>
</head>
<body>

<header class="nav">
  <div class="wrap nav-inner">
    <a class="brand" href="/">${BRAND_MARK_SVG}<span>ORQUANTA</span></a>
    <nav class="nav-links" aria-label="Main navigation">
      <a href="#platform">Platform</a>
      <a href="#models">Models</a>
      <a href="#security">Security</a>
      <a href="#developers">Developers</a>
    </nav>
    <div class="nav-cta">
      <a class="btn btn-secondary" href="${loginUrl}">Sign in</a>
      <a class="btn btn-primary" href="${dashboardUrl}">Get Started</a>
      <button class="nav-toggle" id="navToggle" type="button" aria-label="Toggle navigation menu" aria-expanded="false">
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
      </button>
    </div>
  </div>
  <nav id="mobileMenu" aria-label="Mobile navigation">
    <a href="#platform">Platform</a>
    <a href="#models">Models</a>
    <a href="#security">Security</a>
    <a href="#developers">Developers</a>
    <a href="${dashboardUrl}">Open Console</a>
  </nav>
</header>

<section class="hero">
  <div class="hero-glow" aria-hidden="true"></div>
  <div class="wrap">
    <div class="eyebrow reveal">OrQuanta 2.0 · Global AI Infrastructure</div>
    <h1 class="display reveal">THE INTELLIGENCE INFRASTRUCTURE FOR THE AI ERA.</h1>
    <p class="reveal">Unify multi-cloud GPU capacity, OpenAI-compatible model inference, and governed autonomous AI agents inside one enterprise control plane.</p>
    <div class="hero-actions reveal">
      <a class="btn btn-primary btn-lg" href="${dashboardUrl}">Open Control Console</a>
      <a class="btn btn-secondary btn-lg" href="#platform">Explore Architecture</a>
      <a class="btn btn-secondary btn-lg" href="${docsUrl}">Documentation</a>
    </div>
  </div>
</section>

<section id="platform" class="tinted">
  <div class="wrap">
    <div class="sec-head reveal">
      <div class="eyebrow">Platform</div>
      <h2 class="display">Built for production AI infrastructure</h2>
    </div>
    <div class="grid">
      <div class="card reveal"><span class="pill-tag">Playground</span><h3>AI Playground</h3><p>Test prompts across open models and Amazon Ergo 1.0 with real SSE streaming.</p></div>
      <div class="card reveal" id="models"><span class="pill-tag">Model Hub</span><h3>AI Models</h3><p>Discover chat and embedding models with VRAM compatibility checks.</p></div>
      <div class="card reveal"><span class="pill-tag">Inference</span><h3>Unified Inference API</h3><p>OpenAI-compatible /v1/chat/completions surface with tenant audit logging.</p></div>
      <div class="card reveal"><span class="pill-tag">Compute</span><h3>Multi-Cloud GPU Cloud</h3><p>Compare live or reference GPU rates across cloud provider adapters.</p></div>
      <div class="card reveal"><span class="pill-tag">Agents</span><h3>Agentic Orchestration</h3><p>Scheduler, Cost Optimizer, Healing, and Safety Governor coordination.</p></div>
      <div class="card reveal"><span class="pill-tag">Observability</span><h3>Telemetry &amp; Audit</h3><p>Transparent job execution status, cost analytics, and readiness health checks.</p></div>
    </div>
  </div>
</section>

<section id="security">
  <div class="wrap">
    <div class="sec-head reveal">
      <div class="eyebrow">Trust</div>
      <h2 class="display">Security &amp; governance built into every call</h2>
    </div>
    <div class="grid">
      <div class="card reveal"><span class="pill-tag">Isolation</span><h3>Tenant Scoping &amp; RBAC</h3><p>Organization-scoped audit logs, JWT revocation checks, and role permissions.</p></div>
      <div class="card reveal" id="governance"><span class="pill-tag">Safety</span><h3>Safety Governor</h3><p>Configurable daily spend caps and emergency kill switches across agent and gateway flows.</p></div>
      <div class="card reveal"><span class="pill-tag">Credentials</span><h3>Encrypted BYOK Vault</h3><p>Cloud provider keys and Bedrock secrets encrypted at rest with startup validation.</p></div>
    </div>
  </div>
</section>

<section id="developers" class="tinted">
  <div class="wrap">
    <div class="card reveal" style="display:flex;gap:24px;flex-wrap:wrap;align-items:center;justify-content:space-between">
      <div style="max-width:560px">
        <div class="eyebrow" style="margin-bottom:8px">Developers</div>
        <h2 class="display" style="font-size:1.5rem;margin-bottom:8px">Integrate via REST &amp; OpenAI SDKs</h2>
        <p style="color:var(--text-2);font-size:.9375rem;line-height:1.7">Create scoped API keys, route inference streams, and inspect the live OpenAPI schema.</p>
      </div>
      <div style="display:flex;gap:10px;flex-wrap:wrap">
        <a class="btn btn-secondary" href="${dashboardUrl}">Open Console</a>
        <a class="btn btn-primary" href="${docsUrl}">API Docs</a>
      </div>
    </div>
  </div>
</section>

<footer>
  <div class="wrap">
    <div class="foot-grid">
      <div class="brand">${BRAND_MARK_SVG}<span>ORQUANTA</span></div>
      <div>
        <a href="#platform">Platform</a>
        <a href="#models">Models</a>
        <a href="#security">Security</a>
      </div>
      <div>
        <a href="${docsUrl}">Documentation</a>
        <a href="${healthUrl}">System Health</a>
        <a href="${loginUrl}">Sign in</a>
        <a href="#developers">Developers</a>
      </div>
    </div>
    <div class="foot-note">&copy; ${new Date().getFullYear()} OrQuanta. All rights reserved.</div>
  </div>
</footer>

<script>${SCRIPT}</script>
</body>
</html>`, {
    headers: {
      "content-type": "text/html; charset=utf-8",
      "referrer-policy": "strict-origin-when-cross-origin",
      "x-content-type-options": "nosniff",
    },
  });
}

export default landingPageRedesign;
