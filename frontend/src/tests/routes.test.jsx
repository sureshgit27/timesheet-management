import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from '../App'
import { AuthContext } from '../context/authContext'
import { listResource } from '../services/resources'
import { safeReturnPath, mondayOfWeek } from '../utils/format'
import useRegistrationPolicy from '../hooks/useRegistrationPolicy'

vi.mock('../hooks/useRegistrationPolicy', () => ({
  default: vi.fn(() => ({ status: 'ready', enabled: true })),
}))

afterEach(() => { useRegistrationPolicy.mockReturnValue({ status: 'ready', enabled: true }) })

vi.mock('../services/resources', () => ({
  listResource: vi.fn(async () => ({ items: [], total: 0, page: 1, page_size: 20 })),
  getResource: vi.fn(),
}))

function view(path, role = null, extra = {}) {
  const user = role ? { id: 1, role, full_name: 'Suresh User', email: 'suresh@example.com' } : null
  const auth = {
    status: role ? 'authenticated' : 'anonymous', user, notice: null,
    login: vi.fn().mockResolvedValue(user), register: vi.fn().mockResolvedValue({}),
    logout: vi.fn().mockResolvedValue({ confirmed: true }),
    restore: vi.fn(), abandonSession: vi.fn(), ...extra,
  }
  render(<MemoryRouter initialEntries={[path]}><AuthContext.Provider value={auth}><App /></AuthContext.Provider></MemoryRouter>)
  return auth
}

describe('protected routes and role navigation', () => {
  it('redirects unauthenticated visitors to login', async () => {
    view('/timesheets')
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(listResource).not.toHaveBeenCalled()
  })
  it('does not show protected content while restoring a session', () => {
    view('/dashboard', null, { status: 'initializing' })
    expect(screen.getByRole('heading', { name: 'Restoring your session' })).toBeInTheDocument()
    expect(listResource).not.toHaveBeenCalled()
  })
  it('allows recovery after a connection outage', async () => {
    const auth = view('/dashboard', null, { status: 'unavailable', notice: 'Offline' })
    expect(screen.getByText('Offline')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Retry connection' }))
    expect(auth.restore).toHaveBeenCalled()
  })
  it('blocks employee access to admin clients before the API request', async () => {
    view('/clients', 'employee')
    expect(await screen.findByRole('heading', { name: 'Access denied' })).toBeInTheDocument()
    expect(listResource).not.toHaveBeenCalled()
  })
  it('shows admin-specific navigation', async () => {
    view('/dashboard', 'admin')
    expect(await screen.findByText('Active users')).toBeInTheDocument()
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByRole('link', { name: 'Users' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Clients' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Pending approvals' })).not.toBeInTheDocument()
  })
  it('shows manager-scoped team and approvals', async () => {
    view('/dashboard', 'manager')
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByRole('link', { name: 'My team' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Pending approvals' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Clients' })).not.toBeInTheDocument()
    await screen.findByText('Active team members')
  })
  it('shows employee navigation only', async () => {
    view('/dashboard', 'employee')
    const nav = screen.getByRole('navigation', { name: 'Main navigation' })
    expect(within(nav).getByRole('link', { name: 'Assigned projects' })).toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'My timesheets' })).toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Users' })).not.toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Pending approvals' })).not.toBeInTheDocument()
    await screen.findByText('Hours this week')
  })
  it('blocks admin review queue (manager only)', async () => {
    view('/approvals', 'admin')
    expect(await screen.findByRole('heading', { name: 'Access denied' })).toBeInTheDocument()
  })
  it('loads real paginated project resources for the employee', async () => {
    view('/projects', 'employee')
    await screen.findByText('No matching records.')
    expect(listResource).toHaveBeenCalledWith('/projects', { page: 1, page_size: 20 }, expect.any(AbortSignal))
  })
  it('redirects an already signed-in user away from login', async () => {
    view('/login', 'employee')
    expect(await screen.findByRole('heading', { name: 'Welcome, Suresh' })).toBeInTheDocument()
  })
  it('calls login with email and password without a role', async () => {
    const auth = view('/login')
    await userEvent.type(screen.getByLabelText('Email address'), 'user@example.com')
    await userEvent.type(screen.getByLabelText('Password', { exact: true }), 'testing-password')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(auth.login).toHaveBeenCalledWith({ email: 'user@example.com', password: 'testing-password' }))
  })
  it('registers without any ability to choose an administrator role', async () => {
    const auth = view('/register')
    expect(screen.queryByLabelText('Role')).not.toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('Full name'), 'New Employee')
    await userEvent.type(screen.getByLabelText('Email address'), 'new@example.com')
    await userEvent.type(screen.getByLabelText('Password', { exact: true }), 'my-testing-password')
    await userEvent.type(screen.getByLabelText('Confirm password', { exact: true }), 'my-testing-password')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(auth.register).toHaveBeenCalledWith({ full_name: 'New Employee', email: 'new@example.com', password: 'my-testing-password' })
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })
  it('rejects mismatching registration passwords', async () => {
    const auth = view('/register')
    await userEvent.type(screen.getByLabelText('Full name'), 'New Employee')
    await userEvent.type(screen.getByLabelText('Email address'), 'new@example.com')
    await userEvent.type(screen.getByLabelText('Password', { exact: true }), 'my-testing-password')
    await userEvent.type(screen.getByLabelText('Confirm password', { exact: true }), 'different-password')
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Passwords do not match')
    expect(auth.register).not.toHaveBeenCalled()
  })
  it('hides public signup when the server disables it', async () => {
    useRegistrationPolicy.mockReturnValue({ status: 'ready', enabled: false })
    view('/login')
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Create an account' })).not.toBeInTheDocument()
    expect(screen.getByText('Contact your administrator to obtain an account.')).toBeInTheDocument()
  })
  it('blocks direct registration URLs when disabled', async () => {
    useRegistrationPolicy.mockReturnValue({ status: 'ready', enabled: false })
    const auth = view('/register')
    expect(await screen.findByRole('heading', { name: 'Registration unavailable' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Full name')).not.toBeInTheDocument()
    expect(auth.register).not.toHaveBeenCalled()
  })
  it('fails closed when registration policy is unavailable', async () => {
    useRegistrationPolicy.mockReturnValue({ status: 'unavailable', enabled: false })
    const auth = view('/register')
    expect(await screen.findByRole('heading', { name: 'Registration unavailable' })).toBeInTheDocument()
    expect(auth.register).not.toHaveBeenCalled()
  })
  it('rejects external return locations', () => {
    expect(safeReturnPath('https://example.com')).toBe('/dashboard')
    expect(safeReturnPath('//example.com')).toBe('/dashboard')
    expect(safeReturnPath('/timesheets/1')).toBe('/timesheets/1')
  })
  it('calculates a Monday based on local calendar dates', () => {
    expect(mondayOfWeek(new Date(2026, 11, 27))).toBe('2026-12-21')
    expect(mondayOfWeek(new Date(2026, 11, 28))).toBe('2026-12-28')
  })
})
