import { useCallback, useEffect, useRef, useState } from 'react'
import { X, Save } from 'lucide-react'
import useApiQuery from '../../hooks/useApiQuery'
import { fetchAll, mutateResource } from '../../services/workflows'
import { errorMessage } from '../../utils/errors'
import { ErrorState, LoadingState } from '../common/AsyncState'

const field = (key, label, options = {}) => ({ key, label, ...options })
const activeField = field('is_active','Active',{type:'checkbox',default:true})
const description = field('description','Description',{type:'textarea',maxLength:2000})
const roleChoices = [['employee','Employee'],['manager','Manager'],['admin','Administrator']]
const statusChoices = [['active','Active'],['on_hold','On hold'],['completed','Completed'],['archived','Archived']]
function fieldsFor(kind, row, role, options, model) {
  if (kind === 'users') return [
    field('full_name','Full name',{required:true,maxLength:150}),
    field('email','Email',{required:true,type:'email',maxLength:254}),
    ...(!row ? [field('password','Initial password',{required:true,type:'password',minLength:12,maxLength:72}),
      field('role','Role',{type:'select',choices:roleChoices,default:'employee',required:true})] : []),
    ...((row?.role || model.role || 'employee') === 'employee' ? [field('manager_id','Reporting manager',{type:'select',choices:options.managers,nullable:true})] : []),
    ...(row ? [activeField] : []),
  ]
  if (kind === 'clients') return [
    field('name','Client name',{required:true,maxLength:200}),
    field('contact_name','Contact name',{maxLength:150,nullable:true}),
    field('contact_email','Contact email',{maxLength:254,type:'email',nullable:true}),
    field('contact_phone','Contact phone',{maxLength:40,nullable:true}),
    field('notes','Notes',{type:'textarea',maxLength:2000,nullable:true}), ...(row ? [activeField] : []),
  ]
  if (kind === 'projects') return [
    field('code','Project code',{required:true,maxLength:50}), field('name','Project name',{required:true,maxLength:200}),
    ...(role === 'admin' ? [
      field('manager_id','Project manager',{required:true,type:'select',choices:options.managers}),
      field('client_id','Client',{type:'select',choices:options.clients,nullable:true}),
    ] : []),
    field('is_billable','Billable project',{type:'checkbox',default:true}),
    ...(model.is_billable !== false ? [field('hourly_rate','Hourly rate',{type:'number',required:true,min:0,step:0.01,default:'0.00'})] : []),
    field('status','Status',{type:'select',choices:statusChoices,default:'active',required:true}),
    field('start_date','Start date',{type:'date',nullable:true}),field('end_date','End date',{type:'date',nullable:true}),
    {...description,nullable:true},
  ]
  return [field('name','Task name',{required:true,maxLength:150}),{...description,nullable:true},...(row ? [activeField] : [])]
}
const emptyOptions = { managers: [], clients: [] }
function initialValues(kind,row,role) {
  const init = { is_billable: row?.is_billable ?? true, role: row?.role || 'employee' }
  for (const f of fieldsFor(kind,row,role,emptyOptions,init)) {
    const value = row?.[f.key] ?? f.default ?? (f.type === 'checkbox' ? false : '')
    init[f.key] = f.type === 'checkbox' ? Boolean(value) : String(value)
  }
  if (kind === 'projects') init.hourly_rate = String(row?.hourly_rate ?? '0.00')
  return init
}
function payloadFor(kind,row,role,options,model,original) {
  const payload = {}
  for (const f of fieldsFor(kind,row,role,options,model)) {
    const value = model[f.key] ?? (f.type === 'checkbox' ? false : '')
    if (f.required && f.type !== 'checkbox' && !String(value).trim()) throw new Error(f.label + ' is required.')
    if (row && value === original[f.key]) continue
    if (f.key === 'password') {
      if ([...value].length < 12 || new TextEncoder().encode(value).length > 72) throw new Error('Password requires at least 12 characters and at most 72 UTF-8 bytes.')
      payload[f.key] = value
    } else if (f.type === 'checkbox') payload[f.key] = value
    else if (f.key.endsWith('_id')) payload[f.key] = value ? Number(value) : null
    else payload[f.key] = f.nullable && !String(value).trim() ? null : String(value).trim()
  }
  if (kind === 'projects') {
    if (model.start_date && model.end_date && model.end_date < model.start_date) throw new Error('End date cannot precede start date.')
    if (model.is_billable === false && (!row || row.is_billable)) payload.hourly_rate = '0.00'
  }
  if (kind === 'users' && !row && model.role !== 'employee') delete payload.manager_id
  return payload
}
function FormField({ f, value, onChange, busy, row }) {
  const id = 'edit-' + f.key
  if (f.type === 'checkbox') return <label className="check-field" htmlFor={id}><input type="checkbox" id={id} checked={!!value} onChange={e => onChange(e.target.checked)} disabled={busy}/>{f.label}</label>
  const props = { id, value: value ?? '', required: !!f.required, disabled: busy, onChange: e => onChange(e.target.value) }
  return <div className={'field ' + (f.type === 'textarea' ? 'form-wide' : '')}><label htmlFor={id}>{f.label}</label>
    {f.type === 'select' ? <select {...props}>
      {!f.default && <option value="">{f.nullable ? 'None' : 'Select ' + f.label.toLowerCase()}</option>}
      {value && !f.choices.some(([key]) => String(key) === String(value)) && <option value={value}>{(f.key === 'manager_id' ? row?.manager_name : row?.client_name) || 'Current selection'} (unavailable)</option>}
      {f.choices.map(([key,label]) => <option value={key} key={key}>{label}</option>)}
    </select> : f.type === 'textarea' ? <textarea {...props} rows={3} maxLength={f.maxLength}/> :
      <input {...props} type={f.type || 'text'} maxLength={f.maxLength} minLength={f.minLength} min={f.min} step={f.step} autoComplete={f.type === 'password' ? 'new-password' : undefined}/>}
  </div>
}
export default function CatalogEditor({ kind, row = null, path, role, onClose, onSaved }) {
  const [original] = useState(() => initialValues(kind,row,role))
  const [model,setModel] = useState(original)
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const heading = useRef(null)
  const inFlight = useRef(false)
  const load = useCallback(async signal => {
    const needsManagers = role === 'admin' && (kind === 'users' || kind === 'projects')
    const [managers,clients] = await Promise.all([
      needsManagers ? fetchAll('/users',{role:'manager',active:true},signal) : [],
      role === 'admin' && kind === 'projects' ? fetchAll('/clients',{active:true},signal) : [],
    ])
    return { managers: managers.map(v => [v.id,v.full_name]), clients: clients.map(v => [v.id,v.name]) }
  }, [kind,role])
  const query = useApiQuery(load)
  const title = (row ? 'Edit ' : 'Create ') + ({users:'user',clients:'client',projects:'project',tasks:'task'})[kind]
  useEffect(() => { heading.current?.focus(); heading.current?.scrollIntoView?.({block:'nearest'}) }, [])
  async function submit(event) {
    event.preventDefault()
    if (inFlight.current || !query.data) return
    setError('')
    let payload
    try { payload = payloadFor(kind,row,role,query.data,model,original) }
    catch (err) { setError(err.message); return }
    try {
      if (row && !Object.keys(payload).length) return onClose()
      inFlight.current = true; setBusy(true)
      const saved = await mutateResource(row ? 'patch' : 'post',row ? path + '/' + row.id : path,payload)
      onSaved(saved)
    } catch (err) { setError(errorMessage(err)) }
    finally { inFlight.current = false; setBusy(false) }
  }
  return <section className="panel management-editor" aria-labelledby="catalog-editor-title">
    <div className="section-heading"><h2 ref={heading} tabIndex={-1} id="catalog-editor-title">{title}</h2><button type="button" className="button secondary icon-button" aria-label="Close editor" disabled={busy} onClick={onClose}><X size={18}/></button></div>
    {query.loading ? <LoadingState/> : query.error ? <ErrorState message={query.error} retry={query.retry}/> :
      <form className="management-form" onSubmit={submit}>
        {row && kind === 'users' && <p className="muted form-wide">Role: {row.role}. Existing account roles and passwords cannot be changed here.</p>}
        {fieldsFor(kind,row,role,query.data,model).map(f => <FormField key={f.key} f={f} row={row} value={model[f.key]} busy={busy} onChange={value => {setModel(old => ({...old,[f.key]:value}));setError('')}}/>)}
        {error && <p className="notice error-notice form-wide" role="alert">{error}</p>}
        <div className="page-actions form-wide"><button type="submit" className="button primary" disabled={busy}><Save size={16}/>{busy ? 'Saving…' : 'Save'}</button><button type="button" className="button secondary" disabled={busy} onClick={onClose}>Cancel</button></div>
      </form>}
  </section>
}
