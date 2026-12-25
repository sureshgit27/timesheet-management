import { useRef, useState } from 'react'
import { CheckCircle2, XCircle } from 'lucide-react'
import { decideSheet } from '../../services/workflows'
import { errorMessage } from '../../utils/errors'

export default function ApprovalReview({ sheet, onUpdated }) {
  const [comment,setComment] = useState('')
  const [busy,setBusy] = useState('')
  const [error,setError] = useState('')
  const inFlight = useRef(false)
  async function decide(action) {
    const text = comment.trim()
    if (inFlight.current) return
    if (action === 'reject' && !text) return setError('Rejection requires a comment.')
    if (text.length > 2000) return setError('Comment cannot exceed 2000 characters.')
    if (!window.confirm(action === 'approve' ? 'Approve this timesheet?' : 'Reject this timesheet and return it to the employee?')) return
    inFlight.current = true; setBusy(action); setError('')
    try { onUpdated(await decideSheet(sheet.id, action, text), action === 'approve' ? 'Timesheet approved.' : 'Timesheet rejected and returned for correction.') }
    catch (err) { setError(errorMessage(err)) }
    finally { inFlight.current = false; setBusy('') }
  }
  return <section className="panel detail-panel review-panel"><h2>Review submitted timesheet</h2>
    <div className="field"><label htmlFor="review-comment">Manager comment (required for rejection)</label>
      <textarea id="review-comment" rows={4} value={comment} maxLength={2000} onChange={e => {setComment(e.target.value);setError('')}} disabled={!!busy}/></div>
    {error && <p className="notice error-notice" role="alert">{error}</p>}
    <div className="page-actions"><button type="button" className="button primary" disabled={!!busy} onClick={() => decide('approve')}><CheckCircle2 size={18}/> {busy === 'approve' ? 'Approving…' : 'Approve'}</button>
      <button type="button" className="button danger-button" disabled={!!busy} onClick={() => decide('reject')}><XCircle size={18}/> {busy === 'reject' ? 'Rejecting…' : 'Reject'}</button></div>
  </section>
}
