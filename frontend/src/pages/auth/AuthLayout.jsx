import Brand from '../../components/common/Brand'

export default function AuthLayout({ children }) {
  return <main className="auth-page">
    <div className="auth-container">
      <Brand />
      <section className="auth-card">{children}</section>
      <p className="auth-footer">Timesheet Management System</p>
    </div>
  </main>
}
