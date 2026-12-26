import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { UserRound, KeyRound, LogOut } from 'lucide-react'
import PageHeader from '../components/common/PageHeader'
import PasswordField from '../components/common/PasswordField'
import useAuth from '../hooks/useAuth'
import { updateProfile, changePassword, logoutAll } from '../services/account'
import { passwordError } from '../utils/passwords'
import { errorMessage } from '../utils/errors'

function Profile({ user, applyUser }) {
  const [name, setName] = useState(user.full_name)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState(null)
  async function submit(event) {
    event.preventDefault()
    if (busy || !name.trim()) return
    setBusy(true)
    setMessage(null)
    try {
      const updated = await updateProfile(name.trim())
      applyUser(updated)
      setName(updated.full_name)
      setMessage({ ok: true, text: 'Profile updated.' })
    } catch (err) { setMessage({ ok: false, text: errorMessage(err, 'Unable to update your profile.') }) }
    finally { setBusy(false) }
  }
  return <section className="panel p-6">
    <h2 className="flex items-center gap-2 mb-5"><UserRound size={20} /> Profile</h2>
    {message && <p className={`notice ${message.ok ? 'success-notice' : 'error-notice'}`}
      role={message.ok ? 'status' : 'alert'}>{message.text}</p>}
    <form className="auth-form" onSubmit={submit}>
      <div className="field"><label htmlFor="profile-name">Full name</label>
        <input id="profile-name" value={name} maxLength={150} required autoComplete="name"
          onChange={event => setName(event.target.value)} /></div>
      <div className="field"><label htmlFor="profile-email">Email address</label>
        <input id="profile-email" value={user.email} readOnly /></div>
      <div className="field"><label htmlFor="profile-role">Role</label>
        <input id="profile-role" value={user.role} readOnly className="capitalize" /></div>
      <p className="field-help">Contact an administrator to change your email or role.</p>
      <button className="button primary self-start" disabled={busy || !name.trim() || name.trim() === user.full_name}>
        {busy ? 'Saving…' : 'Save profile'}
      </button>
    </form>
  </section>
}

function Security({ finish }) {
  const [current, setCurrent] = useState('')
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  async function submit(event) {
    event.preventDefault()
    if (busy) return
    const invalid = passwordError(password, confirmation)
    if (invalid) { setError(invalid); return }
    setBusy(true)
    setError(null)
    try {
      await changePassword(current, password)
      finish('Password changed. Sign in with your new password.')
    } catch (err) { setError(errorMessage(err, 'Unable to change the password.')) }
    finally { setBusy(false); setCurrent(''); setPassword(''); setConfirmation('') }
  }
  return <section className="panel p-6">
    <h2 className="flex items-center gap-2 mb-5"><KeyRound size={20} /> Change password</h2>
    {error && <p className="notice error-notice" role="alert">{error}</p>}
    <form className="auth-form" onSubmit={submit}>
      <PasswordField id="current-password" label="Current password" value={current}
        onChange={event => setCurrent(event.target.value)} autoComplete="current-password" />
      <PasswordField id="change-new" label="New password" value={password}
        onChange={event => setPassword(event.target.value)} autoComplete="new-password" minLength={12} />
      <PasswordField id="change-confirm" label="Confirm password" value={confirmation}
        onChange={event => setConfirmation(event.target.value)} autoComplete="new-password" minLength={12} />
      <p className="field-help">At least 12 characters. Changing your password signs you out on every device.</p>
      <button className="button primary self-start" disabled={busy}>{busy ? 'Changing…' : 'Change password'}</button>
    </form>
  </section>
}

function Sessions({ finish }) {
  const [confirming, setConfirming] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  async function revoke() {
    if (busy) return
    setBusy(true)
    setError(null)
    try { await logoutAll(); finish('All sessions signed out.') }
    catch (err) { setError(errorMessage(err, 'Unable to sign out all devices.')) }
    finally { setBusy(false) }
  }
  return <section className="panel p-6 mt-5">
    <h2 className="flex items-center gap-2 mb-3"><LogOut size={20} /> Sessions</h2>
    <p className="muted mb-4 text-sm">End all sessions, including this browser. Existing recovery links will also expire.</p>
    {error && <p className="notice error-notice" role="alert">{error}</p>}
    {confirming ? <div className="flex gap-3 flex-wrap">
      <p className="w-full">Sign out on every device?</p>
      <button className="button primary" disabled={busy} onClick={revoke}>{busy ? 'Signing out…' : 'Confirm sign out'}</button>
      <button className="button secondary" disabled={busy} onClick={() => setConfirming(false)}>Cancel</button>
    </div> : <button className="button secondary" onClick={() => setConfirming(true)}>Sign out all devices</button>}
  </section>
}

export default function AccountPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const finish = message => {
    auth.accountChanged()
    navigate('/login', { replace: true, state: { accountNotice: message } })
  }
  return <>
    <PageHeader title="My account" description="Manage your profile, password and active sessions." />
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <Profile key={auth.user.id} user={auth.user} applyUser={auth.updateUser} />
      <Security finish={finish} />
    </div>
    <Sessions finish={finish} />
  </>
}
