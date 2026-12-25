import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Pencil, Plus } from 'lucide-react'
import useAuth from '../hooks/useAuth'
import CatalogEditor from '../components/management/CatalogEditor'
import Assignments from '../components/management/Assignments'
import useApiQuery from '../hooks/useApiQuery'
import { getResource, listResource } from '../services/resources'
import { displayDate, formatHours } from '../utils/format'
import PageHeader from '../components/common/PageHeader'
import StatusBadge from '../components/common/StatusBadge'
import DataTable from '../components/common/DataTable'
import Pagination from '../components/common/Pagination'
import { EmptyState, ErrorState, LoadingState } from '../components/common/AsyncState'
import { taskColumns } from './columns'

export default function ProjectDetailPage() {
  const { projectId } = useParams()
  const { user } = useAuth()
  const [editor,setEditor] = useState(null)
  const [notice,setNotice] = useState('')
  const manage = ['admin','manager'].includes(user.role)
  const [page, setPage] = useState(1)
  const path = `/projects/${encodeURIComponent(projectId)}`
  const projectLoad = useCallback(signal => getResource(path, signal), [path])
  const taskLoad = useCallback(signal => listResource(`${path}/tasks`, { page, page_size: 20 }, signal), [path, page])
  const project = useApiQuery(projectLoad)
  const tasks = useApiQuery(taskLoad)
  if (project.loading) return <LoadingState />
  if (project.error) return <><Link className="back-link" to="/projects"><ArrowLeft size={16} /> Back to projects</Link><ErrorState message={project.error} retry={project.retry} /></>
  const p = project.data
  const columns = [...taskColumns,...(manage ? [{key:'action',label:'Action',render:row=><button type="button" className="button secondary" aria-label={'Edit ' + row.name} onClick={()=>{setNotice('');setEditor({kind:'tasks',row})}}><Pencil size={15}/> Edit</button>}] : [])]
  function saved() {
    if (editor.kind === 'projects') project.retry()
    else tasks.retry()
    setNotice('Record saved.');setEditor(null)
  }
  return <>
    <Link className="back-link" to="/projects"><ArrowLeft size={16} /> Back to projects</Link>
    <PageHeader title={p.name} description={p.code}><StatusBadge status={p.status} />{manage && <button className="button secondary" type="button" onClick={()=>{setNotice('');setEditor({kind:'projects',row:p})}}><Pencil size={16}/> Edit project</button>}</PageHeader>
    {notice && <p className="notice success-notice" role="status">{notice}</p>}
    {editor && manage && <CatalogEditor key={editor.kind + '-' + (editor.row?.id || 'new')} kind={editor.kind} row={editor.row} path={editor.kind === 'projects' ? '/projects' : path + '/tasks'} role={user.role} onClose={()=>setEditor(null)} onSaved={saved}/>}
    <section className="panel detail-panel">
      <dl className="detail-grid">
        <div><dt>Client</dt><dd>{p.client_name || '—'}</dd></div><div><dt>Manager</dt><dd>{p.manager_name || '—'}</dd></div>
        <div><dt>Billing</dt><dd>{p.is_billable ? 'Billable' : 'Non-billable'}</dd></div>
        {p.hourly_rate != null && <div><dt>Hourly rate</dt><dd>{formatHours(p.hourly_rate)}</dd></div>}
        <div><dt>Start date</dt><dd>{displayDate(p.start_date)}</dd></div><div><dt>End date</dt><dd>{displayDate(p.end_date)}</dd></div>
      </dl>
      {p.description && <p className="detail-description">{p.description}</p>}
    </section>
    <section className="panel dashboard-list">
      <div className="section-heading"><h2>Tasks</h2>{manage && p.status === 'active' && <button className="button primary" type="button" onClick={()=>{setNotice('');setEditor({kind:'tasks',row:null})}}><Plus size={16}/> New task</button>}</div>
      {tasks.loading ? <LoadingState /> : tasks.error ? <ErrorState message={tasks.error} retry={tasks.retry} /> : <>
        {tasks.data.items.length ? <DataTable caption="Project tasks" columns={columns} rows={tasks.data.items} /> : <EmptyState message="No tasks available for this project." />}
        <Pagination page={page} pageSize={20} total={tasks.data.total} onPage={setPage} />
      </>}
    </section>
    {manage && <Assignments key={p.id} project={p}/>}
  </>
}
