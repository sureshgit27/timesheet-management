import api from './api'

export async function listNotifications({ page = 1, pageSize = 20, unreadOnly = false } = {}, signal) {
  const { data } = await api.get('/notifications', {
    params: { page, page_size: pageSize, unread_only: unreadOnly }, signal,
  })
  if (!Array.isArray(data?.items) || !Number.isInteger(data?.total) || data.total < 0) {
    throw new Error('Unexpected notification list response.')
  }
  return data
}

export async function getUnreadCount(signal) {
  const { data } = await api.get('/notifications/unread-count', { signal })
  if (!Number.isInteger(data?.count) || data.count < 0) throw new Error('Unexpected unread count.')
  return data.count
}

export async function markNotificationRead(id) {
  await api.post(`/notifications/${id}/read`)
}

export async function markAllNotificationsRead() {
  const { data } = await api.post('/notifications/read-all')
  return data.updated
}
