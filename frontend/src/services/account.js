import api, { authTransport } from './api'
import { withCookieLock } from './browserSession'

export const recoveryPolicy = signal => authTransport.get('/auth/recovery-policy', { signal }).then(r => r.data)
export const requestPasswordReset = email => authTransport.post('/auth/forgot-password', { email }).then(r => r.data)
export const resetPassword = (token, newPassword) => withCookieLock(() =>
  authTransport.post('/auth/reset-password', { token, new_password: newPassword }))
export const updateProfile = fullName => api.patch('/auth/me', { full_name: fullName }).then(r => r.data)
export const changePassword = (currentPassword, newPassword) =>
  api.post('/auth/change-password', { current_password: currentPassword, new_password: newPassword })
export const logoutAll = () => api.post('/auth/logout-all')
