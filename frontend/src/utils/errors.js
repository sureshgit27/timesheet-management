export function errorMessage(error, fallback = 'Something went wrong. Please try again.') {
  const status = error?.response?.status
  if (status === 429) {
    const retry = Number(error.response.headers?.['retry-after'])
    return Number.isInteger(retry) && retry > 0 && retry <= 86400
      ? `Too many authentication requests. Try again in ${retry} seconds.`
      : 'Too many authentication requests. Try again later.'
  }
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail)) {
    return detail.map(item => {
      const name = Array.isArray(item.loc) ? item.loc.slice(1).join('.') : ''
      return [name, item.msg].filter(Boolean).join(': ')
    }).filter(Boolean).join('; ') || 'Please check your input.'
  }
  if (status === 401) return 'Your session expired. Please sign in again.'
  if (status === 403) return 'You do not have permission for this operation.'
  if (status >= 500) return 'The backend is temporarily unavailable. Please try again.'
  if (error?.name === 'SessionError') return error.message
  if (error?.code === 'ECONNABORTED') return 'Request timed out. Check your connection and retry.'
  if (error?.code === 'ERR_NETWORK') return 'Cannot connect to the API. Verify the backend is running.'
  return fallback
}
