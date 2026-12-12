import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, serverSentEvents } from '../api/client'

function mockFetch(impl: () => Promise<Response>) {
  vi.stubGlobal('fetch', vi.fn(impl))
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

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

describe('serverSentEvents', () => {
  function body(...chunks: string[]): ReadableStream<Uint8Array> {
    const encoder = new TextEncoder()
    return new ReadableStream({
      start(controller) {
        for (const c of chunks) controller.enqueue(encoder.encode(c))
        controller.close()
      },
    })
  }

  it('parses events split anywhere across network chunks', async () => {
    const events = []
    for await (const e of serverSentEvents(
      body(
        'event: stage\nda',
        'ta: {"pages":3}\n\nevent: status\ndata: {"status":"an',
        'swered"}\n\n',
      ),
    )) {
      events.push(e)
    }
    expect(events).toEqual([
      { name: 'stage', data: { pages: 3 } },
      { name: 'status', data: { status: 'answered' } },
    ])
  })

  it('resolves askStream with the saved entry and reports events; errors reject', async () => {
    const done = { id: 'q1', question: 'Q?' }
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        body(
          'event: status\ndata: {"status":"answered"}\n\n',
          `event: done\ndata: ${JSON.stringify(done)}\n\n`,
        ),
        { status: 200 },
      ),
    )
    const seen: unknown[] = []
    await expect(api.askStream('doc-1', 'Q?', (e) => seen.push(e))).resolves.toEqual(done)
    expect(seen).toEqual([{ type: 'status', status: 'answered' }])

    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        body('event: error\ndata: {"code":"llm_bad_output","message":"Bad reply."}\n\n'),
      ),
    )
    await expect(api.askStream('doc-1', 'Q?', () => {})).rejects.toMatchObject({
      code: 'llm_bad_output',
      message: 'Bad reply.',
    })
  })
})
