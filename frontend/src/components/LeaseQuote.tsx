/**
 * The lease's own words. Set in the serif "lease voice" so it is never confused with what
 * LeaseLens says (sans). Clicking it highlights the sentence in the PDF.
 */
import type { TextSpan } from '../lib/citations'
import { whereInLease, type QuotedSentence } from '../lib/quotes'

export function LeaseQuote({
  quote,
  onShow,
}: {
  quote: QuotedSentence
  onShow: (span: TextSpan) => void
}) {
  const where = whereInLease(quote)
  return (
    <button
      type="button"
      onClick={() => onShow(quote)}
      aria-label={`Show in the lease: ${where}`}
      className="group block w-full rounded-[var(--radius-sm)] px-3 py-2 text-left transition-colors duration-150 hover:bg-accent-soft"
    >
      <q className="font-lease text-[1.0625rem] leading-relaxed text-ink">
        {quote.text.split(/\s+/).join(' ')}
      </q>
      <span className="mt-1 block text-sm text-muted group-hover:text-accent">
        {where}, show in the lease
      </span>
    </button>
  )
}
