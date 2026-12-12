/**
 * What you can do with a finished answer: copy it (with its quotes), ask it again, and rate it.
 * Ratings are stored locally with the answer; a thumbs-down can say what was wrong, which is how
 * answers worth adding to the evaluation set are found.
 */
import { useId, useState } from 'react'

import type { Answer, Feedback } from '../api/client'
import { answerAsText } from '../lib/answers'

export function AnswerActions({
  question,
  answer,
  feedback,
  onAskAgain,
  onRate,
  canAskAgain,
}: {
  question: string
  answer: Answer
  feedback: Feedback | null
  onAskAgain: () => void
  onRate?: (feedback: Feedback | null, note?: string) => Promise<void>
  canAskAgain: boolean
}) {
  const noteId = useId()
  const [copied, setCopied] = useState(false)
  const [noteOpen, setNoteOpen] = useState(false)
  const [note, setNote] = useState('')

  async function copy() {
    try {
      await navigator.clipboard.writeText(answerAsText(question, answer))
      setCopied(true)
      window.setTimeout(() => setCopied(false), 2000)
    } catch {
      // Clipboard refused (permissions): nothing useful to show beyond not confirming.
    }
  }

  async function rate(value: Feedback) {
    if (!onRate) return
    const next = feedback === value ? null : value
    await onRate(next)
    setNoteOpen(next === 'down')
  }

  const action =
    'min-h-11 rounded-[var(--radius-sm)] px-2 text-sm text-muted transition-colors duration-150 hover:text-accent disabled:opacity-50'
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Answer actions">
        <button type="button" className={action} onClick={() => void copy()}>
          {copied ? 'Copied' : 'Copy'}
        </button>
        <button type="button" className={action} onClick={onAskAgain} disabled={!canAskAgain}>
          Ask again
        </button>
        <span className="flex-1" />
        {onRate && (
          <>
            <button
              type="button"
              className={`${action} ${feedback === 'up' ? 'font-bold text-accent' : ''}`}
              aria-pressed={feedback === 'up'}
              onClick={() => void rate('up')}
            >
              <Thumb /> Helpful
            </button>
            <button
              type="button"
              className={`${action} ${feedback === 'down' ? 'font-bold text-accent' : ''}`}
              aria-pressed={feedback === 'down'}
              onClick={() => void rate('down')}
            >
              <Thumb down /> Not helpful
            </button>
          </>
        )}
      </div>
      {noteOpen && onRate && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            void onRate('down', note.trim()).then(() => setNoteOpen(false))
          }}
        >
          <label className="block text-sm font-bold" htmlFor={noteId}>
            What was wrong? <span className="font-normal text-muted">Optional</span>
          </label>
          <textarea
            id={noteId}
            rows={2}
            maxLength={1000}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            className="w-full rounded-[var(--radius-sm)] border border-field bg-surface px-3 py-2"
          />
          <div className="flex items-center gap-2">
            <p className="flex-1 text-xs text-muted">Notes stay on this computer.</p>
            <button type="button" className={action} onClick={() => setNoteOpen(false)}>
              Skip
            </button>
            <button
              type="submit"
              className="min-h-11 rounded-[var(--radius-sm)] border border-field px-3 text-sm font-bold hover:border-accent hover:text-accent"
            >
              Send note
            </button>
          </div>
        </form>
      )}
    </div>
  )
}

function Thumb({ down = false }: { down?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`inline align-[-0.15em] ${down ? 'rotate-180' : ''}`}
    >
      <path d="M7 10v11H4a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h3Zm0 0 4-8a3 3 0 0 1 3 3v4h5.5a2 2 0 0 1 2 2.3l-1.4 8a2 2 0 0 1-2 1.7H7" />
    </svg>
  )
}
