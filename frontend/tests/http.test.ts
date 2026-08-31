import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, request } from '../src/api/http'

describe('API client', () => {
  beforeEach(() => {
    document.head.innerHTML = '<meta name="resume-api-token" content="local-test-token">'
  })

  it('injects both local token and bearer headers', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ data: { ok: true } }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    await expect(request<{ ok: boolean }>('/api/v1/profile')).resolves.toEqual({ ok: true })
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit
    const headers = init.headers as Headers
    expect(headers.get('X-Resume-Token')).toBe('local-test-token')
    expect(headers.get('Authorization')).toBe('Bearer local-test-token')
  })

  it('turns the backend error contract into an actionable ApiError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({
      error: { code: 'REVISION_CONFLICT', message: '内容已发生变化。', action: '刷新后重新应用修改。' },
    }), { status: 409, headers: { 'Content-Type': 'application/json' } })))
    const failure = await request('/api/v1/resumes/r1/blocks/b1').catch((error: unknown) => error)
    expect(failure).toBeInstanceOf(ApiError)
    expect(failure).toMatchObject({
      code: 'REVISION_CONFLICT',
      message: '内容已发生变化。',
      action: '刷新后重新应用修改。',
      status: 409,
    })
  })
})
