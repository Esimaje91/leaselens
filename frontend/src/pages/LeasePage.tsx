import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, api, type Chunk, type DocumentDetail } from '../api/client'
import { ErrorMessage } from '../components/Layout'
import { PdfViewer, type PageHighlight } from '../components/PdfViewer'
import type { TextSpan } from '../lib/citations'
import { highlightSpan } from '../lib/highlight'

export function LeasePage() {
  const { id = '' } = useParams()
  const [document, setDocument] = useState<DocumentDetail | null>(null)
  const [chunks, setChunks] = useState<Chunk[]>([])
  const [highlights, setHighlights] = useState<PageHighlight[]>([])
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    Promise.all([api.getDocument(id), api.listChunks(id)]).then(
      ([doc, list]) => {
        setDocument(doc)
        setChunks(list.items)
      },
      (e: unknown) => setError(e instanceof ApiError ? e.message : 'Could not load this lease.'),
    )
  }, [id])

  const pageLengths = useMemo(
    () => Object.fromEntries((document?.pages ?? []).map((p) => [p.page_number, p.char_count])),
    [document],
  )

  async function show(span: TextSpan) {
    try {
      setHighlights(await highlightSpan(id, span, pageLengths))
    } catch (e) {
      setError(e instanceof ApiError ? e.message : 'Could not highlight that passage.')
    }
  }

  if (error && !document) {
    return (
      <div className="mx-auto max-w-2xl space-y-4 p-6">
        <ErrorMessage message={error} />
        <Link to="/" className="text-blue-700 hover:underline">
          Back to your leases
        </Link>
      </div>
    )
  }
  if (!document) {
    return <p className="p-6 text-slate-500">Loading…</p>
  }
  return (
    <div className="grid h-full grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <section className="min-h-0 border-r border-slate-200" aria-label="Lease PDF">
        <PdfViewer url={api.fileUrl(id)} highlights={highlights} />
      </section>
      <aside className="flex min-h-0 flex-col overflow-y-auto bg-white">
        <div className="border-b border-slate-200 px-4 py-3">
          <h1 className="truncate font-semibold" title={document.filename}>
            {document.filename}
          </h1>
          <p className="text-xs text-slate-500">{document.page_count} pages</p>
        </div>
        {error && (
          <div className="p-3">
            <ErrorMessage message={error} onDismiss={() => setError(null)} />
          </div>
        )}
        <ClauseOutline chunks={chunks} onSelect={(c) => void show(c)} />
      </aside>
    </div>
  )
}

/** The lease's clauses in reading order; selecting one highlights it in the PDF. */
export function ClauseOutline({
  chunks,
  onSelect,
}: {
  chunks: Chunk[]
  onSelect: (chunk: Chunk) => void
}) {
  return (
    <nav aria-label="Clauses" className="p-2">
      <h2 className="px-2 py-1 text-xs font-semibold uppercase tracking-wide text-slate-500">
        Clauses
      </h2>
      <ul>
        {chunks.map((c) => (
          <li key={c.index}>
            <button
              type="button"
              onClick={() => onSelect(c)}
              aria-label={clauseLabel(c)}
              className="w-full rounded px-2 py-1.5 text-left text-sm hover:bg-slate-100"
            >
              <span className="font-medium">
                {c.kind === 'preamble' ? 'Opening text' : `Clause ${c.section_number ?? ''}`}
              </span>
              {c.section_title && <span className="text-slate-600"> · {c.section_title}</span>}
              {c.part_count > 1 && (
                <span className="text-slate-400">
                  {' '}
                  (part {c.part} of {c.part_count})
                </span>
              )}
              <span className="block text-xs text-slate-400">
                page {c.page_start}
                {c.page_end !== c.page_start && `–${c.page_end}`}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </nav>
  )
}

function clauseLabel(c: Chunk): string {
  const name = c.kind === 'preamble' ? 'Opening text' : `Clause ${c.section_number ?? ''}`
  const title = c.section_title ? `, ${c.section_title}` : ''
  const part = c.part_count > 1 ? `, part ${c.part} of ${c.part_count}` : ''
  const pages =
    c.page_end !== c.page_start ? `pages ${c.page_start} to ${c.page_end}` : `page ${c.page_start}`
  return `${name}${title}${part}, ${pages}`
}
