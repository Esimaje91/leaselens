/**
 * The lease's key terms. Analysis runs on the server in the background (a few minutes with a local
 * model): this panel starts it, polls until it finishes, and shows the saved result next time.
 */
import { useEffect, useState } from 'react'

import { ApiError, api, type Analysis, type KeyTerm, type ReviewFlag } from '../api/client'
import type { TextSpan } from '../lib/citations'
import { ErrorMessage } from './Layout'
import { LeaseQuote } from './LeaseQuote'

export const POLL_MS = 3000

const STATUS: Record<KeyTerm['status'], { label: string; color: string; mark: string }> = {
  stated: { label: 'In the lease', color: 'text-stated', mark: 'bg-stated' },
  blank_in_form: { label: 'Left blank in the form', color: 'text-blank', mark: 'bg-blank' },
  not_in_lease: { label: 'Not in the lease', color: 'text-muted', mark: 'bg-muted' },
  unclear: { label: 'Unclear', color: 'text-unclear', mark: 'bg-unclear' },
}

async function loadAnalysis(documentId: string): Promise<State> {
  try {
    return { kind: 'analysis', analysis: await api.getAnalysis(documentId) }
  } catch (e) {
    if (e instanceof ApiError && e.code === 'analysis_not_found') return { kind: 'none' }
    return { kind: 'error', message: e instanceof ApiError ? e.message : 'Could not load.' }
  }
}

type State =
  | { kind: 'loading' }
  | { kind: 'none' }
  | { kind: 'analysis'; analysis: Analysis }
  | { kind: 'error'; message: string }

export function SummaryPanel({
  documentId,
  onShow,
}: {
  documentId: string
  onShow: (s: TextSpan) => void
}) {
  const [state, setState] = useState<State>({ kind: 'loading' })

  const [version, setVersion] = useState(0) // bump to re-fetch (polling)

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
      setState({ kind: 'analysis', analysis: await api.startAnalysis(documentId, refresh) })
    } catch (e) {
      setState({ kind: 'error', message: e instanceof ApiError ? e.message : 'Could not start.' })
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
        <p className="max-w-prose">
          Get the lease’s key terms in plain English: rent, deposit, how to end the lease and more,
          each with the sentences it comes from.
        </p>
        <StartButton onClick={() => void start(false)} label="Summarise this lease" />
        <p className="text-sm text-muted">Takes a few minutes. It runs on this computer.</p>
      </div>
    )
  }
  const { analysis } = state
  if (analysis.status === 'running') {
    return <AnalysisRunning analysis={analysis} />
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
    <div className="space-y-6 px-5 py-5">
      <ol className="space-y-4">
        {analysis.result.key_terms.map((term) => (
          <KeyTermCard key={term.key} term={term} onShow={onShow} />
        ))}
      </ol>
      <section aria-labelledby="flags-heading" className="space-y-3">
        <h2 id="flags-heading" className="text-xl font-bold">
          Deadlines and blanks to check
        </h2>
        {analysis.result.flags.length === 0 ? (
          <p className="text-muted">No deadlines, fees or empty blanks were found to point out.</p>
        ) : (
          <>
            <p className="max-w-prose text-muted">
              Deadlines and charges that fall on you, and parts of the form still left blank. Each
              one quotes the lease; click a quote to see it on the page.
            </p>
            <ul className="space-y-4">
              {analysis.result.flags.map((flag, i) => (
                <FlagCard key={i} flag={flag} onShow={onShow} />
              ))}
            </ul>
          </>
        )}
      </section>
      <p className="text-sm text-muted">
        Summarised by {analysis.model} on{' '}
        {new Date(analysis.completed_at ?? analysis.started_at).toLocaleDateString()}. Check
        anything important against the lease itself.{' '}
        <button
          type="button"
          className="underline hover:text-accent"
          onClick={() => void start(true)}
        >
          Summarise again
        </button>
      </p>
    </div>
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

/** While the analysis runs: the step it is on, and placeholder cards in the final layout. */
export function AnalysisRunning({ analysis }: { analysis: Analysis }) {
  const step = analysis.progress
  const stage =
    step?.stage === 'clauses'
      ? `Checking the clauses (group ${Math.min(step.done + 1, step.total)} of ${step.total})`
      : 'Reading the key terms'
  return (
    <div className="space-y-4 px-5 py-5">
      <div role="status" className="space-y-1">
        <p className="font-bold">{stage}…</p>
        <p className="text-sm text-muted">
          Started {new Date(analysis.started_at).toLocaleTimeString()}. This usually takes two to
          four minutes; you can ask questions meanwhile, though answers will wait their turn.
        </p>
      </div>
      <ol aria-hidden className="space-y-4">
        {[0, 1, 2].map((i) => (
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
      </ol>
    </div>
  )
}

const FLAG_KIND: Record<ReviewFlag['category'], string> = {
  deadline_or_penalty: 'Deadline or charge',
  blank_or_incomplete: 'Still blank',
}

/** A deadline, charge or blank: the lease's own words, and a question the renter could ask. */
export function FlagCard({ flag, onShow }: { flag: ReviewFlag; onShow: (s: TextSpan) => void }) {
  const cited = flag.citations[0]
  return (
    <li className="space-y-2 rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="text-lg font-bold">{flag.topic}</h3>
        <p className="text-sm font-bold text-muted">{FLAG_KIND[flag.category]}</p>
      </div>
      {cited && <LeaseQuote quote={{ ...cited, text: flag.quote }} onShow={onShow} />}
      <p className="max-w-prose">
        <span className="font-bold">You could ask: </span>
        {flag.question_to_ask}
      </p>
    </li>
  )
}

export function KeyTermCard({ term, onShow }: { term: KeyTerm; onShow: (s: TextSpan) => void }) {
  const status = STATUS[term.status]
  return (
    <li className="rounded-[var(--radius-md)] bg-surface p-4 shadow-[0_0_0_1px_var(--color-line)]">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="text-lg font-bold">{term.label}</h3>
        <p className={`flex items-center gap-2 text-sm font-bold ${status.color}`}>
          <span aria-hidden className={`inline-block size-2.5 rounded-[2px] ${status.mark}`} />
          {status.label}
        </p>
      </div>
      {term.summary && <p className="mt-2 max-w-prose">{term.summary}</p>}
      {term.citations.length > 0 && (
        <details className="mt-2">
          <summary className="min-h-11 py-2 text-sm text-accent">
            {term.citations.length === 1
              ? 'The sentence it comes from'
              : `The ${term.citations.length} sentences it comes from`}
          </summary>
          <div className="space-y-1">
            {term.citations.map((c) => (
              <LeaseQuote key={c.sentence_id} quote={c} onShow={onShow} />
            ))}
          </div>
        </details>
      )}
      {term.notices.map((n) => (
        <p key={n} className="mt-2 text-sm text-danger">
          Check this: {n}
        </p>
      ))}
    </li>
  )
}
