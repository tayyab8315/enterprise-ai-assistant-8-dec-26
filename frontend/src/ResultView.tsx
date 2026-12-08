import { useState } from 'react'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { ChartData, Result, Turn } from './types'
import { chartPoints, displayCell, pageRows, statusLabels } from './presentation'

function Table({result}:{result:Result}) {
  const [page,setPage]=useState(0)
  const data=pageRows(result.data_rows,page)
  if (!result.data_columns.length) return null
  return <section className="data-panel">
    <div className="panel-heading"><strong>Query results</strong><span>{result.data_rows.length} returned rows</span></div>
    <div className="table-scroll"><table><thead><tr>{result.data_columns.map((col,i)=><th key={i} scope="col">{col}</th>)}</tr></thead>
      <tbody>{data.rows.map((row,i)=><tr key={i}>{row.map((cell,j)=><td key={j}>{displayCell(cell)}</td>)}</tr>)}</tbody>
    </table></div>
    {!result.data_rows.length && <p className="muted">No records returned.</p>}
    <div className="pagination"><button disabled={data.current===0} onClick={()=>setPage(data.current-1)}>Previous</button>
      <span>Page {data.current+1} of {data.totalPages}</span>
      <button disabled={data.current+1>=data.totalPages} onClick={()=>setPage(data.current+1)}>Next</button></div>
  </section>
}
function Chart({chart}:{chart:ChartData}) {
  const points=chartPoints(chart)
  if (!points.length) return <p className="muted">Chart unavailable.</p>
  const min=Math.min(0,...points.map(p=>p.value)), max=Math.max(0,...points.map(p=>p.value))
  const scale=Math.max(Math.abs(min),Math.abs(max),1)
  const low=min/scale, high=max/scale, range=high-low || 1
  const width=Math.max(560,points.length*56), height=240, base=196, top=16
  const y=(v:number)=>base-(v/scale-low)/range*(base-top)
  const x=(i:number)=>44+(i+.5)*(width-60)/points.length
  const zero=y(0)
  return <section className="data-panel"><div className="panel-heading"><strong>{chart.title}</strong><span>Actual returned data</span></div>
    <div className="table-scroll"><svg role="img" aria-label={chart.title} width={width} height={height} viewBox={'0 0 '+width+' '+height}>
      <line x1="36" x2={width-10} y1={zero} y2={zero} className="axis"/>
      {chart.kind==='line' && <polyline points={points.map((p,i)=>x(i)+','+y(p.value)).join(' ')} fill="none" stroke="var(--accent)" strokeWidth="2.5"/>}
      {points.map((p,i)=><g key={i}>
        <title>{p.label}: {p.raw}</title>
        {chart.kind==='bar'?<rect x={x(i)-14} y={Math.min(zero,y(p.value))} width="28" height={Math.abs(zero-y(p.value))} rx="2" fill="var(--accent)"/>:
          <circle cx={x(i)} cy={y(p.value)} r="4" fill="var(--accent)"/>}
        <text x={x(i)} y={Math.max(12,Math.min(zero,y(p.value))-6)} textAnchor="middle" className="chart-label">{p.raw.length>12?p.raw.slice(0,11)+'…':p.raw}</text>
        <text x={x(i)} y="220" textAnchor="middle" className="chart-label">{p.label.length>8?p.label.slice(0,7)+'…':p.label}</text>
      </g>)}
    </svg></div>
    <details><summary>Exact chart values</summary><div className="table-scroll"><table><thead><tr><th>{chart.x_column}</th><th>{chart.y_column}</th></tr></thead>
      <tbody>{points.map((p,i)=><tr key={i}><td>{p.label}</td><td>{p.raw}</td></tr>)}</tbody></table></div></details>
  </section>
}
export function ResultView({turn}:{turn:Turn}) {
  const r=turn.result
  return <div className="answer" dir="auto">
    <div className="result-meta" dir="ltr"><span className={'status '+r.status}>{statusLabels[r.status] ?? 'Unknown status'}</span><span>{turn.route.replaceAll('_',' ')}</span>{turn.language&&<span>{turn.language}</span>}</div>
    {r.status==='partial'&&<p className="notice">This response may be incomplete. Do not treat it as a full result.</p>}
    {r.answer?<Markdown remarkPlugins={[remarkGfm]} skipHtml components={{
      a:({children})=><span>{children}</span>,
      img:({alt})=><span>{alt || 'Image omitted'}</span>,
      input:()=>null,
    }}>{r.answer}</Markdown>:<p>{statusLabels[r.status] ?? 'No response'}. {r.error_code&&<code>{r.error_code}</code>}</p>}
    {turn.diagnostics&&<details><summary>Execution summary</summary><p>Workflow: {turn.route} · {turn.diagnostics.elapsed_ms} ms · {turn.diagnostics.model_calls} model calls</p><p className="muted small">Request-level summary, not individual node timings.</p></details>}
    <Table result={r}/>
    {!!r.analysis_metrics.length&&<div className="metrics">{r.analysis_metrics.map(([label,value],i)=><div key={i}><span>{label}</span><strong>{value}</strong></div>)}</div>}
    {r.chart&&<Chart chart={r.chart}/>}
    {!!r.evidence_refs.length&&<p className="muted">{r.evidence_refs.length} referenced evidence chunks. Source locations are shown in the answer.</p>}
  </div>
}
