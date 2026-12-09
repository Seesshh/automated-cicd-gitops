import { describe, expect, it, vi } from 'vitest'
import { ApiError, apiGet, apiSend, setAdminToken } from './client'
import { mockApi } from '../test/utils'

describe('api client', () => {
  it('surfaces problem+json details', async () => {
    mockApi({ '/api/v1/runs/9': () => ({ status: 404, body: { title: 'Not Found', detail: 'Run 9 not found' } }) })
    await expect(apiGet('/api/v1/runs/9')).rejects.toMatchObject({ status: 404, detail: 'Run 9 not found' })
  })

  it('explains an unreachable backend', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    const err = await apiGet('/api/v1/runs').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect((err as ApiError).detail).toMatch(/backend.sh/)
  })

  it('drops empty query parameters', async () => {
    const { calls } = mockApi({ '/api/v1/runs': { items: [] } })
    await apiGet('/api/v1/runs', { source: undefined, page: 2, status: '' })
    expect(calls[0]!.url.search).toBe('?page=2')
  })

  it('sends the admin token on mutations when set', async () => {
    const { calls } = mockApi({ '/api/v1/github/sync': { status: 'accepted', detail: 'ok', run_id: null } })
    setAdminToken('s3cret')
    await apiSend('POST', '/api/v1/github/sync')
    expect((calls[0]!.init!.headers as Record<string, string>).Authorization).toBe('Bearer s3cret')
    setAdminToken('')
  })
})
