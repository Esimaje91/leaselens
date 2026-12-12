import type { TextSpan } from './citations'

export interface QuotedSentence extends TextSpan {
  text: string
  section_number: string | null
  section_title: string | null
}

export function whereInLease(q: QuotedSentence): string {
  const clause = q.section_number ? `Clause ${q.section_number}` : 'Opening text'
  const page =
    q.page_start === q.page_end ? `page ${q.page_start}` : `pages ${q.page_start} to ${q.page_end}`
  return `${clause}, ${page}`
}

/** "Highlighted from your summary: Rent" + a quote -> "...: Rent, clause 4, page 2". */
export function showLabel(context: string, q: QuotedSentence): string {
  const where = whereInLease(q)
  return `${context}, ${where.charAt(0).toLowerCase()}${where.slice(1)}`
}
