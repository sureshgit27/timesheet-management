import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { Clock3, RefreshCw } from 'lucide-react'
import useAuth from '../hooks/useAuth'
import { safeReturnPath } from '../utils/format'

export function SessionScreen() {
  const auth = useAuth()
  return <main className="session-screen">
    <div className="panel session-panel">
      <Clock3 size={34} className="text-accent" aria-hidden="true" />
      {auth.status === 'initializing' ? <>
        <h1>Restoring your session</h1>
        <p role="status" className="muted">Connecting securely to your workspace…</p>
        <span className="spinner" aria-hidden="true" />
      </> : <>
        <h1>Connection unavailable</h1>
        <p role="alert" className="muted">{auth.notice || 'Check the backend connection.'}</p>
        <button className="button primary" onClick={auth.restore}><RefreshCw size={16} /> Retry connection</button>
        <button className="button secondary" onClick={auth.abandonSession}>Sign in instead</button>
      </>}
    </div>
  </main>
}

export function ProtectedRoute() {
  const auth = useAuth()
  const location = useLocation()
  if (auth.status === 'initializing' || auth.status === 'unavailable') return <SessionScreen />
  if (auth.status !== 'authenticated') return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  return <Outlet />
}

export function PublicOnlyRoute() {
  const auth = useAuth()
  const location = useLocation()
  if (auth.status === 'initializing' || auth.status === 'unavailable') return <SessionScreen />
  if (auth.status === 'authenticated') return <Navigate to={safeReturnPath(location.state?.from)} replace />
  return <Outlet />
}

export function RoleRoute({ roles }) {
  const { user } = useAuth()
  return roles.includes(user?.role) ? <Outlet /> : <Navigate to="/forbidden" replace />
}
