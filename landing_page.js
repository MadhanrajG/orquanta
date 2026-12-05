// OrQuanta — redesigned public homepage (dark, lavender accent).
// "The Open AI Infrastructure, Security & Governance Platform."
//
// This is a PREPARED, NOT-DEPLOYED replacement for worker.js landingPage().
// To adopt (separate, explicitly-approved change):
//   1. Import:  import { landingPageRedesign } from "./landing_page";
//   2. In worker.js fetch handler, replace `return landingPage(env)` for the
//      root/marketing route with `return landingPageRedesign(env)`.
// Until then, worker.js keeps serving the original landingPage(). No Cloudflare
// or Worker config is changed by adding this file.

const SCRIPT = `
  const io = (s) => new IntersectionObserver((es) => {
    es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target); } });
  }, { threshold: 0.12 });
  document.querySelectorAll('.reveal').forEach((el) => io.observe(el));
  const btn = document.getElementById('navToggle');
  const menu = document.getElementById('mobileMenu');
  if (btn && menu) btn.addEventListener('click', () => menu.classList.toggle('open'));
`;

export function landingPageRedesign(env) {
  const appUrl = env.APP_URL || "/app";
  const docsUrl = env.DOCS_URL || "/docs";
  return new Response(`<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>OrQuanta — The Open AI Infrastructure, Security &amp; Governance Platform</title>
<meta name="description" content="Discover models, deploy inference, provision GPUs and operate autonomous agents — with security and governance built in. An open platform to build, run and govern AI infrastructure." />
<meta name="theme-color" content="#0A0B0F" />
<meta property="og:title" content="OrQuanta — The Open AI Infrastructure, Security &amp; Governance Platform" />
<meta property="og:description" content="An open platform to build, run and govern AI infrastructure: models, inference, GPUs and agents with governance built in." />
<meta property="og:type" content="website" />
<link rel="preconnect" href="https://fonts.googleapis.com" />
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&family=Space+Grotesk:wght@400;500;600;700&display=swap" rel="stylesheet" />
<style>
*{margin:0;padding:0;box-sizing:border-box}
:root{
  --bg:#0A0B0F;--surface:#14161D;--surface-2:#191C24;--border:#23262F;
  --text:#ECEEF3;--text-2:#A7ADBA;--text-3:#6C7280;
  --accent:#8B7CF6;--accent-soft:rgba(139,124,246,.12);
  --success:#34D399;--radius:12px;--max:1120px;
}
html{scroll-behavior:smooth}
body{background:var(--bg);color:var(--text);font-family:'Inter',system-ui,sans-serif;-webkit-font-smoothing:antialiased;overflow-x:hidden;line-height:1.5}
a{color:inherit;text-decoration:none}
.wrap{max-width:var(--max);margin:0 auto;padding:0 24px}
.display{font-family:'Space Grotesk','Inter',sans-serif;letter-spacing:-.02em}
.eyebrow{font-size:.6875rem;font-weight:600;letter-spacing:.12em;text-transform:uppercase;color:var(--text-3)}

/* Nav */
header.nav{position:sticky;top:0;z-index:50;background:rgba(10,11,15,.72);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border-bottom:1px solid var(--border)}
.nav-inner{height:64px;display:flex;align-items:center;gap:24px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;letter-spacing:-.02em;font-size:1.0625rem}
.logo{width:30px;height:30px;border-radius:8px;background:linear-gradient(150deg,var(--accent),#6C5CE7);display:flex;align-items:center;justify-content:center;color:#0A0B0F;font-weight:800}
.nav-links{display:flex;gap:26px;margin-left:8px}
.nav-links a{font-size:.875rem;color:var(--text-2);transition:color .15s}
.nav-links a:hover{color:var(--text)}
.nav-cta{margin-left:auto;display:flex;gap:10px;align-items:center}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:40px;padding:0 16px;border-radius:8px;font-size:.875rem;font-weight:600;border:1px solid transparent;transition:background .15s,border-color .15s;white-space:nowrap}
.btn-primary{background:var(--accent);color:#0A0B0F}
.btn-primary:hover{background:#9D90F8}
.btn-secondary{background:var(--surface-2);color:var(--text);border-color:var(--border)}
.btn-secondary:hover{background:#20242D}
.btn-lg{height:48px;padding:0 22px;font-size:.9375rem}
.nav-toggle{display:none;background:none;border:none;color:var(--text);font-size:1.5rem;cursor:pointer}
#mobileMenu{display:none;flex-direction:column;gap:4px;padding:8px 24px 16px;border-top:1px solid var(--border)}
#mobileMenu.open{display:flex}
#mobileMenu a{padding:10px 0;color:var(--text-2);font-size:.9375rem}

/* Hero */
.hero{padding:96px 0 64px;position:relative}
.hero .eyebrow{color:var(--accent);margin-bottom:18px}
.hero h1{font-size:clamp(2.25rem,5vw,3.5rem);line-height:1.06;max-width:860px}
.hero p{color:var(--text-2);font-size:1.0625rem;line-height:1.7;max-width:640px;margin-top:20px}
.hero-actions{display:flex;gap:12px;flex-wrap:wrap;margin-top:32px}
.hero-glow{position:absolute;top:-120px;left:50%;transform:translateX(-50%);width:900px;height:480px;background:radial-gradient(ellipse,rgba(139,124,246,.14),transparent 62%);pointer-events:none;z-index:-1}

/* Sections */
section{padding:72px 0}
.sec-head{margin-bottom:32px}
.sec-head h2{font-size:clamp(1.5rem,3vw,2rem);margin-top:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:22px;transition:border-color .18s,background .18s}
.card:hover{border-color:#2E323D;background:var(--surface-2)}
.card .ico{width:38px;height:38px;border-radius:10px;background:var(--accent-soft);display:flex;align-items:center;justify-content:center;margin-bottom:14px;color:var(--accent);font-size:1.1rem}
.card h3{font-size:1rem;font-weight:600;margin-bottom:6px}
.card p{color:var(--text-2);font-size:.875rem;line-height:1.6}
.soon{display:inline-block;margin-top:10px;font-size:.6875rem;font-weight:600;color:var(--accent);background:var(--accent-soft);border-radius:6px;padding:2px 8px}

/* Footer */
footer{border-top:1px solid var(--border);padding:48px 0;margin-top:40px}
.foot-grid{display:flex;justify-content:space-between;gap:24px;flex-wrap:wrap}
.foot-grid a{color:var(--text-2);font-size:.875rem;display:block;padding:4px 0}
.foot-grid a:hover{color:var(--text)}
.foot-note{color:var(--text-3);font-size:.75rem;margin-top:32px}

.reveal{opacity:0;transform:translateY(10px);transition:opacity .5s ease,transform .5s ease}
.reveal.in{opacity:1;transform:none}

@media(max-width:820px){
  .nav-links{display:none}
  .nav-toggle{display:block}
  .nav-cta .btn-secondary{display:none}
  .hero{padding:64px 0 48px}
}
</style>
</head>
<body>
<div class="hero-glow"></div>

<header class="nav">
  <div class="wrap nav-inner">
    <div class="brand"><span class="logo">O</span>OrQuanta</div>
    <nav class="nav-links">
      <a href="#models">Models</a>
      <a href="#platform">Platform</a>
      <a href="#security">Security</a>
      <a href="#developers">Developers</a>
    </nav>
    <div class="nav-cta">
      <a class="btn btn-secondary" href="${appUrl}">Sign in</a>
      <a class="btn btn-primary" href="${appUrl}">Open Platform</a>
      <button class="nav-toggle" id="navToggle" aria-label="Toggle menu">☰</button>
    </div>
  </div>
  <nav id="mobileMenu">
    <a href="#models">Models</a>
    <a href="#platform">Platform</a>
    <a href="#security">Security</a>
    <a href="#governance">Governance</a>
    <a href="#developers">Developers</a>
    <a href="${appUrl}">Open Platform</a>
  </nav>
</header>

<!-- Hero -->
<section class="hero">
  <div class="wrap">
    <div class="eyebrow reveal">The Open AI Infrastructure, Security &amp; Governance Platform</div>
    <h1 class="display reveal">The open platform to build, run and govern AI infrastructure.</h1>
    <p class="reveal">Discover models, deploy inference, provision GPUs and operate autonomous agents — with security and governance built in from the start.</p>
    <div class="hero-actions reveal">
      <a class="btn btn-primary btn-lg" href="${appUrl}">Open Platform</a>
      <a class="btn btn-secondary btn-lg" href="#models">Explore Models</a>
      <a class="btn btn-secondary btn-lg" href="${docsUrl}">Read the Docs</a>
    </div>
  </div>
</section>

<!-- Platform capabilities -->
<section id="platform">
  <div class="wrap">
    <div class="sec-head reveal">
      <div class="eyebrow">Platform</div>
      <h2 class="display">Everything you need to run AI in production</h2>
    </div>
    <div class="grid">
      <div class="card reveal"><div class="ico">✦</div><h3>AI Playground</h3><p>Run and compare hosted open models in your browser.</p><span class="soon">In development</span></div>
      <div class="card reveal"><div class="ico">▤</div><h3 id="models">AI Models</h3><p>Discover and deploy open models from a single catalog.</p></div>
      <div class="card reveal"><div class="ico">⟨/⟩</div><h3>AI Code</h3><p>Generation, completion and review with open code models.</p><span class="soon">In development</span></div>
      <div class="card reveal"><div class="ico">☁</div><h3>Inference Cloud</h3><p>OpenAI-compatible serverless inference endpoints.</p><span class="soon">In development</span></div>
      <div class="card reveal"><div class="ico">▦</div><h3>GPU Cloud</h3><p>Provision GPU capacity across the provider ecosystem.</p></div>
      <div class="card reveal"><div class="ico">◈</div><h3>Agent Platform</h3><p>Monitor autonomous agents that operate your workloads.</p></div>
    </div>
  </div>
</section>

<!-- Security -->
<section id="security">
  <div class="wrap">
    <div class="sec-head reveal">
      <div class="eyebrow">Trust</div>
      <h2 class="display">Security &amp; governance, built in</h2>
    </div>
    <div class="grid">
      <div class="card reveal"><div class="ico">✓</div><h3>Security</h3><p>A trust centre, audit trails and spend governance across your organisation.</p></div>
      <div class="card reveal"><div class="ico">§</div><h3 id="governance">Governance</h3><p>Policy-aware operations with full auditability of every action.</p></div>
      <div class="card reveal"><div class="ico">◉</div><h3>Observability</h3><p>Metrics, logs and health across models, inference and infrastructure.</p></div>
    </div>
  </div>
</section>

<!-- Developers -->
<section id="developers">
  <div class="wrap">
    <div class="card reveal" style="display:flex;gap:24px;flex-wrap:wrap;align-items:center;justify-content:space-between">
      <div style="max-width:560px">
        <div class="eyebrow" style="margin-bottom:8px">Developers</div>
        <h2 class="display" style="font-size:1.375rem;margin-bottom:8px">Integrate via API</h2>
        <p style="color:var(--text-2);font-size:.9375rem;line-height:1.7">A REST API and an OpenAI-compatible inference surface. Create API keys, explore endpoints and follow onboarding guides.</p>
      </div>
      <div style="display:flex;gap:10px">
        <a class="btn btn-secondary" href="${appUrl}">API Keys</a>
        <a class="btn btn-primary" href="${docsUrl}">Documentation</a>
      </div>
    </div>
  </div>
</section>

<footer>
  <div class="wrap">
    <div class="foot-grid">
      <div class="brand" style="margin-bottom:8px"><span class="logo">O</span>OrQuanta</div>
      <div>
        <a href="#models">Models</a>
        <a href="#platform">Platform</a>
        <a href="#security">Security</a>
      </div>
      <div>
        <a href="${docsUrl}">Documentation</a>
        <a href="${appUrl}">Sign in</a>
        <a href="#developers">API</a>
      </div>
    </div>
    <div class="foot-note">Capabilities marked “In development” are planned and not yet available. &copy; ${new Date().getFullYear()} OrQuanta.</div>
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