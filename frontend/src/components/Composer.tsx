/**
 * The question box, pinned under the conversation. It grows with the text (up to about six lines);
 * Enter asks, Shift+Enter starts a new line. While an answer is being written the next question
 * can be typed, and Ask becomes Stop. While the local AI is down, asking is paused.
 */
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'

const MAX_HEIGHT_PX = 168

export function Composer({
  busy,
  paused = false,
  followUp = false,
  prefill,
  onAsk,
  onStop,
  inputRef,
}: {
  busy: boolean
  /** The local AI is not running: questions can't be asked. */
  paused?: boolean
  /** There is a conversation to follow up on (changes the placeholder). */
  followUp?: boolean
  /** Text to put in the box (e.g. "Answered as" being changed); ``n`` makes each request new. */
  prefill?: { text: string; n: number } | null
  onAsk: (question: string) => boolean
  onStop: () => void
  inputRef?: RefObject<HTMLTextAreaElement | null>
}) {
  const [text, setText] = useState('')
  const own = useRef<HTMLTextAreaElement | null>(null)
  const box = inputRef ?? own

  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT_PX)}px`
  }, [text, box])

  // A new prefill replaces the text (adjusting state while rendering, as React recommends).
  const [seenPrefill, setSeenPrefill] = useState(0)
  if (prefill && prefill.n !== seenPrefill) {
    setSeenPrefill(prefill.n)
    setText(prefill.text)
  }
  useEffect(() => {
    if (prefill) box.current?.focus()
  }, [prefill, box])

  function submit() {
    if (!busy && !paused && text.trim() && onAsk(text)) setText('')
  }

  const hint = paused
    ? 'Start the local AI to ask questions.'
    : busy
      ? 'Answering now. You can type your next question.'
      : 'Enter to ask. Shift + Enter for a new line.'
  return (
    <form
      className="bg-bg px-4 pt-2 pb-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <div className="rounded-[var(--radius-md)] border border-field bg-surface px-3 pt-2 pb-2 focus-within:border-accent">
        <label htmlFor="question" className="sr-only">
          Your question
        </label>
        <textarea
          id="question"
          ref={box}
          rows={1}
          value={text}
          maxLength={1000}
          autoComplete="off"
          disabled={paused}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              submit()
            }
          }}
          placeholder={
            paused
              ? 'Asking is paused until the local AI is running'
              : followUp
                ? 'Ask a follow-up'
                : 'Ask about this lease'
          }
          className="block w-full resize-none bg-transparent leading-snug outline-none placeholder:text-muted disabled:cursor-not-allowed"
        />
        <div className="mt-1 flex items-center justify-between gap-3">
          <p className="text-xs text-muted">{hint}</p>
          {busy ? (
            <button
              type="button"
              onClick={onStop}
              className="min-h-11 min-w-20 rounded-[var(--radius-sm)] bg-accent px-4 font-bold text-on-accent transition-colors duration-150 hover:bg-accent-strong"
            >
              ■ Stop
            </button>
          ) : (
            <button
              type="submit"
              disabled={paused || !text.trim()}
              className="min-h-11 min-w-20 rounded-[var(--radius-sm)] bg-accent px-4 font-bold text-on-accent transition-colors duration-150 hover:bg-accent-strong disabled:opacity-50"
            >
              ↑ Ask
            </button>
          )}
        </div>
      </div>
    </form>
  )
}
