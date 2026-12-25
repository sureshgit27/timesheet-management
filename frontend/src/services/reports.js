import api from './api'
import { getResource } from './resources'
import { isMonday } from '../utils/weeklyGrid'

export function validateReportRange(from,to) {
  if (!isMonday(from) || !isMonday(to)) return 'Both report dates must be Mondays.'
  if (from < '1000-01-01' || to > '9999-12-20' || to < from) return 'Select a valid, ordered date range.'
  if ((Date.parse(to) - Date.parse(from)) / 86400000 > 364) return 'Select at most 53 weeks.'
  return ''
}
export async function getReport(from,to,signal) {
  const params = new URLSearchParams({from_week:from,to_week:to})
  const data = await getResource('/reports/summary?' + params,signal)
  if (!data?.statuses || !Number.isFinite(Number(data.total_hours))) throw new Error('Unexpected report response.')
  return data
}
export async function exportReport(from,to,signal) {
  try {
    const {data} = await api.get('/reports/approved.csv',{params:{from_week:from,to_week:to},responseType:'blob',signal})
    if (signal?.aborted) return
    const link = document.createElement('a')
    const url = URL.createObjectURL(data)
    try {
      link.href=url;link.download='approved-timesheets-' + from + '-' + to + '.csv'
      document.body.appendChild(link);link.click()
    } finally {link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000)}
  } catch(error) {
    if (error.response?.data instanceof Blob) {
      try { error.response.data = JSON.parse(await error.response.data.text()) } catch { /* Keep original network error. */ }
    }
    throw error
  }
}
