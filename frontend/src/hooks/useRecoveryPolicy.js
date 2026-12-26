import { useEffect, useState } from 'react'
import { recoveryPolicy } from '../services/account'

export default function useRecoveryPolicy() {
  const [policy, setPolicy] = useState({ status: 'loading', enabled: false })
  useEffect(() => {
    const controller = new AbortController()
    recoveryPolicy(controller.signal).then(data => {
      if (!controller.signal.aborted) setPolicy({
        status: typeof data?.recovery_enabled === 'boolean' ? 'ready' : 'unavailable',
        enabled: data?.recovery_enabled === true,
      })
    }).catch(() => {
      if (!controller.signal.aborted) setPolicy({ status: 'unavailable', enabled: false })
    })
    return () => controller.abort()
  }, [])
  return policy
}
