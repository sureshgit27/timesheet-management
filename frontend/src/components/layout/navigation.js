import { CalendarClock, ClipboardCheck, FolderKanban, LayoutDashboard, Users, Building2, ChartNoAxesCombined, Settings, Bell } from 'lucide-react'

const common = [
  { to: '/dashboard', label: 'Overview', icon: LayoutDashboard },
]

export const navigationForRole = role => [
  ...common,
  ...(role === 'admin' ? [
    { to: '/users', label: 'Users', icon: Users },
    { to: '/clients', label: 'Clients', icon: Building2 },
  ] : role === 'manager' ? [
    { to: '/users', label: 'My team', icon: Users },
  ] : []),
  { to: '/projects', label: role === 'employee' ? 'Assigned projects' : 'Projects', icon: FolderKanban },
  { to: '/timesheets', label: role === 'employee' ? 'My timesheets' : 'Timesheets', icon: CalendarClock },
  ...(role === 'manager' ? [{ to: '/approvals', label: 'Pending approvals', icon: ClipboardCheck }] : []),
  { to: '/reports', label: 'Reports', icon: ChartNoAxesCombined },
  { to: '/notifications', label: 'Notifications', icon: Bell },
  { to: '/account', label: 'My account', icon: Settings },
]
