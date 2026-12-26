/** Stateful auth controller, deliberately independent of React. */
export class SessionError extends Error {
  constructor(message, code = 'SESSION_REQUIRED') {
    super(message)
    this.name = 'SessionError'
    this.code = code
  }
}

const roles = new Set(['admin', 'manager', 'employee'])

function validateSession(data) {
  if (
    typeof data?.access_token !== 'string' || !data.access_token ||
    typeof data?.csrf_token !== 'string' || !data.csrf_token ||
    !Number.isInteger(data?.user?.id) || data.user.id <= 0 ||
    typeof data.user.full_name !== 'string' || typeof data.user.email !== 'string' ||
    !roles.has(data.user.role)
  ) throw new SessionError('Unexpected authentication response.', 'INVALID_RESPONSE')
  return data
}

export function createSessionManager({
  transport, readCsrf, withLock = operation => operation(),
  isBlocked = () => false, setBlocked = () => {}, broadcast = () => {},
}) {
  let epoch = 0
  let expectedUserId = null
  let refreshFlight = null
  let state = { status: 'initializing', user: null, accessToken: null, notice: null, epoch }
  const listeners = new Set()
  const getSnapshot = () => state
  const subscribe = listener => {
    listeners.add(listener)
    return () => listeners.delete(listener)
  }

  function publish(next) {
    state = { ...next, epoch }
    listeners.forEach(listener => listener())
  }

  function clear(status, notice = null, { retainIdentity = false } = {}) {
    epoch += 1
    if (!retainIdentity) expectedUserId = null
    publish({ status, user: null, accessToken: null, notice })
  }

  function applySession(data) {
    validateSession(data)
    expectedUserId = data.user.id
    publish({ status: 'authenticated', user: data.user, accessToken: data.access_token, notice: null })
    return data.access_token
  }

  function ensureCurrent(startEpoch) {
    if (epoch !== startEpoch) throw new SessionError('Session changed. Retry the request.', 'SESSION_CHANGED')
  }

  function refresh() {
    if (refreshFlight?.epoch === epoch) return refreshFlight.promise
    const startEpoch = epoch
    const previousId = expectedUserId
    const flight = { epoch: startEpoch, promise: null }
    flight.promise = Promise.resolve().then(() => withLock(async () => {
      ensureCurrent(startEpoch)
      const csrf = readCsrf()
      if (isBlocked() || !csrf) throw new SessionError('Sign in again to continue.')
      const { data } = await transport.post('/auth/refresh', null, {
        headers: { 'X-CSRF-Token': csrf },
      })
      ensureCurrent(startEpoch)
      validateSession(data)
      if (previousId !== null && data.user.id !== previousId) {
        clear('anonymous', 'The account changed in another tab. Sign in again.')
        throw new SessionError('Account changed.', 'SESSION_CHANGED')
      }
      if (readCsrf() !== data.csrf_token) {
        throw new SessionError('Session cookies are not available. Use the same hostname for the frontend and API.', 'COOKIE_MISSING')
      }
      return applySession(data)
    })).catch(error => {
      if (epoch === startEpoch) {
        const status = error.response?.status
        const invalid = status === 401 || status === 403 ||
          ['SESSION_REQUIRED', 'COOKIE_MISSING', 'INVALID_RESPONSE'].includes(error.code)
        if (invalid) {
          clear('anonymous', error.code === 'COOKIE_MISSING' ? error.message : 'Your session ended. Please sign in again.')
        } else {
          clear('unavailable', 'Unable to restore your session. Check the backend connection and retry.', { retainIdentity: true })
        }
      }
      throw error
    }).finally(() => {
      if (refreshFlight === flight) refreshFlight = null
    })
    refreshFlight = flight
    return flight.promise
  }

  async function restore() {
    if (state.status === 'authenticated') return
    if (isBlocked() || !readCsrf()) {
      if (state.status !== 'anonymous') clear('anonymous')
      return
    }
    if (state.status !== 'initializing') {
      publish({ status: 'initializing', user: null, accessToken: null, notice: null })
    }
    // StrictMode mounting twice intentionally shares the same refresh.
    try { await refresh() } catch { /* State already contains the correct outcome. */ }
  }

  async function login(credentials) {
    const startEpoch = ++epoch
    expectedUserId = null
    publish({ status: 'anonymous', user: null, accessToken: null, notice: null })
    return withLock(async () => {
      ensureCurrent(startEpoch)
      const { data } = await transport.post('/auth/login', credentials)
      ensureCurrent(startEpoch)
      validateSession(data)
      if (readCsrf() !== data.csrf_token) {
        throw new SessionError(
          'Login succeeded but session cookies are blocked. Use localhost for both services and allow cookies.',
          'COOKIE_MISSING',
        )
      }
      setBlocked(false)
      applySession(data)
      broadcast('login')
      return data.user
    })
  }

  async function register(payload) {
    const { data } = await transport.post('/auth/register', payload)
    return data
  }

  async function logout() {
    clear('anonymous')
    const startEpoch = epoch
    setBlocked(true)
    broadcast('logout')
    try {
      await withLock(async () => {
        ensureCurrent(startEpoch)
        const csrf = readCsrf()
        await transport.post('/auth/logout', null, {
          headers: csrf ? { 'X-CSRF-Token': csrf } : {},
        })
      })
      return { confirmed: true }
    } catch (error) {
      if (epoch === startEpoch) {
        publish({
          status: 'anonymous', user: null, accessToken: null,
          notice: 'Signed out locally. Server sign-out could not be confirmed; sign in again when the API is reachable.',
        })
      }
      return { confirmed: false, error }
    }
  }

  function abandonSession() {
    setBlocked(true)
    clear('anonymous', 'Sign in again to continue.')
  }

  function accountChanged() {
    setBlocked(true)
    clear('anonymous')
    broadcast('logout')
  }

  function updateUser(user) {
    if (state.status !== 'authenticated' || state.user.id !== user?.id ||
        state.user.role !== user.role || typeof user.full_name !== 'string' ||
        state.user.email !== user.email) return
    publish({ ...state, user })
  }

  function expireIfCurrent(requestEpoch) {
    if (epoch === requestEpoch) clear('anonymous', 'Your session expired. Please sign in again.')
  }

  function externalChange(kind) {
    clear('anonymous', kind === 'logout'
      ? 'You signed out in another tab.'
      : 'The account changed in another tab. Sign in again.')
  }

  return {
    subscribe, getSnapshot, restore, login, register, logout, refresh,
    abandonSession, accountChanged, updateUser, expireIfCurrent, externalChange,
  }
}
