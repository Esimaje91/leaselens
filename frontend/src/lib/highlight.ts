import { api } from '../api/client'
import type { PageHighlight } from '../components/PdfViewer'
import { pageRanges, type TextSpan } from './citations'

/** Fetch rectangles for a span of lease text, one request per page it touches. */
export async function highlightSpan(
  documentId: string,
  span: TextSpan,
  pageLengths: Record<number, number>,
): Promise<PageHighlight[]> {
  const ranges = pageRanges(span, pageLengths)
  return Promise.all(
    ranges.map(async (r) => {
      const result = await api.highlight(documentId, r.page, r.start, r.end)
      return { page: r.page, rects: result.rects }
    }),
  )
}
