import { listResource } from './resources'

async function count(path, signal, filters = {}) {
  const result = await listResource(path, { page: 1, page_size: 1, ...filters }, signal)
  return result.total
}

export async function loadDashboard(role, weekStart, signal) {
  const recentPromise = listResource('/timesheets', { page: 1, page_size: 5 }, signal)
  let metricsPromise
  if (role === 'admin') {
    metricsPromise = Promise.all([
      count('/users', signal, { active: true }),
      count('/clients', signal, { active: true }),
      count('/projects', signal, { status: 'active' }),
      count('/timesheets', signal, { status: 'submitted' }),
    ])
  } else if (role === 'manager') {
    metricsPromise = Promise.all([
      count('/users', signal, { active: true }),
      count('/projects', signal, { status: 'active' }),
      count('/approvals/pending', signal),
      count('/timesheets', signal, { status: 'approved' }),
    ])
  } else {
    metricsPromise = Promise.all([
      count('/projects', signal),
      listResource('/timesheets', { page: 1, page_size: 1, week_start: weekStart }, signal).then(result => result.items[0]?.total_hours ?? '0'),
      count('/timesheets', signal, { status: 'submitted' }),
      count('/timesheets', signal, { status: 'approved' }),
    ])
  }
  const [recent, metrics] = await Promise.all([recentPromise, metricsPromise])
  return { recent: recent.items, metrics }
}

