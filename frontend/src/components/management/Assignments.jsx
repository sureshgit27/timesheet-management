import { useCallback, useRef, useState } from 'react'
import { UserPlus, UserMinus } from 'lucide-react'
import { listResource } from '../../services/resources'
import { fetchAll, mutateResource } from '../../services/workflows'
import useApiQuery from '../../hooks/useApiQuery'
import { errorMessage } from '../../utils/errors'
import DataTable from '../common/DataTable'
import Pagination from '../common/Pagination'
import StatusBadge from '../common/StatusBadge'
import { EmptyState, ErrorState, LoadingState } from '../common/AsyncState'

export default function Assignments({ project }) {
  const [page,setPage] = useState(1)
  const [employee,setEmployee] = useState('')
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const [notice,setNotice] = useState('')
  const lock = useRef(false)
  const path = '/projects/' + project.id + '/assignments'
  const load = useCallback(signal => listResource(path,{page,page_size:20},signal),[path,page])
  const employeesLoad = useCallback(signal => fetchAll('/users',{role:'employee',active:true},signal),[])
  const query = useApiQuery(load)
  const employees = useApiQuery(employeesLoad)
  async function change(method,id) {
    if (lock.current || !id) return
    if (method === 'delete' && !window.confirm('Deactivate this assignment? Existing logged hours are preserved.')) return
    lock.current = true; setBusy(true);setError('');setNotice('')
    try {
      await mutateResource(method,method === 'delete' ? path + '/' + id : path,method === 'post' ? {employee_id:Number(id)} : undefined)
      setEmployee('');setNotice(method === 'post' ? 'Employee assigned.' : 'Assignment deactivated.');query.retry()
    } catch (err) {setError(errorMessage(err))}
    finally {lock.current=false;setBusy(false)}
  }
  const columns = [
    {key:'employee_name',label:'Employee'},
    {key:'active',label:'Status',render:r => <StatusBadge status={r.is_active ? 'active' : 'inactive'}/>},
    {key:'action',label:'Action',render:r => r.is_active ? <button type="button" className="button secondary" disabled={busy} onClick={() => change('delete',r.employee_id)}><UserMinus size={15}/> Deactivate</button> : <button type="button" className="button secondary" disabled={busy || project.status !== 'active'} onClick={() => change('post',r.employee_id)}><UserPlus size={15}/> Reactivate</button>},
  ]
  return <section className="panel dashboard-list"><div className="section-heading"><h2>Employee assignments</h2></div>
    {project.status === 'active' && <form className="week-picker" onSubmit={e => {e.preventDefault();change('post',employee)}}>
      {employees.error ? <ErrorState message={employees.error} retry={employees.retry}/> : <><div className="field"><label htmlFor="assigned-employee">Assign employee</label><select id="assigned-employee" value={employee} onChange={e=>setEmployee(e.target.value)} required disabled={busy || employees.loading}><option value="">{employees.loading ? 'Loading…' : 'Select employee'}</option>{(employees.data||[]).map(e => <option key={e.id} value={e.id}>{e.full_name} · {e.email}</option>)}</select></div>
      <button className="button primary" disabled={busy || !employee || employees.loading}><UserPlus size={16}/> Assign</button></>}
    </form>}
    {error && <p className="notice error-notice padded-notice" role="alert">{error}</p>}{notice && <p className="notice success-notice padded-notice" role="status">{notice}</p>}
    {query.loading ? <LoadingState/> : query.error ? <ErrorState message={query.error} retry={query.retry}/> : <>
      {query.data.items.length ? <DataTable columns={columns} rows={query.data.items} rowKey={r=>r.employee_id} caption="Employee assignments"/> : <EmptyState message="No assignments yet."/>}
      <Pagination page={page} pageSize={20} total={query.data.total} onPage={setPage}/></>}
  </section>
}
