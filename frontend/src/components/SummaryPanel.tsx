/**
 * The lease's key terms, and the deadlines and blanks to check. Analysis runs on the server in the
 * background (a few minutes with a local model): this panel starts it, shows its real steps while
 * it runs (and the key terms as soon as they exist), can stop it, and shows the saved result.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { ApiError, api, type Analysis, type KeyTerm, type ReviewFlag } from '../api/client'
import type { ShowFn } from '../lib/citations'
import { ErrorMessage } from './Layout'
import { LeaseQuote } from './LeaseQuote'

export const POLL_MS = 3000

const STATUS: Record<KeyTerm['status'], { label: string; color: string; soft: string }> = {
  stated: { label: 'Stated', color: 'text-stated', soft: 'bg-stated-soft' },
  blank_in_form: { label: 'Blank in the form', color: 'text-blank', soft: 'bg-blank-soft' },
  unclear: { label: 'Unclear', color: 'text-unclear', soft: 'bg-unclear-soft' },
  not_in_lease: { label: 'Not in the lease', color: 'text-muted', soft: 'bg-absent-soft' },
}

async function loadAnalysis(documentId: string): Promise<State> {
  try {
    return { kind: 'analysis', analysis: await api.getAnalysis(documentId), fetchedAt: Date.now() }
  } catch (e) {
    if (e instanceof ApiError && e.code === 'analysis_not_found') return { kind: 'none' }
    return { kind: 'error', message: e instanceof ApiError ? e.message : 'Could not load.' }
  }
}

type State =
  | { kind: 'loading' }
  | { kind: 'none' }
  | { kind: 'analysis'; analysis: Analysis; fetchedAt: number }
  | { kind: 'error'; message: string }

export function SummaryPanel({
  documentId,
  pageCount,
  onShow,
}: {
  documentId: string
  pageCount: number
  onShow: ShowFn
}) {
  const [state, setState] = useState<State>({ kind: 'loading' })
  const [version, setVersion] = useState(0) // bump to re-fetch (polling)
  const [stopping, setStopping] = useState(false)

  useEffect(() => {
    let cancelled = false
    void loadAnalysis(documentId).then((next) => {
      if (!cancelled) setState(next)
    })
    return () => {
      cancelled = true
    }
  }, [documentId, version])

  const running = state.kind === 'analysis' && state.analysis.status === 'running'
  useEffect(() => {
    if (!running) return
    const timer = window.setTimeout(() => setVersion((v) => v + 1), POLL_MS)
    return () => window.clearTimeout(timer)
  }, [running, state])

  async function start(refresh: boolean) {
    try {
      const analysis = await api.startAnalysis(documentId, refresh)
      setState({ kind: 'analysis', analysis, fetchedAt: Date.now() })
    } catch (e) {
      setState({ kind: 'error', message: e instanceof ApiError ? e.message : 'Could not start.' })
    }
  }

  async function stop() {
    setStopping(true)
    try {
      await api.stopAnalysis(documentId)
      setState({ kind: 'none' })
    } catch (e) {
      setState({ kind: 'error', message: e instanceof ApiError ? e.message : 'Could not stop.' })
    } finally {
      setStopping(false)
    }
  }

  if (state.kind === 'loading') return <p className="p-5 text-muted">Loading…</p>
  if (state.kind === 'error') {
    return (
      <div className="space-y-3 p-5">
        <ErrorMessage message={state.message} />
        <StartButton onClick={() => void start(false)} label="Try again" />
      </div>
    )
  }
  if (state.kind === 'none') {
    return (
      <div className="space-y-4 p-5">
        <h2 className="text-xl font-bold">Summarise this lease</h2>
        <p className="max-w-prose">
          Get the lease’s key terms in plain English (rent, deposit, how to end the lease and more)
          and the deadlines and blanks to check, each with the sentences it comes from.
        </p>
        <StartButton onClick={() => void start(false)} label="Summarise this lease" />
        <p className="text-sm text-muted">Takes a few minutes. It runs on this computer.</p>
      </div>
    )
  }
  const { analysis } = state
  if (analysis.status === 'running') {
    return (
      <AnalysisRunning
        analysis={analysis}
        fetchedAt={state.fetchedAt}
        pageCount={pageCount}
        onShow={onShow}
        onStop={() => void stop()}
        stopping={stopping}
      />
    )
  }
  if (analysis.status === 'failed' || !analysis.result) {
    return (
      <div className="space-y-3 p-5">
        <ErrorMessage message={analysis.error ?? 'The summary could not be made.'} />
        <StartButton onClick={() => void start(false)} label="Try again" />
      </div>
    )
  }
  return (
    <SummaryResult
      analysis={analysis}
      pageCount={pageCount}
      onShow={onShow}
      onRefresh={() => void start(true)}
    />
  )
}

function StartButton({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="min-h-11 rounded-[var(--radius-sm)] bg-accent px-5 font-bold text-on-accent transition-colors duration-150 hover:bg-accent-strong"
    >
      {label}
    </button>
  )
}

// --- The finished summary -----------------------------------------------------------------------

function whenSummarised(analysis: Analysis): string {
  const at = new Date(analysis.completed_at ?? analysis.started_at)
  const time = at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  const today = new Date().toDateString() === at.toDateString()
  return today ? `today at ${time}` : `on ${at.toLocaleDateString()}`
}

function SummaryResult({
  analysis,
  pageCount,
  onShow,
  onRefresh,
}: {
  analysis: Analysis
  pageCount: number
  onShow: ShowFn
  onRefresh: () => void
}) {
  const result = analysis.result!
  const [showAll, setShowAll] = useState(false)
  const flagsHeading = useRef<HTMLHeadingElement>(null)
  const deadlines = result.flags.filter((f) => f.category === 'deadline_or_penalty').length
  const blanks = result.flags.length - deadlines
  return (
    <div className="space-y-6 px-5 py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2 text-sm text-muted">
        <p>
          Summarised {whenSummarised(analysis)}
          {result.read_whole_lease && ` from all ${pageCount} pages`} by {analysis.model}.
        </p>
        <button type="button" onClick={onRefresh} className="min-h-11 font-bold hover:text-accent">
          Summarise again
        </button>
      </div>

      <StatusTiles terms={result.key_terms} />

      {result.flags.length > 0 && (
        <button
          type="button"
          onClick={() => flagsHeading.current?.scrollIntoView?.({ behavior: 'smooth' })}
          className="flex w-full items-center justify-between gap-3 rounded-[var(--radius-md)] bg-surface px-4 py-3 text-left shadow-[0_0_0_1px_var(--color-line)] transition-colors duration-150 hover:bg-accent-soft"
        >
          <span>
            <span className="block font-bold">
              {result.flags.length} {result.flags.length === 1 ? 'thing' : 'things'} to check before
              you sign
            </span>
            <span className="text-sm text-muted">
              {plural(deadlines, 'deadline or charge', 'deadlines or charges')} and{' '}
              {plural(blanks, 'blank', 'blanks')}
            </span>
          </span>
          <span aria-hidden className="text-accent">
            ↓
          </span>
        </button>
      )}

      <section aria-labelledby="terms-heading" className="space-y-3">
        <div className="flex items-baseline justify-between gap-3">
          <h2 id="terms-heading" className="text-xl font-bold">
            Key terms{' '}
            <span className="text-base font-normal text-muted tabular-nums">
              {result.key_terms.length}
            </span>
          </h2>
          <button
            type="button"
            aria-pressed={showAll}
            onClick={() => setShowAll((s) => !s)}
            className="min-h-11 text-sm font-bold text-muted hover:text-accent"
          >
            {showAll ? 'Hide all sentences' : 'Show all sentences'}
          </button>
        </div>
        <ul className="space-y-3">
          {result.key_terms.map((term) => (
            <KeyTermCard
              key={`${term.key}-${showAll}`}
              term={term}
              onShow={onShow}
              open={showAll}
              checkedPages={result.read_whole_lease ? pageCount : null}
            />
          ))}
        </ul>
      </section>

      <section aria-labelledby="flags-heading" className="space-y-3">
        <div>
          <h2 id="flags-heading" ref={flagsHeading} className="text-xl font-bold">
            Deadlines and blanks to check
          </h2>
          <p className="text-sm text-muted">
            {result.flags.length === 0
              ? 'No deadlines, charges or empty blanks were found to point out.'
              : 'Deadlines and charges that fall on you, and parts of the form still blank. Worth confirming with your landlord before you sign.'}
          </p>
        </div>
        <ul className="space-y-3">
          {result.flags.map((flag, i) => (
            <FlagCard key={i} flag={flag} onShow={onShow} />
          ))}
        </ul>
      </section>
      {result.notices.length > 0 && (
        <ul className="space-y-1 text-sm text-muted" aria-label="Notes about this summary">
          {result.notices.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`
}

/** How many key terms have each status, at a glance. */
export function StatusTiles({ terms }: { terms: KeyTerm[] }) {
  const order: KeyTerm['status'][] = ['stated', 'blank_in_form', 'unclear', 'not_in_lease']
  return (
    <ul aria-label="Key terms by status" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {order.map((status) => {
        const s = STATUS[status]
        const count = terms.filter((t) => t.status === status).length
        return (
          <li
            key={status}
            className="rounded-[var(--radius-md)] bg-surface px-3 py-2 shadow-[0_0_0_1px_var(--color-line)]"
          >
            <span className={`block text-2xl font-bold tabular-nums ${s.color}`}>{count}</span>
            <span className="text-sm">{s.label}</span>
          </li>
        )
      })}
    </ul>
  )
}

function StatusBadge({ status }: { status: KeyTerm['status'] }) {
  const s = STATUS[status]
  return (
    <span
      className={`shrink-0 rounded-[var(--radius-sm)] px-2 py-0.5 text-sm font-bold ${s.color} ${s.soft}`}
    >
      {s.label}
    </span>
  )
}

export function KeyTermCard({
  term,
  onShow,
  open = false,
  checkedPages = null,
}: {
  term: KeyTerm
  onShow: ShowFn
  open?: boolean
  /** Pages read for this term, if the whole lease was read (for "not in the lease"). */
  checkedPages?: number | null
}) {
  return (
    <li className="rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="text-lg font-bold">{term.label}</h3>
        <StatusBadge status={term.status} />
      </div>
      {term.summary && <p className="mt-1 max-w-prose">{term.summary}</p>}
      {term.citations.length > 0 ? (
        <details className="mt-1" open={open}>
          <summary className="min-h-11 py-2 text-sm font-bold text-accent">
            {term.citations.length === 1
              ? 'The sentence it comes from'
              : `The ${term.citations.length} sentences it comes from`}
          </summary>
          <div className="space-y-1">
            {term.citations.map((c) => (
              <LeaseQuote
                key={c.sentence_id}
                quote={c}
                onShow={onShow}
                context={`Highlighted from your summary: ${term.label}`}
              />
            ))}
          </div>
        </details>
      ) : (
        term.status === 'not_in_lease' && (
          <p className="mt-2 text-sm text-muted">
            No sentence to show.
            {checkedPages && ` LeaseLens checked all ${checkedPages} pages.`}
          </p>
        )
      )}
      {term.notices.map((n) => (
        <p key={n} className="mt-2 text-sm text-danger">
          Check this: {n}
        </p>
      ))}
    </li>
  )
}

const FLAG_KIND: Record<ReviewFlag['category'], string> = {
  deadline_or_penalty: 'Deadline or charge',
  blank_or_incomplete: 'Still blank',
}

/** A deadline, charge or blank: the lease's own words, and a question the renter could ask. */
export function FlagCard({ flag, onShow }: { flag: ReviewFlag; onShow: ShowFn }) {
  const cited = flag.citations[0]
  const blank = flag.category === 'blank_or_incomplete'
  return (
    <li className="space-y-2 rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="text-lg font-bold">{flag.topic}</h3>
        <span
          className={`shrink-0 rounded-[var(--radius-sm)] px-2 py-0.5 text-sm font-bold ${blank ? 'bg-blank-soft text-blank' : 'bg-absent-soft text-ink'}`}
        >
          {FLAG_KIND[flag.category]}
        </span>
      </div>
      {cited && (
        <LeaseQuote
          quote={{ ...cited, text: flag.quote }}
          onShow={onShow}
          context={`Highlighted from your summary: ${flag.topic}`}
        />
      )}
      <p className="max-w-prose">
        <span className="font-bold">You could ask: </span>“{flag.question_to_ask}”
      </p>
    </li>
  )
}

// --- While it runs ------------------------------------------------------------------------------

/** A rough time left, from how long the clause groups done so far took (server timestamps,
 * read at ``fetchedAt``). Null until at least one group is done. */
function timeLeft(progress: Analysis['progress'], fetchedAt: number): string | null {
  if (progress?.stage !== 'clauses' || !progress.stage_started_at || progress.done < 1) return null
  const perGroup = (fetchedAt - Date.parse(progress.stage_started_at)) / progress.done
  const seconds = (perGroup * (progress.total - progress.done)) / 1000
  if (!Number.isFinite(seconds) || seconds < 0) return null
  if (seconds < 60) return 'Less than a minute left, roughly.'
  return `About ${Math.round(seconds / 60)} minutes left, roughly.`
}

export function AnalysisRunning({
  analysis,
  fetchedAt = 0,
  pageCount = 0,
  onShow = () => {},
  onStop,
  stopping = false,
}: {
  analysis: Analysis
  fetchedAt?: number
  pageCount?: number
  onShow?: ShowFn
  onStop?: () => void
  stopping?: boolean
}) {
  const step = analysis.progress
  const partial = analysis.result
  const checking = step?.stage === 'clauses'
  const group = checking ? Math.min(step.done + 1, step.total) : 0
  const stage = checking
    ? `Checking the clauses (group ${group} of ${step.total})`
    : 'Reading the key terms'
  const left = timeLeft(step, fetchedAt)
  const segments = checking ? step.total + 1 : 0
  return (
    <div className="space-y-6 px-5 py-5">
      <div className="space-y-3 rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]">
        <div className="flex items-start justify-between gap-3">
          <div role="status">
            <h2 className="text-lg font-bold">Summarising this lease</h2>
            <p>{stage}…</p>
          </div>
          {onStop && (
            <button
              type="button"
              onClick={onStop}
              disabled={stopping}
              className="min-h-11 rounded-[var(--radius-sm)] border border-field px-4 font-bold hover:border-danger hover:text-danger disabled:opacity-50"
            >
              {stopping ? 'Stopping…' : 'Stop'}
            </button>
          )}
        </div>
        {segments > 0 && (
          <div aria-hidden className="flex gap-1">
            {Array.from({ length: segments }, (_, i) => (
              <span
                key={i}
                className={`h-1.5 flex-1 rounded-full ${i < step!.done + 1 ? 'bg-accent' : 'bg-absent-soft'}`}
              />
            ))}
          </div>
        )}
        <p className="text-sm text-muted">
          {left ?? 'This usually takes two to four minutes.'} You can read the lease or ask a
          question meanwhile, though answers wait their turn.
        </p>
        <ol className="space-y-1 text-sm">
          <Step state={checking ? 'done' : 'current'}>Read the lease for the key terms</Step>
          <Step state={checking ? 'current' : 'todo'}>
            Check the clauses for deadlines and blanks
            {checking && `, group ${group} of ${step.total}`}
          </Step>
        </ol>
      </div>

      <section aria-labelledby="running-terms" className="space-y-3">
        <div>
          <h2 id="running-terms" className="text-xl font-bold">
            Key terms
          </h2>
          <p className="text-sm text-muted">
            {partial
              ? 'Ready to read while the clauses are checked.'
              : 'These appear when the lease has been read.'}
          </p>
        </div>
        {partial ? (
          <ul className="space-y-3">
            {partial.key_terms.map((term) => (
              <KeyTermCard
                key={term.key}
                term={term}
                onShow={onShow}
                checkedPages={partial.read_whole_lease ? pageCount : null}
              />
            ))}
          </ul>
        ) : (
          <Placeholders count={3} />
        )}
      </section>
      <section aria-labelledby="running-flags" className="space-y-3">
        <div>
          <h2 id="running-flags" className="text-xl font-bold">
            Deadlines and blanks to check
          </h2>
          <p className="text-sm text-muted">These appear once all clauses are checked.</p>
        </div>
        <Placeholders count={2} />
      </section>
    </div>
  )
}

function Step({ state, children }: { state: 'done' | 'current' | 'todo'; children: ReactNode }) {
  return (
    <li
      className={`flex items-center gap-2 ${state === 'current' ? 'font-bold' : state === 'todo' ? 'text-muted' : ''}`}
    >
      <span
        aria-hidden
        className={`inline-flex size-4 items-center justify-center rounded-full text-[10px] ${
          state === 'done'
            ? 'bg-stated-soft text-stated'
            : state === 'current'
              ? 'ring-2 ring-accent'
              : 'ring-1 ring-field'
        }`}
      >
        {state === 'done' ? '✓' : ''}
      </span>
      <span className="sr-only">
        {state === 'done' ? 'Done: ' : state === 'current' ? 'Now: ' : 'Next: '}
      </span>
      {children}
    </li>
  )
}

function Placeholders({ count }: { count: number }) {
  return (
    <ul aria-hidden className="space-y-3">
      {Array.from({ length: count }, (_, i) => (
        <li
          key={i}
          className="space-y-3 rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]"
        >
          <div className="flex justify-between gap-4">
            <div className="h-5 w-32 rounded-[var(--radius-sm)] bg-absent-soft" />
            <div className="h-4 w-20 rounded-[var(--radius-sm)] bg-absent-soft" />
          </div>
          <div className="h-4 w-full max-w-prose rounded-[var(--radius-sm)] bg-absent-soft" />
          <div className="h-4 w-2/3 rounded-[var(--radius-sm)] bg-absent-soft" />
        </li>
      ))}
    </ul>
  )
}
