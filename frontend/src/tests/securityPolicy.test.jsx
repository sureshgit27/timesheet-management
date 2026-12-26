import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderHook, waitFor } from '@testing-library/react'
import useRegistrationPolicy from '../hooks/useRegistrationPolicy'
import { authTransport } from '../services/api'
import { errorMessage } from '../utils/errors'

vi.mock('../services/api', () => ({ authTransport: { get: vi.fn() } }))

afterEach(() => vi.resetAllMocks())

describe('server registration policy', () => {
  it.each([true, false])('respects enabled=%s from backend', async enabled => {
    authTransport.get.mockResolvedValue({ data: { registration_enabled: enabled } })
    const { result } = renderHook(() => useRegistrationPolicy())
    await waitFor(() => expect(result.current).toEqual({ status: 'ready', enabled }))
    expect(authTransport.get).toHaveBeenCalledWith('/auth/policy', { signal: expect.any(AbortSignal) })
  })
  it('fails closed for a malformed response', async () => {
    authTransport.get.mockResolvedValue({ data: { registration_enabled: 'yes' } })
    const { result } = renderHook(() => useRegistrationPolicy())
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', enabled: false }))
  })
  it('fails closed if the API is unavailable', async () => {
    authTransport.get.mockRejectedValue(new Error('offline'))
    const { result } = renderHook(() => useRegistrationPolicy())
    await waitFor(() => expect(result.current).toEqual({ status: 'unavailable', enabled: false }))
  })
  it('cancels outstanding policy requests on unmount', () => {
    authTransport.get.mockReturnValue(new Promise(() => {}))
    const { unmount } = renderHook(() => useRegistrationPolicy())
    const signal = authTransport.get.mock.calls[0][1].signal
    unmount()
    expect(signal.aborted).toBe(true)
  })
})

describe('authentication throttling feedback', () => {
  it('uses Retry-After without auto-retrying a login', () => {
    expect(errorMessage({ response: { status: 429, headers: { 'retry-after': '37' } } }))
      .toContain('37 seconds')
  })
  it('does not display an invalid Retry-After value', () => {
    expect(errorMessage({ response: { status: 429, headers: { 'retry-after': 'bad' } } }))
      .toBe('Too many authentication requests. Try again later.')
  })
})
