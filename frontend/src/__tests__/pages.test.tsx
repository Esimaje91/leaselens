import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api, type Chunk, type DocumentSummary } from '../api/client'
import type { PageHighlight } from '../components/PdfViewer'
import { HomePage, UploadBox } from '../pages/HomePage'
import { LeasePage } from '../pages/LeasePage'

// pdf.js needs a real browser canvas; the viewer is replaced by a probe that shows its props.
vi.mock('../components/PdfViewer', () => ({
  PdfViewer: ({ url, highlights }: { url: string; highlights: PageHighlight[] }) => (
    <div data-testid="pdf" data-url={url}>
      {JSON.stringify(highlights)}
    </div>
  ),
}))

const DOC: DocumentSummary = {
  id: 'doc-1',
  filename: 'hud-lease.pdf',
  sha256: 'a'.repeat(64),
  size_bytes: 1000,
  page_count: 2,
  total_characters: 150,
  warnings: [],
  chunker_version: 'clause-v1',
  embedding_status: 'complete',
  created_at: '2026-12-11T10:00:00Z',
}

const CHUNK: Chunk = {
  index: 1,
  kind: 'clause',
  section_number: '7',
  section_title: 'Security Deposit',
  part: 1,
  part_count: 1,
  page_start: 1,
  start_offset: 40,
  page_end: 2,
  end_offset: 20,
  char_count: 80,
  text: '7. Security Deposit. ...',
}

function renderAt(path: string) {
  const router = createMemoryRouter(
    [
      { path: '/', element: <HomePage /> },
      { path: '/leases/:id', element: <LeasePage /> },
    ],
    { initialEntries: [path] },
  )
  return render(<RouterProvider router={router} />)
}

beforeEach(() => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})
afterEach(() => vi.restoreAllMocks())

describe('HomePage', () => {
  it('lists leases with a link to each', async () => {
    vi.spyOn(api, 'listDocuments').mockResolvedValue({
      items: [DOC],
      total: 1,
      limit: 100,
      offset: 0,
    })

    renderAt('/')

    const link = await screen.findByRole('link', { name: 'hud-lease.pdf' })
    expect(link).toHaveAttribute('href', '/leases/doc-1')
    expect(screen.getByText(/2 pages/)).toBeInTheDocument()
  })

  it('deletes a lease after confirmation and reloads the list', async () => {
    const list = vi
      .spyOn(api, 'listDocuments')
      .mockResolvedValueOnce({ items: [DOC], total: 1, limit: 100, offset: 0 })
      .mockResolvedValueOnce({ items: [], total: 0, limit: 100, offset: 0 })
    const remove = vi.spyOn(api, 'deleteDocument').mockResolvedValue(undefined)
    renderAt('/')

    await userEvent.click(await screen.findByRole('button', { name: 'Delete' }))

    expect(remove).toHaveBeenCalledWith('doc-1')
    expect(await screen.findByText(/No leases yet/)).toBeInTheDocument()
    expect(list).toHaveBeenCalledTimes(2)
  })

  it('shows the server error message when the list fails', async () => {
    const { ApiError } = await import('../api/client')
    vi.spyOn(api, 'listDocuments').mockRejectedValue(
      new ApiError(503, 'database_unavailable', 'The database is not available.'),
    )

    renderAt('/')

    expect(await screen.findByRole('alert')).toHaveTextContent('The database is not available.')
  })
})

describe('UploadBox', () => {
  it('uploads a PDF, shows its progress, and reports success', async () => {
    let finish: (doc: typeof DOC) => void = () => {}
    let report: (sent: number) => void = () => {}
    const upload = vi.spyOn(api, 'uploadDocument').mockImplementation((_file, onProgress) => {
      report = onProgress ?? report
      return new Promise((resolve) => (finish = resolve))
    })
    const onUploaded = vi.fn()
    render(<UploadBox onUploaded={onUploaded} onError={vi.fn()} />)

    const file = new File(['%PDF-1.4'], 'lease.pdf', { type: 'application/pdf' })
    await userEvent.upload(screen.getByLabelText('Lease PDF'), file)
    act(() => report(0.42))

    expect(upload.mock.calls[0]?.[0]).toBe(file)
    expect(screen.getByText('Uploading… 42%')).toBeInTheDocument()
    act(() => report(1))
    expect(screen.getByText('Reading your lease…')).toBeInTheDocument()
    await act(async () => finish(DOC))
    await waitFor(() => expect(onUploaded).toHaveBeenCalled())
  })

  it('rejects other file types before uploading', async () => {
    const upload = vi.spyOn(api, 'uploadDocument')
    const onError = vi.fn()
    render(<UploadBox onUploaded={vi.fn()} onError={onError} />)

    const file = new File(['hello'], 'notes.txt', { type: 'text/plain' })
    await userEvent.upload(screen.getByLabelText('Lease PDF'), file, { applyAccept: false })

    expect(upload).not.toHaveBeenCalled()
    expect(onError).toHaveBeenCalledWith('Please choose a PDF file.')
  })
})

describe('LeasePage', () => {
  it('shows the PDF and highlights a clause across pages when it is selected', async () => {
    vi.spyOn(api, 'getDocument').mockResolvedValue({
      ...DOC,
      pages: [
        { page_number: 1, text: 'x'.repeat(100), char_count: 100, has_text: true },
        { page_number: 2, text: 'y'.repeat(50), char_count: 50, has_text: true },
      ],
    })
    vi.spyOn(api, 'listChunks').mockResolvedValue({
      document_id: 'doc-1',
      chunker_version: 'clause-v1',
      items: [CHUNK],
    })
    const highlight = vi.spyOn(api, 'highlight').mockImplementation(async (_id, page) => ({
      page,
      width: 612,
      height: 792,
      rects: [{ x0: 1, y0: 2, x1: 3, y1: 4 }],
      exact: true,
    }))

    vi.spyOn(api, 'getAnalysis').mockRejectedValue(
      new (await import('../api/client')).ApiError(404, 'analysis_not_found', 'Not analysed.'),
    )
    renderAt('/leases/doc-1')

    expect(await screen.findByTestId('pdf')).toHaveAttribute(
      'data-url',
      '/api/v1/documents/doc-1/file',
    )
    await userEvent.click(screen.getByRole('tab', { name: 'Clauses' }))
    await userEvent.click(
      screen.getByRole('button', { name: 'Clause 7, Security Deposit, pages 1 to 2' }),
    )

    expect(highlight).toHaveBeenCalledWith('doc-1', 1, 40, 100)
    expect(highlight).toHaveBeenCalledWith('doc-1', 2, 0, 20)
    await waitFor(() =>
      expect(screen.getByTestId('pdf')).toHaveTextContent(
        JSON.stringify([
          { page: 1, rects: [{ x0: 1, y0: 2, x1: 3, y1: 4 }] },
          { page: 2, rects: [{ x0: 1, y0: 2, x1: 3, y1: 4 }] },
        ]),
      ),
    )
  })

  it('shows an error with a way back when the lease does not exist', async () => {
    const { ApiError } = await import('../api/client')
    vi.spyOn(api, 'getDocument').mockRejectedValue(
      new ApiError(404, 'document_not_found', 'No document with id x.'),
    )
    vi.spyOn(api, 'listChunks').mockResolvedValue({
      document_id: 'x',
      chunker_version: null,
      items: [],
    })

    renderAt('/leases/x')

    expect(await screen.findByRole('alert')).toHaveTextContent('No document with id x.')
    expect(screen.getByRole('link', { name: /Back to your leases/ })).toBeInTheDocument()
  })
})
