import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'

import { ApiError, api, type DocumentSummary } from '../api/client'
import { ErrorMessage } from '../components/Layout'
import { useTitle } from '../lib/useTitle'

const MAX_MB = 20

export function HomePage() {
  useTitle('Your leases')
  const [documents, setDocuments] = useState<DocumentSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api.listDocuments().then(
      (list) => setDocuments(list.items),
      (e: unknown) => setError(e instanceof ApiError ? e.message : 'Could not load your leases.'),
    )
  }, [])

  useEffect(load, [load])

  const errorMessage = error && <ErrorMessage message={error} onDismiss={() => setError(null)} />
  if (documents === null && !error) {
    return <p className="p-6 text-muted">Loading…</p>
  }
  if (!documents || documents.length === 0) {
    return (
      <Welcome>
        <UploadBox onUploaded={load} onError={setError} />
        {errorMessage}
        <SampleButton onError={setError} prominent />
      </Welcome>
    )
  }
  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <UploadBox onUploaded={load} onError={setError} />
      {errorMessage}
      <section>
        <h2 className="mb-3 text-xl font-bold">Your leases</h2>
        <DocumentTable documents={documents} onDeleted={load} onError={setError} />
      </section>
      <SampleButton onError={setError} />
    </div>
  )
}

const STEPS = [
  { title: 'Upload your lease', detail: 'A PDF, as you received it.' },
  {
    title: 'Read the summary',
    detail: 'Rent, deposit, ending the lease and more, plus deadlines and blanks to check.',
  },
  { title: 'Ask anything', detail: 'Answers quote the lease, so you can check every word.' },
]

/** The first visit: what LeaseLens does, that the lease stays here, and how to start. */
function Welcome({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto max-w-3xl space-y-8 px-6 py-10">
      <div className="space-y-3">
        <h1 className="text-3xl font-bold tracking-tight">
          Read your lease with someone beside you
        </h1>
        <p className="max-w-prose text-lg">
          Upload your lease and get its key terms in plain English, the deadlines and blanks to
          check, and answers to your questions, each one quoting the lease.
        </p>
        <p className="max-w-prose text-muted">
          Your lease never leaves this computer: the AI runs here, not online.
        </p>
      </div>
      <ol className="grid gap-6 sm:grid-cols-3">
        {STEPS.map((step, i) => (
          <li key={step.title} className="space-y-1">
            <p className="font-bold">
              <span className="tabular-nums">{i + 1}.</span> {step.title}
            </p>
            <p className="text-sm text-muted">{step.detail}</p>
          </li>
        ))}
      </ol>
      <div className="space-y-4">{children}</div>
    </div>
  )
}

/** Adds the bundled sample lease (the FTC's public sample) and opens it. */
export function SampleButton({
  onError,
  prominent = false,
}: {
  onError: (message: string) => void
  prominent?: boolean
}) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)

  async function open() {
    setBusy(true)
    try {
      const document = await api.addSampleDocument()
      void navigate(`/leases/${document.id}`)
    } catch (e) {
      onError(e instanceof ApiError ? e.message : 'Could not open the sample lease.')
      setBusy(false)
    }
  }

  return (
    <p className={prominent ? 'text-center' : 'text-sm text-muted'}>
      {prominent ? 'No lease to hand? ' : 'Want to show someone how it works? '}
      <button
        type="button"
        onClick={() => void open()}
        disabled={busy}
        className="min-h-11 font-bold text-accent underline underline-offset-2 hover:text-accent-strong disabled:opacity-50"
      >
        {busy ? 'Opening the sample…' : 'Try it with a sample lease'}
      </button>
    </p>
  )
}

interface UploadProps {
  onUploaded: () => void
  onError: (message: string) => void
}

export function UploadBox({ onUploaded, onError }: UploadProps) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(0)
  const [dragging, setDragging] = useState(false)

  async function upload(file: File) {
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf') {
      onError('Please choose a PDF file.')
      return
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      onError(`That file is larger than ${MAX_MB} MB.`)
      return
    }
    setBusy(true)
    setSent(0)
    try {
      await api.uploadDocument(file, setSent)
      onUploaded()
    } catch (e) {
      onError(e instanceof ApiError ? e.message : 'The upload failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className={`rounded-[var(--radius-md)] border-2 border-dashed p-8 text-center transition-colors duration-200 ${
        dragging ? 'border-accent bg-accent-soft' : 'border-field bg-surface'
      }`}
      onDragOver={(e) => {
        e.preventDefault()
        setDragging(true)
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault()
        setDragging(false)
        const file = e.dataTransfer.files[0]
        if (file) void upload(file)
      }}
    >
      <p className="mb-4 font-lease text-xl" role={busy ? 'status' : undefined}>
        {!busy
          ? 'Drop your lease here, or'
          : sent < 1
            ? `Uploading… ${Math.round(sent * 100)}%`
            : 'Reading your lease…'}
      </p>
      {busy && sent < 1 && (
        <progress
          value={sent}
          max={1}
          aria-label="Upload progress"
          className="mx-auto mb-4 block h-2 w-full max-w-xs accent-accent"
        />
      )}
      <button
        type="button"
        disabled={busy}
        onClick={() => input.current?.click()}
        className="min-h-11 rounded-[var(--radius-sm)] bg-accent px-5 font-bold text-on-accent transition-colors duration-150 hover:bg-accent-strong disabled:opacity-50"
      >
        Choose a PDF
      </button>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
        className="hidden"
        aria-label="Lease PDF"
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) void upload(file)
          e.target.value = ''
        }}
      />
      <p className="mt-4 text-sm text-muted">
        A PDF up to {MAX_MB} MB. It stays on this computer: nothing is sent to an online service.
      </p>
    </div>
  )
}

interface TableProps {
  documents: DocumentSummary[]
  onDeleted: () => void
  onError: (message: string) => void
}

export function DocumentTable({ documents, onDeleted, onError }: TableProps) {
  async function remove(document: DocumentSummary) {
    if (!window.confirm(`Delete "${document.filename}" and everything derived from it?`)) return
    try {
      await api.deleteDocument(document.id)
      onDeleted()
    } catch (e) {
      onError(e instanceof ApiError ? e.message : 'Could not delete the lease.')
    }
  }

  return (
    <ul className="space-y-2">
      {documents.map((d) => (
        <li
          key={d.id}
          className="flex items-center gap-4 rounded-[var(--radius-md)] bg-surface px-4 py-3 shadow-[0_0_0_1px_var(--color-line)]"
        >
          <div className="min-w-0 flex-1">
            <Link
              to={`/leases/${d.id}`}
              className="font-bold underline-offset-4 hover:text-accent hover:underline"
            >
              {d.filename}
            </Link>
            <p className="text-sm text-muted">
              {d.page_count} {d.page_count === 1 ? 'page' : 'pages'}, added{' '}
              {new Date(d.created_at).toLocaleDateString()}
              {d.warnings.length > 0 &&
                `. ${d.warnings.length === 1 ? 'One warning' : `${d.warnings.length} warnings`} when reading it`}
            </p>
          </div>
          <button
            type="button"
            onClick={() => void remove(d)}
            className="min-h-11 px-2 text-sm text-muted transition-colors duration-150 hover:text-danger"
          >
            Delete
          </button>
        </li>
      ))}
    </ul>
  )
}
