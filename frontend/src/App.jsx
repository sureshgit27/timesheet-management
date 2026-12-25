import { useEffect, useState } from 'react'
import {
  Clock3,
  Server,
  CheckCircle2,
  AlertCircle,
  RefreshCw,
  Layers3,
} from 'lucide-react'

import api from './services/api'

function App() {
  const [health, setHealth] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  async function checkBackend(signal) {
    setLoading(true)
    setError('')
    setHealth(null)

    try {
      const response = await api.get('/health', {
        signal,
      })

      if (response.data.status !== 'healthy') {
        throw new Error('Unexpected health response')
      }

      if (!signal?.aborted) {
        setHealth(response.data)
      }
    } catch (err) {
      if (!signal?.aborted) {
        setError(
          'Unable to connect to the FastAPI backend.'
        )
      }
    } finally {
      if (!signal?.aborted) {
        setLoading(false)
      }
    }
  }

  useEffect(() => {
    const controller = new AbortController()

    checkBackend(controller.signal)

    return () => controller.abort()
  }, [])

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100">
      <div className="mx-auto max-w-5xl px-6 py-16">

        <header className="mb-12 flex items-center gap-4">
          <div className="rounded-2xl bg-blue-600 p-4">
            <Clock3 size={32} />
          </div>

          <div>
            <h1 className="text-2xl font-bold sm:text-3xl">
              Timesheet Management
            </h1>

            <p className="mt-1 text-slate-400">
              Enterprise Workforce Management
            </p>
          </div>
        </header>

        <section className="rounded-2xl border border-slate-800 bg-slate-900 p-8">

          <div className="mb-4 flex items-center gap-2 text-blue-400">
            <Layers3 size={20} />

            <span className="text-sm font-semibold">
              PHASE 1 — PROJECT INITIALIZATION
            </span>
          </div>

          <h2 className="mb-3 text-3xl font-bold">
            System Foundation
          </h2>

          <p className="mb-8 text-slate-400">
            Frontend and backend connectivity verification.
          </p>

          <div className="grid gap-4 md:grid-cols-2">

            <div className="rounded-xl border border-slate-700 p-5">
              <div className="mb-3 flex items-center gap-2">
                <CheckCircle2
                  className="text-emerald-400"
                  size={20}
                />

                <h3 className="font-semibold">
                  Frontend
                </h3>
              </div>

              <p className="text-sm text-slate-400">
                React + Vite + Tailwind CSS
              </p>

              <p className="mt-3 text-sm text-emerald-400">
                Operational
              </p>
            </div>

            <div className="rounded-xl border border-slate-700 p-5">

              <div className="mb-3 flex items-center gap-2">
                <Server size={20} />

                <h3 className="font-semibold">
                  Backend API
                </h3>
              </div>

              <p className="text-sm text-slate-400">
                FastAPI REST API
              </p>

              {loading ? (
                <p className="mt-3 text-sm text-amber-400">
                  Checking connection...
                </p>
              ) : error ? (
                <div className="mt-3 flex items-center gap-2 text-red-400">
                  <AlertCircle size={16} />
                  <span className="text-sm">
                    Disconnected
                  </span>
                </div>
              ) : (
                <div className="mt-3 flex items-center gap-2 text-emerald-400">
                  <CheckCircle2 size={16} />
                  <span className="text-sm">
                    Connected
                  </span>
                </div>
              )}
            </div>
          </div>

          {error && (
            <div
              role="alert"
              className="mt-6 rounded-lg border border-red-900 bg-red-950/40 p-4 text-sm text-red-300"
            >
              {error}
            </div>
          )}

          {health && (
            <div className="mt-6 rounded-lg bg-slate-950 p-5">
              <p className="mb-3 text-sm text-slate-400">
                API Response
              </p>

              <pre className="overflow-x-auto text-sm text-emerald-400">
                {JSON.stringify(health, null, 2)}
              </pre>
            </div>
          )}

          <button
            type="button"
            disabled={loading}
            onClick={() => checkBackend()}
            className="mt-6 inline-flex items-center gap-2 rounded-lg bg-blue-600 px-5 py-3 font-medium hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <RefreshCw
              size={18}
              className={loading ? 'animate-spin' : ''}
            />

            {loading
              ? 'Checking...'
              : 'Check Connection'}
          </button>
        </section>

        <footer className="mt-8 text-center text-sm text-slate-500">
          Timesheet Management System · V0.1.0
        </footer>

      </div>
    </main>
  )
}

export default App
