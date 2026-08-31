import type { ApiErrorShape } from '../types/workspace'

interface ApiEnvelope<T> {
  data: T
}

interface ErrorEnvelope {
  error?: Partial<ApiErrorShape>
  detail?: string | Array<{ msg?: string }>
}

export class ApiError extends Error {
  readonly code: string
  readonly action?: string
  readonly status: number

  constructor(error: ApiErrorShape, status = 0) {
    super(error.message)
    this.name = 'ApiError'
    this.code = error.code
    this.action = error.action
    this.status = status
  }
}

function injectedToken(): string {
  const fromMeta = document.querySelector<HTMLMetaElement>('meta[name="resume-api-token"]')?.content.trim() ?? ''
  if (fromMeta && !fromMeta.includes('{{')) return fromMeta
  return import.meta.env.VITE_API_TOKEN?.trim() ?? ''
}

function errorMessage(payload: ErrorEnvelope, status: number): ApiErrorShape {
  const nested = payload.error
  if (nested?.message) {
    return {
      code: nested.code ?? `HTTP_${status}`,
      message: nested.message,
      action: nested.action,
    }
  }
  if (typeof payload.detail === 'string') {
    return { code: `HTTP_${status}`, message: payload.detail, action: '请检查输入后重试。' }
  }
  if (Array.isArray(payload.detail)) {
    const details = payload.detail.map((item) => item.msg).filter(Boolean).join('；')
    if (details) return { code: 'VALIDATION_ERROR', message: details, action: '请修正标记字段后重试。' }
  }
  return { code: `HTTP_${status}`, message: '请求失败。', action: '请稍后重试；若问题持续，请检查本地服务。' }
}

function unwrap<T>(payload: T | ApiEnvelope<T>): T {
  if (payload && typeof payload === 'object' && 'data' in payload) {
    return (payload as ApiEnvelope<T>).data
  }
  return payload as T
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set('Accept', 'application/json')
  const token = injectedToken()
  if (token) {
    headers.set('X-Resume-Token', token)
    headers.set('Authorization', `Bearer ${token}`)
  }
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')

  let response: Response
  try {
    response = await fetch(path, { ...init, headers })
  } catch {
    throw new ApiError({
      code: 'NETWORK_ERROR',
      message: '无法连接本地简历服务。',
      action: '请确认后端已启动，然后刷新页面。',
    })
  }

  if (response.status === 204) return undefined as T
  const payload = (await response.json().catch(() => ({}))) as T | ApiEnvelope<T> | ErrorEnvelope
  if (!response.ok) throw new ApiError(errorMessage(payload as ErrorEnvelope, response.status), response.status)
  return unwrap(payload as T | ApiEnvelope<T>)
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body?: unknown) => request<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  }),
  put: <T>(path: string, body?: unknown) => request<T>(path, {
    method: 'PUT',
    body: body === undefined ? undefined : JSON.stringify(body),
  }),
  patch: <T>(path: string, body?: unknown) => request<T>(path, {
    method: 'PATCH',
    body: body === undefined ? undefined : JSON.stringify(body),
  }),
  delete: <T>(path: string) => request<T>(path, { method: 'DELETE' }),
}

export function describeError(error: unknown): string {
  if (error instanceof ApiError) return [error.message, error.action].filter(Boolean).join(' ')
  if (error instanceof Error) return error.message
  return '发生未知错误，请重试。'
}

