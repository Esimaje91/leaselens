/**
 * Questions and answers for one lease, as a conversation. Answers stream in statement by statement
 * (each one complete and citation-checked before it is shown) and can be stopped. Finished answers
 * are saved per lease and shown again on the next visit.
 *
 * Follow-ups: the last few answered exchanges of the current conversation go with each question,
 * so "and pets?" can be understood. A conversation is what was asked since the page opened or
 * since "New conversation"; saved history from earlier visits is shown but never sent.
 */
import { useEffect, useRef, useState, type RefObject } from 'react'

import {
  ApiError,
  api,
  type Answer,
  type AnswerEvent,
  type Feedback,
  type PreviousExchange,
  type SavedQuestion,
  type Statement,
} from '../api/client'
import type { TextSpan } from '../lib/citations'
import { AnswerActions } from './AnswerActions'
import { AnswerView } from './AnswerView'
import { Composer } from './Composer'
import { ErrorMessage } from './Layout'

const EXAMPLES = [
  'Can I have a pet?',
  'How much notice do I need to give before moving out?',
  'When will I get my deposit back?',
]

/** Within this many pixels of the bottom counts as "at the bottom" (the view follows new text). */
const FOLLOW_SLACK_PX = 48

type Phase = 'understanding' | 'reading' | 'writing' | 'done' | 'stopped' | 'failed'

/** How many earlier exchanges go with a question (the server accepts at most 3). */
const CONTEXT_EXCHANGES = 3

interface Turn {
  key: string
  question: string
  conversation: number // 0: saved history from an earlier visit
  previous: PreviousExchange[] // the context it was asked with (reused by "Ask again")
  askedAs?: string // the follow-up as it was answered, if it was rewritten
  phase: Phase
  pages?: number
  startedAt: number
  status?: Answer['status']
  statements: Statement[]
  saved?: SavedQuestion
  error?: string
}

let nextKey = 0
const newKey = () => `turn-${++nextKey}`

function isActive(phase: Phase): boolean {
  return phase === 'understanding' || phase === 'reading' || phase === 'writing'
}

function fromSaved(saved: SavedQuestion): Turn {
  return {
    key: saved.id,
    question: saved.question,
    conversation: 0,
    previous: [],
    askedAs: saved.answer.asked_as ?? undefined,
    phase: 'done',
    startedAt: 0,
    status: saved.answer.status,
    statements: saved.answer.statements,
    saved,
  }
}

export function AskPanel({
  documentId,
  onShow,
  inputRef,
}: {
  documentId: string
  onShow: (s: TextSpan) => void
  inputRef?: RefObject<HTMLTextAreaElement | null>
}) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [conversation, setConversation] = useState(1)
  const [error, setError] = useState<string | null>(null)
  const [atBottom, setAtBottom] = useState(true)
  const controller = useRef<AbortController | null>(null)
  const thread = useRef<HTMLDivElement>(null)
  const busy = turns.some((t) => isActive(t.phase))
  const inConversation = turns.filter((t) => t.conversation === conversation)

  useEffect(() => {
    let cancelled = false
    api.questionHistory(documentId).then(
      (saved) => {
        if (!cancelled) setTurns((now) => [...saved.items.map(fromSaved), ...now])
      },
      () => {
        // History is a convenience: if it can't load, asking still works.
      },
    )
    return () => {
      cancelled = true
      controller.current?.abort()
    }
  }, [documentId])

  // Follow new content only while the reader is at the bottom; never pull them away from rereading.
  const lastTurn = turns.at(-1)
  // ``following`` mirrors atBottom in a ref, so scrolling alone never triggers a jump.
  const following = useRef(true)
  function follow(value: boolean) {
    following.current = value
    setAtBottom(value)
  }
  useEffect(() => {
    if (following.current) scrollToEnd()
  }, [turns.length, lastTurn?.statements.length, lastTurn?.phase])

  function scrollToEnd() {
    const el = thread.current
    if (el) el.scrollTo?.({ top: el.scrollHeight, behavior: 'smooth' })
  }

  function update(key: string, change: Partial<Turn> | ((t: Turn) => Partial<Turn>)) {
    setTurns((all) =>
      all.map((t) =>
        t.key === key ? { ...t, ...(typeof change === 'function' ? change(t) : change) } : t,
      ),
    )
  }

  function context(): PreviousExchange[] {
    return inConversation
      .filter((t) => t.phase === 'done' && t.saved)
      .slice(-CONTEXT_EXCHANGES)
      .map((t) => ({
        question: t.askedAs ?? t.question,
        answer: t.statements.map((s) => s.text).join(' '),
      }))
  }

  function ask(text: string, previous: PreviousExchange[] = context()): boolean {
    const question = text.trim()
    if (!question || busy) return false
    const key = newKey()
    const abort = new AbortController()
    controller.current = abort
    setError(null)
    follow(true)
    setTurns((all) => [
      ...all,
      {
        key,
        question,
        conversation,
        previous,
        phase: 'reading',
        startedAt: Date.now(),
        statements: [],
      },
    ])
    const onEvent = (event: AnswerEvent) => {
      if (event.type === 'stage' && event.stage === 'understanding')
        update(key, { phase: 'understanding' })
      else if (event.type === 'stage') update(key, { phase: 'reading', pages: event.pages })
      else if (event.type === 'rewritten') update(key, { askedAs: event.question })
      else if (event.type === 'status') update(key, { status: event.status, phase: 'writing' })
      else
        update(key, (t) => ({ phase: 'writing', statements: [...t.statements, event.statement] }))
    }
    api.askStream(documentId, question, onEvent, abort.signal, previous).then(
      (saved) => update(key, { ...fromSaved(saved), key, conversation, previous }),
      (e: unknown) => {
        if (e instanceof DOMException && e.name === 'AbortError') {
          update(key, { phase: 'stopped' })
        } else {
          update(key, {
            phase: 'failed',
            error: e instanceof ApiError ? e.message : 'The question could not be answered.',
          })
        }
      },
    )
    return true
  }

  async function rate(turn: Turn, feedback: Feedback | null, note?: string) {
    if (!turn.saved) return
    try {
      const saved = await api.rateAnswer(documentId, turn.saved.id, feedback, note)
      update(turn.key, { saved })
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not save your rating.')
    }
  }

  async function clearHistory() {
    if (!window.confirm('Clear the questions and answers saved for this lease?')) return
    try {
      await api.clearQuestionHistory(documentId)
      setTurns((all) => all.filter((t) => t.phase !== 'done'))
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not clear the history.')
    }
  }

  return (
    <div className="relative flex h-full flex-col">
      <div
        ref={thread}
        onScroll={(e) => {
          const el = e.currentTarget
          follow(el.scrollHeight - el.scrollTop - el.clientHeight < FOLLOW_SLACK_PX)
        }}
        className="flex-1 space-y-8 overflow-y-auto px-5 py-5"
      >
        {turns.length === 0 && (
          <div className="space-y-3">
            <p className="text-muted">
              Ask about anything in this lease. Answers quote the lease, and you can click a quote
              to see it on the page.
            </p>
            <div className="flex flex-wrap gap-2">
              {EXAMPLES.map((example) => (
                <button
                  key={example}
                  type="button"
                  onClick={() => ask(example)}
                  className="min-h-11 rounded-[var(--radius-sm)] border border-field bg-surface px-3 text-sm transition-colors duration-150 hover:border-accent hover:text-accent"
                >
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.length > 0 && (
          <div className="flex justify-end gap-1">
            {inConversation.length > 0 && (
              <button
                type="button"
                onClick={() => setConversation((c) => c + 1)}
                disabled={busy}
                className="min-h-11 px-2 text-sm text-muted transition-colors duration-150 hover:text-accent disabled:opacity-50"
              >
                New conversation
              </button>
            )}
            {turns.some((t) => t.saved) && (
              <button
                type="button"
                onClick={() => void clearHistory()}
                disabled={busy}
                className="min-h-11 px-2 text-sm text-muted transition-colors duration-150 hover:text-danger disabled:opacity-50"
              >
                Clear history
              </button>
            )}
          </div>
        )}
        {turns.map((turn, i) => (
          <article key={turn.key} className="space-y-3" aria-busy={isActive(turn.phase)}>
            {i > 0 && turns[i - 1]?.conversation !== turn.conversation && (
              <p className="text-center text-sm text-muted">
                {turn.conversation > 0 ? 'New conversation' : 'Earlier questions'}
              </p>
            )}
            <h3 className="ml-auto w-fit max-w-[85%] rounded-[var(--radius-md)] bg-absent-soft px-4 py-2 text-base font-bold whitespace-pre-wrap">
              {turn.question}
            </h3>
            <TurnBody
              turn={turn}
              onShow={onShow}
              onAskAgain={() => ask(turn.question, turn.previous)}
              canAskAgain={!busy}
              onRate={turn.saved ? (f, n) => rate(turn, f, n) : undefined}
            />
          </article>
        ))}
      </div>
      {!atBottom && (
        <button
          type="button"
          onClick={() => {
            follow(true)
            scrollToEnd()
          }}
          className="absolute bottom-36 left-1/2 min-h-11 -translate-x-1/2 rounded-[var(--radius-sm)] bg-surface px-4 text-sm font-bold shadow-[0_0_0_1px_var(--color-line),0_4px_12px_rgb(21_35_46/0.12)] hover:text-accent"
        >
          Jump to latest
        </button>
      )}
      {error && (
        <div className="px-5">
          <ErrorMessage message={error} onDismiss={() => setError(null)} />
        </div>
      )}
      <Composer
        busy={busy}
        onAsk={ask}
        onStop={() => controller.current?.abort()}
        inputRef={inputRef}
      />
    </div>
  )
}

function TurnBody({
  turn,
  onShow,
  onAskAgain,
  canAskAgain,
  onRate,
}: {
  turn: Turn
  onShow: (s: TextSpan) => void
  onAskAgain: () => void
  canAskAgain: boolean
  onRate?: (feedback: Feedback | null, note?: string) => Promise<void>
}) {
  const streaming = isActive(turn.phase)
  const answer = turn.saved?.answer
  return (
    <div className="space-y-3">
      {turn.askedAs && (
        <p className="text-sm text-muted">
          <span className="font-bold">Answered as:</span> {turn.askedAs}
        </p>
      )}
      {turn.phase === 'understanding' ? (
        <p role="status" className="text-muted">
          Working out what your follow-up refers to…
        </p>
      ) : turn.phase === 'reading' ? (
        <Reading pages={turn.pages} startedAt={turn.startedAt} />
      ) : (
        <AnswerView
          answer={{ status: turn.status, statements: turn.statements, notices: answer?.notices }}
          onShow={onShow}
          streaming={streaming}
        />
      )}
      {turn.phase === 'writing' && (
        <p role="status" className="text-sm text-muted">
          Writing the answer…
        </p>
      )}
      {turn.phase === 'stopped' && (
        <p className="text-sm text-muted">Stopped. This answer is incomplete and wasn’t saved.</p>
      )}
      {turn.phase === 'failed' && (
        <div className="space-y-2">
          <p role="alert" className="text-danger">
            {turn.error}
          </p>
          <button
            type="button"
            onClick={onAskAgain}
            disabled={!canAskAgain}
            className="min-h-11 rounded-[var(--radius-sm)] border border-field px-3 text-sm font-bold hover:border-accent hover:text-accent disabled:opacity-50"
          >
            Try again
          </button>
        </div>
      )}
      {turn.phase === 'done' && answer && (
        <AnswerActions
          question={turn.question}
          answer={answer}
          feedback={(turn.saved?.feedback as Feedback | null | undefined) ?? null}
          onAskAgain={onAskAgain}
          canAskAgain={canAskAgain}
          onRate={onRate}
        />
      )}
    </div>
  )
}

/** Before the first statement: what is happening, and for how long. */
function Reading({ pages, startedAt }: { pages?: number; startedAt: number }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const seconds = Math.max(0, Math.floor((now - startedAt) / 1000))
  return (
    <p role="status" className="text-muted">
      {pages ? `Reading the ${pages}-page lease…` : 'Reading the lease…'}
      {seconds >= 2 && <span className="tabular-nums"> {seconds} s</span>}
    </p>
  )
}
