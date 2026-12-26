import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Mail } from 'lucide-react'
import AuthLayout from './AuthLayout'
import useRecoveryPolicy from '../../hooks/useRecoveryPolicy'
import { requestPasswordReset } from '../../services/account'
import { errorMessage } from '../../utils/errors'

export default function ForgotPasswordPage() {
  const policy = useRecoveryPolicy()
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)
  const [error, setError] = useState(null)
  async function submit(event) {
    event.preventDefault()
    if (busy || !policy.enabled) return
    setError(null)
    setBusy(true)
    try {
      await requestPasswordReset(email.trim())
      setSent(true)
    } catch (err) { setError(errorMessage(err, 'Unable to request a reset link.')) }
    finally { setBusy(false) }
  }
  return <AuthLayout>
    <header className="auth-heading">
      <h1>Forgot password?</h1>
      <p className="muted">Request a secure link to reset your password.</p>
    </header>
    {error && <p className="notice error-notice" role="alert">{error}</p>}
    {sent ? <p className="notice success-notice" role="status">
      If the account is eligible, a reset link will be sent. Check your email.
    </p> : policy.enabled ? <form className="auth-form" onSubmit={submit}>
      <div className="field"><label htmlFor="recovery-email">Email address</label>
        <input id="recovery-email" type="email" autoComplete="email" required maxLength={254}
          value={email} onChange={event => setEmail(event.target.value)} /></div>
      <button type="submit" className="button primary full-width" disabled={busy}>
        <Mail size={18} /> {busy ? 'Sending…' : 'Send reset link'}
      </button>
    </form> : <p className="notice" role="status">{policy.status === 'loading'
      ? 'Checking recovery availability…' : 'Password recovery is unavailable. Contact your administrator.'}</p>}
    <p className="auth-alternate"><Link to="/login">Back to sign in</Link></p>
  </AuthLayout>
}
