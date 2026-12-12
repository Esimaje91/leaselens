/**
 * The lease's clauses in reading order, with a filter. Each row shows the clause number, its title
 * (or first words), its pages, and what's worth knowing at a glance: a blank still to fill in
 * (found in the text), a term the summary found unclear, and which clause is in view in the PDF.
 * Selecting a row highlights the clause in the PDF.
 */
import { useEffect, useMemo, useState } from 'react'

import { api, type Analysis, type Chunk } from '../api/client'
import type { ShowFn } from '../lib/citations'

interface ClauseRow {
  key: string
  number: string | null
  title: string
  pageStart: number
  pageEnd: number
  hasBlank: boolean
  span: Chunk // the first part; the highlight covers all parts below
  endOffset: number
  endPage: number
  text: string
}

/** One row per clause: the parts of a long clause are joined. */
function clauseRows(chunks: Chunk[]): ClauseRow[] {
  const rows: ClauseRow[] = []
  for (const c of chunks) {
    const last = rows.at(-1)
    if (c.part > 1 && last && last.number === c.section_number) {
      last.pageEnd = c.page_end
      last.endPage = c.page_end
      last.endOffset = c.end_offset
      last.hasBlank ||= c.text.includes('___')
      last.text += ` ${c.text}`
      continue
    }
    const words = c.text
      .replace(/^\s*\d+\.\s*/, '')
      .split(/\s+/)
      .slice(0, 6)
      .join(' ')
    rows.push({
      key: `${c.index}`,
      number: c.kind === 'preamble' ? null : c.section_number,
      title: c.kind === 'preamble' ? 'Opening text' : (c.section_title ?? `${words}…`),
      pageStart: c.page_start,
      pageEnd: c.page_end,
      hasBlank: c.text.includes('___'),
      span: c,
      endOffset: c.end_offset,
      endPage: c.page_end,
      text: c.text,
    })
  }
  return rows
}

function unclearClauses(analysis: Analysis | null): Set<string> {
  const clauses = new Set<string>()
  for (const term of analysis?.result?.key_terms ?? []) {
    if (term.status !== 'unclear') continue
    for (const c of term.citations) if (c.section_number) clauses.add(c.section_number)
  }
  return clauses
}

export function ClauseList({
  documentId,
  chunks,
  pageInView,
  active,
  onShow,
}: {
  documentId: string
  chunks: Chunk[]
  pageInView: number
  active: boolean
  onShow: ShowFn
}) {
  const [filter, setFilter] = useState('')
  const [analysis, setAnalysis] = useState<Analysis | null>(null)
  const rows = useMemo(() => clauseRows(chunks), [chunks])

  // The summary's "unclear" terms, fetched whenever the tab is opened (it may have changed).
  useEffect(() => {
    if (!active) return
    let cancelled = false
    api.getAnalysis(documentId).then(
      (a) => !cancelled && setAnalysis(a),
      () => !cancelled && setAnalysis(null),
    )
    return () => {
      cancelled = true
    }
  }, [active, documentId])

  const unclear = unclearClauses(analysis)
  const query = filter.trim().toLowerCase()
  const shown = query
    ? rows.filter((r) => `${r.number ?? ''} ${r.title} ${r.text}`.toLowerCase().includes(query))
    : rows
  const numbered = rows.filter((r) => r.number).length
  const inView = rows.find((r) => pageInView >= r.pageStart && pageInView <= r.pageEnd)

  return (
    <div className="space-y-4 px-5 py-5">
      <div className="space-y-1">
        <h2 className="text-xl font-bold">Clauses in this lease</h2>
        <p className="text-sm text-muted">
          {numbered} clauses, in the order they appear. Pick one to see it in the lease.
        </p>
      </div>
      <input
        type="search"
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
        placeholder="Filter clauses, for example deposit"
        aria-label="Filter clauses"
        className="min-h-11 w-full rounded-[var(--radius-sm)] border border-field bg-surface px-3"
      />
      {shown.length === 0 ? (
        <p className="text-muted">No clause mentions “{filter.trim()}”.</p>
      ) : (
        <ul
          aria-label="Clauses"
          className="rounded-[var(--radius-md)] bg-surface p-1 shadow-[0_0_0_1px_var(--color-line)]"
        >
          {shown.map((r) => {
            const here = r === inView
            const pages =
              r.pageStart === r.pageEnd ? `p. ${r.pageStart}` : `pp. ${r.pageStart}–${r.pageEnd}`
            const name = r.number ? `clause ${r.number}, ${r.title}` : r.title
            return (
              <li key={r.key}>
                <button
                  type="button"
                  onClick={() =>
                    onShow(
                      { ...r.span, page_end: r.endPage, end_offset: r.endOffset },
                      `Jumped to: ${name}, ${r.pageStart === r.pageEnd ? 'page' : 'pages'} ${r.pageStart}${r.pageStart === r.pageEnd ? '' : `–${r.pageEnd}`}`,
                    )
                  }
                  aria-current={here ? 'location' : undefined}
                  className={`flex min-h-11 w-full items-center gap-3 rounded-[var(--radius-sm)] px-3 py-2 text-left transition-colors duration-150 hover:bg-bg ${here ? 'bg-accent-soft' : ''}`}
                >
                  <span className="w-6 shrink-0 text-right text-sm text-muted tabular-nums">
                    {r.number ?? ''}
                  </span>
                  <span className={`flex-1 ${here ? 'font-bold' : ''}`}>{r.title}</span>
                  {here && <Badge>In view</Badge>}
                  {r.hasBlank && <Badge tone="blank">Has a blank</Badge>}
                  {r.number && unclear.has(r.number) && <Badge tone="unclear">Unclear</Badge>}
                  <span className="shrink-0 text-sm text-muted tabular-nums">{pages}</span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

function Badge({ children, tone }: { children: string; tone?: 'blank' | 'unclear' }) {
  const colors =
    tone === 'blank'
      ? 'bg-blank-soft text-blank'
      : tone === 'unclear'
        ? 'bg-unclear-soft text-unclear'
        : 'text-accent'
  return (
    <span className={`shrink-0 rounded-[var(--radius-sm)] px-2 py-0.5 text-xs font-bold ${colors}`}>
      {children}
    </span>
  )
}
