import { Link } from 'react-router-dom'
import StatusBadge from '../components/common/StatusBadge'
import { displayDate, formatHours, formatWeek, roleLabel } from '../utils/format'

export const timesheetColumns = ({ employee = false } = {}) => [
  { key: 'week', label: 'Week', render: row => <Link className="table-link" to={`/timesheets/${row.id}`}>{formatWeek(row)}</Link> },
  ...(!employee ? [{ key: 'employee_name', label: 'Employee' }] : []),
  { key: 'total_hours', label: 'Hours', align: 'right', render: row => formatHours(row.total_hours) },
  { key: 'status', label: 'Status', render: row => <StatusBadge status={row.status} /> },
]
export const projectColumns = [
  { key: 'name', label: 'Project', render: row => <div className="table-primary"><Link className="table-link" to={`/projects/${row.id}`}>{row.name}</Link><span className="muted text-xs">{row.code}</span></div> },
  { key: 'client_name', label: 'Client' },
  { key: 'manager_name', label: 'Manager' },
  { key: 'billing', label: 'Billing', render: row => row.is_billable ? 'Billable' : 'Non-billable' },
  { key: 'status', label: 'Status', render: row => <StatusBadge status={row.status} /> },
]
export const userColumns = [
  { key: 'full_name', label: 'Name' },
  { key: 'email', label: 'Email' },
  { key: 'role', label: 'Role', render: row => roleLabel(row.role) },
  { key: 'active', label: 'Status', render: row => <StatusBadge status={row.is_active ? 'active' : 'inactive'} /> },
]
export const clientColumns = [
  { key: 'name', label: 'Client' },
  { key: 'contact_name', label: 'Contact' },
  { key: 'contact_email', label: 'Email' },
  { key: 'contact_phone', label: 'Phone' },
  { key: 'active', label: 'Status', render: row => <StatusBadge status={row.is_active ? 'active' : 'inactive'} /> },
]
export const taskColumns = [
  { key: 'name', label: 'Task' },
  { key: 'description', label: 'Description' },
  { key: 'active', label: 'Status', render: row => <StatusBadge status={row.is_active ? 'active' : 'inactive'} /> },
]
export const entryColumns = [
  { key: 'work_date', label: 'Date', render: row => displayDate(row.work_date) },
  { key: 'project_name', label: 'Project' },
  { key: 'task_name', label: 'Task' },
  { key: 'hours', label: 'Hours', align: 'right', render: row => formatHours(row.hours) },
  { key: 'notes', label: 'Work notes' },
]
