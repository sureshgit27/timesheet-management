import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { CalendarPlus } from 'lucide-react'
import { mondayOfWeek } from '../../utils/format'
import { isMonday } from '../../utils/weeklyGrid'
import { openWeek } from '../../services/workflows'
import { errorMessage } from '../../utils/errors'

export default function OpenWeek() {
  const [week, setWeek] = useState(mondayOfWeek)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const navigate = useNavigate()
  async function open(event) {
    event.preventDefault()
    if (busy) return
    setError('')
    if (!isMonday(week)) return setError('Select a Monday to start your weekly timesheet.')
    setBusy(true)
    try {
      const sheet = await openWeek(week)
      navigate('/timesheets/' + sheet.id)
    } catch (err) { setError(errorMessage(err)) }
    finally { setBusy(false) }
  }
  return <form className="panel week-picker" onSubmit={open}>
    <div className="field"><label htmlFor="new-week">Week starting (Monday)</label><input type="date" id="new-week" required value={week} max="9999-12-20" onChange={e => setWeek(e.target.value)} disabled={busy} /></div>
    <button className="button primary" disabled={busy}><CalendarPlus size={18} /> {busy ? 'Opening…' : 'Open weekly timesheet'}</button>
    {error && <p className="notice error-notice w-full" role="alert">{error}</p>}
  </form>
}
