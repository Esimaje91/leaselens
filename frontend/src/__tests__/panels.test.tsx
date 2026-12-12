import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  ApiError,
  api,
  type Analysis,
  type Answer,
  type AnswerEvent,
  type KeyTerm,
  type ReviewFlag,
  type SavedQuestion,
} from '../api/client'
import { AnswerView } from '../components/AnswerView'
import { AskPanel } from '../components/AskPanel'
import { FlagCard, KeyTermCard, POLL_MS, SummaryPanel } from '../components/SummaryPanel'
import { answerAsText } from '../lib/answers'
import { HealthProvider } from '../lib/health'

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
  it('keeps what the lease says apart from the explanation, with numbered sources', async () => {
    const onShow = vi.fn()
    render(<AnswerView answer={answer()} onShow={onShow} />)

    expect(screen.getByText('The lease answers this.')).toBeInTheDocument()
    const leaseSays = screen.getByText(/Pets need written permission\./).closest('p')
    expect(leaseSays).toHaveClass('font-lease')
    expect(leaseSays).toHaveTextContent('The lease says: Pets need written permission.1')
    expect(screen.getByText(/Ask the landlord/).closest('p')).toHaveTextContent(
      'LeaseLens: Ask the landlord before you move in.',
    )

    const chip = screen.getByRole('button', {
      name: 'Source 1: Clause 13, page 2. Show in the lease',
    })
    await userEvent.hover(chip)
    expect(screen.getByRole('tooltip')).toHaveTextContent(
      'The Tenant may keep one cat with written permission.',
    )
    await userEvent.click(chip)
    expect(onShow).toHaveBeenCalledWith(
      CITE,
      'Highlighted from your answer: source 1, clause 13, page 2',
    )

    await userEvent.click(screen.getByText(/Sources \(1\)/))
    const quote = screen.getByRole('button', { name: 'Show in the lease: Clause 13, page 2' })
    expect(quote).toHaveTextContent('The Tenant may keep one cat with written permission.')
  })

  it('numbers each cited sentence once, in order of first citation', () => {
    const other = { ...CITE, sentence_id: '4.1', section_number: '4' }
    render(
      <AnswerView
        answer={answer({
          statements: [
            { text: 'A.', kind: 'lease_says', verified: true, citations: [CITE, other] },
            { text: 'B.', kind: 'lease_says', verified: true, citations: [other] },
          ],
        })}
        onShow={vi.fn()}
      />,
    )
    const names = screen
      .getAllByRole('button', { name: /^Source/ })
      .map((b) => b.getAttribute('aria-label')?.slice(0, 8))
    expect(names).toEqual(['Source 1', 'Source 2', 'Source 2'])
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

describe('answerAsText', () => {
  it('copies the answer with its quotes and the disclaimer', () => {
    expect(answerAsText('Can I have a cat?', answer())).toBe(
      [
        'Can I have a cat?',
        '',
        'The lease answers this.',
        'Pets need written permission. [1]',
        'LeaseLens: Ask the landlord before you move in.',
        '',
        'Sources:',
        '[1] “The Tenant may keep one cat with written permission.” (Clause 13, page 2)',
        '',
        'not legal advice',
      ].join('\n'),
    )
  })
})

const NO_HISTORY = { document_id: 'doc-1', items: [] }

function saved(overrides: Partial<SavedQuestion> = {}): SavedQuestion {
  return {
    id: 'q1',
    question: 'Earlier question?',
    answer: answer(),
    asked_at: '2026-12-12T10:00:00Z',
    feedback: null,
    feedback_note: null,
    ...overrides,
  }
}

/** A fake askStream: sends the events, then resolves when `finish` is called. */
function scriptedStream() {
  let finish: (value: SavedQuestion) => void = () => {}
  let send: (e: AnswerEvent) => void = () => {}
  let signal: AbortSignal | undefined
  const spy = vi.spyOn(api, 'askStream').mockImplementation((_id, _question, onEvent, abort) => {
    send = onEvent
    signal = abort
    return new Promise((resolve, reject) => {
      finish = resolve
      abort?.addEventListener('abort', () =>
        reject(new DOMException('The user aborted a request.', 'AbortError')),
      )
    })
  })
  return {
    spy,
    send: (e: AnswerEvent) => act(() => send(e)),
    finish: (value: SavedQuestion) => act(async () => finish(value)),
    aborted: () => signal?.aborted,
  }
}

const STATEMENT = answer().statements[0]!

describe('AskPanel', () => {
  it('shows saved questions when it opens, and can clear them', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue({
      document_id: 'doc-1',
      items: [saved()],
    })
    const clear = vi.spyOn(api, 'clearQuestionHistory').mockResolvedValue(undefined)
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)

    expect(await screen.findByText(/Earlier conversation/)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Earlier question?' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show' }))
    expect(screen.getByRole('heading', { name: 'Earlier question?' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear saved questions' }))

    expect(clear).toHaveBeenCalledWith('doc-1')
    expect(screen.queryByRole('heading', { name: 'Earlier question?' })).not.toBeInTheDocument()
  })

  it('streams the answer statement by statement, then offers the actions', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue(NO_HISTORY)
    const stream = scriptedStream()
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)

    await userEvent.type(screen.getByLabelText('Your question'), 'Can I have a cat?{Enter}')

    expect(stream.spy.mock.calls[0]?.slice(0, 2)).toEqual(['doc-1', 'Can I have a cat?'])
    expect(screen.getByRole('heading', { name: 'Can I have a cat?' })).toBeInTheDocument()
    expect(screen.getByLabelText('Your question')).toHaveValue('')
    stream.send({ type: 'stage', stage: 'reading', pages: 14, context: 'whole_lease' })
    expect(screen.getByText('Reading the 14-page lease…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Stop/ })).toBeInTheDocument()

    stream.send({ type: 'status', status: 'answered' })
    stream.send({ type: 'statement', statement: STATEMENT })
    expect(screen.getByText('The lease answers this.')).toBeInTheDocument()
    expect(screen.getByText(/Pets need written permission/)).toBeInTheDocument()
    expect(screen.getByText('Checking the next sentence…')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Copy' })).not.toBeInTheDocument()

    await stream.finish(saved({ question: 'Can I have a cat?' }))
    expect(screen.getByText(/Ask the landlord/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Copy' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '↑ Ask' })).toBeInTheDocument()
  })

  it('stops an answer being written, and says it was not saved', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue(NO_HISTORY)
    const stream = scriptedStream()
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)
    await userEvent.type(screen.getByLabelText('Your question'), 'Pets?{Enter}')
    stream.send({ type: 'statement', statement: STATEMENT })

    await userEvent.click(screen.getByRole('button', { name: /Stop/ }))

    expect(stream.aborted()).toBe(true)
    expect(await screen.findByText('You stopped this answer.')).toBeInTheDocument()
    expect(screen.getByText(/Pets need written permission/)).toBeInTheDocument() // what arrived stays
  })

  it('Shift+Enter starts a new line instead of asking', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue(NO_HISTORY)
    const stream = scriptedStream()
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)

    await userEvent.type(
      screen.getByLabelText('Your question'),
      'Line one{Shift>}{Enter}{/Shift}two',
    )

    expect(stream.spy).not.toHaveBeenCalled()
    expect(screen.getByLabelText('Your question')).toHaveValue('Line one\ntwo')
  })

  it('rates an answer and keeps a note on a thumbs-down', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue({ document_id: 'doc-1', items: [saved()] })
    const rate = vi
      .spyOn(api, 'rateAnswer')
      .mockImplementation(async (_d, _q, feedback, note) =>
        saved({ feedback, feedback_note: note ?? null }),
      )
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)

    await userEvent.click(await screen.findByRole('button', { name: 'Show' }))
    await userEvent.click(screen.getByRole('button', { name: 'Not helpful' }))
    expect(rate).toHaveBeenLastCalledWith('doc-1', 'q1', 'down', undefined)
    expect(screen.getByRole('button', { name: 'Not helpful' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await userEvent.type(screen.getByLabelText('What was wrong? Optional'), 'Wrong clause')
    await userEvent.click(screen.getByRole('button', { name: 'Send note' }))

    expect(rate).toHaveBeenLastCalledWith('doc-1', 'q1', 'down', 'Wrong clause')
  })

  it('sends this conversation as context for a follow-up, never older history', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue({ document_id: 'doc-1', items: [saved()] })
    const stream = scriptedStream()
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)
    await screen.findByText(/Earlier conversation/)

    await userEvent.type(screen.getByLabelText('Your question'), 'Can I have a cat?{Enter}')
    expect(stream.spy.mock.calls[0]?.[4]).toEqual([]) // saved history is not context
    await stream.finish(saved({ id: 'q2', question: 'Can I have a cat?' }))

    await userEvent.type(screen.getByLabelText('Your question'), 'Is there a fee?{Enter}')
    expect(stream.spy.mock.calls[1]?.[4]).toEqual([
      {
        question: 'Can I have a cat?',
        answer: 'Pets need written permission. Ask the landlord before you move in.',
      },
    ])
    stream.send({ type: 'stage', stage: 'understanding' })
    expect(screen.getByText('Working out what your follow-up refers to…')).toBeInTheDocument()
    stream.send({ type: 'rewritten', question: 'Is there a fee for having a cat?' })
    expect(screen.getByText(/Answered as: “Is there a fee for having a cat\?”/)).toBeInTheDocument()
    await stream.finish(saved({ id: 'q3', question: 'Is there a fee?' }))

    await userEvent.click(screen.getByRole('button', { name: '+ New conversation' }))
    await userEvent.type(screen.getByLabelText('Your question'), 'Who fixes the boiler?{Enter}')
    expect(stream.spy.mock.calls[2]?.[4]).toEqual([])
  })

  it('asks again as a new entry, and offers examples and shows errors', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue(NO_HISTORY)
    vi.spyOn(api, 'askStream').mockRejectedValue(
      new ApiError(
        0,
        'llm_unavailable',
        'Cannot reach the local Ollama server. Start the Ollama app.',
      ),
    )
    render(<AskPanel documentId="doc-1" onShow={vi.fn()} />)

    await userEvent.click(screen.getByRole('button', { name: /Who pays for repairs\?/ }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'LeaseLens couldn’t finish this answer.',
    )
    expect(screen.getByText(/Start the Ollama app.*kept here/)).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findAllByRole('heading', { name: 'Who pays for repairs?' })).toHaveLength(2)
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
            read_whole_lease: true,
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
    expect(screen.getByText('Blank in the form')).toBeInTheDocument()
    expect(screen.getByText('The sentence it comes from')).toBeInTheDocument()
    expect(screen.getByText(/Check this: .*900/)).toBeInTheDocument()
  })
})

describe('FlagCard', () => {
  it('shows the lease’s words, the kind of flag and a question to ask', async () => {
    const onShow = vi.fn()
    const flag: ReviewFlag = {
      category: 'deadline_or_penalty',
      topic: 'Late rent fee',
      quote: 'a $25 late fee',
      question_to_ask: 'Is there a grace period?',
      citations: [CITE],
    }
    render(
      <ul>
        <FlagCard flag={flag} onShow={onShow} />
      </ul>,
    )

    expect(screen.getByRole('heading', { name: 'Late rent fee' })).toBeInTheDocument()
    expect(screen.getByText('Deadline or charge')).toBeInTheDocument()
    expect(screen.getByText(/You could ask:/).closest('p')).toHaveTextContent(
      'You could ask: “Is there a grace period?”',
    )
    const quote = screen.getByRole('button', { name: 'Show in the lease: Clause 13, page 2' })
    expect(quote).toHaveTextContent('a $25 late fee')
    await userEvent.click(quote)
    expect(onShow).toHaveBeenCalledWith(
      expect.objectContaining({ page_start: 2, start_offset: 10 }),
      'Highlighted from your summary: Late rent fee, clause 13, page 2',
    )
  })
})

describe('SummaryPanel', () => {
  it('says so when no deadlines or blanks were found', async () => {
    vi.spyOn(api, 'getAnalysis').mockResolvedValue(analysis('complete', [TERM]))
    render(<SummaryPanel documentId="doc-1" pageCount={2} onShow={vi.fn()} />)

    expect(
      await screen.findByRole('heading', { name: 'Deadlines and blanks to check' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/No deadlines, charges or empty blanks/)).toBeInTheDocument()
  })

  it('starts an analysis, polls while it runs, then shows the key terms', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const get = vi
      .spyOn(api, 'getAnalysis')
      .mockRejectedValueOnce(new ApiError(404, 'analysis_not_found', 'Not analysed.'))
      .mockResolvedValueOnce({
        ...analysis('running'),
        progress: { stage: 'clauses', done: 2, total: 9 },
      })
      .mockResolvedValueOnce(analysis('complete', [TERM]))
    const start = vi.spyOn(api, 'startAnalysis').mockResolvedValue(analysis('running'))
    render(<SummaryPanel documentId="doc-1" pageCount={2} onShow={vi.fn()} />)

    await userEvent.click(await screen.findByRole('button', { name: 'Summarise this lease' }))
    expect(start).toHaveBeenCalledWith('doc-1', false)
    expect(await screen.findByText('Reading the key terms…')).toBeInTheDocument()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS)
    })
    expect(await screen.findByText('Checking the clauses (group 3 of 9)…')).toBeInTheDocument()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(POLL_MS)
    })

    expect(await screen.findByRole('heading', { name: 'Rent' })).toBeInTheDocument()
    expect(get).toHaveBeenCalledTimes(3)
    expect(screen.getByText(/by qwen3\.5:9b/)).toBeInTheDocument()
  })

  it('explains a failed analysis and offers to try again', async () => {
    vi.spyOn(api, 'getAnalysis').mockResolvedValue(analysis('failed'))
    const start = vi.spyOn(api, 'startAnalysis').mockResolvedValue(analysis('running'))
    render(<SummaryPanel documentId="doc-1" pageCount={2} onShow={vi.fn()} />)

    expect(await screen.findByRole('alert')).toHaveTextContent('did not answer in time')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(start).toHaveBeenCalled()
  })
})

describe('Summary at a glance', () => {
  const ABSENT: KeyTerm = {
    key: 'insurance',
    label: "Renter's insurance",
    status: 'not_in_lease',
    summary: 'The lease does not mention it.',
    citations: [],
    notices: [],
  }
  const FLAG: ReviewFlag = {
    category: 'blank_or_incomplete',
    topic: 'Pet deposit',
    quote: 'a pet deposit of $____',
    question_to_ask: 'How much is it?',
    citations: [CITE],
  }

  it('counts terms by status, links to the things to check, and opens every sentence', async () => {
    const done = analysis('complete', [TERM, ABSENT])
    done.result!.flags = [FLAG]
    vi.spyOn(api, 'getAnalysis').mockResolvedValue(done)
    render(<SummaryPanel documentId="doc-1" pageCount={14} onShow={vi.fn()} />)

    const tiles = await screen.findByRole('list', { name: 'Key terms by status' })
    expect(tiles).toHaveTextContent('0Stated1Blank in the form0Unclear1Not in the lease')
    expect(
      screen.getByRole('button', { name: /1 thing to check before you sign/ }),
    ).toHaveTextContent('0 deadlines or charges and 1 blank')
    expect(screen.getByText(/from all 14 pages/)).toBeInTheDocument()
    expect(
      screen.getByText(/No sentence to show\. LeaseLens checked all 14 pages\./),
    ).toBeInTheDocument()

    const details = document
      .querySelector('#terms-heading')!
      .closest('section')!
      .querySelector('details')!
    expect(details.open).toBe(false)
    await userEvent.click(screen.getByRole('button', { name: 'Show all sentences' }))
    expect(
      document.querySelector('#terms-heading')!.closest('section')!.querySelector('details')!.open,
    ).toBe(true)
  })

  it('shows the key terms while the clauses are still checked, and can stop', async () => {
    const running = analysis('running')
    running.progress = {
      stage: 'clauses',
      done: 2,
      total: 6,
      stage_started_at: new Date(Date.now() - 60_000).toISOString(),
    }
    running.result = {
      key_terms: [TERM],
      flags: [],
      read_whole_lease: true,
      notices: [],
      usage: { llm_calls: 0, prompt_tokens: 0, output_tokens: 0, seconds: 0 },
    }
    vi.spyOn(api, 'getAnalysis').mockResolvedValue(running)
    const stop = vi.spyOn(api, 'stopAnalysis').mockResolvedValue(undefined)
    render(<SummaryPanel documentId="doc-1" pageCount={14} onShow={vi.fn()} />)

    expect(await screen.findByText('Checking the clauses (group 3 of 6)…')).toBeInTheDocument()
    expect(screen.getByText(/About 2 minutes left, roughly\./)).toBeInTheDocument() // 30 s a group
    expect(screen.getByRole('heading', { name: 'Rent' })).toBeInTheDocument() // already readable
    expect(screen.getByText('These appear once all clauses are checked.')).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Stop' }))

    expect(stop).toHaveBeenCalledWith('doc-1')
    expect(await screen.findByRole('button', { name: 'Summarise this lease' })).toBeInTheDocument()
  })
})

describe('Ask: health, sources and changing a reading', () => {
  it('pauses asking while the local AI is down', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue(NO_HISTORY)
    vi.spyOn(api, 'readiness').mockResolvedValue({
      status: 'degraded',
      database: 'ok',
      llm: { status: 'unavailable', model: 'm', detail: 'Open the Ollama app.' },
      embeddings: { status: 'disabled', model: null, detail: null },
    })
    render(
      <HealthProvider>
        <AskPanel documentId="doc-1" onShow={vi.fn()} />
      </HealthProvider>,
    )

    await vi.waitFor(() =>
      expect(screen.getByLabelText('Your question')).toHaveAttribute(
        'placeholder',
        'Asking is paused until the local AI is running',
      ),
    )
    expect(screen.getByLabelText('Your question')).toBeDisabled()
    expect(screen.getByText('Start the local AI to ask questions.')).toBeInTheDocument()
  })

  it('highlights the latest source as it arrives, and lets a reading be changed', async () => {
    vi.spyOn(api, 'questionHistory').mockResolvedValue(NO_HISTORY)
    const stream = scriptedStream()
    const onShow = vi.fn()
    render(<AskPanel documentId="doc-1" pageCount={14} onShow={onShow} />)
    await userEvent.type(screen.getByLabelText('Your question'), 'and the cat?{Enter}')

    stream.send({ type: 'rewritten', question: 'Can I keep a cat?' })
    stream.send({ type: 'status', status: 'answered' })
    stream.send({ type: 'statement', statement: STATEMENT })

    expect(onShow).toHaveBeenLastCalledWith(CITE, 'Latest source in the answer, clause 13, page 2')
    expect(screen.getByText(/Read the 14-page lease in \d+ s/)).toBeInTheDocument()
    await stream.finish(
      saved({
        id: 'q9',
        question: 'and the cat?',
        answer: answer({ asked_as: 'Can I keep a cat?' }),
      }),
    )

    await userEvent.click(screen.getByRole('button', { name: 'Change' }))
    expect(screen.getByLabelText('Your question')).toHaveValue('Can I keep a cat?')
    await userEvent.type(screen.getByLabelText('Your question'), '{Enter}')
    expect(stream.spy.mock.calls[1]?.[4]).toEqual([]) // asked on its own, not as a follow-up
  })
})
