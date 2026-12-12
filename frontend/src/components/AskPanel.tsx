import { useEffect, useRef, useState } from 'react'

import { ApiError, api, type Answer } from '../api/client'
import type { TextSpan } from '../lib/citations'
import { AnswerView } from './AnswerView'
import { ErrorMessage } from './Layout'

const EXAMPLES = [
  'Can I have a pet?',
  'How much notice do I need to give before moving out?',
  'When will I get my deposit back?',
]

interface Exchange {
  question: string
  answer: Answer
}

/** Questions and answers for one lease. The history lasts while the page is open. */
export function AskPanel({
  documentId,
  onShow,
}: {
  documentId: string
  onShow: (s: TextSpan) => void
}) {
  const [question, setQuestion] = useState('')
  const [history, setHistory] = useState<Exchange[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const end = useRef<HTMLDivElement>(null)

  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
  }, [history.length, busy])

  async function ask(text: string) {
    const trimmed = text.trim()
    if (!trimmed || busy) return
    setBusy(true)
    setError(null)
    try {
      const answer = await api.ask(documentId, trimmed)
      setHistory((h) => [...h, { question: trimmed, answer }])
      setQuestion('')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'The question could not be answered.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 space-y-8 overflow-y-auto px-5 py-5">
        {history.length === 0 && !busy && (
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
                  onClick={() => void ask(example)}
                  className="min-h-11 rounded-[var(--radius-sm)] border border-field bg-surface px-3 text-sm transition-colors duration-150 hover:border-accent hover:text-accent"
                >
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        {history.map((exchange, i) => (
          <article key={i} className="space-y-3">
            <h3 className="text-lg font-bold">{exchange.question}</h3>
            <AnswerView answer={exchange.answer} onShow={onShow} />
          </article>
        ))}
        {busy && (
          <p role="status" className="text-muted">
            Reading the lease…
          </p>
        )}
        <div ref={end} />
      </div>
      <form
        className="space-y-2 bg-surface px-5 pt-3 pb-4 shadow-[0_-1px_0_var(--color-line)]"
        onSubmit={(e) => {
          e.preventDefault()
          void ask(question)
        }}
      >
        {error && <ErrorMessage message={error} onDismiss={() => setError(null)} />}
        <label htmlFor="question" className="block text-sm font-bold">
          Your question
        </label>
        <div className="flex gap-2">
          <input
            id="question"
            type="text"
            value={question}
            maxLength={1000}
            autoComplete="off"
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g. Who pays for repairs?"
            className="min-h-11 flex-1 rounded-[var(--radius-sm)] border border-field bg-surface px-3"
          />
          <button
            type="submit"
            disabled={busy || !question.trim()}
            className="min-h-11 w-24 rounded-[var(--radius-sm)] bg-accent px-4 font-bold text-white transition-colors duration-150 hover:bg-accent-strong disabled:opacity-50"
          >
            {busy ? 'Asking…' : 'Ask'}
          </button>
        </div>
      </form>
    </div>
  )
}
