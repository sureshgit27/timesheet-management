import { Link } from 'react-router-dom'
import { ShieldAlert, FileQuestion } from 'lucide-react'

export default function AccessPage({ forbidden = false }) {
  const Icon = forbidden ? ShieldAlert : FileQuestion
  return <section className="panel access-panel">
    <Icon size={42} className="text-accent" aria-hidden="true" />
    <h1>{forbidden ? 'Access denied' : 'Page not found'}</h1>
    <p className="muted">{forbidden ? 'Your current role does not have access to this page.' : 'The requested page does not exist.'}</p>
    <Link className="button primary" to="/dashboard">Return to dashboard</Link>
  </section>
}
