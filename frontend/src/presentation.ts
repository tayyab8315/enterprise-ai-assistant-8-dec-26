import type { Cell, ChartData, Status } from './types'
export const statusLabels: Record<Status,string> = {
  ok:'Response ready', partial:'Partial response', clarification:'Clarification needed',
  out_of_scope:'Outside scope', access_denied:'Access denied', unavailable:'Information unavailable',
  not_implemented:'Capability unavailable', error:'Request failed',
}
export function pageRows<T>(rows: readonly T[], page: number, size = 10) {
  const safeSize = Math.max(1, Math.floor(size))
  const totalPages = Math.max(1, Math.ceil(rows.length / safeSize))
  const current = Math.max(0, Math.min(totalPages-1, Math.floor(page)))
  return {rows: rows.slice(current*safeSize, (current+1)*safeSize), current, totalPages}
}
export function displayCell(value: Cell): string { return value === null ? 'NULL' : String(value) }
export function chartPoints(chart: ChartData) {
  if (!['bar','line'].includes(chart.kind) || !Array.isArray(chart.points) || chart.points.length > 100) return []
  const points = chart.points.map(([label, raw]) => ({label, raw, value:Number(raw)}))
  return points.every(p=>typeof p.label==='string' && typeof p.raw==='string' && p.raw.trim()!=='' && Number.isFinite(p.value)) ? points : []
}
