import type { Accepted, Audit, AuditCheck, Claim, ClaimDetail, Decision, Graph, History, ReviewAction, ReviewInput, Snapshot, Task, Token, User } from './types.ts'

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public requestId?: string) {
    super(message)
  }
}

export function client(token?: string, onExpired?: () => void) {
  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const headers = new Headers(init.headers)
    if (token) headers.set('Authorization', `Bearer ${token}`)
    const response = await fetch(`/api${path}`, { ...init, headers, cache: 'no-store', credentials: 'omit' })
    if (!response.ok) {
      const body = await response.json().catch(() => null)
      if (token && response.status === 401) onExpired?.()
      throw new ApiError(response.status, body?.error?.code ?? 'request_failed',
        body?.error?.message ?? `Request failed (HTTP ${response.status}).`, body?.error?.request_id)
    }
    return response.status === 204 ? undefined as T : response.json()
  }
  const json = (body: object): RequestInit => ({
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  const claim = (id: string) => `/claims/${encodeURIComponent(id)}`
  const task = (id: string) => `/review/tasks/${encodeURIComponent(id)}`
  return {
    login: (username: string, password: string) => request<Token>('/auth/token', json({ username, password })),
    logout: () => request<void>('/auth/logout', { method: 'POST' }),
    me: () => request<User>('/me'),
    ready: (signal?: AbortSignal) => request<{ status: string }>('/ready', { signal }),
    claims: (signal?: AbortSignal) => request<Claim[]>('/claims?limit=200', { signal }),
    claim: (id: string, signal?: AbortSignal) => request<ClaimDetail>(claim(id), { signal }),
    decision: (id: string, signal?: AbortSignal) => request<Decision>(`${claim(id)}/decision`, { signal }),
    evidence: (id: string, signal?: AbortSignal) => request<Snapshot>(`${claim(id)}/evidence`, { signal }),
    history: (id: string, signal?: AbortSignal) => request<History>(`${claim(id)}/history`, { signal }),
    graph: (id: string, signal?: AbortSignal) => request<Graph>(`${claim(id)}/evidence-graph?format=json`, { signal }),
    audit: (id: string, signal?: AbortSignal) => request<Audit>(`${claim(id)}/audit`, { signal }),
    verify: (signal?: AbortSignal) => request<AuditCheck>('/audit/verify', { signal }),
    tasks: (signal?: AbortSignal) => request<Task[]>('/review/tasks', { signal }),
    claimTask: (t: Task) => request<Task>(`${task(t.task_id)}/claim`, json({ expected_version: t.version })),
    releaseTask: (t: Task, reason: string) => request<Task>(`${task(t.task_id)}/release`, json({ expected_version: t.version, reason })),
    decideTask: (t: Task, input: ReviewInput) => request<ReviewAction>(`${task(t.task_id)}/decision`, json(input)),
    submit: (form: FormData, key: string) => request<Accepted>('/claims', {
      method: 'POST', body: form, headers: { 'Idempotency-Key': key },
    }),
  }
}
export type Api = ReturnType<typeof client>

export async function optional<T>(request: Promise<T>): Promise<T | null> {
  try {
    return await request
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
  }
}
