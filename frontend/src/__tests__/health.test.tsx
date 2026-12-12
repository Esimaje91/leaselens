import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, type Readiness } from '../api/client'
import { HealthBanner } from '../components/HealthBanner'

afterEach(() => vi.restoreAllMocks())

const OFF = { status: 'disabled', model: null, detail: null } as const

function ready(llm: Readiness['llm']): Readiness {
  return {
    status: llm.status === 'unavailable' ? 'degraded' : 'ok',
    database: 'ok',
    llm,
    embeddings: OFF,
  }
}

describe('HealthBanner', () => {
  it('says nothing when everything works', async () => {
    const check = vi
      .spyOn(api, 'readiness')
      .mockResolvedValue(ready({ status: 'ok', model: 'm', detail: null }))
    render(<HealthBanner />)
    await vi.waitFor(() => expect(check).toHaveBeenCalled())
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('explains what to do when the local AI is unavailable', async () => {
    vi.spyOn(api, 'readiness').mockResolvedValue(
      ready({
        status: 'unavailable',
        model: 'qwen3.5:9b',
        detail: "The local AI (Ollama) isn't running. Open the Ollama app.",
      }),
    )
    render(<HealthBanner />)
    expect(await screen.findByRole('status')).toHaveTextContent(
      /Open the Ollama app.*reading and searching still work/,
    )
  })

  it('reports when the server cannot be reached', async () => {
    vi.spyOn(api, 'readiness').mockRejectedValue(
      new ApiError(0, 'network_error', 'Cannot reach the LeaseLens server.'),
    )
    render(<HealthBanner />)
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Cannot reach the LeaseLens server.',
    )
  })
})
