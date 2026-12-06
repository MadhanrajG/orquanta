/* OrQuanta 2.0 Service Worker — production-safe.
 * Caches ONLY the static application shell and same-origin static assets.
 * NEVER caches API, auth, websocket, provider, health or metrics requests,
 * and never caches non-GET (mutating) requests. Authenticated/private data
 * is always fetched live and is never persisted offline.
 */
'use strict'

const VERSION = 'v1'
const CACHE = `orquanta-app-${VERSION}`
const SHELL = '/app/'
const APP_SHELL = [
  '/app/',
  '/app/manifest.webmanifest',
  '/app/icon-192.png',
  '/app/icon-512.png',
  '/app/icon-maskable-192.png',
  '/app/icon-maskable-512.png',
  '/app/apple-touch-icon.png',
]

// Prefixes that must always hit the network and never be cached.
const EXCLUDE_PREFIXES = [
  '/api/', '/auth/', '/ws/', '/v1/', '/providers/',
  '/health', '/metrics', '/goals', '/jobs', '/agents',
]

function isExcluded(url) {
  const p = url.pathname
  return EXCLUDE_PREFIXES.some((pre) => p === pre.replace(/\/$/, '') || p.startsWith(pre))
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => Promise.allSettled(APP_SHELL.map((u) => cache.add(u))))
      .then(() => self.skipWaiting())
  )
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k.startsWith('orquanta-app-') && k !== CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  )
})

// Allow the page to trigger activation of a waiting worker after the user
// accepts an update (avoids interrupting an active session unexpectedly).
self.addEventListener('message', (event) => {
  if (event.data === 'SKIP_WAITING') self.skipWaiting()
})

async function networkFirstNavigation(request) {
  try {
    const fresh = await fetch(request)
    if (fresh && fresh.ok) {
      const cache = await caches.open(CACHE)
      cache.put(SHELL, fresh.clone())
    }
    return fresh
  } catch (e) {
    const cached = await caches.match(SHELL)
    if (cached) return cached
    return new Response('OrQuanta is offline and the app shell is not cached yet.', {
      status: 503,
      headers: { 'Content-Type': 'text/plain' },
    })
  }
}

async function cacheFirstAsset(request) {
  const cached = await caches.match(request)
  if (cached) return cached
  const fresh = await fetch(request)
  if (fresh && fresh.ok && fresh.type === 'basic') {
    const cache = await caches.open(CACHE)
    cache.put(request, fresh.clone())
  }
  return fresh
}

self.addEventListener('fetch', (event) => {
  const req = event.request
  const url = new URL(req.url)

  // Never intercept mutating or excluded (API/auth/ws/...) requests.
  if (req.method !== 'GET' || isExcluded(url) || url.origin !== self.location.origin) return

  if (req.mode === 'navigate') {
    event.respondWith(networkFirstNavigation(req))
    return
  }

  // Static same-origin assets only (hashed JS/CSS, icons, manifest).
  if (url.pathname.startsWith('/app/')) {
    event.respondWith(cacheFirstAsset(req))
  }
})