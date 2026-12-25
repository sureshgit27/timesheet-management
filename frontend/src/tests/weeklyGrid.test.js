import { describe,expect,it } from 'vitest'
import { datePlus, editableSheet, gridPayload, hoursText, isMonday, newRow, reviewableSheet, rowsFromEntries, toHundredths } from '../utils/weeklyGrid'
import { validateReportRange } from '../services/reports'
const week = '2026-12-21'
const row = (project=1,task=2,hours=['7.50']) => ({...newRow(project,task),hours:Array.from({length:7},(_,i)=>hours[i]||'')})
describe('weekly timesheet validation',()=>{
  it.each([['7.5',750],['.25',25],['24.00',2400],['',0],['0',0],['0.01',1],['7.',700]])('parses %s without floating-point drift',(value,cents)=>expect(toHundredths(value)).toBe(cents))
  it.each(['-1','25','24.01','1.001','1e1','NaN','Infinity','abc'])('rejects %s',value=>expect(toHundredths(value)).toBeNull())
  it('groups entries into the same project and task row and preserves daily notes',()=>{
    const rows=rowsFromEntries([
      {project_id:1,task_id:2,project_name:'P',task_name:'T',day_index:0,hours:'7.50',notes:'Monday'},
      {project_id:1,task_id:2,project_name:'P',task_name:'T',day_index:1,hours:'8.00',notes:'Tuesday'},
    ])
    expect(rows).toHaveLength(1);expect(rows[0].notes.slice(0,2)).toEqual(['Monday','Tuesday'])
    expect(gridPayload(rows,week).entries).toEqual([
      {project_id:1,task_id:2,day_index:0,hours:'7.50',notes:'Monday'},
      {project_id:1,task_id:2,day_index:1,hours:'8.00',notes:'Tuesday'},
    ])
  })
  it('aggregates decimal hundredths and allows exactly 24 hours',()=>{
    const result=gridPayload([row(1,2,['12.10']),row(1,3,['11.90'])],week)
    expect(result.errors).toEqual([]);expect(result.totals[0]).toBe(2400);expect(hoursText(result.total)).toBe('24.00')
  })
  it('blocks daily totals above 24 across different rows',()=>{
    expect(gridPayload([row(1,2,['15']),row(1,3,['9.01'])],week).errors).toContain('Monday exceeds 24 hours.')
  })
  it('warns rather than blocks above 40 weekly hours',()=>{
    const result=gridPayload([row(1,2,['8','8','8','8','8.01'])],week)
    expect(result.total).toBe(4001);expect(result.warning).toBe(true);expect(result.errors).toEqual([])
    expect(gridPayload([row(1,2,['8','8','8','8','8'])],week).warning).toBe(false)
  })
  it('rejects duplicate project and task rows',()=>expect(gridPayload([row(),row()],week).errors[0]).toContain('duplicate'))
  it('requires selections for non-empty entries and disallows orphan notes',()=>{
    const a=row('','');a.notes[1]='Notes only'
    const result=gridPayload([a],week)
    expect(result.errors.join(';')).toContain('choose a project and task');expect(result.errors.join(';')).toContain('enter hours for the work note.')
  })
  it('rejects entries for unavailable projects and dates outside project range',()=>{
    expect(gridPayload([row()],week,[]).errors.join(';')).toContain('active assigned')
    expect(gridPayload([row()],week,[{id:1,start_date:'2026-12-22'}]).errors.join(';')).toContain('outside project dates')
  })
  it('omits empty and zero entries, includes the seventh day',()=>{
    const result=gridPayload([row(1,2,['0','','','','','','1.25']),newRow()],week)
    expect(result.entries).toEqual([{project_id:1,task_id:2,day_index:6,hours:'1.25',notes:null}])
  })
  it('validates maximum 500 entries',()=>{
    const rows=Array.from({length:72},(_,i)=>row(1,i+1,Array(7).fill('0.01')))
    expect(gridPayload(rows,week).errors).toContain('A weekly timesheet may contain at most 500 daily entries.')
  })
  it('only lets the owner edit a draft or rejected sheet',()=>{
    const employee={id:1,role:'employee'}
    expect(editableSheet({employee_id:1,status:'draft'},employee)).toBe(true)
    expect(editableSheet({employee_id:1,status:'rejected'},employee)).toBe(true)
    expect(editableSheet({employee_id:1,status:'approved'},employee)).toBe(false)
    expect(editableSheet({employee_id:1,status:'submitted'},employee)).toBe(false)
    expect(editableSheet({employee_id:2,status:'draft'},employee)).toBe(false)
    expect(editableSheet({employee_id:1,status:'draft'},{id:1,role:'admin'})).toBe(false)
  })
  it('only lets the responsible manager review submitted sheets',()=>{
    const sheet={approver_id:3,status:'submitted'}
    expect(reviewableSheet(sheet,{id:3,role:'manager'})).toBe(true)
    expect(reviewableSheet(sheet,{id:4,role:'manager'})).toBe(false)
    expect(reviewableSheet(sheet,{id:3,role:'admin'})).toBe(false)
    expect(reviewableSheet({...sheet,status:'rejected'},{id:3,role:'manager'})).toBe(false)
  })
  it('calculates week boundaries without time-zone drift',()=>{
    expect(isMonday(week)).toBe(true);expect(isMonday('2026-12-22')).toBe(false)
    expect(isMonday('2026-02-30')).toBe(false);expect(datePlus('2026-12-28',6)).toBe('2027-01-03')
  })
  it('validates report ranges without silently rounding dates',()=>{
    expect(validateReportRange(week,week)).toBe('')
    expect(validateReportRange('2026-12-22',week)).toContain('Mondays')
    expect(validateReportRange('2026-12-28',week)).toContain('ordered')
    expect(validateReportRange(week,'2028-01-03')).toContain('53 weeks')
  })
})
