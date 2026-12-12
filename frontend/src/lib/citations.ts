/**
 * Turning a cited span of the lease into per-page highlight requests.
 *
 * Every citation (and every chunk) carries where it starts and ends: a page number and a character
 * offset into that page's stored text. A span can cross pages; the highlight endpoint works one
 * page at a time.
 */

export interface TextSpan {
  page_start: number
  start_offset: number
  page_end: number
  end_offset: number
}

export interface PageRange {
  page: number
  start: number
  end: number
}

/** One range per page the span touches. ``pageLengths[n]`` is the length of page n's text. */
export function pageRanges(span: TextSpan, pageLengths: Record<number, number>): PageRange[] {
  const ranges: PageRange[] = []
  for (let page = span.page_start; page <= span.page_end; page++) {
    const length = pageLengths[page] ?? 0
    const start = page === span.page_start ? span.start_offset : 0
    const end = page === span.page_end ? span.end_offset : length
    if (end > start) {
      ranges.push({ page, start, end })
    }
  }
  return ranges
}

export interface Box {
  left: number
  top: number
  width: number
  height: number
}

/**
 * A rectangle in PDF points (origin top-left, y downwards, as the backend returns it) to CSS
 * pixels on a page rendered at ``scale`` CSS pixels per point. A little padding makes thin lines
 * easier to see.
 */
export function toBox(
  rect: { x0: number; y0: number; x1: number; y1: number },
  scale: number,
  padding = 1.5,
): Box {
  return {
    left: rect.x0 * scale - padding,
    top: rect.y0 * scale - padding,
    width: (rect.x1 - rect.x0) * scale + 2 * padding,
    height: (rect.y1 - rect.y0) * scale + 2 * padding,
  }
}

/** Show a span of the lease in the PDF; ``label`` says where it was asked from, for the banner
 * above the PDF (e.g. "Highlighted from your summary: Rent, clause 4, page 2"). */
export type ShowFn = (span: TextSpan, label: string) => void
