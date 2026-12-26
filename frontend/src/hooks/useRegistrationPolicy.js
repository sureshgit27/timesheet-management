import { useEffect, useState } from 'react'
import { authTransport } from '../services/api'

/** The backend owns registration policy. Fail closed when unavailable. */
export default function useRegistrationPolicy() {
  const [policy, setPolicy] = useState({ status: 'loading', enabled: false })
  useEffect(() => {
    const controller = new AbortController()
    authTransport.get('/auth/policy', { signal: controller.signal })
      .then(({ data }) => {
        if (controller.signal.aborted) return
        if (typeof data?.registration_enabled !== 'boolean') {
          setPolicy({ status: 'unavailable', enabled: false })
          return
        }
        setPolicy({ status: 'ready', enabled: data.registration_enabled })
      })
      .catch(() => {
        if (!controller.signal.aborted) setPolicy({ status: 'unavailable', enabled: false })
      })
    return () => controller.abort()
  }, [])
  return policy
}
