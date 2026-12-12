/**
 * The question box, pinned under the conversation. It grows with the text (up to about six lines);
 * Enter sends, Shift+Enter starts a new line. While an answer is being written, Ask becomes Stop.
 */
import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'

const MAX_HEIGHT_PX = 168

export function Composer({
  busy,
  onAsk,
  onStop,
  inputRef,
}: {
  busy: boolean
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

  useEffect(() => {
    if (!busy) box.current?.focus()
  }, [busy, box])

  function submit() {
    if (!busy && text.trim() && onAsk(text)) setText('')
  }

  return (
    <form
      className="space-y-1 bg-surface px-5 pt-3 pb-3 shadow-[0_-1px_0_var(--color-line)]"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <label htmlFor="question" className="block text-sm font-bold">
        Your question
      </label>
      <div className="flex items-end gap-2">
        <textarea
          id="question"
          ref={box}
          rows={1}
          value={text}
          maxLength={1000}
          autoComplete="off"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              submit()
            }
          }}
          placeholder="e.g. Who pays for repairs?"
          className="min-h-11 flex-1 resize-none rounded-[var(--radius-sm)] border border-field bg-surface px-3 py-2 leading-snug"
        />
        {busy ? (
          <button
            type="button"
            onClick={onStop}
            className="min-h-11 w-24 rounded-[var(--radius-sm)] border border-field bg-surface px-4 font-bold text-ink transition-colors duration-150 hover:border-danger hover:text-danger"
          >
            Stop
          </button>
        ) : (
          <button
            type="submit"
            disabled={!text.trim()}
            className="min-h-11 w-24 rounded-[var(--radius-sm)] bg-accent px-4 font-bold text-on-accent transition-colors duration-150 hover:bg-accent-strong disabled:opacity-50"
          >
            Ask
          </button>
        )}
      </div>
      <p className="text-xs text-muted">
        Enter sends; Shift+Enter starts a new line. Press ⌘K (Ctrl+K) to come back here.
      </p>
    </form>
  )
}
