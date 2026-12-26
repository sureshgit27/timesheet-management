import { Navigate, Route, Routes } from 'react-router-dom'
import AppLayout from './components/layout/AppLayout'
import { ProtectedRoute, PublicOnlyRoute, RoleRoute } from './routes/guards'
import LoginPage from './pages/auth/LoginPage'
import RegisterPage from './pages/auth/RegisterPage'
import DashboardPage from './pages/DashboardPage'
import ResourceListPage from './pages/ResourceListPage'
import ProjectDetailPage from './pages/ProjectDetailPage'
import TimesheetDetailPage from './pages/TimesheetDetailPage'
import AccessPage from './pages/AccessPage'
import ReportsPage from './pages/ReportsPage'
import AccountPage from './pages/AccountPage'
import NotificationsPage from './pages/NotificationsPage'
import ForgotPasswordPage from './pages/auth/ForgotPasswordPage'
import ResetPasswordPage from './pages/auth/ResetPasswordPage'

export default function App() {
  return <Routes>
    <Route path="/" element={<Navigate to="/dashboard" replace />} />
    <Route path="/forgot-password" element={<ForgotPasswordPage />} />
    <Route path="/reset-password" element={<ResetPasswordPage />} />
    <Route element={<PublicOnlyRoute />}>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
    </Route>
    <Route element={<ProtectedRoute />}>
      <Route element={<AppLayout />}>
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/projects" element={<ResourceListPage key="projects" kind="projects" />} />
        <Route path="/projects/:projectId" element={<ProjectDetailPage />} />
        <Route path="/timesheets" element={<ResourceListPage key="timesheets" kind="timesheets" />} />
        <Route path="/timesheets/:timesheetId" element={<TimesheetDetailPage />} />
        <Route element={<RoleRoute roles={['admin', 'manager']} />}>
          <Route path="/users" element={<ResourceListPage key="users" kind="users" />} />
        </Route>
        <Route element={<RoleRoute roles={['admin']} />}>
          <Route path="/clients" element={<ResourceListPage key="clients" kind="clients" />} />
        </Route>
        <Route element={<RoleRoute roles={['manager']} />}>
          <Route path="/approvals" element={<ResourceListPage key="approvals" kind="approvals" />} />
        </Route>
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/account" element={<AccountPage />} />
        <Route path="/reports" element={<ReportsPage />} />
        <Route path="/forbidden" element={<AccessPage forbidden />} />
        <Route path="*" element={<AccessPage />} />
      </Route>
    </Route>
  </Routes>
}
