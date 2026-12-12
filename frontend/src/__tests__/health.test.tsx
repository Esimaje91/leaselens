import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, type Readiness } from '../api/client'
import { HealthBanner } from '../components/HealthBanner'
import { HealthProvider } from '../lib/health'

const banner = () =>
  render(
    <HealthProvider>
      <HealthBanner />
    </HealthProvider>,
  )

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
    banner()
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
    banner()
    expect(await screen.findByRole('status')).toHaveTextContent(
      /The local AI isn’t running.*still read the lease/,
    )
    await userEvent.click(screen.getByRole('button', { name: 'How to start it' }))
    expect(screen.getByText(/Open the Ollama app/)).toBeInTheDocument()
  })

  it('checks again on request', async () => {
    const check = vi
      .spyOn(api, 'readiness')
      .mockResolvedValue(
        ready({ status: 'unavailable', model: 'm', detail: 'Open the Ollama app.' }),
      )
    banner()
    await screen.findByRole('status')
    check.mockResolvedValue(ready({ status: 'ok', model: 'm', detail: null }))

    await userEvent.click(screen.getByRole('button', { name: 'Check again' }))

    await vi.waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument())
  })

  it('reports when the server cannot be reached', async () => {
    vi.spyOn(api, 'readiness').mockRejectedValue(
      new ApiError(0, 'network_error', 'Cannot reach the LeaseLens server.'),
    )
    banner()
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Cannot reach the LeaseLens server.',
    )
  })
})
