import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { AuthContext } from '../context/authContext'
import App from '../App'
import WeeklyGrid from '../components/timesheets/WeeklyGrid'
import ApprovalReview from '../components/timesheets/ApprovalReview'
import CatalogEditor from '../components/management/CatalogEditor'
import Assignments from '../components/management/Assignments'
import ReportsPage from '../pages/ReportsPage'
import { fetchAll, saveEntries, submitSheet, decideSheet, mutateResource, openWeek } from '../services/workflows'
import { listResource, getResource } from '../services/resources'
import { getReport, exportReport } from '../services/reports'

vi.mock('../services/workflows',()=>({
  fetchAll:vi.fn(),saveEntries:vi.fn(),submitSheet:vi.fn(),decideSheet:vi.fn(),mutateResource:vi.fn(),openWeek:vi.fn(),
}))
vi.mock('../services/resources',()=>({listResource:vi.fn(),getResource:vi.fn()}))
vi.mock('../services/reports',async importOriginal=>({...await importOriginal(),getReport:vi.fn(),exportReport:vi.fn()}))

const week='2026-12-21'
const sheet={id:10, employee_id:1, employee_name:'Employee One', approver_id:3, week_start:week,week_end:'2026-12-27',
  status:'draft',total_hours:'0',billable_hours:'0',non_billable_hours:'0',entries:[],approval_events:[],weekly_warning:false}
const project={id:4,code:'P1',name:'Portal',status:'active',manager_id:3,client_id:2,is_billable:true,hourly_rate:'1000.00'}
const task={id:5,name:'Development',is_active:true}
const entry={id:22,project_id:4,project_name:'Portal',task_id:5,task_name:'Development',day_index:0,hours:'7.50',notes:'Test work',work_date:week,is_billable:true}
const saved={...sheet,entries:[entry],total_hours:'7.50',billable_hours:'7.50'}
const summary={total_hours:'12.00',billable_hours:'9.00',non_billable_hours:'3.00',approved_hours:'7.50',total_timesheets:3,statuses:{draft:1,submitted:1,approved:1,rejected:0}}

function auth(role='employee',id=1) {
  return {status:'authenticated',user:{id,role,full_name:'Test User',email:'test@example.com'},logout:vi.fn()}
}
function appAt(path,role='employee',id=1) {
  return render(<MemoryRouter initialEntries={[path]}><AuthContext.Provider value={auth(role,id)}><App/></AuthContext.Provider></MemoryRouter>)
}
beforeEach(()=>{
  vi.clearAllMocks()
  vi.spyOn(window,'confirm').mockReturnValue(true)
  fetchAll.mockImplementation(async path=>path.endsWith('/tasks')?[task]:path==='/projects'?[project]:path==='/users'?[{id:3,full_name:'Manager One',email:'manager@example.com'}]:path==='/clients'?[{id:2,name:'Client One'}]:[])
  listResource.mockResolvedValue({items:[],total:0,page:1,page_size:20})
  getResource.mockResolvedValue(saved)
  getReport.mockResolvedValue(summary)
  mutateResource.mockResolvedValue({id:1})
  saveEntries.mockResolvedValue(saved)
  submitSheet.mockResolvedValue({...saved,status:'submitted'})
  decideSheet.mockImplementation(async (_,action)=>({...saved,status:action==='approve'?'approved':'rejected'}))
  exportReport.mockResolvedValue(undefined)
})

function EditorHarness() {
  const [data,setData]=useState(sheet)
  return <WeeklyGrid sheet={data} onUpdated={setData}/>
}

describe('weekly entry workflow',()=>{
  it('selects an assigned project and task, saves daily hours and notes, then submits only the saved version',async()=>{
    const user=userEvent.setup()
    render(<EditorHarness/>)
    await user.click(await screen.findByRole('button',{name:'Add row'}))
    const projectInput=screen.getByLabelText('Project 1')
    await user.selectOptions(projectInput,'4')
    await screen.findByRole('option',{name:'Development'})
    await user.selectOptions(screen.getByLabelText('Task 1'),'5')
    await user.type(screen.getByLabelText('Monday hours, row 1'),'7.5')
    await user.click(screen.getByText('Daily work notes'))
    await user.type(screen.getByLabelText('Monday notes, row 1'),'Test work')
    expect(screen.getByRole('button',{name:'Submit timesheet'})).toBeDisabled()
    await user.click(screen.getByRole('button',{name:'Save draft'}))
    await waitFor(()=>expect(saveEntries).toHaveBeenCalledWith(10,[{project_id:4,task_id:5,day_index:0,hours:'7.50',notes:'Test work'}]))
    await waitFor(()=>expect(screen.getByRole('button',{name:'Submit timesheet'})).toBeEnabled())
    await user.click(screen.getByRole('button',{name:'Submit timesheet'}))
    await waitFor(()=>expect(submitSheet).toHaveBeenCalledWith(10))
  })
  it('disables saving invalid hours and keeps server-side state untouched',async()=>{
    const user=userEvent.setup()
    render(<WeeklyGrid sheet={saved} onUpdated={vi.fn()}/>)
    const input=await screen.findByLabelText('Monday hours, row 1')
    await user.clear(input);await user.type(input,'25')
    expect(await screen.findByRole('alert')).toHaveTextContent('0–24 hours')
    expect(screen.getByRole('button',{name:'Save draft'})).toBeDisabled()
    expect(saveEntries).not.toHaveBeenCalled()
  })
  it('keeps editable inputs after a failed save',async()=>{
    const user=userEvent.setup()
    saveEntries.mockRejectedValueOnce({response:{status:422,data:{detail:'Project no longer active'}}})
    render(<WeeklyGrid sheet={saved} onUpdated={vi.fn()}/>)
    const input=await screen.findByLabelText('Monday hours, row 1')
    await user.clear(input);await user.type(input,'8')
    await user.click(screen.getByRole('button',{name:'Save draft'}))
    expect(await screen.findByRole('alert')).toHaveTextContent('Project no longer active')
    expect(input).toHaveValue('8')
  })
  it('shows an editable grid for a rejected personal timesheet',async()=>{
    getResource.mockResolvedValueOnce({...saved,status:'rejected'})
    appAt('/timesheets/10')
    expect(await screen.findByRole('heading',{name:'Weekly time entry'})).toBeInTheDocument()
  })
  it.each(['submitted','approved'])('locks an employee %s timesheet',async status=>{
    getResource.mockResolvedValueOnce({...saved,status})
    appAt('/timesheets/10')
    expect(await screen.findByText('This timesheet is read-only.')).toBeInTheDocument()
    expect(screen.queryByRole('button',{name:'Save draft'})).not.toBeInTheDocument()
    expect(screen.queryByRole('button',{name:'Approve'})).not.toBeInTheDocument()
  })
  it('opens an existing or new week for an employee',async()=>{
    const user=userEvent.setup()
    openWeek.mockResolvedValue({id:10})
    appAt('/timesheets')
    await user.click(await screen.findByRole('button',{name:'Open weekly timesheet'}))
    expect(openWeek).toHaveBeenCalledWith(expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/))
    await screen.findByRole('heading',{name:'Weekly time entry'})
  })
})

describe('approval controls',()=>{
  it('rejects blank comments without an API request',async()=>{
    const user=userEvent.setup()
    render(<ApprovalReview sheet={saved} onUpdated={vi.fn()}/>)
    await user.click(screen.getByRole('button',{name:'Reject'}))
    expect(await screen.findByRole('alert')).toHaveTextContent('Rejection requires a comment')
    expect(decideSheet).not.toHaveBeenCalled()
  })
  it('sends a mandatory trimmed rejection reason and updates the view',async()=>{
    const user=userEvent.setup(),updated=vi.fn()
    render(<ApprovalReview sheet={saved} onUpdated={updated}/>)
    await user.type(screen.getByLabelText(/Manager comment/),'  Add work notes  ')
    await user.click(screen.getByRole('button',{name:'Reject'}))
    await waitFor(()=>expect(decideSheet).toHaveBeenCalledWith(10,'reject','Add work notes'))
    expect(updated).toHaveBeenCalledWith(expect.objectContaining({status:'rejected'}),expect.any(String))
  })
  it('allows the manager to approve without a comment',async()=>{
    const user=userEvent.setup()
    getResource.mockResolvedValueOnce({...saved,status:'submitted'})
    appAt('/timesheets/10','manager',3)
    await user.click(await screen.findByRole('button',{name:'Approve'}))
    await waitFor(()=>expect(decideSheet).toHaveBeenCalledWith(10,'approve',''))
    expect(await screen.findByText('Timesheet approved.')).toBeInTheDocument()
    expect(screen.queryByRole('button',{name:'Approve'})).not.toBeInTheDocument()
  })
  it('does not give another manager review controls',async()=>{
    getResource.mockResolvedValueOnce({...saved,status:'submitted'})
    appAt('/timesheets/10','manager',99)
    await screen.findByText('This timesheet is read-only.')
    expect(screen.queryByRole('button',{name:'Approve'})).not.toBeInTheDocument()
  })
  it('renders the manager pending queue with a detail review link',async()=>{
    listResource.mockResolvedValueOnce({items:[{...saved,status:'submitted'}],total:1,page:1,page_size:20})
    appAt('/approvals','manager',3)
    expect(await screen.findByRole('link',{name:'Review'})).toHaveAttribute('href','/timesheets/10')
  })
})

describe('management and reports',()=>{
  it('creates a client through the real request contract',async()=>{
    const user=userEvent.setup(),onSaved=vi.fn()
    render(<CatalogEditor kind="clients" role="admin" path="/clients" onSaved={onSaved} onClose={vi.fn()}/>)
    await user.type(await screen.findByLabelText('Client name'),'Acme')
    await user.click(screen.getByRole('button',{name:'Save'}))
    await waitFor(()=>expect(mutateResource).toHaveBeenCalledWith('post','/clients',{name:'Acme',contact_name:null,contact_email:null,contact_phone:null,notes:null}))
    expect(onSaved).toHaveBeenCalled()
  })
  it('deactivates a client using a minimal soft-deletion update',async()=>{
    const user=userEvent.setup()
    render(<CatalogEditor kind="clients" role="admin" path="/clients" row={{id:8,name:'Acme',is_active:true}} onSaved={vi.fn()} onClose={vi.fn()}/>)
    await user.click(await screen.findByLabelText('Active'))
    await user.click(screen.getByRole('button',{name:'Save'}))
    await waitFor(()=>expect(mutateResource).toHaveBeenCalledWith('patch','/clients/8',{is_active:false}))
  })
  it('manager project edit omits fields that would violate ownership restrictions',async()=>{
    const user=userEvent.setup()
    render(<CatalogEditor kind="projects" role="manager" path="/projects" row={project} onSaved={vi.fn()} onClose={vi.fn()}/>)
    const name=await screen.findByLabelText('Project name')
    expect(screen.queryByLabelText('Project manager')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Client')).not.toBeInTheDocument()
    await user.clear(name);await user.type(name,'Updated portal');await user.click(screen.getByRole('button',{name:'Save'}))
    await waitFor(()=>expect(mutateResource).toHaveBeenCalledWith('patch','/projects/4',{name:'Updated portal'}))
  })
  it('admin can create a project with a manager and billable rate',async()=>{
    const user=userEvent.setup()
    render(<CatalogEditor kind="projects" role="admin" path="/projects" onSaved={vi.fn()} onClose={vi.fn()}/>)
    await user.type(await screen.findByLabelText('Project code'),'P-002')
    await user.type(screen.getByLabelText('Project name'),'Website')
    await user.selectOptions(screen.getByLabelText('Project manager'),'3')
    await user.selectOptions(screen.getByLabelText('Client'),'2')
    await user.click(screen.getByRole('button',{name:'Save'}))
    await waitFor(()=>expect(mutateResource).toHaveBeenCalledWith('post','/projects',expect.objectContaining({name:'Website',manager_id:3,client_id:2,is_billable:true,hourly_rate:'0.00'})))
  })
  it('employee has no project create action',async()=>{
    appAt('/projects')
    await screen.findByText('No matching records.')
    expect(screen.queryByRole('button',{name:'New project'})).not.toBeInTheDocument()
  })
  it('assigns a selected employee by id',async()=>{
    const user=userEvent.setup()
    fetchAll.mockResolvedValueOnce([{id:7,full_name:'Employee Seven',email:'employee7@example.com'}])
    render(<Assignments project={project}/>)
    await screen.findByRole('option',{name:/Employee Seven/})
    expect(fetchAll).toHaveBeenCalledWith('/users',{role:'employee',active:true},expect.any(AbortSignal))
    await user.selectOptions(screen.getByLabelText('Assign employee'),'7')
    await user.click(screen.getByRole('button',{name:'Assign'}))
    await waitFor(()=>expect(mutateResource).toHaveBeenCalledWith('post','/projects/4/assignments',{employee_id:7}))
  })
  it('creates reports from API data and initiates approved CSV export',async()=>{
    const user=userEvent.setup()
    render(<AuthContext.Provider value={auth('admin',9)}><ReportsPage/></AuthContext.Provider>)
    expect(await screen.findByText('Total hours logged')).toBeInTheDocument()
    expect(screen.getByRole('img',{name:'75.0% billable hours'})).toBeInTheDocument()
    await user.click(screen.getByRole('button',{name:'Export approved CSV'}))
    await waitFor(()=>expect(exportReport).toHaveBeenCalledWith(expect.any(String),expect.any(String),expect.any(AbortSignal)))
    expect(await screen.findByRole('status')).toHaveTextContent('download initiated')
  })
  it('disables CSV export when there are no approved sheets',async()=>{
    getReport.mockResolvedValueOnce({...summary,statuses:{...summary.statuses,approved:0}})
    render(<AuthContext.Provider value={auth()}><ReportsPage/></AuthContext.Provider>)
    await screen.findByText('Total hours logged')
    expect(screen.getByRole('button',{name:'Export approved CSV'})).toBeDisabled()
    expect(within(screen.getByRole('heading',{name:'Timesheet reports'}).parentElement).getByText('Your personal time records')).toBeInTheDocument()
  })
})
