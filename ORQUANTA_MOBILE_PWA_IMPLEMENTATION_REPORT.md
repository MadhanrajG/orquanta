# OrQuanta Mobile PWA — Implementation Report

_Date: 2026-12-06 · Branch: `uiux/premium-redesign` · Scope: mobile-first PWA enablement for `v4/frontend`_

## 1. Summary

The OrQuanta control plane (`v4/frontend`, React 18 + Vite, served under `/app/`) is now an
installable, offline-capable Progressive Web App with an honest, local-only notification capability.
All work was validated locally against the real FastAPI server (`http://127.0.0.1:8000`) with
Playwright/Chromium. No production deploy, DNS, secrets, or paid GPU workloads were touched.

Result: **17/17 contract tests pass**, production build succeeds, and browser QA shows installability
signals present, the service worker controlling the page, and the app shell loading from cache with the
network disabled.

## 2. What was delivered

| Area | Change | Files |
|------|--------|-------|
| Web manifest | Installable manifest: name/short_name, `start_url`/`scope` `/app/`, `display: standalone`, theme/background `#0A0B0F`, 192/512 + maskable icons, app shortcuts | `public/manifest.webmanifest` |
| App icons | 192/512, maskable 192/512, apple-touch, favicon 32/ico (generated via Pillow) | `public/icon-*.png`, `public/apple-touch-icon.png`, `public/favicon.*` |
| Service worker | Cache `orquanta-app-v1`; network-first navigation, cache-first `/app/` assets, API prefixes excluded; `SKIP_WAITING` update support | `public/sw.js` |
| SW registration + UX | Registers SW (prod + localhost), detects updates, renders offline/degraded banner + "update available" toast | `src/components/PwaLayer.jsx` (mounted globally in `App.jsx`) |
| Document head | `manifest`, `theme-color`, `apple-touch-icon`, `viewport-fit=cover`, apple web-app meta | `index.html` |
| Safe-area | Notched-device insets for topbar + main padding | `src/theme.css` |
| Static serving | Backend serves real files (sw.js/manifest/icons) under `/app/` before SPA fallback; path-traversal guarded | `v4/api/main.py` (`serve_react_app`) |
| Notifications (audit + feature) | Documented in-app-only baseline; added **local OS notifications**, opt-in, gated on permission + backgrounded tab | `src/lib/notify.js`, `src/store.js`, `src/pages/ProfilePage.jsx` |
| Tests | 4 new PWA contract tests (manifest, head links, SW wiring, honest notifications) | `tests/app_contracts.test.mjs` |

## 3. Notifications / push audit

- **Before:** notifications were in-app only — a Zustand `notifications` list, Profile preference
  toggles persisted to `/api/v1/auth/notifications`, and a local toast in `ModelHubPage`. There was
  **no** Web Push and **no** OS-level notification path.
- **Remote Web Push is intentionally out of scope.** It requires backend VAPID key management,
  a push subscription store, and a sender service — none of which exist, and which would require
  secrets/infrastructure the task forbids provisioning. The implementation does **not** claim remote
  push (a contract test asserts no `pushManager`/`VAPID`/`applicationServerKey` usage).
- **Delivered instead:** honest, local-only OS notifications. When the user opts in (Profile →
  Notifications → "Device Notifications") and grants browser permission, `store.addNotification`
  surfaces an OS notification **only while the tab is backgrounded**. No network service is contacted.
  The opt-in state persists in `localStorage` (`orquanta_device_notifications`).

## 4. Validation evidence

- **Contract tests:** `npm test` → 17 pass / 0 fail.
- **Build:** `npm run build` → success (index chunk 403.13 kB / 126.43 kB gzip; +~4 kB for PWA layer).
- **Installability (Playwright, 390×844):** manifest found & valid; SW `registered: true`,
  `controller: true`, scope `http://127.0.0.1:8000/app/`; all four icon purposes present.
- **Offline:** with the network disabled, `GET /app/dashboard` → **200**, body **5340 chars** served
  from the service-worker cache. Only console error is the expected `ERR_INTERNET_DISCONNECTED`.
- **Static file MIME (backend):** `/app/sw.js` → `application/javascript`; `/app/manifest.webmanifest`
  → `application/manifest+json`; `/app/icon-192.png` → `image/png`; `/app/apple-touch-icon.png` →
  `image/png`; `/app/favicon.ico` → `image/x-icon` (all 200).
- **Responsive overflow matrix:** widths 320/360/375/390/430/768/1024/1440/1920 across 7 routes
  (dashboard, marketplace, jobs, deploy, models, billing, observe) → **0 overflow cases**.
- **Device notifications opt-in:** Enable button present; clicking with granted permission sets
  `orquanta_device_notifications=enabled`; no page errors.

## 5. Honesty & scope notes

- Local notifications are **device-local** and only fire while the app/tab is alive. They are not a
  substitute for server-driven push (job completion while the app is fully closed will not alert).
- The service worker uses a static cache name (`orquanta-app-v1`). **Release checklist:** bump this
  version whenever shipping new assets so returning clients refresh. Navigation is network-first, so
  online clients still pick up new hashed assets; the bump guarantees a clean cache reset.
- Physical iOS/Android device testing (install prompt, standalone launch, safe-area on notched
  hardware) still requires real devices and is not covered by headless Chromium.

## 6. Follow-ups (not in this change)

1. Real-device install/standalone QA on iOS Safari + Android Chrome.
2. Optional server-side Web Push (VAPID) if background-alerts-while-closed becomes a requirement.
3. Cache-version bump automation tied to the release pipeline.