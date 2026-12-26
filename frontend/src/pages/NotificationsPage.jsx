import { useCallback, useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { Bell, CheckCheck, CheckCircle2, CircleAlert, ClipboardCheck, RefreshCw, ArrowUpRight } from 'lucide-react'
import PageHeader from '../components/common/PageHeader'
import Pagination from '../components/common/Pagination'
import { EmptyState, ErrorState, LoadingState } from '../components/common/AsyncState'
import useApiQuery from '../hooks/useApiQuery'
import { displayDate } from '../utils/format'
import { errorMessage } from '../utils/errors'
import { listNotifications, markNotificationRead, markAllNotificationsRead } from '../services/notifications'

const labels = {
  submitted: { title: 'Timesheet submitted for review', icon: ClipboardCheck },
  approved: { title: 'Your timesheet was approved', icon: CheckCircle2 },
  rejected: { title: 'Your timesheet was rejected', icon: CircleAlert },
}

function displayTimestamp(raw) {
  if (!raw) return ''
  // The API's existing database timestamps are UTC, serialized without an offset.
  const value = /(?:Z|[+-]\d\d:\d\d)$/.test(raw) ? raw : `${raw}Z`
  const date = new Date(value)
  return Number.isNaN(date.valueOf()) ? '' : new Intl.DateTimeFormat('en-GB', {
    dateStyle: 'medium', timeStyle: 'short',
  }).format(date)
}

function NotificationRow({ notice, busy, onRead }) {
  const { title, icon: Icon } = labels[notice.action] || { title: 'Timesheet update', icon: Bell }
  return <li className={`notification-row ${notice.read_at ? '' : 'notification-unread'}`}>
    <span className={`notification-icon notification-${notice.action}`} aria-hidden="true"><Icon size={22} /></span>
    <div className="notification-content">
      <div className="notification-title">
        <strong>{title}</strong>
        {!notice.read_at && <span className="notification-new">Unread</span>}
      </div>
      <p>Week of {displayDate(notice.week_start)}</p>
      <time dateTime={notice.created_at}>{displayTimestamp(notice.created_at)}</time>
    </div>
    <div className="notification-actions">
      <Link className="button secondary" to={`/timesheets/${notice.timesheet_id}`}>
        View timesheet <ArrowUpRight size={15} aria-hidden="true" />
      </Link>
      {!notice.read_at && <button type="button" className="button secondary" disabled={busy} onClick={() => onRead(notice.id)}>
        Mark as read
      </button>}
    </div>
  </li>
}

export default function NotificationsPage() {
  const outlet = useOutletContext()
  const count = outlet?.notificationCount
  const refreshCount = outlet?.refreshNotifications
  const [page, setPage] = useState(1)
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)
  const load = useCallback(signal => listNotifications({ page, pageSize: 20, unreadOnly }, signal), [page, unreadOnly])
  const query = useApiQuery(load)

  function refresh() {
    query.retry()
    refreshCount?.()
  }
  function selectFilter(value) {
    setUnreadOnly(value)
    setPage(1)
    setError(null)
    setNotice(null)
  }
  async function markRead(id) {
    if (busy) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await markNotificationRead(id)
      if (unreadOnly && page > 1 && query.data?.items.length === 1) setPage(page - 1)
      else query.retry()
      refreshCount?.()
    } catch (err) { setError(errorMessage(err, 'Unable to mark notification as read.')) }
    finally { setBusy(false) }
  }
  async function markAllRead() {
    if (busy) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await markAllNotificationsRead()
      if (page !== 1) setPage(1)
      else query.retry()
      refreshCount?.()
      setNotice('All notifications marked as read.')
    } catch (err) { setError(errorMessage(err, 'Unable to mark notifications as read.')) }
    finally { setBusy(false) }
  }

  return <>
    <PageHeader title="Notifications" description="Timesheet submissions and approval decisions.">
      <button type="button" className="button secondary" onClick={refresh} disabled={busy}>
        <RefreshCw size={16} /> Refresh
      </button>
      <button type="button" className="button primary" disabled={busy || count === 0} onClick={markAllRead}>
        <CheckCheck size={18} /> Mark all as read
      </button>
    </PageHeader>
    {error && <p role="alert" className="notice error-notice">{error}</p>}
    {notice && <p role="status" className="notice success-notice">{notice}</p>}
    <section className="panel" aria-label="Notification inbox">
      <div className="notification-toolbar">
        <div className="notification-tabs" aria-label="Filter notifications">
          <button type="button" className={`button ${!unreadOnly ? 'primary' : 'secondary'}`}
            aria-pressed={!unreadOnly} disabled={busy} onClick={() => selectFilter(false)}>All</button>
          <button type="button" className={`button ${unreadOnly ? 'primary' : 'secondary'}`}
            aria-pressed={unreadOnly} disabled={busy} onClick={() => selectFilter(true)}>Unread</button>
        </div>
        {Number.isInteger(count) && <span className="muted text-sm">{count} unread</span>}
      </div>
      {query.loading ? <LoadingState label="Loading notifications…" /> : query.error ?
        <ErrorState message={query.error} retry={refresh} /> : query.data?.items.length ?
          <>
            <ul className="notification-list">
              {query.data.items.map(item => <NotificationRow key={item.id} notice={item} busy={busy} onRead={markRead} />)}
            </ul>
            <Pagination page={page} pageSize={20} total={query.data.total} onPage={setPage} />
          </> : <>
            <EmptyState message={unreadOnly ? 'You’re all caught up.' : 'No notifications yet.'} />
            {page > 1 && <Pagination page={page} pageSize={20} total={query.data?.total || 0} onPage={setPage} />}
          </>}
    </section>
  </>
}
