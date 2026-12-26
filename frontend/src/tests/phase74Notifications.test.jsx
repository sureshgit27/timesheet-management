import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Outlet, Route, Routes } from 'react-router-dom'
import NotificationsPage from '../pages/NotificationsPage'
import { navigationForRole } from '../components/layout/navigation'
import useNotificationCount from '../hooks/useNotificationCount'
import { getUnreadCount, listNotifications, markAllNotificationsRead, markNotificationRead } from '../services/notifications'

vi.mock('../services/notifications', () => ({
  getUnreadCount: vi.fn().mockResolvedValue(2),
  listNotifications: vi.fn(),
  markAllNotificationsRead: vi.fn().mockResolvedValue(1),
  markNotificationRead: vi.fn().mockResolvedValue(),
}))

const submitted = {
  id: 7, timesheet_id: 42, action: 'submitted', week_start: '2026-12-21',
  read_at: null, created_at: '2026-12-25T09:00:00',
}
const approved = {
  ...submitted, id: 6, timesheet_id: 43, action: 'approved', read_at: '2026-12-25T09:01:00',
}
const page = (items, total = items.length) => ({ items, total, page: 1, page_size: 20 })

function renderInbox(count = 1) {
  const refresh = vi.fn()
  render(<MemoryRouter initialEntries={['/notifications']}>
    <Routes>
      <Route element={<Outlet context={{ notificationCount: count, refreshNotifications: refresh }} />}>
        <Route path="/notifications" element={<NotificationsPage />} />
        <Route path="/timesheets/:id" element={<p>Timesheet detail</p>} />
      </Route>
    </Routes>
  </MemoryRouter>)
  return refresh
}

afterEach(() => {
  vi.clearAllMocks()
  listNotifications.mockReset()
  getUnreadCount.mockResolvedValue(2)
  markNotificationRead.mockResolvedValue()
  markAllNotificationsRead.mockResolvedValue(1)
})

describe('notification inbox', () => {
  it.each(['admin', 'manager', 'employee'])('adds notifications navigation for %s', role => {
    expect(navigationForRole(role).find(item => item.to === '/notifications')?.label).toBe('Notifications')
  })
  it('lists events and links to their timesheets', async () => {
    listNotifications.mockResolvedValue(page([submitted, approved]))
    renderInbox()
    expect(await screen.findByText('Timesheet submitted for review')).toBeInTheDocument()
    expect(screen.getByText('Your timesheet was approved')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: 'View timesheet' })[0]).toHaveAttribute('href', '/timesheets/42')
    expect(screen.getByText('1 unread')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: 'Mark as read' })).toHaveLength(1)
  })
  it('filters unread on request', async () => {
    listNotifications.mockResolvedValueOnce(page([submitted, approved])).mockResolvedValueOnce(page([submitted]))
    renderInbox()
    await screen.findByText('Your timesheet was approved')
    await userEvent.click(screen.getByRole('button', { name: 'Unread', exact: true }))
    await waitFor(() => expect(listNotifications).toHaveBeenLastCalledWith({
      page: 1, pageSize: 20, unreadOnly: true,
    }, expect.any(AbortSignal)))
    await waitFor(() => expect(screen.queryByText('Your timesheet was approved')).not.toBeInTheDocument())
  })
  it('marks a single notification and reloads the unread counter', async () => {
    listNotifications.mockResolvedValueOnce(page([submitted]))
      .mockResolvedValueOnce(page([{ ...submitted, read_at: '2026-12-25T09:20:00' }]))
    const refresh = renderInbox()
    await userEvent.click(await screen.findByRole('button', { name: 'Mark as read', exact: true }))
    expect(markNotificationRead).toHaveBeenCalledWith(submitted.id)
    await waitFor(() => expect(refresh).toHaveBeenCalled())
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Mark as read', exact: true })).not.toBeInTheDocument())
  })
  it('marks all as read after server confirmation', async () => {
    listNotifications.mockResolvedValue(page([submitted]))
    const refresh = renderInbox()
    await userEvent.click(screen.getByRole('button', { name: 'Mark all as read' }))
    await waitFor(() => expect(markAllNotificationsRead).toHaveBeenCalledTimes(1))
    expect(await screen.findByText('All notifications marked as read.')).toBeInTheDocument()
    expect(refresh).toHaveBeenCalled()
  })
  it('does not claim success if marking failed', async () => {
    listNotifications.mockResolvedValue(page([submitted]))
    markAllNotificationsRead.mockRejectedValueOnce({ response: { status: 503 } })
    const refresh = renderInbox()
    await userEvent.click(screen.getByRole('button', { name: 'Mark all as read' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.queryByText('All notifications marked as read.')).not.toBeInTheDocument()
    expect(refresh).not.toHaveBeenCalled()
  })
  it('shows an empty inbox', async () => {
    listNotifications.mockResolvedValue(page([]))
    renderInbox(0)
    expect(await screen.findByText('No notifications yet.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Mark all as read' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Unread', exact: true }))
    expect(await screen.findByText('You’re all caught up.')).toBeInTheDocument()
  })
  it('handles failed list requests with retry', async () => {
    listNotifications.mockRejectedValueOnce({ response: { status: 503 } }).mockResolvedValueOnce(page([submitted]))
    renderInbox()
    await screen.findByRole('alert')
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('Timesheet submitted for review')).toBeInTheDocument()
  })
  it('requests the next page', async () => {
    listNotifications.mockResolvedValueOnce(page([submitted], 25)).mockResolvedValueOnce(page([approved], 25))
    renderInbox()
    await screen.findByText('Timesheet submitted for review')
    await userEvent.click(screen.getByRole('button', { name: 'Next page' }))
    expect(await screen.findByText('Your timesheet was approved')).toBeInTheDocument()
    expect(listNotifications).toHaveBeenLastCalledWith({ page: 2, pageSize: 20, unreadOnly: false }, expect.any(AbortSignal))
  })
  it('manual refresh reloads list and count', async () => {
    listNotifications.mockResolvedValue(page([submitted]))
    const refresh = renderInbox()
    await screen.findByText('Timesheet submitted for review')
    await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(listNotifications).toHaveBeenCalledTimes(2))
    expect(refresh).toHaveBeenCalled()
  })
})

describe('unread counter', () => {
  it('fetches count and aborts on unmount', async () => {
    const { result, unmount } = renderHook(() => useNotificationCount(9))
    await waitFor(() => expect(result.current.count).toBe(2))
    const signal = getUnreadCount.mock.calls[0][0]
    unmount()
    expect(signal.aborted).toBe(true)
  })
  it('does not leak previous user count while identity changes', async () => {
    const { result, rerender } = renderHook(({ id }) => useNotificationCount(id), { initialProps: { id: 9 } })
    await waitFor(() => expect(result.current.count).toBe(2))
    getUnreadCount.mockReturnValueOnce(new Promise(() => {}))
    rerender({ id: 10 })
    expect(result.current.count).toBeNull()
  })
  it('refreshes on browser visibility change', async () => {
    const { result } = renderHook(() => useNotificationCount(9))
    await waitFor(() => expect(result.current.count).toBe(2))
    getUnreadCount.mockResolvedValueOnce(5)
    fireEvent(document, new Event('visibilitychange'))
    if (document.visibilityState === 'visible') {
      await waitFor(() => expect(result.current.count).toBe(5))
    } else {
      expect(result.current.count).toBe(2)
    }
  })
})
