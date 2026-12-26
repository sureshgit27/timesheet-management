import axios, { CanceledError } from 'axios'
import { createSessionManager, SessionError } from './authSession'
import {
  readCsrfCookie, withCookieLock, isLocallySignedOut,
  setLocallySignedOut, broadcastSessionChange,
} from './browserSession'

// Production is served through a same-origin HTTPS reverse proxy. Do not
// accidentally embed a developer's localhost API address in a release build.
const baseURL = import.meta.env.PROD
  ? '/api/v1'
  : (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1').replace(/\/+$/, '')
const commonConfig = {
  baseURL,
  withCredentials: true,
  allowAbsoluteUrls: false,
  timeout: 15000,
  headers: { Accept: 'application/json' },
}

export const authTransport = axios.create(commonConfig)
export const sessionManager = createSessionManager({
  transport: authTransport,
  readCsrf: readCsrfCookie,
  withLock: withCookieLock,
  isBlocked: isLocallySignedOut,
  setBlocked: setLocallySignedOut,
  broadcast: broadcastSessionChange,
})

/** Configure an isolated, authenticated API instance; refresh uses bare transport. */
export function installAuthInterceptors(client, session) {
  client.interceptors.request.use(config => {
    if (config.signal?.aborted) throw new CanceledError()
    if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(config.url || '')) {
      throw new SessionError('Only relative API paths may use the authenticated client.', 'INVALID_API_PATH')
    }
    const current = session.getSnapshot()
    if (current.status !== 'authenticated' || !current.accessToken) {
      throw new SessionError('Sign in to continue.')
    }
    if (config._authEpoch !== undefined && config._authEpoch !== current.epoch) {
      throw new SessionError('Session changed.', 'SESSION_CHANGED')
    }
    config._authEpoch = current.epoch
    config._sentAccessToken = current.accessToken
    config.headers.set('Authorization', `Bearer ${current.accessToken}`)
    return config
  })

  client.interceptors.response.use(response => response, async error => {
    const config = error.config
    if (axios.isCancel(error) || !config || error.response?.status !== 401) throw error
    let current = session.getSnapshot()
    if (config._authEpoch !== current.epoch || current.status !== 'authenticated') throw error
    if (config._retry) {
      session.expireIfCurrent(config._authEpoch)
      throw error
    }
    config._retry = true
    // A different request may already have completed the single shared refresh.
    if (current.accessToken === config._sentAccessToken) await session.refresh()
    current = session.getSnapshot()
    if (config.signal?.aborted) throw new CanceledError()
    if (config._authEpoch !== current.epoch || current.status !== 'authenticated') {
      throw new SessionError('Session changed. Retry the request.', 'SESSION_CHANGED')
    }
    return client(config)
  })
  return client
}

const api = installAuthInterceptors(axios.create(commonConfig), sessionManager)
export default api
