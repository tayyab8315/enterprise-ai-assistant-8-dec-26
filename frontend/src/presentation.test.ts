import {describe,it,expect} from 'vitest'
import {pageRows,displayCell,chartPoints} from './presentation'
import {errorMessage} from './api'

describe('result presentation',()=>{
  it('paginates without dropping rows',()=>{
    const rows=Array.from({length:23},(_,i)=>i)
    expect(pageRows(rows,99)).toEqual({rows:[20,21,22],current:2,totalPages:3})
    expect(pageRows([],0).totalPages).toBe(1)
  })
  it('preserves zero, null and whitespace',()=>{
    expect(displayCell(0)).toBe('0')
    expect(displayCell(null)).toBe('NULL')
    expect(displayCell('  A  ')).toBe('  A  ')
  })
  it('keeps exact chart labels and refuses nonfinite values',()=>{
    const chart={kind:'bar' as const,title:'T',x_column:'x',y_column:'y',points:[['A','0.100000000000000001']] as [string,string][]}
    expect(chartPoints(chart)[0].raw).toBe('0.100000000000000001')
    expect(chartPoints({...chart,points:[['A','Infinity']]})).toEqual([])
  })
  it('distinguishes authentication and conflicts',()=>{
    expect(errorMessage(401)).not.toBe(errorMessage(403))
    expect(errorMessage(409)).toContain('conflict')
  })
})
