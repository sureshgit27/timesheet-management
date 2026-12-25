export const roleLabel = role => ({ admin: 'Administrator', manager: 'Manager', employee: 'Employee' })[role] || 'User'

export const statusLabel = status => ({
  draft: 'Draft', submitted: 'Submitted', approved: 'Approved', rejected: 'Rejected',
  active: 'Active', inactive: 'Inactive', on_hold: 'On hold', completed: 'Completed', archived: 'Archived',
})[status] || status || '—'

export function displayDate(date) {
  if (!date) return '—'
  const parsed = new Date(`${String(date).slice(0, 10)}T00:00:00`)
  return Number.isNaN(parsed.valueOf()) ? '—' : new Intl.DateTimeFormat('en-GB', {
    day: '2-digit', month: 'short', year: 'numeric',
  }).format(parsed)
}

export function formatHours(value) {
  const number = Number(value)
  return Number.isFinite(number) ? number.toLocaleString('en-IN', { maximumFractionDigits: 2 }) : '—'
}

export function formatWeek(sheet) {
  return `${displayDate(sheet.week_start)} – ${displayDate(sheet.week_end)}`
}

export function mondayOfWeek(today = new Date()) {
  const monday = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  monday.setDate(monday.getDate() - (monday.getDay() + 6) % 7)
  return [monday.getFullYear(), String(monday.getMonth() + 1).padStart(2, '0'),
    String(monday.getDate()).padStart(2, '0')].join('-')
}

export function safeReturnPath(value) {
  if (typeof value !== 'string' || !value.startsWith('/') || value.startsWith('//') || value.includes('\\')) return '/dashboard'
  const pathname = value.split(/[?#]/)[0]
  if (pathname === '/login' || pathname === '/register') return '/dashboard'
  return value
}
