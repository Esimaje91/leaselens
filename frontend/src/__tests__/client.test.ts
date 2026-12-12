import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api } from '../api/client'

function mockFetch(impl: () => Promise<Response>) {
  vi.stubGlobal('fetch', vi.fn(impl))
}

afterEach(() => vi.unstubAllGlobals())

describe('api client', () => {
  it('returns parsed JSON on success', async () => {
    mockFetch(async () => Response.json({ items: [], total: 0, limit: 100, offset: 0 }))
    await expect(api.listDocuments()).resolves.toMatchObject({ total: 0 })
    expect(fetch).toHaveBeenCalledWith('/api/v1/documents?limit=100', undefined)
  })

  it("turns the backend's error shape into an ApiError with its code and message", async () => {
    mockFetch(async () =>
      Response.json(
        { error: { code: 'not_a_pdf', message: 'The file is not a PDF.' } },
        { status: 415 },
      ),
    )
    const error = await api.getDocument('x').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 415,
      code: 'not_a_pdf',
      message: 'The file is not a PDF.',
    })
  })

  it('explains when the server cannot be reached', async () => {
    mockFetch(async () => {
      throw new TypeError('Failed to fetch')
    })
    await expect(api.listDocuments()).rejects.toMatchObject({
      code: 'network_error',
      message: expect.stringContaining('Cannot reach the LeaseLens server'),
    })
  })

  it('handles empty 204 responses', async () => {
    mockFetch(async () => new Response(null, { status: 204 }))
    await expect(api.deleteDocument('x')).resolves.toBeUndefined()
  })

  it('handles non-JSON error pages', async () => {
    mockFetch(async () => new Response('<html>Bad gateway</html>', { status: 502 }))
    await expect(api.listDocuments()).rejects.toMatchObject({ status: 502, code: 'http_error' })
  })
})
