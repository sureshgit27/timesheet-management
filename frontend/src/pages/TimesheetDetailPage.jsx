import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, AlertTriangle } from 'lucide-react'
import useApiQuery from '../hooks/useApiQuery'
import { getResource } from '../services/resources'
import { displayDate, formatHours, formatWeek, statusLabel } from '../utils/format'
import PageHeader from '../components/common/PageHeader'
import StatusBadge from '../components/common/StatusBadge'
import DataTable from '../components/common/DataTable'
import { EmptyState, ErrorState, LoadingState } from '../components/common/AsyncState'
import { entryColumns } from './columns'
import useAuth from '../hooks/useAuth'
import WeeklyGrid, { LockedMessage } from '../components/timesheets/WeeklyGrid'
import ApprovalReview from '../components/timesheets/ApprovalReview'
import { editableSheet, reviewableSheet } from '../utils/weeklyGrid'

export default function TimesheetDetailPage() {
  const { timesheetId } = useParams()
  const load = useCallback(signal => getResource(`/timesheets/${encodeURIComponent(timesheetId)}`, signal), [timesheetId])
  const query = useApiQuery(load)
  if (query.loading) return <LoadingState />
  if (query.error) return <><Link className="back-link" to="/timesheets"><ArrowLeft size={16} /> Back to timesheets</Link><ErrorState message={query.error} retry={query.retry} /></>
  return <TimesheetWorkspace key={query.data.id} initialSheet={query.data}/>
}
function TimesheetWorkspace({ initialSheet }) {
  const { user } = useAuth()
  const [sheet,setSheet] = useState(initialSheet)
  const [notice,setNotice] = useState('')
  const editable = editableSheet(sheet,user)
  const reviewable = reviewableSheet(sheet,user)
  const backToQueue = user.role === 'manager' && initialSheet.status === 'submitted'
  function updated(next,message) { setSheet(next); setNotice(message) }
  return <>
    <Link className="back-link" to={backToQueue ? '/approvals' : '/timesheets'}><ArrowLeft size={16} /> {backToQueue ? 'Back to approval queue' : 'Back to timesheets'}</Link>
    <PageHeader title={formatWeek(sheet)} description={sheet.employee_name}><StatusBadge status={sheet.status} /></PageHeader>
    {notice && <p className="notice success-notice" role="status">{notice}</p>}
    <div className="kpi-grid three">
      { [['Total hours', sheet.total_hours], ['Billable hours', sheet.billable_hours], ['Non-billable hours', sheet.non_billable_hours]].map(([label, amount]) =>
        <div className="panel metric-card" key={label}><span className="metric-label">{label}</span><strong className="metric-number">{formatHours(amount)}<small> hrs</small></strong></div>)}
    </div>
    {!editable && sheet.weekly_warning && <div className="notice warning-notice"><AlertTriangle size={18} /> This timesheet exceeds 40 hours.</div>}
    {editable ? <WeeklyGrid sheet={sheet} onUpdated={updated}/> : <>
    <LockedMessage/>
    <section className="panel dashboard-list"><div className="section-heading"><h2>Daily entries</h2></div>
      {sheet.entries.length ? <DataTable caption="Daily timesheet entries" rows={sheet.entries} columns={entryColumns} /> : <EmptyState message="No hours entered." />}
    </section>
    </>}
    {reviewable && <ApprovalReview sheet={sheet} onUpdated={updated}/>}
    <section className="panel detail-panel"><h2>Approval history</h2>
      {sheet.approval_events.length ? <ol className="event-list">{sheet.approval_events.map(event => <li key={event.id}>
        <span className="event-dot" /><div><strong>{statusLabel(event.action)}</strong> <span className="muted">· {event.actor_name} · {displayDate(event.created_at)}</span>{event.comment && <p>{event.comment}</p>}</div>
      </li>)}</ol> : <p className="muted">No approval activity yet.</p>}
    </section>
  </>
}
