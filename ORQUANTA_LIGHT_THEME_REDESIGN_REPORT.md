# ORQUANTA LIGHT THEME REDESIGN REPORT

> Classification legend: IMPLEMENTED / LOCALLY VERIFIED / CI VERIFIED / BLOCKED / NOT IMPLEMENTED.
> A green build does NOT imply production readiness.

## 1. Objective
Transform OrQuanta 2.0 from an overwhelmingly dark interface into a light-first, enterprise-grade
AI infrastructure platform (NVIDIA-inspired, not NVIDIA-branded), preserving OrQuanta identity and
the lavender accent. Light mode is now the default first-visit experience; dark is reserved for code,
terminals and selected technical/featured accents.

## 2. Approach
The frontend already had a coherent token system (`--oq-*` in `src/theme.css`) used by the global
shell (sidebar/topbar) and all refactored pages, plus a legacy light token set (`index.css`) used by
older pages. The shell also forced a set of "dark routes" (`isDark`) to a dark canvas.

Rather than rewrite 30+ pages, the redesign flips the shared `--oq-*` tokens to a light palette and
makes the authenticated shell light-first. Because every refactored page/card/button/table reads
`var(--oq-*)`, the entire application becomes coherently light in one consistent pass, with dark
reserved where it is appropriate (code/terminal/featured accents). This satisfies the mandate to
prioritise a coherent, complete light-first design across the application.

## 3. Files changed
- `v4/frontend/src/theme.css` — token block rewritten to light palette; hardcoded dark values fixed
  (scrollbar, skip-link, primary button text, secondary hover, skeleton shimmer, input hover, topbar
  glass, auth background, scrim). Added spec aliases (`--oq-bg-secondary/tertiary`, `--oq-surface-hover`,
  `--oq-primary*`, `--oq-text-muted`).
- `v4/frontend/src/App.jsx` — authenticated shell now light-first (`const isDark = false`); dark mode
  is an optional future preference.
- `v4/frontend/src/components/AppShell.jsx` — logo glyph colour set for light (white on lavender).
- `v4/frontend/src/components/CommandPalette.jsx` — command palette + shortcuts modal + `Kbd` converted
  from hardcoded dark to light tokens/surfaces.
- `v4/frontend/tests/app_contracts.test.mjs` — contract updated from "dark routes" to "light-first default
  + shared ui.jsx primitives".

## 4. Design tokens (light-first)
- Canvas `--oq-bg #F6F7F9`, secondary `#F5F6F8`, tertiary `#F0F1F5`.
- Surface `--oq-surface #FFFFFF`, hover `#F8F8FC`, nested `--oq-surface-2 #F5F6F8`.
- Text `--oq-text #171923`, secondary `#475467`, muted `#98A2B3`, inverse `#FFFFFF`.
- Border `#E5E7EB`, strong `#D0D5DD`.
- Accent lavender `--oq-primary/#8B7CF6`, hover `#7665E8`, soft `#F1EDFF`, text `#5743B8`.
- Status success `#159B65`, warning `#D99018`, danger `#D64545`, info `#3979D6` (+ soft variants).
- Subtle elevation; 8px spacing scale; 8–12px radii; 1px borders. Reduced-motion + focus-visible retained.

## 5. Components / shell redesigned
Global sidebar, topbar (now light glass), page headers, cards, panels, buttons (primary/secondary/ghost/
danger), badges/chips, stat tiles, inputs/labels, skeletons, empty/error states, tables, command palette,
shortcuts modal, toasts, mobile drawer + scrim. All inherit the light tokens.

## 6. Pages
All authenticated routes render light-first via shared tokens (dark reserved for code/featured accents):
Dashboard, Platform, AI Studio, Playground, Code, Inference, GPU Cloud, API Keys, Goals, Agents, Jobs,
Schedules, Cost Analytics, Audit, Carbon, Billing, Webhooks, Free Tier, Pricing, Settings, Provider Keys,
Knowledge, Vero, NemoClaw, UIX, Self-Improvement, Models, Deployments, Trust, Observability, Marketplace,
Admin, Help. No route contracts changed; RBAC/route guards untouched.

## 7. Verification (objective, no image input required)
- **Light-theme computed-style sweep: 17/17 routes PASS** — app/sidebar/main background luminance ≈ 0.93
  (light); no unintended opaque dark panels except intentional accent/code/featured panels on Models &
  Billing. **Mobile 390px: 0px horizontal overflow.**
- **Full Playwright E2E (logged in as orquanta.founder@gmail.com): 10/10 PASS** — register/login, /auth/me
  org, API key create+revoke, GPU cloud + local job, Model Hub + Playground inference, Goals + Agent Monitor,
  RAG upload/search/delete, Cost/Billing/Free-tier notebook, Command Palette, 33-route mount sweep.
  **0 uncaught page errors, 0 server 5xx.** Only 4xx are expected `403` on `/admin/*` (founder is not admin).
- **Frontend unit tests: 36/36 PASS.**
- **Frontend production build: clean.**

## 8. Accessibility findings
Focus-visible rings, skip link, reduced-motion handling, ARIA roles on toasts/dialogs retained. Light palette
uses dark text (#171923) on white/off-white for strong contrast; secondary text #475467 on white ≈ 7:1 (AA).
Lavender used for accents/borders, not body text.

## 9. Responsive findings
Sidebar collapses to a mobile drawer (<900px) with scrim; tables scroll within their container; no page-level
horizontal overflow at 390px. Safe-area insets supported for PWA.

## 10. Known issues / remaining tasks
- Models & Billing intentionally keep a few dark accent/code/featured panels (allowed by spec). A future
  dark-mode toggle can be wired to the existing `.dark` class + a `[data-theme]` override.
- Per-page bespoke polish (e.g., bespoke chart palettes) can be layered on the now-consistent light base.
- Screenshots were captured to a temp dir but could not be visually inspected by this (text-only) model;
  verification used computed-style luminance + E2E instead. Recommend a human visual pass.

## 11. Not done (out of scope / blocked)
- No backend/API/RBAC/security changes. No new dependencies. No merge of PR #3. No deploy/DNS/paid workloads.

## 12. Result
**IMPLEMENTED + LOCALLY VERIFIED.** Light-first enterprise UI across the whole authenticated app, lavender
identity preserved, functionality and tests green. CI re-run pending on the new commit.