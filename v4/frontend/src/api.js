/**
 * OrQuanta — Central API base URL utility
 *
 * Resolves the API base from VITE_API_BASE_URL (production env) with
 * VITE_API_URL as a fallback for backward-compat, then empty string
 * (same-origin, handled by Vite proxy in dev / FastAPI static in prod).
 */
const _RAW_API = import.meta.env.VITE_API_BASE_URL
    || import.meta.env.VITE_API_URL
    || ''

const _IS_LOCAL_HOST = typeof window !== 'undefined'
    && ['localhost', '127.0.0.1', '[::1]'].includes(window.location?.hostname)

export const API = (_IS_LOCAL_HOST && _RAW_API.startsWith('https://')) ? '' : _RAW_API

/**
 * Convenience: build an auth header object from a JWT token.
 * Usage: headers: authHeader(token)
 */
export function authHeader(token) {
    return token ? { Authorization: `Bearer ${token}` } : {}
}

/**
 * Safely extract a clean human-readable error message from a FastAPI / Worker
 * JSON error payload (handling string `detail`, Pydantic validation arrays,
 * `error`, or `message` without ever exposing `[object Object]` or tracebacks).
 */
export function extractApiError(body, fallback = 'Request failed. Please try again.') {
    if (!body || typeof body !== 'object') return fallback
    if (typeof body.detail === 'string' && body.detail.trim()) return body.detail.trim()
    if (Array.isArray(body.detail) && body.detail.length > 0) {
        const msgs = body.detail
            .map((item) => {
                if (typeof item === 'string') return item
                if (item && typeof item.msg === 'string') {
                    return item.msg.replace(/^Value error,\s*/i, '')
                }
                return ''
            })
            .filter(Boolean)
        if (msgs.length > 0) return msgs.join(' · ')
    }
    if (typeof body.error === 'string' && body.error.trim()) return body.error.trim()
    if (typeof body.message === 'string' && body.message.trim()) return body.message.trim()
    return fallback
}

/**
 * Convenience: authenticated fetch with timeout (default 10s).
 */
export async function apiFetch(path, token, options = {}, timeoutMs = 10_000) {
    const { headers = {}, ...rest } = options
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), timeoutMs)
    try {
        const res = await fetch(`${API}${path}`, {
            credentials: 'include',
            ...rest,
            headers: { ...authHeader(token), ...headers },
            signal: controller.signal,
        })
        if (res.status === 401 && token) {
            window.dispatchEvent(new CustomEvent('orquanta:auth-expired'))
        }
        return res
    } finally {
        clearTimeout(timer)
    }
}
