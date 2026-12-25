import { useCallback, useEffect, useRef, useState } from 'react'
import { Download, Filter } from 'lucide-react'
import useAuth from '../hooks/useAuth'
import useApiQuery from '../hooks/useApiQuery'
import { getReport, exportReport, validateReportRange } from '../services/reports'
import { mondayOfWeek, statusLabel } from '../utils/format'
import { datePlus } from '../utils/weeklyGrid'
import { errorMessage } from '../utils/errors'
import PageHeader from '../components/common/PageHeader'
import ReportMetrics from '../components/common/ReportMetrics'
import StatusBadge from '../components/common/StatusBadge'
import { LoadingState, ErrorState } from '../components/common/AsyncState'

export default function ReportsPage() {
  const {user} = useAuth()
  const current = mondayOfWeek()
  const [from,setFrom] = useState(()=>datePlus(current,-28))
  const [to,setTo] = useState(current)
  const [range,setRange] = useState(()=>({from:datePlus(current,-28),to:current}))
  const [error,setError] = useState('')
  const [busy,setBusy] = useState(false)
  const [notice,setNotice] = useState('')
  const exportController = useRef(null)
  const load = useCallback(signal=>getReport(range.from,range.to,signal),[range])
  const query = useApiQuery(load)
  useEffect(()=>()=>exportController.current?.abort(),[])
  function apply(event) {
    event.preventDefault();setError('');setNotice('')
    const validation=validateReportRange(from,to)
    if(validation) return setError(validation)
    setRange({from,to})
  }
  async function download() {
    if (exportController.current) return
    const controller = new AbortController()
    exportController.current=controller;setBusy(true);setError('');setNotice('')
    try {
      await exportReport(range.from,range.to,controller.signal)
      if(!controller.signal.aborted) setNotice('Approved CSV download initiated.')
    } catch(err) {if(!controller.signal.aborted) setError(errorMessage(err))}
    finally {if(!controller.signal.aborted) setBusy(false);exportController.current=null}
  }
  const changes = from !== range.from || to !== range.to
  return <>
    <PageHeader title="Timesheet reports" description={user.role==='admin' ? 'Organization-wide reporting' : user.role==='manager' ? 'Timesheets assigned to your approval scope' : 'Your personal time records'}>
      <button type="button" className="button primary" disabled={busy || changes || query.loading || !!query.error || !query.data?.statuses.approved} onClick={download}><Download size={17}/>{busy ? 'Exporting…' : 'Export approved CSV'}</button>
    </PageHeader>
    <form className="panel report-filter" onSubmit={apply}>
      <div className="field"><label htmlFor="report-from">From week (Monday)</label><input id="report-from" type="date" value={from} required onChange={e=>setFrom(e.target.value)} disabled={busy}/></div>
      <div className="field"><label htmlFor="report-to">Through week (Monday)</label><input id="report-to" type="date" value={to} required onChange={e=>setTo(e.target.value)} disabled={busy}/></div>
      <button className="button secondary" disabled={busy}><Filter size={16}/> Apply range</button>
      <p className="field-help w-full">Includes the full final week. Maximum 53 weeks per report.</p>
    </form>
    {error && <p className="notice error-notice" role="alert">{error}</p>}{notice && <p className="notice success-notice" role="status">{notice}</p>}
    {changes && <p className="muted report-panel">Apply the new dates before exporting.</p>}
    {query.loading ? <LoadingState/> : query.error ? <ErrorState message={query.error} retry={query.retry}/> : <>
      <div className="section-heading"><h2>{range.from} to {datePlus(range.to,6)}</h2><span className="muted">All statuses</span></div>
      <ReportMetrics data={query.data}/>
      <section className="panel detail-panel"><h2>Timesheets by status</h2><p className="muted mt-2">{query.data.total_timesheets} timesheets in the selected period</p>
        <div className="report-statuses">{Object.entries(query.data.statuses).map(([status,value])=><div className="report-status-row" key={status}><StatusBadge status={status}/><span aria-label={statusLabel(status)+' count'}>{value}</span></div>)}</div>
        <p className="field-help">CSV includes approved daily entries only. Billing hours use recorded entry snapshots; hourly rates are not exported.</p>
      </section>
    </>}
  </>
}
