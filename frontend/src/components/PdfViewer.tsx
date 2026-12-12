/**
 * Renders a PDF with pdf.js, one canvas per page, and draws highlight rectangles over it.
 *
 * Highlights arrive in PDF points (from the backend's /highlight endpoint); each page is drawn at
 * ``scale`` CSS pixels per point, so a rectangle maps to CSS by multiplying by the scale. When the
 * highlights change, the first one is scrolled into view.
 */
import * as pdfjs from 'pdfjs-dist'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { useEffect, useRef, useState, type ReactNode } from 'react'

import { toBox } from '../lib/citations'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

export interface PageHighlight {
  page: number
  rects: { x0: number; y0: number; x1: number; y1: number }[]
}

interface Props {
  url: string
  highlights: PageHighlight[]
  /** What the highlight is, for the banner above the pages; null hides the banner. */
  label: string | null
  onClear: () => void
  /** Shown at the start of the toolbar (the way back and the file name). */
  leading?: ReactNode
  /** Told the page most in view whenever it changes. */
  onPageInView?: (page: number) => void
}

const ZOOM_STEPS = [0.75, 1, 1.25, 1.5, 2]

export function PdfViewer({ url, highlights, label, onClear, leading, onPageInView }: Props) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1.25)
  const [page, setPage] = useState(1)
  const [pageInput, setPageInput] = useState('1')
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let cancelled = false
    const task = pdfjs.getDocument({ url })
    task.promise.then(
      (doc) => !cancelled && setPdf(doc),
      () => !cancelled && setError('The PDF could not be displayed.'),
    )
    return () => {
      cancelled = true
      void task.destroy()
    }
  }, [url])

  // The page most in view: the one covering the most of the scrolling area.
  useEffect(() => {
    const root = scroller.current
    if (!pdf || !root || typeof IntersectionObserver === 'undefined') return
    const ratios = new Map<number, number>()
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          ratios.set(Number((entry.target as HTMLElement).dataset.page), entry.intersectionRatio)
        }
        let best = 1
        let bestRatio = -1
        for (const [n, ratio] of ratios) {
          if (ratio > bestRatio) [best, bestRatio] = [n, ratio]
        }
        setPage(best)
        setPageInput(String(best))
        onPageInView?.(best)
      },
      { root, threshold: [0, 0.25, 0.5, 0.75, 1] },
    )
    root.querySelectorAll('[data-page]').forEach((el) => observer.observe(el))
    return () => observer.disconnect()
  }, [pdf, zoom, onPageInView])

  function goTo(n: number) {
    if (!pdf) return
    const target = Math.min(Math.max(1, n), pdf.numPages)
    scroller.current
      ?.querySelector(`[data-page="${target}"]`)
      ?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })
    setPageInput(String(target))
  }

  if (error) {
    return <p className="p-6 text-danger">{error}</p>
  }
  if (!pdf) {
    return <p className="p-6 text-muted">Loading the PDF…</p>
  }
  const zoomIndex = ZOOM_STEPS.indexOf(zoom)
  const tool =
    'flex min-h-11 min-w-11 items-center justify-center rounded-[var(--radius-sm)] text-muted hover:bg-bg hover:text-ink disabled:opacity-40'
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-1 bg-surface px-3 text-sm shadow-[0_1px_0_var(--color-line)]">
        <div className="flex min-w-0 flex-1 items-center gap-3">{leading}</div>
        <nav aria-label="Pages" className="flex items-center gap-1">
          <button
            type="button"
            className={tool}
            onClick={() => goTo(page - 1)}
            disabled={page <= 1}
            aria-label="Previous page"
          >
            <Chevron up />
          </button>
          <label className="flex items-center gap-1 text-muted">
            Page
            <input
              value={pageInput}
              inputMode="numeric"
              aria-label={`Page number, of ${pdf.numPages}`}
              onChange={(e) => setPageInput(e.target.value.replace(/\D/g, ''))}
              onKeyDown={(e) => e.key === 'Enter' && goTo(Number(pageInput))}
              onBlur={() => goTo(Number(pageInput) || page)}
              className="h-8 w-9 rounded-[var(--radius-sm)] border border-field bg-surface text-center text-ink tabular-nums"
            />
            <span className="tabular-nums">of {pdf.numPages}</span>
          </label>
          <button
            type="button"
            className={tool}
            onClick={() => goTo(page + 1)}
            disabled={page >= pdf.numPages}
            aria-label="Next page"
          >
            <Chevron />
          </button>
        </nav>
        <span aria-hidden className="mx-1 h-5 w-px bg-line" />
        <button
          type="button"
          className={`${tool} text-lg`}
          onClick={() => setZoom(ZOOM_STEPS[zoomIndex - 1] ?? zoom)}
          disabled={zoomIndex <= 0}
          aria-label="Zoom out"
        >
          −
        </button>
        <span className="w-12 text-center tabular-nums">{Math.round(zoom * 100)}%</span>
        <button
          type="button"
          className={`${tool} text-lg`}
          onClick={() => setZoom(ZOOM_STEPS[zoomIndex + 1] ?? zoom)}
          disabled={zoomIndex >= ZOOM_STEPS.length - 1}
          aria-label="Zoom in"
        >
          +
        </button>
      </div>
      <div ref={scroller} className="relative flex-1 overflow-auto bg-pdf-backdrop p-4">
        {label && (
          <div
            role="status"
            className="sticky top-0 z-10 mx-auto mb-3 flex max-w-xl items-center gap-3 rounded-[var(--radius-md)] bg-surface px-4 py-1 text-sm shadow-[0_0_0_1px_var(--color-line),0_4px_12px_rgb(21_35_46/0.10)]"
          >
            <span className="flex-1">{label}</span>
            <button
              type="button"
              onClick={onClear}
              className="min-h-11 px-2 font-bold hover:text-accent"
            >
              Clear
            </button>
          </div>
        )}
        {Array.from({ length: pdf.numPages }, (_, i) => (
          <PdfPage
            key={i + 1}
            pdf={pdf}
            pageNumber={i + 1}
            scale={zoom}
            highlights={highlights.filter((h) => h.page === i + 1)}
            scrollIntoView={highlights[0]?.page === i + 1}
          />
        ))}
      </div>
    </div>
  )
}

function Chevron({ up = false }: { up?: boolean }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width="16"
      height="16"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      className={up ? 'rotate-180' : ''}
    >
      <path d="m6 9 6 6 6-6" />
    </svg>
  )
}

interface PageProps {
  pdf: PDFDocumentProxy
  pageNumber: number
  scale: number
  highlights: PageHighlight[]
  scrollIntoView: boolean
}

function PdfPage({ pdf, pageNumber, scale, highlights, scrollIntoView }: PageProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const firstMark = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<{ width: number; height: number } | null>(null)

  useEffect(() => {
    let cancelled = false
    let renderTask: ReturnType<Awaited<ReturnType<PDFDocumentProxy['getPage']>>['render']> | null =
      null
    void pdf.getPage(pageNumber).then((page) => {
      const canvas = canvasRef.current
      if (cancelled || !canvas) return
      const viewport = page.getViewport({ scale })
      const ratio = window.devicePixelRatio || 1
      canvas.width = Math.floor(viewport.width * ratio)
      canvas.height = Math.floor(viewport.height * ratio)
      canvas.style.width = `${viewport.width}px`
      canvas.style.height = `${viewport.height}px`
      setSize({ width: viewport.width, height: viewport.height })
      renderTask = page.render({
        canvas,
        viewport: page.getViewport({ scale: scale * ratio }),
      })
      renderTask.promise.catch(() => {
        // Cancelled by a newer render (zoom change): nothing to do.
      })
    })
    return () => {
      cancelled = true
      renderTask?.cancel()
    }
  }, [pdf, pageNumber, scale])

  const rects = highlights.flatMap((h) => h.rects)
  useEffect(() => {
    if (scrollIntoView && rects.length > 0) {
      firstMark.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  }, [scrollIntoView, rects.length, scale, size])

  return (
    <div
      className="relative mx-auto mb-4 bg-white shadow"
      style={size ? { width: size.width, height: size.height } : { minHeight: 200 }}
      data-page={pageNumber}
    >
      <canvas ref={canvasRef} aria-label={`Page ${pageNumber}`} />
      {rects.map((rect, i) => {
        const box = toBox(rect, scale)
        return (
          <div
            key={i}
            ref={i === 0 ? firstMark : undefined}
            className="pointer-events-none absolute rounded-[2px] bg-mark ring-1 ring-mark-ring"
            style={box}
            data-testid="highlight"
          />
        )
      })}
    </div>
  )
}
