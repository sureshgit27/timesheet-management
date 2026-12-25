import { useEffect, useState } from 'react'
import axios from 'axios'
import { errorMessage } from '../utils/errors'

/** load must be a stable useCallback. Aborts stale requests on filter/route changes. */
export default function useApiQuery(load) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState({ loading: true, data: null, error: null })
  useEffect(() => {
    const controller = new AbortController()
    let current = true
    setResult({ loading: true, data: null, error: null })
    Promise.resolve().then(() => load(controller.signal)).then(data => {
      if (current) setResult({ loading: false, data, error: null })
    }).catch(error => {
      if (current && !axios.isCancel(error)) setResult({ loading: false, data: null, error: errorMessage(error) })
    })
    return () => { current = false; controller.abort() }
  }, [load, attempt])
  return { ...result, retry: () => setAttempt(value => value + 1) }
}
