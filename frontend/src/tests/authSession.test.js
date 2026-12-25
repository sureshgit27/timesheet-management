import { describe, expect, it, vi } from 'vitest'
import { createSessionManager } from '../services/authSession'
import { readCsrfCookie } from '../services/browserSession'

const user = { id: 11, full_name: 'Ada Employee', email: 'ada@example.com', role: 'employee' }
const tokenResponse = (token = 'access-one', account = user) => ({ access_token: token, csrf_token: 'csrf', user: account })
const httpError = status => Object.assign(new Error(`HTTP ${status}`), { response: { status } })
function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}
function fixture() {
  let cookie = 'csrf'
  let blocked = false
  const transport = { post: vi.fn() }
  const broadcast = vi.fn()
  const session = createSessionManager({
    transport, readCsrf: () => cookie,
    isBlocked: () => blocked, setBlocked: value => { blocked = value }, broadcast,
  })
  return { session, transport, broadcast, setCookie: v => { cookie = v }, block: v => { blocked = v }, isBlocked: () => blocked }
}
async function login(f) {
  f.transport.post.mockResolvedValueOnce({ data: tokenResponse() })
  await f.session.login({ email: user.email, password: 'test-password' })
}

describe('authentication controller', () => {
  it('parses only the named CSRF cookie', () => {
    expect(readCsrfCookie('other=abc; timesheet_csrf=one%3Dtwo; x=1')).toBe('one=two')
    expect(readCsrfCookie('timesheet_csrf_extra=bad')).toBeNull()
    expect(readCsrfCookie('timesheet_csrf=%')).toBeNull()
  })
  it('does not request a refresh when the cookie is absent', async () => {
    const f = fixture()
    f.setCookie(null)
    await f.session.restore()
    expect(f.transport.post).not.toHaveBeenCalled()
    expect(f.session.getSnapshot().status).toBe('anonymous')
  })
  it('does not restore after an explicit local sign-out', async () => {
    const f = fixture(); f.block(true)
    await f.session.restore()
    expect(f.transport.post).not.toHaveBeenCalled()
  })
  it('logs in with in-memory access token and no token persistence', async () => {
    const f = fixture()
    await login(f)
    expect(f.session.getSnapshot()).toMatchObject({ status: 'authenticated', user, accessToken: 'access-one' })
    expect(f.transport.post).toHaveBeenCalledWith('/auth/login', { email: user.email, password: 'test-password' })
    expect(f.broadcast).toHaveBeenCalledWith('login')
    expect(localStorage.length).toBe(0)
  })
  it('rejects a login if browser cookies are unavailable', async () => {
    const f = fixture(); f.setCookie(null)
    f.transport.post.mockResolvedValue({ data: tokenResponse() })
    await expect(f.session.login({})).rejects.toMatchObject({ code: 'COOKIE_MISSING' })
    expect(f.session.getSnapshot().status).toBe('anonymous')
  })
  it('does not automatically log in a registering employee', async () => {
    const f = fixture()
    f.transport.post.mockResolvedValue({ data: user })
    await expect(f.session.register({ email: user.email })).resolves.toEqual(user)
    expect(f.session.getSnapshot().accessToken).toBeNull()
  })
  it('restores from the refresh cookie with the CSRF header', async () => {
    const f = fixture()
    f.transport.post.mockResolvedValue({ data: tokenResponse('renewed') })
    await f.session.restore()
    expect(f.transport.post).toHaveBeenCalledWith('/auth/refresh', null, { headers: { 'X-CSRF-Token': 'csrf' } })
    expect(f.session.getSnapshot().accessToken).toBe('renewed')
  })
  it('shares a single restoration request under StrictMode', async () => {
    const f = fixture(); const flight = deferred()
    f.transport.post.mockReturnValue(flight.promise)
    const one = f.session.restore(), two = f.session.restore()
    await vi.waitFor(() => expect(f.transport.post).toHaveBeenCalledTimes(1))
    flight.resolve({ data: tokenResponse() })
    await Promise.all([one, two])
    expect(f.session.getSnapshot().status).toBe('authenticated')
  })
  it('distinguishes backend outage from expired credentials, then restores on retry', async () => {
    const f = fixture()
    f.transport.post.mockRejectedValueOnce(httpError(503)).mockResolvedValueOnce({ data: tokenResponse() })
    await f.session.restore()
    expect(f.session.getSnapshot().status).toBe('unavailable')
    await f.session.restore()
    expect(f.session.getSnapshot().status).toBe('authenticated')
  })
  it.each([401, 403])('clears invalid refresh session on %s', async status => {
    const f = fixture()
    f.transport.post.mockRejectedValue(httpError(status))
    await f.session.restore()
    expect(f.session.getSnapshot()).toMatchObject({ status: 'anonymous', accessToken: null, user: null })
  })
  it('blocks replay when a different user is returned by refresh', async () => {
    const f = fixture(); await login(f)
    f.transport.post.mockResolvedValueOnce({ data: tokenResponse('new', { ...user, id: 22 }) })
    await expect(f.session.refresh()).rejects.toMatchObject({ code: 'SESSION_CHANGED' })
    expect(f.session.getSnapshot().user).toBeNull()
  })
  it('signs out locally and sends the latest CSRF token', async () => {
    const f = fixture(); await login(f); f.setCookie('new-csrf')
    f.transport.post.mockResolvedValueOnce({ status: 204 })
    expect(await f.session.logout()).toEqual({ confirmed: true })
    expect(f.transport.post).toHaveBeenLastCalledWith('/auth/logout', null, { headers: { 'X-CSRF-Token': 'new-csrf' } })
    expect(f.isBlocked()).toBe(true)
    expect(f.session.getSnapshot().accessToken).toBeNull()
  })
  it('does not claim server logout after a network failure', async () => {
    const f = fixture(); await login(f)
    f.transport.post.mockRejectedValueOnce(new Error('offline'))
    expect((await f.session.logout()).confirmed).toBe(false)
    expect(f.session.getSnapshot().notice).toMatch(/could not be confirmed/i)
    expect(f.isBlocked()).toBe(true)
  })
  it('prevents a stale refresh from signing in after logout', async () => {
    const f = fixture(); await login(f)
    const flight = deferred()
    f.transport.post.mockImplementation(path => path === '/auth/refresh' ? flight.promise : Promise.resolve({ status: 204 }))
    const refresh = f.session.refresh()
    const reject = expect(refresh).rejects.toMatchObject({ code: 'SESSION_CHANGED' })
    await vi.waitFor(() => expect(f.transport.post).toHaveBeenCalledWith('/auth/refresh', null, expect.anything()))
    await f.session.logout()
    flight.resolve({ data: tokenResponse('stale') })
    await reject
    expect(f.session.getSnapshot().status).toBe('anonymous')
  })
  it('clears a session on account change in another tab', async () => {
    const f = fixture(); await login(f)
    f.session.externalChange('login')
    expect(f.session.getSnapshot().user).toBeNull()
    expect(f.session.getSnapshot().notice).toMatch(/another tab/)
  })
})
