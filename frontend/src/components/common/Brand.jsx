import { Clock3 } from 'lucide-react'

export default function Brand({ compact = false }) {
  return <div className={`brand ${compact ? 'brand-compact' : ''}`}>
    <span className="brand-mark"><Clock3 size={24} strokeWidth={2.4} aria-hidden="true" /></span>
    <div><strong>Timesheet</strong><span>Management System</span></div>
  </div>
}
