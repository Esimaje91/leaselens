/**
 * The lease's own words. Set in the serif "lease voice" so it is never confused with what
 * LeaseLens says (sans). Clicking it highlights the sentence in the PDF.
 */
import type { ShowFn } from '../lib/citations'
import { showLabel, whereInLease, type QuotedSentence } from '../lib/quotes'

export function LeaseQuote({
  quote,
  onShow,
  context,
}: {
  quote: QuotedSentence
  onShow: ShowFn
  /** Where it is shown from, for the banner over the PDF, e.g. "Highlighted from your summary: Rent". */
  context: string
}) {
  const where = whereInLease(quote)
  return (
    <button
      type="button"
      onClick={() => onShow(quote, showLabel(context, quote))}
      aria-label={`Show in the lease: ${where}`}
      className="group block w-full rounded-[var(--radius-sm)] bg-bg px-3 py-2 text-left transition-colors duration-150 hover:bg-accent-soft"
    >
      <q className="font-lease text-[1.0625rem] leading-relaxed text-ink">
        {quote.text.split(/\s+/).join(' ')}
      </q>
      <span className="mt-1 flex items-center gap-1 text-sm text-muted group-hover:text-accent">
        <LocateIcon />
        {where}
      </span>
    </button>
  )
}

export function LocateIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width="14"
      height="14"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
    >
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v3M12 19v3M2 12h3M19 12h3" />
    </svg>
  )
}
