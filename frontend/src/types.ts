export type Cell = string | number | boolean | null
export type Status = 'ok' | 'partial' | 'clarification' | 'out_of_scope' | 'access_denied' | 'unavailable' | 'not_implemented' | 'error'
export interface Identity { user_id: string; tenant_id: string; permissions: string[] }
export interface Session { access_token: string; expires_in: number; identity: Identity }
export interface Conversation { conversation_id: string; created_at: string }
export interface SavedTurn { request_id: string; sequence: number; created_at: string; status: Status; historical_content_withheld: boolean }
export interface ChartData { kind: 'bar' | 'line'; title: string; x_column: string; y_column: string; points: [string, string][] }
export interface Result {
  status: Status
  answer: string | null
  data_columns: string[]
  data_rows: Cell[][]
  evidence_refs: string[]
  error_code: string | null
  analysis_metrics: [string, string][]
  chart: ChartData | null
}
export interface Turn { request_id: string; conversation_id: string; route: string; language: string | null; result: Result; diagnostics?: {elapsed_ms:number;model_calls:number} }
export interface Message { id: string; question: string; turn?: Turn; error?: string; exported?: string }
