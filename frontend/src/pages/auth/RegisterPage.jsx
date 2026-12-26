import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'
import AuthLayout from './AuthLayout'
import PasswordField from '../../components/common/PasswordField'
import useAuth from '../../hooks/useAuth'
import useRegistrationPolicy from '../../hooks/useRegistrationPolicy'
import { errorMessage } from '../../utils/errors'

export default function RegisterPage() {
  const { register } = useAuth()
  const registration = useRegistrationPolicy()
  const navigate = useNavigate()
  const location = useLocation()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function onSubmit(event) {
    event.preventDefault()
    if (busy || !registration.enabled) return
    setError(null)
    if (password !== confirm) return setError('Passwords do not match.')
    if ([...password].length < 12 || new TextEncoder().encode(password).length > 72) {
      return setError('Password must contain at least 12 characters and at most 72 UTF-8 bytes.')
    }
    if (!name.trim()) return setError('Enter your full name.')
    setBusy(true)
    try {
      await register({ full_name: name.trim(), email: email.trim(), password })
      navigate('/login', { replace: true, state: { registered: true, from: location.state?.from } })
    } catch (err) {
      setError(errorMessage(err, 'Unable to create account. Please try again.'))
    } finally { setPassword(''); setConfirm(''); setBusy(false) }
  }

  if (!registration.enabled) return <AuthLayout>
    <header className="auth-heading"><h1>{registration.status === 'loading' ? 'Checking registration' : 'Registration unavailable'}</h1>
      <p className="muted">{registration.status === 'loading' ? 'Checking account creation policy…' : 'Contact your administrator to obtain an account.'}</p></header>
    <p className="auth-alternate"><Link to="/login" state={{ from: location.state?.from }}>Return to sign in</Link></p>
  </AuthLayout>

  return <AuthLayout>
    <header className="auth-heading"><h1>Create an account</h1><p className="muted">Register as an employee. Your administrator assigns your manager and projects.</p></header>
    {error && <p className="notice error-notice" role="alert">{error}</p>}
    <form className="auth-form" onSubmit={onSubmit}>
      <div className="field"><label htmlFor="register-name">Full name</label>
        <input id="register-name" autoComplete="name" value={name} onChange={event => setName(event.target.value)} maxLength={150} required /></div>
      <div className="field"><label htmlFor="register-email">Email address</label>
        <input id="register-email" type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} maxLength={254} required /></div>
      <PasswordField id="register-password" value={password} onChange={event => setPassword(event.target.value)} autoComplete="new-password" minLength={12} />
      <p className="field-help">At least 12 characters. Maximum 72 UTF-8 bytes.</p>
      <PasswordField id="register-confirm" label="Confirm password" value={confirm} onChange={event => setConfirm(event.target.value)} autoComplete="new-password" minLength={12} />
      <button type="submit" className="button primary full-width" disabled={busy}>{busy ? 'Creating account…' : <>Create account <ArrowRight size={18} /></>}</button>
    </form>
    <p className="auth-alternate">Already registered? <Link to="/login" state={{ from: location.state?.from }}>Sign in</Link></p>
  </AuthLayout>
}
