import type { Conversation, SavedTurn, Session, Turn } from './types'

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}
export function errorMessage(status: number): string {
  if (status === 401) return 'Session expired or credentials are invalid.'
  if (status === 403) return 'Access denied by the server.'
  if (status === 404) return 'Chat API unavailable. Check the server configuration.'
  if (status === 409) return 'Request conflict or no exportable results. Check the conversation before retrying.'
  if (status === 422) return 'Invalid request. Check your input.'
  if (status === 429) return 'Too many requests. Try again later.'
  if (status >= 500) return 'Service unavailable. Check the server or contact your administrator.'
  return 'Request failed.'
}
async function request(path: string, token?: string, body?: unknown, signal?: AbortSignal) {
  const headers: Record<string,string> = { Accept: 'application/json, text/csv' }
  if (token) headers.Authorization = 'Bearer ' + token
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  const response = await fetch('/api' + path, {
    method: body === undefined ? 'GET' : 'POST', headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store', credentials: 'same-origin', redirect: 'error', signal,
  })
  if (!response.ok) throw new ApiError(response.status, errorMessage(response.status))
  return response
}
async function json<T>(path: string, token?: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  return (await request(path, token, body, signal)).json() as Promise<T>
}
export const api = {
  login: (username: string, password: string, signal?: AbortSignal) =>
    json<Session>('/auth/login', undefined, {username, password}, signal),
  logout: (token: string) => request('/auth/logout', token, {}),
  conversations: (token: string, signal?: AbortSignal) =>
    json<{conversations: Conversation[]}>('/chat/conversations', token, undefined, signal),
  create: (token: string, signal?: AbortSignal) =>
    json<{conversation_id: string}>('/chat/conversations', token, {}, signal),
  history: (token: string, id: string, signal?: AbortSignal) =>
    json<{turns: SavedTurn[]}>('/chat/conversations/' + encodeURIComponent(id) + '/turns', token, undefined, signal),
  ask: (token: string, id: string, requestId: string, text: string, signal?: AbortSignal) =>
    json<Turn>('/chat/conversations/' + encodeURIComponent(id) + '/turns', token,
      {request_id: requestId, text, response_format: 'json'}, signal),
  export: async (token: string, id: string, requestId: string, text: string, signal?: AbortSignal) => {
    const response = await request('/chat/conversations/' + encodeURIComponent(id) + '/turns', token,
      {request_id: requestId, text, response_format: 'csv'}, signal)
    if (!(response.headers.get('content-type') || '').startsWith('text/csv')) throw new Error('Invalid export response.')
    return {blob: await response.blob(), status: response.headers.get('x-result-status') || 'unknown'}
  },
}
export function describeError(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Could not complete the request. Check your connection.'
}

export function adminRequest<T=unknown>(path:string,token:string,body?:unknown,signal?:AbortSignal){return json<T>('/admin'+path,token,body,signal)}
