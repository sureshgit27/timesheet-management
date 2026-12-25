import { useCallback, useState } from 'react'
import { RefreshCw, Search, Plus, Pencil, ClipboardCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import CatalogEditor from '../components/management/CatalogEditor'
import OpenWeek from '../components/timesheets/OpenWeek'
import useAuth from '../hooks/useAuth'
import useApiQuery from '../hooks/useApiQuery'
import { listResource } from '../services/resources'
import PageHeader from '../components/common/PageHeader'
import DataTable from '../components/common/DataTable'
import Pagination from '../components/common/Pagination'
import { EmptyState, ErrorState, LoadingState } from '../components/common/AsyncState'
import { clientColumns, projectColumns, timesheetColumns, userColumns } from './columns'

const configs = {
  projects: {
    path: '/projects', title: 'Projects', columns: projectColumns, search: true,
    filters: { key: 'status', label: 'Project status', options: [['', 'All statuses'], ['active', 'Active'], ['on_hold', 'On hold'], ['completed', 'Completed'], ['archived', 'Archived']] },
  },
  users: {
    path: '/users', title: 'Users', columns: userColumns,
    filters: { key: 'active', label: 'Account status', options: [['', 'All accounts'], ['true', 'Active'], ['false', 'Inactive']] },
  },
  clients: {
    path: '/clients', title: 'Clients', columns: clientColumns,
    filters: { key: 'active', label: 'Client status', options: [['', 'All clients'], ['true', 'Active'], ['false', 'Inactive']] },
  },
  timesheets: {
    path: '/timesheets', title: 'Timesheets',
    filters: { key: 'status', label: 'Timesheet status', options: [['', 'All statuses'], ['draft', 'Draft'], ['submitted', 'Submitted'], ['approved', 'Approved'], ['rejected', 'Rejected']] },
  },
  approvals: { path: '/approvals/pending', title: 'Pending approvals' },
}

export default function ResourceListPage({ kind }) {
  const { user } = useAuth()
  const config = configs[kind]
  const [editor,setEditor] = useState(null)
  const [notice,setNotice] = useState('')
  const [page, setPage] = useState(1)
  const [filter, setFilter] = useState('')
  const [searchText, setSearchText] = useState('')
  const [search, setSearch] = useState('')
  const pageSize = 20
  const filterKey = config.filters?.key
  const path = config.path
  const load = useCallback(signal => listResource(path, {
    page, page_size: pageSize,
    ...(filter && filterKey ? { [filterKey]: filter } : {}),
    ...(search ? { search } : {}),
  }, signal), [path, page, filter, filterKey, search])
  const query = useApiQuery(load)
  const title = kind === 'users' && user.role === 'manager' ? 'My team'
    : kind === 'projects' && user.role === 'employee' ? 'Assigned projects'
    : kind === 'timesheets' && user.role === 'employee' ? 'My timesheets' : config.title
  const canCreate = user.role === 'admin' && ['users','clients','projects'].includes(kind)
  const canEdit = user.role === 'admin' && ['users','clients'].includes(kind)
  const columns = [
    ...(config.columns || timesheetColumns({ employee: user.role === 'employee' })),
    ...(canEdit ? [{key:'action',label:'Action',render:row => <button type="button" className="button secondary" aria-label={'Edit ' + (row.full_name || row.name)} onClick={() => {setNotice('');setEditor({row})}}><Pencil size={15}/> Edit</button>}] : []),
    ...(kind === 'approvals' ? [{key:'review',label:'Review',render:row => <Link className="button secondary" to={'/timesheets/' + row.id}><ClipboardCheck size={15}/> Review</Link>}] : []),
  ]

  function applySearch(event) {
    event.preventDefault()
    setSearch(searchText.trim())
    setPage(1)
  }

  return <>
    <PageHeader title={title} description={kind === 'approvals' ? 'Submitted timesheets assigned to you for review.' : undefined}>
      {canCreate && <button type="button" className="button primary" onClick={() => {setNotice('');setEditor({row:null})}}><Plus size={18}/> New {({users:'user',clients:'client',projects:'project'})[kind]}</button>}
      <button type="button" className="button secondary" onClick={query.retry} disabled={query.loading}><RefreshCw size={16} /> Refresh</button>
    </PageHeader>
    {kind === 'timesheets' && user.role === 'employee' && <OpenWeek/>}
    {notice && <p className="notice success-notice" role="status">{notice}</p>}
    {editor && canCreate && <CatalogEditor key={editor.row?.id || 'new'} kind={kind} row={editor.row} path={path} role={user.role} onClose={()=>setEditor(null)} onSaved={()=>{setEditor(null);setNotice('Record saved.');setPage(1);query.retry()}}/>}
    <section className="panel">
      {(config.search || config.filters) && <div className="list-toolbar">
        {config.search && <form className="search-form" onSubmit={applySearch}>
          <div className="search-input"><Search size={17} aria-hidden="true" /><input aria-label="Search projects" placeholder="Search projects or codes" value={searchText} onChange={event => setSearchText(event.target.value)} maxLength={100} /></div>
          <button type="submit" className="button secondary">Search</button>
          {search && <button type="button" className="button secondary" onClick={() => { setSearch(''); setSearchText(''); setPage(1) }}>Clear</button>}
        </form>}
        {config.filters && <div className="filter-field"><label htmlFor="resource-filter">{config.filters.label}</label>
          <select id="resource-filter" value={filter} onChange={event => { setFilter(event.target.value); setPage(1) }}>
            {config.filters.options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></div>}
      </div>}
      {query.loading ? <LoadingState /> : query.error ? <ErrorState message={query.error} retry={query.retry} /> : <>
        {query.data.items.length ? <DataTable columns={columns} rows={query.data.items} caption={title} /> : <EmptyState message={kind === 'approvals' ? 'No timesheets awaiting your approval.' : 'No matching records.'} />}
        <Pagination page={page} pageSize={pageSize} total={query.data.total} onPage={setPage} />
      </>}
    </section>
  </>
}
