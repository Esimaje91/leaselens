/**
 * One answer. "The lease says" statements are in the lease voice (serif), each with the sentences
 * that back it; LeaseLens's explanations are in its own voice (sans) and labelled as such. A claim
 * about the lease without a valid citation is shown as unverified, never as what the lease says.
 */
import type { Answer } from '../api/client'
import type { TextSpan } from '../lib/citations'
import { LeaseQuote } from './LeaseQuote'

const VERDICT: Record<Answer['status'], string> = {
  answered: 'The lease answers this.',
  partially_answered: 'The lease answers part of this.',
  not_in_lease: 'The lease doesn’t address this.',
}

export function AnswerView({ answer, onShow }: { answer: Answer; onShow: (s: TextSpan) => void }) {
  return (
    <div className="space-y-4">
      <p className="font-bold">{VERDICT[answer.status]}</p>
      {answer.statements.map((statement, i) =>
        statement.kind === 'lease_says' ? (
          <section key={i} aria-label="What the lease says" className="space-y-1">
            {statement.verified ? (
              <p className="font-lease text-lg leading-snug">{statement.text}</p>
            ) : (
              <p className="text-danger">
                <span className="font-bold">Couldn’t verify against the lease: </span>
                {statement.text}
              </p>
            )}
            <div className="space-y-1">
              {statement.citations.map((c) => (
                <LeaseQuote key={c.sentence_id} quote={c} onShow={onShow} />
              ))}
            </div>
          </section>
        ) : (
          <section key={i} aria-label="Explanation" className="text-muted">
            <p>
              <span className="font-bold text-ink">LeaseLens: </span>
              {statement.text}
            </p>
          </section>
        ),
      )}
      {answer.notices.length > 0 && (
        <ul className="space-y-1 text-sm text-muted" aria-label="Notes about this answer">
          {answer.notices.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
