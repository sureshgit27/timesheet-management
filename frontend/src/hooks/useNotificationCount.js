import { useCallback, useEffect, useState } from 'react'
import { getUnreadCount } from '../services/notifications'

/** Poll only while the authenticated layout is mounted; never block navigation. */
export default function useNotificationCount(userId) {
  const [result, setResult] = useState({ userId: null, count: null })
  const [attempt, setAttempt] = useState(0)
  const refresh = useCallback(() => setAttempt(value => value + 1), [])
  useEffect(() => {
    if (!userId) return
    const controller = new AbortController()
    let timer
    async function poll() {
      try {
        const count = await getUnreadCount(controller.signal)
        if (!controller.signal.aborted) setResult({ userId, count })
      } catch {
        if (!controller.signal.aborted) setResult({ userId, count: null })
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(() => {
          if (document.visibilityState !== 'hidden') void poll()
        }, 30000)
      }
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') refresh()
    }
    document.addEventListener('visibilitychange', onVisible)
    void poll()
    return () => {
      controller.abort()
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [userId, attempt, refresh])
  return { count: result.userId === userId ? result.count : null, refresh }
}
