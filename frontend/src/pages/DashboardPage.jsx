import { useCallback } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight, CalendarClock, CheckCircle2, ClipboardCheck, Clock3, FolderKanban, Users, Building2, RefreshCw } from 'lucide-react'
import useAuth from '../hooks/useAuth'
import useApiQuery from '../hooks/useApiQuery'
import ReportMetrics from '../components/common/ReportMetrics'
import { getReport } from '../services/reports'
import { loadDashboard } from '../services/dashboard'
import { mondayOfWeek, displayDate, formatHours, roleLabel } from '../utils/format'
import { LoadingState, ErrorState, EmptyState } from '../components/common/AsyncState'
import PageHeader from '../components/common/PageHeader'
import DataTable from '../components/common/DataTable'
import { timesheetColumns } from './columns'

const metricsByRole = {
  admin: [
    { label: 'Active users', icon: Users, to: '/users' },
    { label: 'Active clients', icon: Building2, to: '/clients' },
    { label: 'Active projects', icon: FolderKanban, to: '/projects' },
    { label: 'Submitted timesheets', icon: CalendarClock, to: '/timesheets' },
  ],
  manager: [
    { label: 'Active team members', icon: Users, to: '/users' },
    { label: 'Active projects', icon: FolderKanban, to: '/projects' },
    { label: 'Pending approvals', icon: ClipboardCheck, to: '/approvals' },
    { label: 'Approved timesheets', icon: CheckCircle2, to: '/timesheets' },
  ],
  employee: [
    { label: 'Assigned projects', icon: FolderKanban, to: '/projects' },
    { label: 'Hours this week', icon: Clock3, to: '/timesheets' },
    { label: 'Submitted timesheets', icon: CalendarClock, to: '/timesheets' },
    { label: 'Approved timesheets', icon: CheckCircle2, to: '/timesheets' },
  ],
}

export default function DashboardPage() {
  const { user } = useAuth()
  const week = mondayOfWeek()
  const role = user.role
  const load = useCallback(signal => loadDashboard(role, week, signal), [role, week])
  const result = useApiQuery(load)
  const reportLoad = useCallback(signal=>getReport(week,week,signal),[week])
  const report = useApiQuery(reportLoad)
  return <>
    <PageHeader title={`Welcome, ${user.full_name.split(/\s+/)[0]}`} description={`${roleLabel(role)} overview · Week of ${displayDate(week)}`}>
      <button type="button" className="button secondary" onClick={result.retry} disabled={result.loading}><RefreshCw size={16} /> Refresh</button>
    </PageHeader>
    {result.loading ? <LoadingState label="Loading workspace…" /> : result.error ? <ErrorState message={result.error} retry={result.retry} /> : <>
      <div className="kpi-grid">
        {metricsByRole[role].map(({ label, icon: Icon, to }, i) => <Link to={to} className="panel metric-card" key={label}>
          <div className="metric-top"><span className="metric-icon"><Icon size={21} /></span><ArrowUpRight size={16} className="muted" /></div>
          <span className="metric-label">{label}</span>
          <strong className="metric-number tabular-nums">{role === 'employee' && i === 1 ? formatHours(result.data.metrics[i]) : result.data.metrics[i]}{role === 'employee' && i === 1 && <small> hrs</small>}</strong>
        </Link>)}
      </div>
      <div className="section-heading"><h2>Weekly hours breakdown</h2><Link className="text-link" to="/reports">View reports <ArrowUpRight size={16}/></Link></div>
      {report.loading ? <LoadingState label="Loading hours…"/> : report.error ? <ErrorState message={report.error} retry={report.retry}/> : <ReportMetrics data={report.data}/>}
      <section className="panel dashboard-list">
        <div className="section-heading"><h2>Recent timesheets</h2><Link className="text-link" to="/timesheets">View all <ArrowUpRight size={16} /></Link></div>
        {result.data.recent.length ? <DataTable caption="Recent timesheets" columns={timesheetColumns({ employee: role === 'employee' })} rows={result.data.recent} /> : <EmptyState message="No timesheets yet." />}
      </section>
    </>}
  </>
}
