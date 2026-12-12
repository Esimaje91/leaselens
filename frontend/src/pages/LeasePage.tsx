import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useParams } from 'react-router'

import { ApiError, api, type Chunk, type DocumentDetail } from '../api/client'
import { AskPanel } from '../components/AskPanel'
import { ErrorMessage } from '../components/Layout'
import { PdfViewer, type PageHighlight } from '../components/PdfViewer'
import { SummaryPanel } from '../components/SummaryPanel'
import { ClauseList } from '../components/ClauseList'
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
  const [highlightLabel, setHighlightLabel] = useState<string | null>(null)
  const [pageInView, setPageInView] = useState(1)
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

  async function show(span: TextSpan, label: string) {
    try {
      setHighlights(await highlightSpan(id, span, pageLengths))
      setHighlightLabel(label)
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
  const onShow = (span: TextSpan, label: string) => void show(span, label)
  const clauseCount = chunks.filter((c) => c.kind !== 'preamble' && c.part === 1).length
  return (
    <div className="grid h-full grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <section className="min-h-0" aria-label="Lease PDF">
        <PdfViewer
          url={api.fileUrl(id)}
          highlights={highlights}
          label={highlightLabel}
          onClear={() => {
            setHighlights([])
            setHighlightLabel(null)
          }}
          onPageInView={setPageInView}
          leading={
            <>
              <Link to="/" className="shrink-0 font-bold hover:text-accent">
                ← All leases
              </Link>
              <span aria-hidden className="h-5 w-px bg-line" />
              <h1 className="truncate text-sm text-muted" title={document.filename}>
                {document.filename}
              </h1>
            </>
          }
        />
      </section>
      <aside className="flex min-h-0 flex-col bg-surface shadow-[-1px_0_0_var(--color-line)]">
        <Tabs current={tab} onChange={setTab} clauseCount={clauseCount} />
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
            className="min-h-0 flex-1 overflow-y-auto bg-bg"
          >
            {panel === 'summary' && (
              <SummaryPanel documentId={id} pageCount={document.page_count} onShow={onShow} />
            )}
            {panel === 'ask' && (
              <AskPanel
                documentId={id}
                pageCount={document.page_count}
                onShow={onShow}
                inputRef={questionBox}
              />
            )}
            {panel === 'clauses' && (
              <ClauseList
                documentId={id}
                chunks={chunks}
                pageInView={pageInView}
                active={tab === 'clauses'}
                onShow={onShow}
              />
            )}
          </div>
        ))}
      </aside>
    </div>
  )
}

/** A tab list with arrow-key navigation, per the WAI-ARIA tabs pattern. */
function Tabs({
  current,
  onChange,
  clauseCount,
}: {
  current: TabId
  onChange: (id: TabId) => void
  clauseCount: number
}) {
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
    <div
      role="tablist"
      aria-label="Lease tools"
      className="flex gap-1 px-3 shadow-[0_1px_0_var(--color-line)]"
      onKeyDown={onKey}
    >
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
            className={`min-h-11 px-3 transition-colors duration-150 ${
              selected
                ? 'font-bold text-ink shadow-[inset_0_-3px_0_var(--color-accent)]'
                : 'text-muted hover:text-ink'
            }`}
          >
            {t.label}
            {t.id === 'clauses' && clauseCount > 0 && (
              <span className="ml-1.5 text-sm font-normal text-muted tabular-nums">
                {clauseCount}
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}
