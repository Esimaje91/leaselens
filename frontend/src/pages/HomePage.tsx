import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'

import { ApiError, api, type DocumentSummary } from '../api/client'
import { ErrorMessage } from '../components/Layout'

const MAX_MB = 20

export function HomePage() {
  const [documents, setDocuments] = useState<DocumentSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    api.listDocuments().then(
      (list) => setDocuments(list.items),
      (e: unknown) => setError(e instanceof ApiError ? e.message : 'Could not load your leases.'),
    )
  }, [])

  useEffect(load, [load])

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <UploadBox onUploaded={load} onError={setError} />
      {error && <ErrorMessage message={error} onDismiss={() => setError(null)} />}
      <section>
        <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
          Your leases
        </h2>
        {documents === null ? (
          <p className="text-slate-500">Loading…</p>
        ) : documents.length === 0 ? (
          <p className="text-slate-500">No leases yet. Upload a PDF to get started.</p>
        ) : (
          <DocumentTable documents={documents} onDeleted={load} onError={setError} />
        )}
      </section>
    </div>
  )
}

interface UploadProps {
  onUploaded: () => void
  onError: (message: string) => void
}

export function UploadBox({ onUploaded, onError }: UploadProps) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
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
    try {
      await api.uploadDocument(file)
      onUploaded()
    } catch (e) {
      onError(e instanceof ApiError ? e.message : 'The upload failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className={`rounded-lg border-2 border-dashed p-8 text-center transition ${
        dragging ? 'border-blue-500 bg-blue-50' : 'border-slate-300 bg-white'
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
      <p className="mb-3 text-slate-700">
        {busy ? 'Uploading and reading your lease…' : 'Drag a lease PDF here, or'}
      </p>
      <button
        type="button"
        disabled={busy}
        onClick={() => input.current?.click()}
        className="rounded bg-blue-600 px-4 py-2 font-medium text-white hover:bg-blue-700 disabled:opacity-50"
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
      <p className="mt-3 text-xs text-slate-500">
        PDF up to {MAX_MB} MB. Everything is processed on this computer.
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
    <ul className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
      {documents.map((d) => (
        <li key={d.id} className="flex items-center gap-4 px-4 py-3">
          <div className="min-w-0 flex-1">
            <Link to={`/leases/${d.id}`} className="font-medium text-blue-700 hover:underline">
              {d.filename}
            </Link>
            <p className="text-xs text-slate-500">
              {d.page_count} {d.page_count === 1 ? 'page' : 'pages'} · uploaded{' '}
              {new Date(d.created_at).toLocaleDateString()}
              {d.warnings.length > 0 && ` · ${d.warnings.length} warning(s)`}
            </p>
          </div>
          <button
            type="button"
            onClick={() => void remove(d)}
            className="text-sm text-slate-500 hover:text-red-700"
          >
            Delete
          </button>
        </li>
      ))}
    </ul>
  )
}
