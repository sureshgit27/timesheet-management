import { Clock3, CheckCircle2, ClipboardCheck } from 'lucide-react'
import { formatHours } from '../../utils/format'

export default function ReportMetrics({ data }) {
  const total = Number(data.total_hours)
  const billable = Number(data.billable_hours)
  const percent = total > 0 ? Math.max(0,Math.min(100, billable/total*100)) : 0
  const metrics = [
    ['Total hours logged',data.total_hours,Clock3,true],
    ['Approved hours',data.approved_hours,CheckCircle2,true],
    ['Pending approvals',data.statuses.submitted,ClipboardCheck,false],
  ]
  return <>
    <div className="kpi-grid three">
      {metrics.map(([label,value,Icon,isHours]) => <div className="panel metric-card" key={label}><span className="metric-icon"><Icon size={20}/></span><span className="metric-label">{label}</span><strong className="metric-number">{isHours ? formatHours(value) : value}{isHours && <small> hrs</small>}</strong></div>)}
    </div>
    <section className="panel detail-panel report-panel">
      <h2>Billable vs. non-billable</h2>
      <div className="ratio-bar" role="img" aria-label={total ? percent.toFixed(1) + '% billable hours' : 'No logged hours'}>
        {total > 0 && <><div className="billable" style={{width:percent+'%'}}/><div className="nonbillable" style={{width:(100-percent)+'%'}}/></>}
      </div>
      <div className="ratio-legend"><span>Billable: <strong>{formatHours(data.billable_hours)} hrs</strong> {total > 0 && '(' + percent.toFixed(1) + '%)'}</span><span>Non-billable: <strong>{formatHours(data.non_billable_hours)} hrs</strong></span></div>
    </section>
  </>
}
