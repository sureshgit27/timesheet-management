import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import AuthLayout from './AuthLayout'
import PasswordField from '../../components/common/PasswordField'
import useAuth from '../../hooks/useAuth'
import useRegistrationPolicy from '../../hooks/useRegistrationPolicy'
import useRecoveryPolicy from '../../hooks/useRecoveryPolicy'
import { errorMessage } from '../../utils/errors'

export default function LoginPage() {
  const auth = useAuth()
  const registration = useRegistrationPolicy()
  const recovery = useRecoveryPolicy()
  const location = useLocation()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function onSubmit(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError(null)
    try { await auth.login({ email: email.trim(), password }) }
    catch (err) { setError(errorMessage(err, 'Unable to sign in. Please try again.')) }
    finally { setPassword(''); setBusy(false) }
  }

  return <AuthLayout>
    <header className="auth-heading"><h1>Sign in</h1><p className="muted">Access your timesheet workspace.</p></header>
    {location.state?.registered && <p className="notice success-notice" role="status">Account created. Sign in to continue.</p>}
    {location.state?.accountNotice && <p className="notice success-notice" role="status">{location.state.accountNotice}</p>}
    {auth.notice && <p className="notice" role="status">{auth.notice}</p>}
    {error && <p className="notice error-notice" role="alert">{error}</p>}
    <form className="auth-form" onSubmit={onSubmit}>
      <div className="field"><label htmlFor="login-email">Email address</label>
        <input id="login-email" type="email" autoComplete="username" value={email} onChange={event => setEmail(event.target.value)}
          maxLength={254} required placeholder="you@example.com" /></div>
      <PasswordField id="login-password" value={password} onChange={event => setPassword(event.target.value)} autoComplete="current-password" />
      {recovery.enabled && <Link className="text-link self-end text-sm" to="/forgot-password">Forgot password?</Link>}
      <button type="submit" className="button primary full-width" disabled={busy}>
        {busy ? <><span className="spinner small" aria-hidden="true" /> Signing in…</> : <>Sign in <ArrowRight size={18} /></>}
      </button>
    </form>
    {registration.enabled
      ? <p className="auth-alternate">New employee? <Link to="/register" state={{ from: location.state?.from }}>Create an account</Link></p>
      : registration.status !== 'loading' && <p className="auth-alternate">Contact your administrator to obtain an account.</p>}
  </AuthLayout>
}
