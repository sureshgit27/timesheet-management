export function passwordError(password, confirmation) {
  if (Array.from(password).length < 12 || new TextEncoder().encode(password).length > 72) {
    return 'Use at least 12 characters and no more than 72 UTF-8 bytes.'
  }
  if (password !== confirmation) return 'Passwords do not match.'
  return null
}

export function readResetToken(hash) {
  const token = new URLSearchParams(hash.slice(1)).get('token')
  return /^[A-Za-z0-9_-]{43}$/.test(token || '') ? token : null
}
