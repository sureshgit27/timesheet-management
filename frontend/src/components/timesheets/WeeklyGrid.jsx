import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertTriangle, Plus, Trash2, Save, Send, LockKeyhole, RefreshCw } from 'lucide-react'
import useApiQuery from '../../hooks/useApiQuery'
import { fetchAll, saveEntries, submitSheet } from '../../services/workflows'
import { DAYS, datePlus, gridPayload, hoursText, newRow, rowsFromEntries, toHundredths } from '../../utils/weeklyGrid'
import { errorMessage } from '../../utils/errors'
import { displayDate } from '../../utils/format'
import { LoadingState, ErrorState } from '../common/AsyncState'

function TaskSelect({ row, index, change, disabled }) {
  const load = useCallback(signal => row.project_id ? fetchAll('/projects/' + row.project_id + '/tasks', {}, signal) : Promise.resolve([]), [row.project_id])
  const query = useApiQuery(load)
  const options = (query.data || []).filter(task => task.is_active)
  const available = options.some(task => String(task.id) === row.task_id)
  return <div className="grid-task">
    <select aria-label={'Task ' + (index + 1)} value={row.task_id} onChange={event => change({ task_id: event.target.value, task_name: '' })} disabled={disabled || !row.project_id || query.loading || !!query.error}>
      <option value="">{query.loading && row.project_id ? 'Loading tasks…' : 'Select task'}</option>
      {row.task_id && !available && <option value={row.task_id}>{row.task_name || 'Selected task'}{query.loading ? '' : ' (unavailable)'}</option>}
      {options.map(task => <option key={task.id} value={task.id}>{task.name}</option>)}
    </select>
    {query.error && row.project_id && <button type="button" className="text-link" disabled={disabled} onClick={query.retry}>Retry tasks</button>}
    {!query.loading && !query.error && row.project_id && !options.length && <span className="field-help">No active tasks</span>}
  </div>
}
function GridRow({ row, index, projects, change, remove, disabled }) {
  const selected = projects.some(p => String(p.id) === row.project_id)
  function changeCell(field, day, value) {
    change({ [field]: row[field].map((old, i) => i === day ? value : old) })
  }
  return <>
    <tr>
      <td className="grid-project">
        <select aria-label={'Project ' + (index + 1)} value={row.project_id} disabled={disabled}
          onChange={event => change({ project_id: event.target.value, task_id: '', project_name: '', task_name: '' })}>
          <option value="">Select project</option>
          {row.project_id && !selected && <option value={row.project_id}>{row.project_name || 'Selected project'} (unavailable)</option>}
          {projects.map(project => <option key={project.id} value={project.id}>{project.code} · {project.name}</option>)}
        </select>
        <TaskSelect key={row.project_id} row={row} index={index} change={change} disabled={disabled}/>
      </td>
      {DAYS.map((day, i) => <td key={day}><input aria-label={day + ' hours, row ' + (index + 1)} className="hours-input" inputMode="decimal" maxLength={5} placeholder="0" value={row.hours[i]} disabled={disabled} onChange={e => changeCell('hours', i, e.target.value)}/></td>)}
      <td className="tabular-nums grid-row-total">{hoursText(row.hours.reduce((sum,h) => sum + (toHundredths(h) || 0), 0))}</td>
      <td><button type="button" className="button secondary icon-button" aria-label={'Remove row ' + (index + 1)} onClick={remove} disabled={disabled}><Trash2 size={16}/></button></td>
    </tr>
    <tr className="notes-row"><td colSpan={10}><details>
      <summary>Daily work notes {row.notes.some(n => n.trim()) && '· Added'}</summary>
      <div className="notes-grid">{DAYS.map((day,i) => <label className="field" key={day}>{day}<textarea rows={2} aria-label={day + ' notes, row ' + (index + 1)} maxLength={2000} value={row.notes[i]} disabled={disabled} onChange={e => changeCell('notes', i, e.target.value)}/></label>)}</div>
    </details></td></tr>
  </>
}
export default function WeeklyGrid({ sheet, onUpdated }) {
  const [rows, setRows] = useState(() => rowsFromEntries(sheet.entries))
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const inFlight = useRef(false)
  const load = useCallback(signal => fetchAll('/projects', { status: 'active' }, signal), [])
  const catalog = useApiQuery(load)
  const projects = catalog.data || []
  const validation = gridPayload(rows, sheet.week_start, catalog.loading || catalog.error ? null : projects)
  useEffect(() => {
    if (!dirty) return
    const unload = event => { event.preventDefault(); event.returnValue = '' }
    const click = event => {
      const anchor = event.target.closest?.('a[href]')
      if (!anchor || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || anchor.target === '_blank' || anchor.origin !== location.origin || (anchor.pathname === location.pathname && anchor.search === location.search)) return
      if (!window.confirm('Leave this page and discard unsaved timesheet changes?')) { event.preventDefault(); event.stopPropagation() }
    }
    window.addEventListener('beforeunload', unload)
    document.addEventListener('click', click, true)
    return () => { window.removeEventListener('beforeunload', unload); document.removeEventListener('click', click, true) }
  }, [dirty])
  function modify(fn) { setRows(fn); setDirty(true); setError('') }
  async function perform(action) {
    if (inFlight.current || catalog.loading || catalog.error || validation.errors.length) return
    if (action === 'submit' && (dirty || !sheet.entries.length)) return
    if (action === 'submit' && !window.confirm('Submit this saved timesheet? Editing will be locked until it is rejected.')) return
    inFlight.current = true
    setBusy(action); setError('')
    try {
      const updated = action === 'save' ? await saveEntries(sheet.id, validation.entries) : await submitSheet(sheet.id)
      setRows(rowsFromEntries(updated.entries)); setDirty(false); onUpdated(updated, action === 'save' ? 'Timesheet saved.' : 'Timesheet submitted for approval.')
    } catch (err) { setError(errorMessage(err)) }
    finally { inFlight.current = false; setBusy('') }
  }
  if (catalog.loading) return <section className="panel"><LoadingState label="Loading assigned projects…"/></section>
  if (catalog.error) return <section className="panel"><ErrorState message={catalog.error} retry={catalog.retry}/></section>
  return <section className="panel weekly-grid-panel">
    <div className="section-heading grid-heading"><div><h2>Weekly time entry</h2><p className="muted">Enter decimal hours, then save before submitting.</p></div><div className="page-actions"><button type="button" className="button secondary" disabled={!!busy} onClick={catalog.retry}><RefreshCw size={16}/> Refresh choices</button><button type="button" className="button secondary" disabled={!!busy || rows.length >= 500} onClick={() => modify(old => [...old, newRow()])}><Plus size={17}/> Add row</button></div></div>
    {!projects.length && <p className="notice warning-notice">No active assigned projects. Contact your manager.</p>}
    <div className="table-scroll"><table className="weekly-table">
      <caption className="sr-only">Weekly timesheet entry Monday to Sunday</caption>
      <thead><tr><th scope="col">Project / Task</th>{DAYS.map((day,i) => <th key={day} scope="col">{day.slice(0,3)}<span>{displayDate(datePlus(sheet.week_start,i))}</span></th>)}<th scope="col">Total</th><th scope="col"><span className="sr-only">Remove row</span></th></tr></thead>
      <tbody>{rows.map((row,index) => <GridRow key={row.key} row={row} index={index} projects={projects} disabled={!!busy}
        change={patch => modify(old => old.map(item => item.key === row.key ? {...item,...patch} : item))}
        remove={() => modify(old => old.filter(item => item.key !== row.key))}/>)}
        {!rows.length && <tr><td colSpan={10} className="grid-empty">Add a project and task row to log work.</td></tr>}
      </tbody>
      <tfoot><tr><th scope="row">Daily total</th>{validation.totals.map((amount,i) => <td key={i} className={amount > 2400 ? 'over-limit' : ''}>{hoursText(amount)}</td>)}<td>{hoursText(validation.total)}</td><td/></tr></tfoot>
    </table></div>
    <div className="grid-feedback">
      {validation.warning && <p className="notice warning-notice"><AlertTriangle size={18}/> Weekly total exceeds 40 hours. You may still submit a valid timesheet.</p>}
      {!!validation.errors.length && <div className="notice error-notice" role="alert"><strong>Correct these entries before saving:</strong><ul>{validation.errors.slice(0,10).map((msg,i) => <li key={i}>{msg}</li>)}</ul>{validation.errors.length > 10 && <p>Additional corrections: {validation.errors.length-10}</p>}</div>}
      {error && <p className="notice error-notice" role="alert">{error}</p>}
      <div className="grid-actions"><span className="muted">{dirty ? 'Unsaved changes' : 'Saved version'} · {hoursText(validation.total)} hours</span><div className="page-actions">
        <button type="button" className="button secondary" onClick={() => perform('save')} disabled={!!busy || !dirty || !!validation.errors.length}><Save size={17}/>{busy === 'save' ? 'Saving…' : 'Save draft'}</button>
        <button type="button" className="button primary" onClick={() => perform('submit')} disabled={!!busy || dirty || !!validation.errors.length || !sheet.entries.length}><Send size={17}/>{busy === 'submit' ? 'Submitting…' : 'Submit timesheet'}</button>
      </div></div>
      {dirty && <p className="field-help">Save changes to enable submission. Avoid editing the same week in multiple tabs.</p>}
    </div>
  </section>
}
export function LockedMessage() {
  return <p className="notice locked-notice"><LockKeyhole size={17}/> This timesheet is read-only.</p>
}
