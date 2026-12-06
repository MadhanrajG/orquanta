const PERM_KEY = 'orquanta_device_notifications'

export function deviceNotificationsSupported() {
  return typeof window !== 'undefined' && 'Notification' in window
}

export function deviceNotificationPermission() {
  if (!deviceNotificationsSupported()) return 'unsupported'
  return Notification.permission
}

export function deviceNotificationsOptedIn() {
  try { return localStorage.getItem(PERM_KEY) === 'enabled' } catch { return false }
}

export async function requestDeviceNotifications() {
  if (!deviceNotificationsSupported()) return 'unsupported'
  try {
    const perm = await Notification.requestPermission()
    try { localStorage.setItem(PERM_KEY, perm === 'granted' ? 'enabled' : 'disabled') } catch {}
    return perm
  } catch {
    return 'denied'
  }
}

export function disableDeviceNotifications() {
  try { localStorage.setItem(PERM_KEY, 'disabled') } catch {}
}

// Fire an OS-level notification via the service worker when available,
// falling back to the Notification constructor. Honest: local only, no push.
export function showDeviceNotification(title, options = {}) {
  if (!deviceNotificationsSupported()) return
  if (Notification.permission !== 'granted' || !deviceNotificationsOptedIn()) return
  const opts = { body: options.body || '', icon: options.icon || '/app/icon-192.png', tag: options.tag, renotify: false }
  try {
    if ('serviceWorker' in navigator) {
      navigator.serviceWorker.getRegistration().then((reg) => {
        if (reg) reg.showNotification(title, opts)
        else new Notification(title, opts)
      }).catch(() => { try { new Notification(title, opts) } catch {} })
    } else {
      new Notification(title, opts)
    }
  } catch { /* notifications are best-effort */ }
}