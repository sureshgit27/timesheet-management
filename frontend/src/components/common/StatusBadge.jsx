import { statusLabel } from '../../utils/format'

export default function StatusBadge({ status }) {
  return <span className={`status-badge status-${status || 'unknown'}`}><span className="status-dot" aria-hidden="true" />{statusLabel(status)}</span>
}
