import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import AuthLayout from './AuthLayout'
import PasswordField from '../../components/common/PasswordField'
import useAuth from '../../hooks/useAuth'
import { resetPassword } from '../../services/account'
import { passwordError, readResetToken } from '../../utils/passwords'
import { errorMessage } from '../../utils/errors'

export default function ResetPasswordPage() {
  const location = useLocation()
  const navigate = useNavigate()
  const auth = useAuth()
  const [token, setToken] = useState(() => readResetToken(location.hash))
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (location.hash) navigate(location.pathname, { replace: true })
  }, [location.hash, location.pathname, navigate])

  async function submit(event) {
    event.preventDefault()
    if (busy || !token) return
    const invalid = passwordError(password, confirmation)
    if (invalid) { setError(invalid); return }
    setBusy(true)
    setError(null)
    try {
      await resetPassword(token, password)
      setToken(null)
      auth.accountChanged()
      navigate('/login', { replace: true, state: { accountNotice: 'Password reset successfully. Sign in with your new password.' } })
    } catch (err) {
      const status = err.response?.status
      if (status === 400) {
        setToken(null)
        setError('Reset link is invalid or expired. Request a new link.')
      } else setError(errorMessage(err, 'Unable to reset the password.'))
    } finally { setBusy(false); setPassword(''); setConfirmation('') }
  }
  return <AuthLayout>
    <header className="auth-heading"><h1>Reset password</h1>
      <p className="muted">Choose a new password to regain access to your workspace.</p></header>
    {error && <p role="alert" className="notice error-notice">{error}</p>}
    {token ? <form className="auth-form" onSubmit={submit}>
      <PasswordField id="reset-new" label="New password" autoComplete="new-password" minLength={12}
        value={password} onChange={event => setPassword(event.target.value)} />
      <PasswordField id="reset-confirm" label="Confirm password" autoComplete="new-password" minLength={12}
        value={confirmation} onChange={event => setConfirmation(event.target.value)} />
      <p className="field-help">At least 12 characters. All previous sessions will end.</p>
      <button type="submit" className="button primary full-width" disabled={busy}>{busy ? 'Resetting…' : 'Reset password'}</button>
    </form> : <p className="notice" role="status">Open a valid link from your email, or <Link className="text-link" to="/forgot-password">request a new link</Link>.</p>}
    <p className="auth-alternate"><Link to="/login">Back to sign in</Link></p>
  </AuthLayout>
}
