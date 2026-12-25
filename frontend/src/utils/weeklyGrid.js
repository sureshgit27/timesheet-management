export const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
let rowSequence = 0
export function newRow(projectId = '', taskId = '') {
  return { key: 'row-' + (++rowSequence), project_id: String(projectId), task_id: String(taskId),
    project_name: '', task_name: '', hours: Array(7).fill(''), notes: Array(7).fill('') }
}
export function rowsFromEntries(entries) {
  const grouped = new Map()
  for (const entry of entries) {
    const key = entry.project_id + ':' + entry.task_id
    if (!grouped.has(key)) grouped.set(key, {
      ...newRow(entry.project_id, entry.task_id), project_name: entry.project_name, task_name: entry.task_name,
    })
    const row = grouped.get(key)
    row.hours[entry.day_index] = String(entry.hours)
    row.notes[entry.day_index] = entry.notes || ''
  }
  return [...grouped.values()]
}
export function toHundredths(value) {
  const text = String(value ?? '').trim()
  if (!text) return 0
  if (!/^(?:\d{1,2}(?:\.\d{0,2})?|\.\d{1,2})$/.test(text)) return null
  const [whole, frac = ''] = text.split('.')
  const cents = Number(whole || 0) * 100 + Number(frac.padEnd(2, '0'))
  return cents <= 2400 ? cents : null
}
export function hoursText(cents) {
  return (cents / 100).toFixed(2)
}
export function datePlus(iso, delta = 0) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso || '')) return ''
  const d = new Date(iso + 'T00:00:00Z')
  if (!Number.isFinite(d.valueOf()) || d.toISOString().slice(0,10) !== iso) return ''
  d.setUTCDate(d.getUTCDate() + delta)
  return d.toISOString().slice(0,10)
}
export function isMonday(iso) {
  return !!datePlus(iso) && new Date(iso + 'T00:00:00Z').getUTCDay() === 1
}
export function gridPayload(rows, weekStart, projects = null) {
  const errors = [], entries = [], totals = Array(7).fill(0), pairs = new Set()
  for (const [index, row] of rows.entries()) {
    const label = 'Row ' + (index + 1)
    const project = projects?.find(p => String(p.id) === row.project_id)
    const hasValues = row.hours.some(v => String(v).trim() !== '') || row.notes.some(v => v.trim())
    if (!hasValues) continue
    const positiveIds = /^\d+$/.test(row.project_id) && +row.project_id > 0 && /^\d+$/.test(row.task_id) && +row.task_id > 0
    if (!positiveIds) errors.push(label + ': choose a project and task.')
    if (projects && !project) errors.push(label + ': choose an active assigned project.')
    const pair = row.project_id + ':' + row.task_id
    if (positiveIds && pairs.has(pair)) errors.push(label + ': duplicate project and task.')
    if (positiveIds) pairs.add(pair)
    for (let day = 0; day < 7; day++) {
      const cents = toHundredths(row.hours[day])
      const note = row.notes[day].trim()
      if (cents === null) { errors.push(label + ', ' + DAYS[day] + ': enter 0–24 hours with up to two decimals.'); continue }
      if (note.length > 2000) errors.push(label + ', ' + DAYS[day] + ': notes exceed 2000 characters.')
      if (note && cents === 0) errors.push(label + ', ' + DAYS[day] + ': enter hours for the work note.')
      totals[day] += cents
      if (!cents) continue
      const date = datePlus(weekStart, day)
      if (project && ((project.start_date && date < project.start_date) || (project.end_date && date > project.end_date))) {
        errors.push(label + ', ' + DAYS[day] + ': work date is outside project dates.')
      }
      if (positiveIds) entries.push({ project_id: +row.project_id, task_id: +row.task_id, day_index: day, hours: hoursText(cents), notes: note || null })
    }
  }
  totals.forEach((value, day) => { if (value > 2400) errors.push(DAYS[day] + ' exceeds 24 hours.') })
  if (entries.length > 500) errors.push('A weekly timesheet may contain at most 500 daily entries.')
  const total = totals.reduce((sum, value) => sum + value, 0)
  return { errors, entries, totals, total, warning: total > 4000 }
}
export function editableSheet(sheet, user) {
  return user?.role === 'employee' && user.id === sheet.employee_id && ['draft', 'rejected'].includes(sheet.status)
}
export function reviewableSheet(sheet, user) {
  return user?.role === 'manager' && user.id === sheet.approver_id && sheet.status === 'submitted'
}
