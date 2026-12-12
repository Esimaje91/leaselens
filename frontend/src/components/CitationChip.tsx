/**
 * A numbered source marker after a statement. Hovering or focusing it previews the quoted lease
 * sentence; clicking it highlights the sentence in the PDF. The preview is fixed-positioned, so the
 * scrolling answer panel never clips it.
 */
import { useId, useRef, useState } from 'react'

import type { ShowFn } from '../lib/citations'
import { showLabel, whereInLease, type QuotedSentence } from '../lib/quotes'

const PREVIEW_WIDTH = 320

export function CitationChip({
  number,
  quote,
  onShow,
}: {
  number: number
  quote: QuotedSentence
  onShow: ShowFn
}) {
  const id = useId()
  const chip = useRef<HTMLButtonElement>(null)
  const [at, setAt] = useState<{ top: number; left: number } | null>(null)
  const where = whereInLease(quote)

  function open() {
    const rect = chip.current?.getBoundingClientRect()
    if (!rect) return
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - PREVIEW_WIDTH - 8))
    setAt({ top: rect.bottom + 6, left })
  }

  return (
    <>
      <button
        ref={chip}
        type="button"
        onClick={() =>
          onShow(quote, showLabel(`Highlighted from your answer: source ${number}`, quote))
        }
        onMouseEnter={open}
        onMouseLeave={() => setAt(null)}
        onFocus={open}
        onBlur={() => setAt(null)}
        onKeyDown={(e) => e.key === 'Escape' && setAt(null)}
        aria-label={`Source ${number}: ${where}. Show in the lease`}
        aria-describedby={at ? id : undefined}
        className="mx-0.5 inline-flex min-h-6 min-w-6 items-center justify-center rounded-[var(--radius-sm)] bg-accent-soft px-1.5 align-[0.1em] font-sans text-xs font-bold text-accent tabular-nums transition-colors duration-150 hover:bg-accent hover:text-on-accent"
      >
        {number}
      </button>
      {at && (
        <span
          id={id}
          role="tooltip"
          style={{ top: at.top, left: at.left, width: PREVIEW_WIDTH }}
          className="fixed z-50 block rounded-[var(--radius-md)] bg-surface p-3 text-left font-sans text-sm shadow-[0_0_0_1px_var(--color-line),0_8px_24px_rgb(21_35_46/0.12)]"
        >
          <q className="block font-lease text-base leading-snug text-ink">
            {quote.text.split(/\s+/).join(' ')}
          </q>
          <span className="mt-1 block text-muted">{where}. Click to show it in the lease.</span>
        </span>
      )}
    </>
  )
}
