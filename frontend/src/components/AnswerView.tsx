/**
 * One answer, finished or still being written. "The lease says" statements are in the lease voice
 * (serif) and end with numbered source chips; LeaseLens's explanations are in its own voice (sans)
 * and labelled as such. A claim about the lease without a valid citation is shown as unverified,
 * never as what the lease says. The quoted sentences are listed, numbered, under "Sources".
 */
import type { Answer, Citation, Statement } from '../api/client'
import { numberSources, VERDICT } from '../lib/answers'
import type { TextSpan } from '../lib/citations'
import { CitationChip } from './CitationChip'
import { LeaseQuote } from './LeaseQuote'

export interface AnswerDraft {
  status?: Answer['status']
  statements: Statement[]
  notices?: string[]
}

export function AnswerView({
  answer,
  onShow,
  streaming = false,
}: {
  answer: AnswerDraft
  onShow: (s: TextSpan) => void
  streaming?: boolean
}) {
  const sources = numberSources(answer.statements)
  return (
    <div className="space-y-3">
      {answer.status && <p className="font-bold">{VERDICT[answer.status]}</p>}
      <div className="space-y-3" aria-live={streaming ? 'polite' : undefined}>
        {answer.statements.map((statement, i) => (
          <StatementView key={i} statement={statement} sources={sources} onShow={onShow} />
        ))}
      </div>
      {answer.notices && answer.notices.length > 0 && (
        <ul className="space-y-1 text-sm text-muted" aria-label="Notes about this answer">
          {answer.notices.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
      {sources.size > 0 && !streaming && (
        <details className="group">
          <summary className="min-h-11 py-2 text-sm font-bold text-muted hover:text-accent">
            Sources ({sources.size})
          </summary>
          <ol className="space-y-1">
            {[...sources.values()].map(({ n, c }) => (
              <li key={c.sentence_id} className="flex gap-1">
                <span className="mt-2 w-6 shrink-0 text-right text-sm font-bold text-muted tabular-nums">
                  {n}
                </span>
                <LeaseQuote quote={c} onShow={onShow} />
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
  onShow: (s: TextSpan) => void
}) {
  if (statement.kind === 'explanation') {
    return (
      <p className="statement-in text-muted">
        <span className="font-bold text-ink">LeaseLens: </span>
        {statement.text}
      </p>
    )
  }
  if (!statement.verified) {
    return (
      <p className="statement-in text-danger">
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
