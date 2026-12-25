import api from './api'
import { listResource } from './resources'

export async function fetchAll(path, params = {}, signal) {
  const items = []
  // Paginated lookups are deliberately bounded; never silently truncate options.
  for (let page = 1; page <= 200; page++) {
    const result = await listResource(path, { ...params, page, page_size: 100 }, signal)
    items.push(...result.items)
    if (items.length >= result.total) return items
    if (!result.items.length) throw new Error('Catalog changed during loading. Refresh and try again.')
  }
  throw new Error('Catalog exceeds the lookup limit. Ask an administrator to narrow active records.')
}
export async function mutateResource(method, path, payload, signal) {
  const { data } = await api.request({ method, url: path, data: payload, signal })
  return data
}
export async function openWeek(weekStart) {
  const lookup = async () => (await listResource('/timesheets', { week_start: weekStart, page: 1, page_size: 1 })).items[0]
  const existing = await lookup()
  if (existing) return existing
  try { return await mutateResource('post', '/timesheets', { week_start: weekStart }) }
  catch (error) {
    if (error.response?.status !== 409) throw error
    const found = await lookup()
    if (found) return found
    throw error
  }
}
export const saveEntries = (id, entries) => mutateResource('put', '/timesheets/' + id + '/entries', { entries })
export const submitSheet = id => mutateResource('post', '/timesheets/' + id + '/submit')
export const decideSheet = (id, action, comment) => mutateResource('post', '/approvals/' + id + '/' + action, { comment: comment || null })
