import type { ReactNode } from 'react'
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
  PdfViewer: ({
    url,
    highlights,
    label,
    leading,
  }: {
    url: string
    highlights: PageHighlight[]
    label: string | null
    leading: ReactNode
  }) => (
    <div data-testid="pdf" data-url={url} data-label={label ?? ''}>
      {leading}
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
    expect(screen.queryByRole('heading', { name: /someone beside you/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try it with a sample lease' })).toBeInTheDocument()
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
    expect(
      await screen.findByRole('heading', { name: 'Read your lease with someone beside you' }),
    ).toBeInTheDocument() // with no leases left, the welcome screen
    expect(list).toHaveBeenCalledTimes(2)
  })

  it('welcomes a first visit and opens the sample lease on request', async () => {
    vi.spyOn(api, 'listDocuments').mockResolvedValue({ items: [], total: 0, limit: 100, offset: 0 })
    const sample = vi.spyOn(api, 'addSampleDocument').mockResolvedValue(DOC)
    const getDocument = vi.spyOn(api, 'getDocument').mockReturnValue(new Promise(() => {}))
    vi.spyOn(api, 'listChunks').mockReturnValue(new Promise(() => {}))
    renderAt('/')

    expect(
      await screen.findByRole('heading', { name: 'Read your lease with someone beside you' }),
    ).toBeInTheDocument()
    expect(screen.getByText(/never leaves this computer/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Choose a PDF' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try it with a sample lease' }))

    expect(sample).toHaveBeenCalled()
    expect(getDocument).toHaveBeenCalledWith('doc-1') // now on the sample's lease page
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
    expect(screen.getByRole('link', { name: '← All leases' })).toHaveAttribute('href', '/')
    await userEvent.click(screen.getByRole('tab', { name: /^Clauses/ }))
    expect(screen.getByRole('heading', { name: 'Clauses in this lease' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Security Deposit/ }))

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
    expect(screen.getByTestId('pdf')).toHaveAttribute(
      'data-label',
      'Jumped to: clause 7, Security Deposit, pages 1–2',
    )
  })

  it('filters clauses and marks blanks and the clause in view', async () => {
    vi.spyOn(api, 'getDocument').mockResolvedValue({ ...DOC, pages: [] })
    vi.spyOn(api, 'listChunks').mockResolvedValue({
      document_id: 'doc-1',
      chunker_version: 'clause-v1',
      items: [
        { ...CHUNK, page_end: 1 },
        {
          ...CHUNK,
          index: 2,
          section_number: '8',
          section_title: null,
          page_start: 2,
          page_end: 2,
          text: '8. Utilities paid by the tenant: ________.',
        },
      ],
    })
    vi.spyOn(api, 'getAnalysis').mockRejectedValue(new Error('none'))
    renderAt('/leases/doc-1')

    await userEvent.click(await screen.findByRole('tab', { name: /^Clauses/ }))
    const list = screen.getByRole('list', { name: 'Clauses' })
    expect(list).toHaveTextContent('Utilities paid by the tenant: ________.…') // no title: first words
    expect(list).toHaveTextContent('Has a blank')
    expect(screen.getByRole('button', { name: /Security Deposit/ })).toHaveAttribute(
      'aria-current',
      'location',
    ) // page 1 is in view
    await userEvent.type(screen.getByLabelText('Filter clauses'), 'utilities')
    expect(screen.queryByRole('button', { name: /Security Deposit/ })).not.toBeInTheDocument()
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
