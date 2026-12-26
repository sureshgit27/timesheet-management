import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { AuthContext } from '../context/authContext'
import ForgotPasswordPage from '../pages/auth/ForgotPasswordPage'
import ResetPasswordPage from '../pages/auth/ResetPasswordPage'
import AccountPage from '../pages/AccountPage'
import LoginPage from '../pages/auth/LoginPage'
import useRecoveryPolicy from '../hooks/useRecoveryPolicy'
import { requestPasswordReset, resetPassword, updateProfile, changePassword, logoutAll } from '../services/account'
import { passwordError, readResetToken } from '../utils/passwords'
import { navigationForRole } from '../components/layout/navigation'
import { createSessionManager } from '../services/authSession'

vi.mock('../hooks/useRecoveryPolicy', () => ({ default: vi.fn(() => ({ status: 'ready', enabled: true })) }))
vi.mock('../hooks/useRegistrationPolicy', () => ({ default: () => ({ status: 'ready', enabled: false }) }))
vi.mock('../services/account', () => ({
  requestPasswordReset: vi.fn().mockResolvedValue({ message: 'Accepted' }),
  resetPassword: vi.fn().mockResolvedValue({}),
  updateProfile: vi.fn(),
  changePassword: vi.fn().mockResolvedValue({}),
  logoutAll: vi.fn().mockResolvedValue({}),
}))

const token = 'A'.repeat(43)
const strong = 'New-Testing-Password-2026'
const user = { id: 1, full_name: 'Employee User', email: 'employee@example.com', role: 'employee' }

function Destination() {
  const location = useLocation()
  return <p>{location.state?.accountNotice || 'Sign in destination'}</p>
}

function renderPage(path, element, extra = {}) {
  const auth = {
    status: 'authenticated', user, notice: null, login: vi.fn(), accountChanged: vi.fn(),
    updateUser: vi.fn(), ...extra,
  }
  render(<MemoryRouter initialEntries={[path]}>
    <AuthContext.Provider value={auth}>
      <Routes>
        <Route path={path.split('#')[0]} element={element} />
        {path !== '/login' && <Route path="/login" element={<Destination />} />}
      </Routes>
    </AuthContext.Provider>
  </MemoryRouter>)
  return auth
}

afterEach(() => { vi.clearAllMocks(); useRecoveryPolicy.mockReturnValue({ status: 'ready', enabled: true }) })

describe('password recovery', () => {
  it('shows reset link only when recovery is enabled', () => {
    renderPage('/login', <LoginPage />)
    expect(screen.getByRole('link', { name: 'Forgot password?' })).toHaveAttribute('href', '/forgot-password')
  })
  it('hides reset link when disabled', () => {
    useRecoveryPolicy.mockReturnValue({ status: 'ready', enabled: false })
    renderPage('/login', <LoginPage />)
    expect(screen.queryByRole('link', { name: 'Forgot password?' })).not.toBeInTheDocument()
  })
  it('requires recovery availability on direct URL', () => {
    useRecoveryPolicy.mockReturnValue({ status: 'ready', enabled: false })
    renderPage('/forgot-password', <ForgotPasswordPage />)
    expect(screen.getByRole('status')).toHaveTextContent('unavailable')
    expect(screen.queryByRole('button', { name: 'Send reset link' })).not.toBeInTheDocument()
  })
  it('uses a generic response after asking for a link', async () => {
    renderPage('/forgot-password', <ForgotPasswordPage />)
    await userEvent.type(screen.getByLabelText('Email address'), user.email)
    await userEvent.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(requestPasswordReset).toHaveBeenCalledWith(user.email)
    expect(await screen.findByRole('status')).toHaveTextContent('If the account is eligible')
  })
  it('requires a valid link', () => {
    renderPage('/reset-password', <ResetPasswordPage />)
    expect(screen.getByRole('status')).toHaveTextContent('Open a valid link')
    expect(screen.queryByRole('button', { name: 'Reset password' })).not.toBeInTheDocument()
  })
  it('rejects mismatched confirmation before calling API', async () => {
    renderPage(`/reset-password#token=${token}`, <ResetPasswordPage />)
    await userEvent.type(screen.getByLabelText('New password', { exact: true }), strong)
    await userEvent.type(screen.getByLabelText('Confirm password', { exact: true }), 'Different-Password-2026')
    await userEvent.click(screen.getByRole('button', { name: 'Reset password' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Passwords do not match')
    expect(resetPassword).not.toHaveBeenCalled()
  })
  it('submits fragment token once and signs out locally', async () => {
    const auth = renderPage(`/reset-password#token=${token}`, <ResetPasswordPage />)
    await userEvent.type(screen.getByLabelText('New password', { exact: true }), strong)
    await userEvent.type(screen.getByLabelText('Confirm password', { exact: true }), strong)
    await userEvent.click(screen.getByRole('button', { name: 'Reset password' }))
    await waitFor(() => expect(resetPassword).toHaveBeenCalledWith(token, strong))
    expect(auth.accountChanged).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('Password reset successfully. Sign in with your new password.')).toBeInTheDocument()
  })
  it('removes form on expired link', async () => {
    resetPassword.mockRejectedValueOnce({ response: { status: 400 } })
    renderPage(`/reset-password#token=${token}`, <ResetPasswordPage />)
    await userEvent.type(screen.getByLabelText('New password', { exact: true }), strong)
    await userEvent.type(screen.getByLabelText('Confirm password', { exact: true }), strong)
    await userEvent.click(screen.getByRole('button', { name: 'Reset password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('invalid or expired')
    expect(screen.queryByRole('button', { name: 'Reset password' })).not.toBeInTheDocument()
  })
})

describe('account settings', () => {
  it.each(['admin', 'manager', 'employee'])('includes account navigation for %s', role => {
    expect(navigationForRole(role).some(link => link.to === '/account')).toBe(true)
  })
  it('allows name edits but not email and role edits', async () => {
    updateProfile.mockResolvedValueOnce({ ...user, full_name: 'Updated Name' })
    const auth = renderPage('/account', <AccountPage />)
    expect(screen.getByLabelText('Email address')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('Role')).toHaveAttribute('readonly')
    const field = screen.getByLabelText('Full name')
    await userEvent.clear(field)
    await userEvent.type(field, 'Updated Name')
    await userEvent.click(screen.getByRole('button', { name: 'Save profile' }))
    expect(updateProfile).toHaveBeenCalledWith('Updated Name')
    expect(auth.updateUser).toHaveBeenCalledWith({ ...user, full_name: 'Updated Name' })
    expect(await screen.findByRole('status')).toHaveTextContent('Profile updated')
  })
  it('changes password with current password and signs out', async () => {
    const auth = renderPage('/account', <AccountPage />)
    await userEvent.type(screen.getByLabelText('Current password'), 'Old-Testing-Password-2026')
    await userEvent.type(screen.getByLabelText('New password', { exact: true }), strong)
    await userEvent.type(screen.getByLabelText('Confirm password', { exact: true }), strong)
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }))
    expect(changePassword).toHaveBeenCalledWith('Old-Testing-Password-2026', strong)
    expect(auth.accountChanged).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('Password changed. Sign in with your new password.')).toBeInTheDocument()
  })
  it('requires confirmation before signing out all devices', async () => {
    const auth = renderPage('/account', <AccountPage />)
    await userEvent.click(screen.getByRole('button', { name: 'Sign out all devices' }))
    expect(logoutAll).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: 'Confirm sign out' }))
    expect(logoutAll).toHaveBeenCalledTimes(1)
    expect(auth.accountChanged).toHaveBeenCalledTimes(1)
  })
  it('does not report success when all-device revocation fails', async () => {
    logoutAll.mockRejectedValueOnce({ response: { status: 503 } })
    const auth = renderPage('/account', <AccountPage />)
    await userEvent.click(screen.getByRole('button', { name: 'Sign out all devices' }))
    await userEvent.click(screen.getByRole('button', { name: 'Confirm sign out' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(auth.accountChanged).not.toHaveBeenCalled()
  })
  it('validates the existing bcrypt limit and fragment format', () => {
    expect(passwordError('é'.repeat(37), 'é'.repeat(37))).toMatch(/72 UTF-8 bytes/)
    expect(passwordError(strong, strong)).toBeNull()
    expect(readResetToken(`#token=${token}`)).toBe(token)
    expect(readResetToken('#token=short')).toBeNull()
  })
  it('clears active session and broadcasts confirmed account revocation', async () => {
    const broadcast = vi.fn()
    const blocked = vi.fn()
    const manager = createSessionManager({
      transport: { post: vi.fn().mockResolvedValue({ data: { access_token: 'access', csrf_token: 'csrf', user } }) },
      readCsrf: () => 'csrf',
      broadcast, setBlocked: blocked,
    })
    await manager.login({})
    manager.updateUser({ ...user, full_name: 'Updated' })
    expect(manager.getSnapshot().user.full_name).toBe('Updated')
    manager.updateUser({ ...user, id: 9 })
    expect(manager.getSnapshot().user.id).toBe(user.id)
    manager.accountChanged()
    expect(manager.getSnapshot().status).toBe('anonymous')
    expect(manager.getSnapshot().accessToken).toBeNull()
    expect(broadcast).toHaveBeenLastCalledWith('logout')
    expect(blocked).toHaveBeenLastCalledWith(true)
  })
})
