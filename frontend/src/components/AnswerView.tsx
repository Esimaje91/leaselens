/**
 * One answer, finished or still being written. "The lease says" statements are in the lease voice
 * (serif) and end with numbered source chips; LeaseLens's explanations are in its own voice (sans)
 * and labelled as such. A claim about the lease without a valid citation is shown apart, as
 * unverified, never as what the lease says. The quoted sentences are listed under "Sources".
 */
import type { Answer, Citation, Statement } from '../api/client'
import { numberSources, VERDICT } from '../lib/answers'
import type { ShowFn } from '../lib/citations'
import { CitationChip } from './CitationChip'
import { LeaseQuote } from './LeaseQuote'

export interface AnswerDraft {
  status?: Answer['status']
  statements: Statement[]
  notices?: string[]
}

const VERDICT_STYLE: Record<Answer['status'], { icon: string; color: string }> = {
  answered: { icon: '✓', color: 'text-stated' },
  partially_answered: { icon: '◐', color: 'text-blank' },
  not_in_lease: { icon: '○', color: 'text-muted' },
}

export function AnswerView({
  answer,
  onShow,
  streaming = false,
}: {
  answer: AnswerDraft
  onShow: ShowFn
  streaming?: boolean
}) {
  const sources = numberSources(answer.statements)
  return (
    <div className="space-y-3">
      {answer.status && (
        <p className={`flex items-center gap-2 font-bold ${VERDICT_STYLE[answer.status].color}`}>
          <span aria-hidden>{VERDICT_STYLE[answer.status].icon}</span>
          {VERDICT[answer.status]}
        </p>
      )}
      <div className="space-y-2" aria-live={streaming ? 'polite' : undefined}>
        {answer.statements.map((statement, i) => {
          const previous = answer.statements[i - 1]
          const startsLeaseSays =
            statement.kind === 'lease_says' &&
            statement.verified &&
            !(previous?.kind === 'lease_says' && previous.verified)
          return (
            <div key={i}>
              {startsLeaseSays && (
                <p className="mb-1 text-xs font-bold text-muted">The lease says</p>
              )}
              <StatementView statement={statement} sources={sources} onShow={onShow} />
            </div>
          )
        })}
      </div>
      {answer.notices && answer.notices.length > 0 && (
        <ul className="space-y-1 text-sm text-muted" aria-label="Notes about this answer">
          {answer.notices.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {sources.size > 0 && !streaming && (
        <details className="group rounded-[var(--radius-sm)] bg-bg px-3">
          <summary className="flex min-h-11 items-center justify-between text-sm font-bold">
            Sources ({sources.size})
            <span aria-hidden className="text-muted transition-transform group-open:rotate-180">
              ⌄
            </span>
          </summary>
          <ol className="space-y-1 pb-2">
            {[...sources.values()].map(({ n, c }) => (
              <li key={c.sentence_id} className="flex gap-1">
                <span className="mt-2 w-6 shrink-0 text-right text-sm font-bold text-muted tabular-nums">
                  {n}
                </span>
                <LeaseQuote
                  quote={c}
                  onShow={onShow}
                  context={`Highlighted from your answer: source ${n}`}
                />
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  )
}

function StatementView({
  statement,
  sources,
  onShow,
}: {
  statement: Statement
  sources: Map<string, { n: number; c: Citation }>
  onShow: ShowFn
}) {
  if (statement.kind === 'explanation') {
    return (
      <p className="statement-in">
        <span className="font-bold">LeaseLens: </span>
        {statement.text}
      </p>
    )
  }
  if (!statement.verified) {
    return (
      <p className="statement-in rounded-[var(--radius-sm)] border border-dashed border-field px-3 py-2 text-sm">
        <span className="font-bold">Couldn’t verify against the lease: </span>
        {statement.text}
      </p>
    )
  }
  return (
    <p className="statement-in font-lease text-lg leading-snug">
      <span className="sr-only">The lease says: </span>
      {statement.text}
      {statement.citations.map((c) => (
        <CitationChip
          key={c.sentence_id}
          number={sources.get(c.sentence_id)?.n ?? 0}
          quote={c}
          onShow={onShow}
        />
      ))}
    </p>
  )
}
