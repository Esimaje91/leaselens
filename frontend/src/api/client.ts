/**
 * The only module that talks to the backend. Types come from `schema.d.ts`, generated from
 * FastAPI's OpenAPI description (`npm run gen:api`), so they can't drift from the API.
 */
import type { components } from './schema'

type Schemas = components['schemas']
export type DocumentSummary = Schemas['DocumentSummary']
export type DocumentDetail = Schemas['DocumentDetail']
export type DocumentList = Schemas['DocumentList']
export type ChunkList = Schemas['ChunkList']
export type Chunk = Schemas['ChunkResponse']
export type HighlightResponse = Schemas['HighlightResponse']
export type Analysis = Schemas['AnalysisResponse']
export type KeyTerm = Schemas['KeyTerm']
export type CitedSentence = Schemas['CitedSentence']
export type Answer = Schemas['QuestionResponse']
export type Statement = Schemas['StatementResponse']
export type Citation = Schemas['CitationResponse']
export type Readiness = Schemas['ReadinessResponse']

const BASE = '/api/v1'

/** An error from the API, with its machine-readable code (see the backend's error shape). */
export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, init)
  } catch {
    throw new ApiError(
      0,
      'network_error',
      'Cannot reach the LeaseLens server. Is the backend running (uvicorn on port 8000)?',
    )
  }
  if (!response.ok) {
    let code = 'http_error'
    let message = `The server returned an error (${response.status}).`
    try {
      const body = (await response.json()) as { error?: { code?: string; message?: string } }
      code = body.error?.code ?? code
      message = body.error?.message ?? message
    } catch {
      // Not JSON (e.g. a proxy error page): keep the generic message.
    }
    throw new ApiError(response.status, code, message)
  }
  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

export const api = {
  readiness: () => request<Readiness>('/health/ready'),

  listDocuments: (limit = 100) => request<DocumentList>(`/documents?limit=${limit}`),

  uploadDocument: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<DocumentSummary>('/documents', { method: 'POST', body: form })
  },

  getDocument: (id: string) => request<DocumentDetail>(`/documents/${id}`),

  deleteDocument: (id: string) => request<void>(`/documents/${id}`, { method: 'DELETE' }),

  listChunks: (id: string) => request<ChunkList>(`/documents/${id}/chunks`),

  highlight: (id: string, page: number, start: number, end: number) =>
    request<HighlightResponse>(
      `/documents/${id}/pages/${page}/highlight?start=${start}&end=${end}`,
    ),

  getAnalysis: (id: string) => request<Analysis>(`/documents/${id}/analysis`),

  startAnalysis: (id: string, refresh = false) =>
    request<Analysis>(`/documents/${id}/analysis${refresh ? '?refresh=true' : ''}`, {
      method: 'POST',
    }),

  ask: (id: string, question: string) =>
    request<Answer>(`/documents/${id}/questions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question }),
    }),

  fileUrl: (id: string) => `${BASE}/documents/${id}/file`,
}
