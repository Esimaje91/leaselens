/**
 * Questions and answers for one lease, as a conversation. Answers stream in statement by statement
 * (each one complete and citation-checked before it is shown) and can be stopped; the PDF follows
 * the latest source. Finished answers are saved per lease; earlier visits fold into one line each.
 *
 * Follow-ups: the last few answered exchanges of the current conversation go with each question,
 * so "and pets?" can be understood. A conversation is what was asked since the page opened or
 * since "New conversation"; saved history from earlier visits is shown but never sent.
 */
import {
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from 'react'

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
import type { ShowFn } from '../lib/citations'
import { useHealth } from '../lib/useHealth'
import { showLabel } from '../lib/quotes'
import { AnswerActions } from './AnswerActions'
import { AnswerView } from './AnswerView'
import { Composer } from './Composer'
import { ErrorMessage } from './Layout'

const EXAMPLES = [
  'Can I end the lease early, and what would it cost?',
  'When do I get my deposit back?',
  'Who pays for repairs?',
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
  readMs?: number // how long until the answer started
  firstOfVisit?: boolean // the first question asked since the page opened
  status?: Answer['status']
  statements: Statement[]
  saved?: SavedQuestion
  error?: string
}

let nextKey = 0
const clock = () => Date.now()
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

/** "Today", "Yesterday" or "28 August". */
function dayLabel(iso: string): string {
  const day = new Date(iso)
  const today = new Date()
  const yesterday = new Date(today.getTime() - 86_400_000)
  if (day.toDateString() === today.toDateString()) return 'today'
  if (day.toDateString() === yesterday.toDateString()) return 'yesterday'
  return day.toLocaleDateString(undefined, { day: 'numeric', month: 'long' })
}

export function AskPanel({
  documentId,
  pageCount = 0,
  onShow,
  inputRef,
}: {
  documentId: string
  pageCount?: number
  onShow: ShowFn
  inputRef?: RefObject<HTMLTextAreaElement | null>
}) {
  const [turns, setTurns] = useState<Turn[]>([])
  const [conversation, setConversation] = useState(1)
  const [error, setError] = useState<string | null>(null)
  const [atBottom, setAtBottom] = useState(true)
  const [prefill, setPrefill] = useState<{ text: string; n: number } | null>(null)
  const askedThisVisit = useRef(0)
  const standaloneNext = useRef(false) // the next question was edited from an "Answered as"
  const controller = useRef<AbortController | null>(null)
  const thread = useRef<HTMLDivElement>(null)
  const { aiProblem } = useHealth()
  const busy = turns.some((t) => isActive(t.phase))
  const earlier = turns.filter((t) => t.conversation === 0)
  const current = turns.filter((t) => t.conversation > 0)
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
    if (standaloneNext.current) return []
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
    if (!question || busy || aiProblem) return false
    standaloneNext.current = false
    const firstOfVisit = askedThisVisit.current === 0
    askedThisVisit.current += 1
    const key = newKey()
    const startedAt = clock()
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
        startedAt,
        statements: [],
        firstOfVisit,
      },
    ])
    const onEvent = (event: AnswerEvent) => {
      if (event.type === 'stage' && event.stage === 'understanding') {
        update(key, { phase: 'understanding' })
      } else if (event.type === 'stage') {
        update(key, { phase: 'reading', pages: event.pages })
      } else if (event.type === 'rewritten') {
        update(key, { askedAs: event.question })
      } else if (event.type === 'status') {
        update(key, { status: event.status, phase: 'writing', readMs: clock() - startedAt })
      } else {
        update(key, (t) => ({ phase: 'writing', statements: [...t.statements, event.statement] }))
        const latest = event.statement.citations.at(-1)
        if (latest) onShow(latest, showLabel('Latest source in the answer', latest))
      }
    }
    api.askStream(documentId, question, onEvent, abort.signal, previous).then(
      (saved) =>
        update(key, (t) => ({
          ...fromSaved(saved),
          key,
          conversation,
          previous,
          readMs: t.readMs,
        })),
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

  function changeAskedAs(text: string) {
    standaloneNext.current = true // it already stands on its own
    setPrefill((p) => ({ text, n: (p?.n ?? 0) + 1 }))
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

  const renderTurn = (turn: Turn) => (
    <article key={turn.key} className="space-y-3" aria-busy={isActive(turn.phase)}>
      <h3 className="ml-auto w-fit max-w-[85%] rounded-[var(--radius-md)] bg-absent-soft px-4 py-2 text-base font-bold whitespace-pre-wrap">
        {turn.question}
      </h3>
      <TurnBody
        turn={turn}
        pageCount={pageCount}
        onShow={onShow}
        onAskAgain={() => ask(turn.question, turn.previous)}
        onChangeAskedAs={changeAskedAs}
        canAskAgain={!busy && !aiProblem}
        onRate={turn.saved ? (f, n) => rate(turn, f, n) : undefined}
      />
    </article>
  )

  return (
    <div className="relative flex h-full flex-col">
      <div
        ref={thread}
        onScroll={(e) => {
          const el = e.currentTarget
          follow(el.scrollHeight - el.scrollTop - el.clientHeight < FOLLOW_SLACK_PX)
        }}
        className="flex-1 space-y-6 overflow-y-auto px-5 py-4"
      >
        <div className="flex items-center justify-between gap-3">
          <p className="text-sm text-muted">Answers use only this lease, on this computer.</p>
          <button
            type="button"
            onClick={() => setConversation((c) => c + 1)}
            disabled={busy || inConversation.length === 0}
            className="min-h-11 shrink-0 rounded-[var(--radius-sm)] border border-field px-3 text-sm font-bold hover:border-accent hover:text-accent disabled:opacity-50"
          >
            + New conversation
          </button>
        </div>

        {earlier.length > 0 && (
          <EarlierConversations
            turns={earlier}
            render={renderTurn}
            onClear={() => void clearHistory()}
          />
        )}

        {current.map((turn, i) => (
          <div key={turn.key}>
            {i > 0 && current[i - 1]?.conversation !== turn.conversation && (
              <p className="mb-6 text-center text-sm text-muted">New conversation</p>
            )}
            {renderTurn(turn)}
          </div>
        ))}

        {inConversation.length === 0 && (
          <EmptyState onAsk={(q) => ask(q, [])} disabled={busy || !!aiProblem} />
        )}
      </div>
      {!atBottom && (
        <button
          type="button"
          onClick={() => {
            follow(true)
            scrollToEnd()
          }}
          className="absolute bottom-32 left-1/2 min-h-11 -translate-x-1/2 rounded-[var(--radius-sm)] bg-surface px-4 text-sm font-bold shadow-[0_0_0_1px_var(--color-line),0_4px_12px_rgb(21_35_46/0.12)] hover:text-accent"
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
        paused={!!aiProblem && !busy}
        followUp={inConversation.length > 0}
        prefill={prefill}
        onAsk={ask}
        onStop={() => controller.current?.abort()}
        inputRef={inputRef}
      />
    </div>
  )
}

/** Saved questions from earlier visits, one folded line per day. */
function EarlierConversations({
  turns,
  render,
  onClear,
}: {
  turns: Turn[]
  render: (turn: Turn) => ReactNode
  onClear: () => void
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const days = new Map<string, Turn[]>()
  for (const t of turns) {
    const day = t.saved ? dayLabel(t.saved.asked_at) : 'earlier'
    days.set(day, [...(days.get(day) ?? []), t])
  }
  return (
    <section aria-label="Earlier conversations" className="space-y-3">
      {[...days.entries()].map(([day, list]) => {
        const shown = open[day] ?? false
        return (
          <div key={day} className="space-y-4">
            <div className="flex items-center gap-3 rounded-[var(--radius-md)] bg-surface px-4 py-2 shadow-[0_0_0_1px_var(--color-line)]">
              <div className="flex-1">
                <p className="font-bold">Earlier conversation, {day}</p>
                <p className="text-sm text-muted">
                  {list.length} {list.length === 1 ? 'question' : 'questions'}, starting with “
                  {list[0]?.question}”
                </p>
              </div>
              <button
                type="button"
                aria-expanded={shown}
                onClick={() => setOpen((o) => ({ ...o, [day]: !shown }))}
                className="min-h-11 px-2 font-bold text-accent hover:text-accent-strong"
              >
                {shown ? 'Hide' : 'Show'}
              </button>
            </div>
            {shown && list.map(render)}
          </div>
        )
      })}
      <div className="flex justify-end">
        <button
          type="button"
          onClick={onClear}
          className="min-h-11 px-2 text-sm text-muted hover:text-danger"
        >
          Clear saved questions
        </button>
      </div>
    </section>
  )
}

/** Before the first question of a conversation: what Ask does, and questions to try. */
function EmptyState({ onAsk, disabled }: { onAsk: (q: string) => void; disabled: boolean }) {
  const items = useRef<(HTMLButtonElement | null)[]>([])
  function onKey(e: KeyboardEvent, i: number) {
    const step = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : 0
    if (!step) return
    e.preventDefault()
    items.current[(i + step + EXAMPLES.length) % EXAMPLES.length]?.focus()
  }
  return (
    <div className="space-y-3 pt-4">
      <h2 className="text-xl font-bold">Ask anything about this lease</h2>
      <p className="max-w-prose text-muted">
        Answers quote the lease and point to the page. If the lease doesn’t say, LeaseLens will tell
        you so.
      </p>
      <div className="rounded-[var(--radius-md)] bg-surface p-2 shadow-[0_0_0_1px_var(--color-line)]">
        <p className="flex justify-between px-2 py-1 text-sm text-muted">
          <span>Try one of these</span>
          <span aria-hidden>↑ ↓ to move, Enter to ask</span>
        </p>
        <ul>
          {EXAMPLES.map((example, i) => (
            <li key={example}>
              <button
                ref={(el) => {
                  items.current[i] = el
                }}
                type="button"
                disabled={disabled}
                onClick={() => onAsk(example)}
                onKeyDown={(e) => onKey(e, i)}
                className="flex min-h-11 w-full items-center gap-2 rounded-[var(--radius-sm)] px-2 text-left transition-colors duration-150 hover:bg-bg focus-visible:bg-bg disabled:opacity-50"
              >
                <span aria-hidden className="text-muted">
                  →
                </span>
                {example}
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

function TurnBody({
  turn,
  pageCount,
  onShow,
  onAskAgain,
  onChangeAskedAs,
  canAskAgain,
  onRate,
}: {
  turn: Turn
  pageCount: number
  onShow: ShowFn
  onAskAgain: () => void
  onChangeAskedAs: (text: string) => void
  canAskAgain: boolean
  onRate?: (feedback: Feedback | null, note?: string) => Promise<void>
}) {
  const answer = turn.saved?.answer
  const pages = turn.pages ?? pageCount
  if (turn.phase === 'understanding' || (turn.phase === 'reading' && !turn.status)) {
    return (
      <div className="space-y-3">
        {turn.askedAs && <AskedAs text={turn.askedAs} onChange={onChangeAskedAs} />}
        {turn.phase === 'understanding' ? (
          <p role="status" className="text-muted">
            Working out what your follow-up refers to…
          </p>
        ) : (
          <Reading pages={pages} startedAt={turn.startedAt} firstThisVisit={!!turn.firstOfVisit} />
        )}
      </div>
    )
  }
  if (turn.phase === 'failed') {
    return (
      <div className="space-y-2 rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]">
        <p role="alert" className="font-bold text-danger">
          ⚠ LeaseLens couldn’t finish this answer.
        </p>
        <p className="text-sm text-muted">
          {turn.error} Your question is kept here, so you can try again.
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
    )
  }
  return (
    <div className="space-y-3 rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]">
      {turn.askedAs && <AskedAs text={turn.askedAs} onChange={onChangeAskedAs} />}
      {turn.readMs !== undefined && pages > 0 && (
        <p className="text-xs text-muted">
          ✓ Read the {pages}-page lease in {Math.max(1, Math.round(turn.readMs / 1000))} s
        </p>
      )}
      <AnswerView
        answer={{ status: turn.status, statements: turn.statements, notices: answer?.notices }}
        onShow={onShow}
        streaming={isActive(turn.phase)}
      />
      {turn.phase === 'writing' && (
        <p role="status" className="text-sm text-muted">
          Checking the next sentence…
        </p>
      )}
      {turn.phase === 'stopped' && (
        <div className="flex items-center gap-3 rounded-[var(--radius-sm)] bg-bg px-3 py-2">
          <div className="flex-1">
            <p className="font-bold">You stopped this answer.</p>
            <p className="text-sm text-muted">This answer is incomplete and wasn’t saved.</p>
          </div>
          <button
            type="button"
            onClick={onAskAgain}
            disabled={!canAskAgain}
            className="min-h-11 rounded-[var(--radius-sm)] border border-field px-3 text-sm font-bold hover:border-accent hover:text-accent disabled:opacity-50"
          >
            Ask again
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

function AskedAs({ text, onChange }: { text: string; onChange: (text: string) => void }) {
  return (
    <p className="text-sm text-muted">
      ↩ Answered as: “{text}”{' '}
      <button
        type="button"
        onClick={() => onChange(text)}
        className="font-bold text-accent underline underline-offset-2 hover:text-accent-strong"
      >
        Change
      </button>
    </p>
  )
}

/** Before the first statement: what is happening, and for how long (never a made-up progress). */
function Reading({
  pages,
  startedAt,
  firstThisVisit,
}: {
  pages: number
  startedAt: number
  firstThisVisit: boolean
}) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  const seconds = Math.max(0, Math.floor((now - startedAt) / 1000))
  return (
    <div className="space-y-3">
      <div role="status">
        <p className="font-bold">
          {pages ? `Reading the ${pages}-page lease…` : 'Reading the lease…'}
          {seconds >= 2 && (
            <span className="font-normal text-muted tabular-nums"> {seconds} s</span>
          )}
        </p>
        {firstThisVisit && (
          <p className="text-sm text-muted">
            The first question on a lease takes a little longer. Later answers come faster.
          </p>
        )}
      </div>
      <div
        aria-hidden
        className="space-y-2 rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]"
      >
        <div className="h-4 w-40 rounded-[var(--radius-sm)] bg-absent-soft" />
        <div className="h-3 w-24 rounded-[var(--radius-sm)] bg-absent-soft" />
        <div className="h-3 w-full rounded-[var(--radius-sm)] bg-absent-soft" />
        <div className="h-3 w-2/3 rounded-[var(--radius-sm)] bg-absent-soft" />
      </div>
    </div>
  )
}
