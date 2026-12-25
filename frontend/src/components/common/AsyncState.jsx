import { AlertCircle, Inbox, RefreshCw } from 'lucide-react'

export function LoadingState({ label = 'Loading data…' }) {
  return <div className="state-box" role="status"><span className="spinner" aria-hidden="true" />{label}</div>
}

export function ErrorState({ message, retry }) {
  return <div className="state-box state-error" role="alert">
    <AlertCircle size={25} aria-hidden="true" /><p>{message}</p>
    {retry && <button type="button" className="button secondary" onClick={retry}><RefreshCw size={15} /> Retry</button>}
  </div>
}

export function EmptyState({ message = 'No records to display.' }) {
  return <div className="state-box"><Inbox size={26} className="muted" aria-hidden="true" /><p>{message}</p></div>
}
