import { beforeEach, describe, expect, it, vi } from 'vitest'
import api from '../services/api'
import { listResource } from '../services/resources'
import { decideSheet, fetchAll, mutateResource, openWeek, saveEntries, submitSheet } from '../services/workflows'
vi.mock('../services/api',()=>({default:{request:vi.fn()}}))
vi.mock('../services/resources',()=>({listResource:vi.fn()}))
beforeEach(()=>{vi.resetAllMocks();api.request.mockResolvedValue({data:{id:5}})})
describe('real workflow request shapes',()=>{
  it('continues paginated lookups rather than silently truncating',async()=>{
    listResource.mockResolvedValueOnce({total:2,items:[{id:1}]}).mockResolvedValueOnce({total:2,items:[{id:2}]})
    const signal=new AbortController().signal
    expect(await fetchAll('/projects',{status:'active'},signal)).toEqual([{id:1},{id:2}])
    expect(listResource).toHaveBeenNthCalledWith(2,'/projects',{status:'active',page:2,page_size:100},signal)
  })
  it('returns an existing week without creating a duplicate',async()=>{
    listResource.mockResolvedValueOnce({items:[{id:5}]})
    expect(await openWeek('2026-12-21')).toEqual({id:5})
    expect(api.request).not.toHaveBeenCalled()
  })
  it('creates a new Monday week when no existing sheet exists',async()=>{
    listResource.mockResolvedValueOnce({items:[]})
    expect(await openWeek('2026-12-21')).toEqual({id:5})
    expect(api.request).toHaveBeenCalledWith(expect.objectContaining({method:'post',url:'/timesheets',data:{week_start:'2026-12-21'}}))
  })
  it('recovers a concurrent duplicate creation using a fresh query',async()=>{
    listResource.mockResolvedValueOnce({items:[]}).mockResolvedValueOnce({items:[{id:99}]})
    api.request.mockRejectedValueOnce({response:{status:409}})
    expect(await openWeek('2026-12-21')).toEqual({id:99})
    expect(api.request).toHaveBeenCalledTimes(1)
  })
  it('does not swallow unexpected creation failures',async()=>{
    listResource.mockResolvedValueOnce({items:[]})
    const error={response:{status:500}}
    api.request.mockRejectedValueOnce(error)
    await expect(openWeek('2026-12-21')).rejects.toBe(error)
  })
  it('replaces all daily entries in a single PUT',async()=>{
    const entry={project_id:1,task_id:2,day_index:0,hours:'7.50',notes:null}
    await saveEntries(5,[entry])
    expect(api.request).toHaveBeenCalledWith(expect.objectContaining({method:'put',url:'/timesheets/5/entries',data:{entries:[entry]}}))
  })
  it('uses the submission endpoint',async()=>{
    await submitSheet(5)
    expect(api.request).toHaveBeenCalledWith(expect.objectContaining({method:'post',url:'/timesheets/5/submit'}))
  })
  it('uses correct approval and rejection routes',async()=>{
    await decideSheet(5,'approve','')
    await decideSheet(5,'reject','Correct notes')
    expect(api.request).toHaveBeenNthCalledWith(1,expect.objectContaining({method:'post',url:'/approvals/5/approve',data:{comment:null}}))
    expect(api.request).toHaveBeenNthCalledWith(2,expect.objectContaining({method:'post',url:'/approvals/5/reject',data:{comment:'Correct notes'}}))
  })
  it('sends assignment deactivation as a DELETE',async()=>{
    await mutateResource('delete','/projects/1/assignments/2')
    expect(api.request).toHaveBeenCalledWith(expect.objectContaining({method:'delete',url:'/projects/1/assignments/2'}))
  })
})
