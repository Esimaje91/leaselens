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
export type ReviewFlag = Schemas['ReviewFlag']
export type CitedSentence = Schemas['CitedSentence']
export type Answer = Schemas['QuestionResponse']
export type Statement = Schemas['StatementResponse']
export type Citation = Schemas['CitationResponse']
export type Readiness = Schemas['ReadinessResponse']
export type QuestionHistory = Schemas['QuestionHistoryResponse']
export type SavedQuestion = Schemas['SavedQuestion']
export type Feedback = 'up' | 'down'

/** Events of a streamed answer, in order (see POST .../questions/stream). */
export type PreviousExchange = Schemas['PreviousExchange']
export type AnswerEvent =
  | { type: 'stage'; stage: 'understanding' }
  | { type: 'rewritten'; question: string }
  | { type: 'stage'; stage: 'reading'; pages: number; context: Answer['context'] }
  | { type: 'status'; status: Answer['status'] }
  | { type: 'statement'; statement: Statement }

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

const UNREACHABLE =
  'Cannot reach the LeaseLens server. Is the backend running (uvicorn on port 8000)?'

async function send(path: string, init?: RequestInit): Promise<Response> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, init)
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, 'network_error', UNREACHABLE)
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
  return response
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await send(path, init)
  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

export const api = {
  readiness: () => request<Readiness>('/health/ready'),

  listDocuments: (limit = 100) => request<DocumentList>(`/documents?limit=${limit}`),

  /**
   * Upload a lease. `onProgress` gets the share of the file sent (0 to 1); fetch can't report
   * upload progress, so XMLHttpRequest is used when it is given.
   */
  uploadDocument: (file: File, onProgress?: (sent: number) => void) => {
    const form = new FormData()
    form.append('file', file)
    if (!onProgress) return request<DocumentSummary>('/documents', { method: 'POST', body: form })
    return new Promise<DocumentSummary>((resolve, reject) => {
      const xhr = new XMLHttpRequest()
      xhr.open('POST', `${BASE}/documents`)
      xhr.responseType = 'json'
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress(e.loaded / e.total)
      }
      xhr.onerror = () => reject(new ApiError(0, 'network_error', UNREACHABLE))
      xhr.onload = () => {
        const body = xhr.response as
          (DocumentSummary & { error?: { code?: string; message?: string } }) | null
        if (xhr.status >= 200 && xhr.status < 300 && body) resolve(body)
        else
          reject(
            new ApiError(
              xhr.status,
              body?.error?.code ?? 'http_error',
              body?.error?.message ?? `The server returned an error (${xhr.status}).`,
            ),
          )
      }
      xhr.send(form)
    })
  },

  /** Add the bundled sample lease (the FTC's public sample); adding it again returns the same one. */
  addSampleDocument: () => request<DocumentSummary>('/documents/sample', { method: 'POST' }),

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

  /**
   * Ask, receiving the answer as it is written. `onEvent` gets each stage, the status and every
   * finished statement; the promise resolves with the saved entry once the answer is complete.
   * Aborting `signal` stops the model (the promise then rejects with an AbortError).
   */
  askStream: async (
    id: string,
    question: string,
    onEvent: (event: AnswerEvent) => void,
    signal?: AbortSignal,
    previous: PreviousExchange[] = [],
  ): Promise<SavedQuestion> => {
    const response = await send(`/documents/${id}/questions/stream`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({ question, previous }),
      signal,
    })
    if (!response.body) throw new ApiError(0, 'no_stream', 'The answer could not be streamed.')
    for await (const { name, data } of serverSentEvents(response.body)) {
      if (name === 'done') return data as SavedQuestion
      if (name === 'error') {
        const { code, message } = data as { code: string; message: string }
        throw new ApiError(0, code, message)
      }
      onEvent({ type: name, ...(data as object) } as AnswerEvent)
    }
    throw new ApiError(0, 'stream_ended', 'The answer stopped before it was complete.')
  },

  rateAnswer: (id: string, questionId: string, feedback: Feedback | null, note?: string) =>
    request<SavedQuestion>(`/documents/${id}/questions/${questionId}/feedback`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ feedback, note: note || null }),
    }),

  /** Stop a running analysis (before its next step), or remove the saved one. */
  stopAnalysis: (id: string) => request<void>(`/documents/${id}/analysis`, { method: 'DELETE' }),

  questionHistory: (id: string) => request<QuestionHistory>(`/documents/${id}/questions`),

  clearQuestionHistory: (id: string) =>
    request<void>(`/documents/${id}/questions`, { method: 'DELETE' }),

  fileUrl: (id: string) => `${BASE}/documents/${id}/file`,
}

/** Parses a Server-Sent Events body into (event name, JSON data) pairs. */
export async function* serverSentEvents(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<{ name: string; data: unknown }> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) return
      buffer += decoder.decode(value, { stream: true })
      let end: number
      while ((end = buffer.indexOf('\n\n')) >= 0) {
        const block = buffer.slice(0, end)
        buffer = buffer.slice(end + 2)
        let name = 'message'
        const data: string[] = []
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) name = line.slice(6).trim()
          else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
        }
        if (data.length) yield { name, data: JSON.parse(data.join('\n')) }
      }
    }
  } finally {
    reader.releaseLock()
  }
}
