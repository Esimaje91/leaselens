import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, api, type Chunk, type DocumentDetail } from '../api/client'
import { AskPanel } from '../components/AskPanel'
import { ErrorMessage } from '../components/Layout'
import { PdfViewer, type PageHighlight } from '../components/PdfViewer'
import { SummaryPanel } from '../components/SummaryPanel'
import type { TextSpan } from '../lib/citations'
import { highlightSpan } from '../lib/highlight'
import { useTitle } from '../lib/useTitle'

const TABS = [
  { id: 'summary', label: 'Summary' },
  { id: 'ask', label: 'Ask' },
  { id: 'clauses', label: 'Clauses' },
] as const
type TabId = (typeof TABS)[number]['id']

export function LeasePage() {
  const { id = '' } = useParams()
  const [document, setDocument] = useState<DocumentDetail | null>(null)
  const [chunks, setChunks] = useState<Chunk[]>([])
  const [highlights, setHighlights] = useState<PageHighlight[]>([])
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState<TabId>('summary')
  const questionBox = useRef<HTMLTextAreaElement>(null)
  useTitle(document?.filename ?? null)

  // ⌘K / Ctrl+K: open the Ask tab and put the cursor in the question box.
  useEffect(() => {
    function onKey(e: globalThis.KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setTab('ask')
        window.requestAnimationFrame(() => questionBox.current?.focus())
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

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
      setError(e instanceof ApiError ? e.message : 'Could not show that passage in the lease.')
    }
  }

  if (error && !document) {
    return (
      <div className="mx-auto max-w-2xl space-y-4 p-6">
        <ErrorMessage message={error} />
        <Link to="/" className="text-accent underline">
          Back to your leases
        </Link>
      </div>
    )
  }
  if (!document) {
    return <p className="p-6 text-muted">Loading…</p>
  }
  return (
    <div className="grid h-full grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <section className="min-h-0" aria-label="Lease PDF">
        <PdfViewer url={api.fileUrl(id)} highlights={highlights} />
      </section>
      <aside className="flex min-h-0 flex-col bg-bg shadow-[-1px_0_0_var(--color-line)]">
        <div className="px-5 pt-4">
          <Link to="/" className="text-sm text-muted hover:text-accent">
            ← Your leases
          </Link>
          <h1 className="mt-1 truncate text-xl font-bold" title={document.filename}>
            {document.filename}
          </h1>
          <p className="text-sm text-muted">{document.page_count} pages</p>
        </div>
        <Tabs current={tab} onChange={setTab} />
        {error && (
          <div className="px-5 pt-3">
            <ErrorMessage message={error} onDismiss={() => setError(null)} />
          </div>
        )}
        {/* All panels stay mounted (hidden when inactive), so an answer being written or an
            analysis being polled carries on while another tab is open. */}
        {TABS.map(({ id: panel }) => (
          <div
            key={panel}
            role="tabpanel"
            id={`panel-${panel}`}
            aria-labelledby={`tab-${panel}`}
            hidden={tab !== panel}
            className="min-h-0 flex-1 overflow-y-auto bg-surface"
          >
            {panel === 'summary' && <SummaryPanel documentId={id} onShow={(s) => void show(s)} />}
            {panel === 'ask' && (
              <AskPanel documentId={id} onShow={(s) => void show(s)} inputRef={questionBox} />
            )}
            {panel === 'clauses' && (
              <ClauseOutline chunks={chunks} onSelect={(c) => void show(c)} />
            )}
          </div>
        ))}
      </aside>
    </div>
  )
}

/** A tab list with arrow-key navigation, per the WAI-ARIA tabs pattern. */
function Tabs({ current, onChange }: { current: TabId; onChange: (id: TabId) => void }) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({})
  function onKey(e: KeyboardEvent) {
    const index = TABS.findIndex((t) => t.id === current)
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    const next = TABS[(index + step + TABS.length) % TABS.length]
    if (next) {
      onChange(next.id)
      refs.current[next.id]?.focus()
    }
  }
  return (
    <div role="tablist" aria-label="Lease tools" className="mt-3 flex gap-1 px-4" onKeyDown={onKey}>
      {TABS.map((t) => {
        const selected = t.id === current
        return (
          <button
            key={t.id}
            ref={(el) => {
              refs.current[t.id] = el
            }}
            role="tab"
            id={`tab-${t.id}`}
            aria-selected={selected}
            aria-controls={`panel-${t.id}`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(t.id)}
            className={`min-h-11 rounded-t-[var(--radius-sm)] px-4 font-bold transition-colors duration-150 ${
              selected
                ? 'bg-surface text-ink shadow-[inset_0_-3px_0_var(--color-accent)]'
                : 'text-muted hover:text-ink'
            }`}
          >
            {t.label}
          </button>
        )
      })}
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
    <nav aria-label="Clauses" className="px-3 py-3">
      <ul className="space-y-0.5">
        {chunks.map((c) => (
          <li key={c.index}>
            <button
              type="button"
              onClick={() => onSelect(c)}
              aria-label={clauseLabel(c)}
              className="min-h-11 w-full rounded-[var(--radius-sm)] px-3 py-2 text-left transition-colors duration-150 hover:bg-bg"
            >
              <span className="font-bold">
                {c.kind === 'preamble' ? 'Opening text' : `Clause ${c.section_number ?? ''}`}
              </span>
              {c.section_title && <span className="font-lease"> {c.section_title}</span>}
              <span className="block text-sm text-muted">
                {c.page_start === c.page_end
                  ? `Page ${c.page_start}`
                  : `Pages ${c.page_start} to ${c.page_end}`}
                {c.part_count > 1 && `, part ${c.part} of ${c.part_count}`}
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
