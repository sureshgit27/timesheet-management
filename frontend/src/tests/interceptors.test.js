import { describe, expect, it, vi } from 'vitest'
import axios from 'axios'
import MockAdapter from 'axios-mock-adapter'
import { createSessionManager } from '../services/authSession'
import { installAuthInterceptors } from '../services/api'

const user = { id: 1, role: 'employee', email: 'employee@example.com', full_name: 'Employee' }
const response = token => ({ data: { access_token: token, csrf_token: 'cookie', user } })
async function setup() {
  const transport = { post: vi.fn().mockResolvedValueOnce(response('old')).mockResolvedValue(response('new')) }
  const manager = createSessionManager({ transport, readCsrf: () => 'cookie' })
  await manager.login({})
  const client = installAuthInterceptors(axios.create({ baseURL: '/api/v1', withCredentials: true }), manager)
  const adapter = new MockAdapter(client)
  return { transport, manager, client, adapter }
}

describe('authenticated Axios client', () => {
  it('adds bearer access token on requests', async () => {
    const f = await setup()
    f.adapter.onGet('/projects').reply(config => [200, { header: config.headers.get('Authorization') }])
    expect((await f.client.get('/projects')).data.header).toBe('Bearer old')
  })
  it('refreshes once and retries after an expired access token', async () => {
    const f = await setup()
    f.adapter.onGet('/projects').reply(config => config.headers.get('Authorization') === 'Bearer old' ? [401] : [200, { ok: true }])
    expect((await f.client.get('/projects')).data.ok).toBe(true)
    expect(f.adapter.history.get).toHaveLength(2)
    expect(f.transport.post).toHaveBeenCalledTimes(2)
  })
  it('shares refresh between parallel expired requests', async () => {
    const f = await setup()
    f.adapter.onGet(/\/projects|\/timesheets/).reply(config =>
      config.headers.get('Authorization') === 'Bearer old' ? [401] : [200, { ok: true }])
    const answers = await Promise.all([f.client.get('/projects'), f.client.get('/timesheets')])
    expect(answers.every(result => result.data.ok)).toBe(true)
    expect(f.transport.post.mock.calls.filter(([path]) => path === '/auth/refresh')).toHaveLength(1)
  })
  it('does not refresh a 403 permission denial', async () => {
    const f = await setup()
    f.adapter.onGet('/users').reply(403, { detail: 'Insufficient permissions' })
    await expect(f.client.get('/users')).rejects.toMatchObject({ response: { status: 403 } })
    expect(f.transport.post).toHaveBeenCalledTimes(1)
    expect(f.manager.getSnapshot().status).toBe('authenticated')
  })
  it('does not retry endlessly after another 401', async () => {
    const f = await setup()
    f.adapter.onGet('/projects').reply(401)
    await expect(f.client.get('/projects')).rejects.toMatchObject({ response: { status: 401 } })
    expect(f.adapter.history.get).toHaveLength(2)
    expect(f.manager.getSnapshot().status).toBe('anonymous')
  })
  it('refuses absolute URL overrides', async () => {
    const f = await setup()
    await expect(f.client.get('https://example.com/')).rejects.toMatchObject({ code: 'INVALID_API_PATH' })
    expect(f.adapter.history.get).toHaveLength(0)
  })
  it('blocks requests after local sign-out', async () => {
    const f = await setup()
    f.manager.abandonSession()
    await expect(f.client.get('/projects')).rejects.toMatchObject({ code: 'SESSION_REQUIRED' })
    expect(f.adapter.history.get).toHaveLength(0)
  })
})
