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
import { useEffect, useRef, useState } from 'react'

import { toBox } from '../lib/citations'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

export interface PageHighlight {
  page: number
  rects: { x0: number; y0: number; x1: number; y1: number }[]
}

interface Props {
  url: string
  highlights: PageHighlight[]
}

const ZOOM_STEPS = [0.75, 1, 1.25, 1.5, 2]

export function PdfViewer({ url, highlights }: Props) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1.25)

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

  if (error) {
    return <p className="p-6 text-danger">{error}</p>
  }
  if (!pdf) {
    return <p className="p-6 text-muted">Loading the PDF…</p>
  }
  const zoomIndex = ZOOM_STEPS.indexOf(zoom)
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 bg-surface px-3 py-1 text-sm shadow-[0_1px_0_var(--color-line)]">
        <span className="text-muted">{pdf.numPages} pages</span>
        <span className="flex-1" />
        <button
          type="button"
          className="min-h-11 min-w-11 rounded-[var(--radius-sm)] text-lg hover:bg-bg disabled:opacity-40"
          onClick={() => setZoom(ZOOM_STEPS[zoomIndex - 1] ?? zoom)}
          disabled={zoomIndex <= 0}
          aria-label="Zoom out"
        >
          −
        </button>
        <span className="w-12 text-center tabular-nums">{Math.round(zoom * 100)}%</span>
        <button
          type="button"
          className="min-h-11 min-w-11 rounded-[var(--radius-sm)] text-lg hover:bg-bg disabled:opacity-40"
          onClick={() => setZoom(ZOOM_STEPS[zoomIndex + 1] ?? zoom)}
          disabled={zoomIndex >= ZOOM_STEPS.length - 1}
          aria-label="Zoom in"
        >
          +
        </button>
      </div>
      <div className="flex-1 overflow-auto bg-pdf-backdrop p-4">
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
