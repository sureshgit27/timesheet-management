const LOGOUT_KEY = 'timesheet.local-signout'
const EVENT_KEY = 'timesheet.session-event'
let cookieQueue = Promise.resolve()

export function readCsrfCookie(cookieString = document.cookie) {
  for (const pair of cookieString.split(';')) {
    const entry = pair.trim()
    const i = entry.indexOf('=')
    if (i >= 0 && entry.slice(0, i) === 'timesheet_csrf') {
      try { return decodeURIComponent(entry.slice(i + 1)) || null }
      catch { return null }
    }
  }
  return null
}

export function withCookieLock(operation) {
  // Serialize cookie mutations per tab, and across tabs in browsers supporting Web Locks.
  const run = () => navigator.locks?.request
    ? navigator.locks.request('timesheet-auth-cookie', operation)
    : operation()
  const pending = cookieQueue.then(run, run)
  cookieQueue = pending.catch(() => {})
  return pending
}

export function isLocallySignedOut() {
  try { return localStorage.getItem(LOGOUT_KEY) === '1' }
  catch { return false }
}

export function setLocallySignedOut(value) {
  // This is a nonsecret boolean, never a token or account identifier.
  try {
    if (value) localStorage.setItem(LOGOUT_KEY, '1')
    else localStorage.removeItem(LOGOUT_KEY)
  } catch { /* Privacy modes may disable localStorage. */ }
}

export function broadcastSessionChange(kind) {
  // No credentials, user data or tokens are sent to other tabs.
  try { localStorage.setItem(EVENT_KEY, JSON.stringify({ kind, nonce: crypto.randomUUID?.() || String(Date.now()) })) }
  catch { /* Cross-tab notifications are best-effort. */ }
}

export function listenForSessionChanges(callback) {
  const handler = event => {
    if (event.key !== EVENT_KEY || !event.newValue) return
    try {
      const value = JSON.parse(event.newValue)
      if (value.kind === 'login' || value.kind === 'logout') callback(value.kind)
    } catch { /* Ignore malformed/nonapplication data. */ }
  }
  window.addEventListener('storage', handler)
  return () => window.removeEventListener('storage', handler)
}
