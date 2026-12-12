import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, type Analysis, type Answer, type KeyTerm } from '../api/client'
import { AnswerView } from '../components/AnswerView'
import { AskPanel } from '../components/AskPanel'
import { KeyTermCard, POLL_MS, SummaryPanel } from '../components/SummaryPanel'

afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

const CITE = {
  sentence_id: '2.3',
  text: 'The Tenant may keep one cat\nwith written permission.',
  chunk_index: 4,
  section_number: '13',
  section_title: 'PETS',
  page_start: 2,
  start_offset: 10,
  page_end: 2,
  end_offset: 60,
}

function answer(overrides: Partial<Answer> = {}): Answer {
  return {
    document_id: 'doc-1',
    status: 'answered',
    grounded: true,
    statements: [
      {
        text: 'Pets need written permission.',
        kind: 'lease_says',
        verified: true,
        citations: [CITE],
      },
      {
        text: 'Ask the landlord before you move in.',
        kind: 'explanation',
        verified: true,
        citations: [],
      },
    ],
    notices: [],
    model: 'qwen3.5:9b',
    prompt_version: 'qa-v1',
    context: 'whole_lease',
    retrievers: [],
    usage: { prompt_tokens: 100, output_tokens: 20, duration_ms: 900 },
    disclaimer: 'not legal advice',
    ...overrides,
  }
}

describe('AnswerView', () => {
  it('keeps what the lease says apart from the explanation, and quotes the lease', async () => {
    const onShow = vi.fn()
    render(<AnswerView answer={answer()} onShow={onShow} />)

    expect(screen.getByText('The lease answers this.')).toBeInTheDocument()
    const leaseSays = screen.getByRole('region', { name: 'What the lease says' })
    expect(within(leaseSays).getByText('Pets need written permission.')).toHaveClass('font-lease')
    const explanation = screen.getByRole('region', { name: 'Explanation' })
    expect(explanation).toHaveTextContent('LeaseLens: Ask the landlord before you move in.')

    const quote = screen.getByRole('button', { name: 'Show in the lease: Clause 13, page 2' })
    expect(quote).toHaveTextContent('The Tenant may keep one cat with written permission.')
    await userEvent.click(quote)
    expect(onShow).toHaveBeenCalledWith(CITE)
  })

  it('never shows an unverified claim as what the lease says', () => {
    const unverified = answer({
      grounded: false,
      statements: [{ text: 'Rent is $9.', kind: 'lease_says', verified: false, citations: [] }],
      notices: ['1 statement(s) about the lease had no valid citation and are marked unverified.'],
    })
    render(<AnswerView answer={unverified} onShow={vi.fn()} />)

    const claim = screen.getByText(/Couldn’t verify against the lease/).closest('p')
    expect(claim).toHaveTextContent('Couldn’t verify against the lease: Rent is $9.')
    expect(claim).not.toHaveClass('font-lease') // not dressed as the lease's own words
    expect(screen.getByText(/no valid citation/)).toBeInTheDocument()
  })

  it('says plainly when the lease does not address the question', () => {
    render(
      <AnswerView
        answer={answer({
          status: 'not_in_lease',
          grounded: false,
          statements: [
            { text: 'Nothing on pools.', kind: 'explanation', verified: true, citations: [] },
          ],
        })}
        onShow={vi.fn()}
      />,
    )
    expect(screen.getByText('The lease doesn’t address this.')).toBeInTheDocument()
  })
})

describe('AskPanel', () => {
  it('asks a question and shows the answer under it', async () => {
    const ask = vi.spyOn(api, 'ask').mockResolvedValue(answer())
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)

    await userEvent.type(screen.getByLabelText('Your question'), 'Can I have a cat?')
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }))

    expect(ask).toHaveBeenCalledWith('doc-1', 'Can I have a cat?')
    expect(await screen.findByRole('heading', { name: 'Can I have a cat?' })).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveValue('')
  })

  it('offers example questions and shows errors from the server', async () => {
    vi.spyOn(api, 'ask').mockRejectedValue(
      new ApiError(
        503,
        'llm_unavailable',
        'Cannot reach the local Ollama server. Start the Ollama app.',
      ),
    )
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)

    await userEvent.click(screen.getByRole('button', { name: 'Can I have a pet?' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Start the Ollama app')
  })
})

const TERM: KeyTerm = {
  key: 'rent',
  label: 'Rent',
  status: 'blank_in_form',
  summary: 'The rent amount is left blank.',
  citations: [CITE],
  notices: ['The summary contains figures not found in the cited lease text: 900.'],
}

function analysis(status: Analysis['status'], terms: KeyTerm[] = []): Analysis {
  return {
    document_id: 'doc-1',
    status,
    model: 'qwen3.5:9b',
    prompt_version: 'analysis-v2',
    started_at: '2026-12-12T10:00:00Z',
    completed_at: status === 'running' ? null : '2026-12-12T10:03:00Z',
    error: status === 'failed' ? 'The local model did not answer in time.' : null,
    result:
      status === 'complete'
        ? {
            key_terms: terms,
            flags: [],
            notices: [],
            usage: { llm_calls: 2, prompt_tokens: 1, output_tokens: 1, seconds: 180 },
          }
        : null,
    disclaimer: 'not legal advice',
  }
}

describe('KeyTermCard', () => {
  it('shows the status in words, the summary, its sources and any warning', () => {
    render(
      <ol>
        <KeyTermCard term={TERM} onShow={vi.fn()} />
      </ol>,
    )
    expect(screen.getByRole('heading', { name: 'Rent' })).toBeInTheDocument()
    expect(screen.getByText('Left blank in the form')).toBeInTheDocument()
    expect(screen.getByText('The sentence it comes from')).toBeInTheDocument()
    expect(screen.getByText(/Check this: .*900/)).toBeInTheDocument()
  })
})

describe('SummaryPanel', () => {
  it('starts an analysis, polls while it runs, then shows the key terms', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const get = vi
      .spyOn(api, 'getAnalysis')
      .mockRejectedValueOnce(new ApiError(404, 'analysis_not_found', 'Not analysed.'))
      .mockResolvedValueOnce(analysis('complete', [TERM]))
    const start = vi.spyOn(api, 'startAnalysis').mockResolvedValue(analysis('running'))
    render(<SummaryPanel documentId="doc-1" onShow={vi.fn()} />)

    await userEvent.click(await screen.findByRole('button', { name: 'Summarise this lease' }))
    expect(start).toHaveBeenCalledWith('doc-1', false)
    expect(await screen.findByText('Reading the lease…')).toBeInTheDocument()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS)
    })

    expect(await screen.findByRole('heading', { name: 'Rent' })).toBeInTheDocument()
    expect(get).toHaveBeenCalledTimes(2)
    expect(screen.getByText(/Summarised by qwen3.5:9b/)).toBeInTheDocument()
  })

  it('explains a failed analysis and offers to try again', async () => {
    vi.spyOn(api, 'getAnalysis').mockResolvedValue(analysis('failed'))
    const start = vi.spyOn(api, 'startAnalysis').mockResolvedValue(analysis('running'))
    render(<SummaryPanel documentId="doc-1" onShow={vi.fn()} />)

    expect(await screen.findByRole('alert')).toHaveTextContent('did not answer in time')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(start).toHaveBeenCalled()
  })
})
