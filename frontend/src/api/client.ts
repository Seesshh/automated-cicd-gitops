// Fetch wrapper: same-origin by default (Vite proxy in development, nginx in
// containers). Set VITE_API_BASE_URL only if the API lives on another origin.

const BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')
const TOKEN_KEY = 'pipeline-dashboard.admin-token'

export class ApiError extends Error {
  readonly status: number
  readonly detail: string

  constructor(status: number, detail: string) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export function apiUrl(path: string): string {
  return `${BASE}${path}`
}

export function getAdminToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_KEY) ?? ''
  } catch {
    return ''
  }
}

export function setAdminToken(token: string): void {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token)
    else sessionStorage.removeItem(TOKEN_KEY)
  } catch {
    // Storage can be unavailable (private mode); the token then lasts for this call only.
  }
}

async function readError(resp: Response): Promise<ApiError> {
  let detail = `${resp.status} ${resp.statusText}`
  try {
    const body = await resp.json()
    // Backend errors are RFC 9457 problem+json documents.
    if (body && typeof body.detail === 'string') detail = body.detail
  } catch {
    // Not JSON (e.g. the backend is down and the proxy answered); keep the status line.
  }
  if (resp.status === 502 || resp.status === 504) {
    detail = 'The backend is not reachable. Is ./backend.sh running?'
  }
  return new ApiError(resp.status, detail)
}

export async function apiGet<T>(path: string, params?: Record<string, string | number | undefined>): Promise<T> {
  const query = params
    ? '?' +
      new URLSearchParams(
        Object.entries(params)
          .filter(([, v]) => v !== undefined && v !== '')
          .map(([k, v]) => [k, String(v)]),
      ).toString()
    : ''
  let resp: Response
  try {
    resp = await fetch(apiUrl(path + (query === '?' ? '' : query)), { headers: { Accept: 'application/json' } })
  } catch {
    throw new ApiError(0, 'The backend is not reachable. Is ./backend.sh running?')
  }
  if (!resp.ok) throw await readError(resp)
  return (await resp.json()) as T
}

export async function apiSend<T>(method: 'POST' | 'PATCH', path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json', 'Content-Type': 'application/json' }
  const token = getAdminToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let resp: Response
  try {
    resp = await fetch(apiUrl(path), { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new ApiError(0, 'The backend is not reachable. Is ./backend.sh running?')
  }
  if (!resp.ok) throw await readError(resp)
  return (await resp.json()) as T
}
