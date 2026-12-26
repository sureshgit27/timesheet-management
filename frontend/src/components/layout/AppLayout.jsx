import { useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { LogOut, Menu, X } from 'lucide-react'
import Brand from '../common/Brand'
import useAuth from '../../hooks/useAuth'
import useNotificationCount from '../../hooks/useNotificationCount'
import { roleLabel } from '../../utils/format'
import { navigationForRole } from './navigation'

function Navigation({ role, close, unread }) {
  return <nav aria-label="Main navigation" className="navigation">
    {navigationForRole(role).map(({ to, label, icon: Icon }) =>
      <NavLink to={to} key={to} onClick={close} className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
        <Icon size={19} strokeWidth={1.8} aria-hidden="true" /><span>{label}</span>
        {to === '/notifications' && unread > 0 && <span className="nav-notification-count" aria-label={`${unread} unread`}>{unread > 99 ? '99+' : unread}</span>}
      </NavLink>)}
  </nav>
}

function Identity({ user }) {
  const initials = user.full_name.trim().split(/\s+/).slice(0, 2).map(v => v[0]).join('').toUpperCase()
  return <div className="identity">
    <div className="avatar" aria-hidden="true">{initials || 'U'}</div>
    <div className="identity-text"><strong>{user.full_name}</strong><span>{roleLabel(user.role)}</span></div>
  </div>
}

export default function AppLayout() {
  const { user, logout } = useAuth()
  const { count, refresh } = useNotificationCount(user.id)
  const [menuOpen, setMenuOpen] = useState(false)
  const [busy, setBusy] = useState(false)

  async function signOut() {
    setBusy(true)
    try { await logout() } finally { setBusy(false) }
  }

  return <div className="app-shell">
    <a className="skip-link" href="#main-content">Skip to main content</a>
    <aside className="sidebar">
      <Brand compact />
      <Navigation role={user.role} unread={count} />
      <div className="sidebar-footer">
        <Identity user={user} />
        <button type="button" className="button signout-button" disabled={busy} onClick={signOut}><LogOut size={18} /> Sign out</button>
      </div>
    </aside>
    <div className="app-main">
      <header className="mobile-header">
        <Brand compact />
        <button type="button" className="button secondary icon-button" aria-label={menuOpen ? 'Close navigation' : 'Open navigation'}
          aria-expanded={menuOpen} aria-controls="mobile-nav" onClick={() => setMenuOpen(value => !value)}>
          {menuOpen ? <X size={22} /> : <Menu size={22} />}
        </button>
      </header>
      {menuOpen && <div id="mobile-nav" className="mobile-nav">
        <Navigation role={user.role} unread={count} close={() => setMenuOpen(false)} />
        <Identity user={user} />
        <button type="button" className="button secondary" disabled={busy} onClick={signOut}><LogOut size={16} /> Sign out</button>
      </div>}
      <header className="desktop-header"><span className="muted">Workspace</span><span className="role-pill">{roleLabel(user.role)}</span></header>
      <main className="content" id="main-content" tabIndex={-1}><Outlet context={{ notificationCount: count, refreshNotifications: refresh }} /></main>
    </div>
  </div>
}
