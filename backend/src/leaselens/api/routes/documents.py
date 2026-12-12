"""Document routes.

All handlers are plain ``def`` (not ``async def``): FastAPI runs them in a worker thread, so
CPU-bound MuPDF parsing and blocking database calls don't stall the event loop.
"""

import threading
import uuid
from collections.abc import Mapping
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, File, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse

from leaselens.analysis.schema import AnalysisProgress, AnalysisResult
from leaselens.api.dependencies import (
    AnalysisRunnerDep,
    AnalysisServiceDep,
    DocumentServiceDep,
    EmbeddingServiceDep,
    QuestionHistoryDep,
    QuestionServiceDep,
    SearchServiceDep,
    SettingsDep,
)
from leaselens.api.sse import Frame, event_stream
from leaselens.api.uploads import read_upload, safe_display_name
from leaselens.core.config import Settings
from leaselens.db.models import Chunk, Document, LeaseAnalysis, Page, QuestionRecord
from leaselens.ingestion.models import ChunkKind, ExtractedDocument
from leaselens.ingestion.validation import UploadLimits
from leaselens.qa.grounding import GroundedStatement
from leaselens.qa.prompts import QA_PROMPT_VERSION
from leaselens.qa.rewrite import Exchange
from leaselens.qa.sources import ChunkLike
from leaselens.samples import SAMPLE_FILENAME, sample_lease
from leaselens.schemas.analysis import AnalysisResponse
from leaselens.schemas.documents import (
    ChunkList,
    ChunkResponse,
    DocumentDetail,
    DocumentList,
    DocumentSummary,
    EmbeddingReportResponse,
    ExtractionResponse,
    ExtractionWarningResponse,
    HighlightRect,
    HighlightResponse,
    PageResponse,
)
from leaselens.schemas.errors import ErrorResponse
from leaselens.schemas.questions import (
    CitationResponse,
    FeedbackRequest,
    QuestionHistoryResponse,
    QuestionRequest,
    QuestionResponse,
    SavedQuestion,
    StatementResponse,
    UsageResponse,
)
from leaselens.schemas.search import SearchHitResponse, SearchRequest, SearchResponse
from leaselens.services import document_service
from leaselens.services.embedding_service import EmbeddingStatus
from leaselens.services.question_service import (
    Answered,
    QuestionAnswer,
    QuestionEvent,
    Reading,
    Rewritten,
    StatementReady,
    StatusKnown,
    Understanding,
)
from leaselens.services.search_service import SearchResult

router = APIRouter(prefix="/documents", tags=["documents"])

UploadedPdf = Annotated[UploadFile, File(description="The lease agreement, as a PDF.")]

_UPLOAD_ERRORS: dict[int | str, dict[str, Any]] = {
    413: {"model": ErrorResponse, "description": "The file exceeds the upload size limit."},
    415: {"model": ErrorResponse, "description": "The file is not a PDF."},
    422: {
        "model": ErrorResponse,
        "description": "Empty, corrupt, password-protected, or too many pages.",
    },
}
_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorResponse, "description": "No document with this id."}
}
_LLM_ERRORS: dict[int | str, dict[str, Any]] = {
    502: {
        "model": ErrorResponse,
        "description": "The model's reply was unusable (llm_bad_output).",
    },
    503: {
        "model": ErrorResponse,
        "description": "The language model is switched off, not running, or not downloaded "
        "(llm_unavailable).",
    },
}
_EMBEDDINGS_UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    503: {
        "model": ErrorResponse,
        "description": "Embeddings are switched off, missing for this document, or the model "
        "failed (codes embeddings_unavailable, embedding_failed).",
    }
}


@router.post(
    "",
    response_model=DocumentSummary,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": DocumentSummary, "description": "Identical file already stored."},
        **_UPLOAD_ERRORS,
    },
    summary="Upload and store a lease PDF",
)
def upload_document(
    file: UploadedPdf,
    request: Request,
    response: Response,
    settings: SettingsDep,
    service: DocumentServiceDep,
) -> DocumentSummary:
    """Validate, extract and store the PDF. Re-uploading an identical file returns the existing
    document with status 200 instead of creating a duplicate."""
    limits = _limits(settings)
    data = read_upload(file, limits.max_bytes)
    result = service.ingest(data, filename=safe_display_name(file.filename), limits=limits)

    if not result.created:
        response.status_code = status.HTTP_200_OK
    response.headers["Location"] = str(
        request.url_for("get_document", document_id=result.document.id).path
    )
    status_by_id = service.embedding_statuses([result.document.id])
    return _to_summary(result.document, status_by_id[result.document.id])


@router.post(
    "/sample",
    response_model=DocumentSummary,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"model": DocumentSummary, "description": "The sample was already added."}},
    summary="Add the bundled sample lease, to try LeaseLens without a lease of your own",
)
def add_sample_document(
    request: Request, response: Response, settings: SettingsDep, service: DocumentServiceDep
) -> DocumentSummary:
    """The FTC's public sample rental agreement, stored like any upload. Adding it again returns
    the same document (200)."""
    result = service.ingest(sample_lease(), filename=SAMPLE_FILENAME, limits=_limits(settings))
    if not result.created:
        response.status_code = status.HTTP_200_OK
    response.headers["Location"] = str(
        request.url_for("get_document", document_id=result.document.id).path
    )
    status_by_id = service.embedding_statuses([result.document.id])
    return _to_summary(result.document, status_by_id[result.document.id])


@router.get("", response_model=DocumentList, summary="List stored documents, newest first")
def list_documents(
    service: DocumentServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    documents, total = service.list_documents(limit=limit, offset=offset)
    statuses = service.embedding_statuses([d.id for d in documents])
    return DocumentList(
        items=[_to_summary(d, statuses[d.id]) for d in documents],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{document_id}",
    response_model=DocumentDetail,
    responses=_NOT_FOUND,
    summary="Get a stored document with its page text",
)
def get_document(document_id: uuid.UUID, service: DocumentServiceDep) -> DocumentDetail:
    document = service.get(document_id)
    status_by_id = service.embedding_statuses([document.id])
    return DocumentDetail(
        **_to_summary(document, status_by_id[document.id]).model_dump(),
        pages=[_page(p) for p in document.pages],
    )


@router.get(
    "/{document_id}/chunks",
    response_model=ChunkList,
    responses=_NOT_FOUND,
    summary="Get a document's clause chunks, in reading order",
)
def list_chunks(document_id: uuid.UUID, service: DocumentServiceDep) -> ChunkList:
    document, chunks = service.list_chunks(document_id)
    return ChunkList(
        document_id=document.id,
        chunker_version=document.chunker_version,
        items=[_chunk(c) for c in chunks],
    )


@router.post(
    "/{document_id}/embeddings",
    response_model=EmbeddingReportResponse,
    responses={**_NOT_FOUND, **_EMBEDDINGS_UNAVAILABLE},
    summary="Embed the document's chunks that have no embedding yet",
)
def embed_document(document_id: uuid.UUID, service: EmbeddingServiceDep) -> EmbeddingReportResponse:
    """Needed for documents uploaded before embeddings were enabled, after an embedding failure
    at upload, or after changing the embedding model. Safe to repeat: only missing chunks are
    embedded."""
    report = service.embed_document(document_id)
    return EmbeddingReportResponse(
        document_id=report.document_id,
        model=report.model,
        embedded_now=report.embedded_now,
        embedded_chunks=report.embedded,
        total_chunks=report.total,
        status=report.status,
    )


@router.post(
    "/{document_id}/search",
    response_model=SearchResponse,
    responses={**_NOT_FOUND, **_EMBEDDINGS_UNAVAILABLE},
    summary="Find the chunks of a document most relevant to a question",
)
def search_document(
    document_id: uuid.UUID, request: SearchRequest, service: SearchServiceDep
) -> SearchResponse:
    """Rank the document's chunks against the query. Each result carries the chunk's clause
    number, title, pages and offsets, so it can be cited."""
    result = service.search(document_id, request.query, top_k=request.top_k, mode=request.mode)
    return _to_search_response(result)


@router.post(
    "/{document_id}/questions",
    response_model=QuestionResponse,
    responses={**_NOT_FOUND, **_LLM_ERRORS},
    summary="Ask a question about the lease; the answer cites the lease's sentences",
)
def ask_question(
    document_id: uuid.UUID,
    request: QuestionRequest,
    service: QuestionServiceDep,
    history: QuestionHistoryDep,
) -> QuestionResponse:
    """Answered by a local language model from the most relevant parts of the lease. Every
    citation's text is the lease's own text, looked up by sentence ID; statements about the lease
    without a valid citation are marked unverified."""
    response = _to_question_response(service.ask(document_id, request.question, _previous(request)))
    history.record(document_id, request.question, response.model_dump(mode="json"))
    return response


@router.post(
    "/{document_id}/questions/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "Server-Sent Events, in order: for a follow-up, `stage` "
            "{stage: understanding} and, if the question was rewritten, `rewritten` "
            "{question}; `stage` {stage: reading, pages, context}; "
            "`status` {status}; `statement` (a StatementResponse, citations checked), repeated; "
            "then `done` (a SavedQuestion: the saved entry; its `answer` is what POST "
            ".../questions returns). On failure "
            "after the stream started: `error` {code, message}. Closing the connection stops "
            "the model; a stopped answer is not saved.",
        },
        **_NOT_FOUND,
        **_LLM_ERRORS,
    },
    summary="Ask a question and receive the answer as it is written",
)
def ask_question_stream(
    document_id: uuid.UUID,
    request: QuestionRequest,
    service: QuestionServiceDep,
    history: QuestionHistoryDep,
) -> StreamingResponse:
    """The same answer as POST .../questions, statement by statement. A statement is sent only
    once it is complete and its citations have been checked. The finished answer is saved to the
    history, as with POST .../questions."""
    stop = threading.Event()
    events = service.ask_stream(
        document_id, request.question, previous=_previous(request), stop=stop.is_set
    )

    def encode(event: QuestionEvent) -> Frame:
        match event:
            case Understanding():
                return "stage", {"stage": "understanding"}
            case Rewritten(question=question):
                return "rewritten", {"question": question}
            case Reading(pages=pages, context=context):
                return "stage", {"stage": "reading", "pages": pages, "context": context}
            case StatusKnown(status=answer_status):
                return "status", {"status": answer_status.value}
            case StatementReady(statement=statement, chunks=chunks):
                return "statement", _statement(statement, chunks).model_dump(mode="json")
            case Answered(answer=answer):
                response = _to_question_response(answer).model_dump(mode="json")
                record = history.record(document_id, request.question, response)
                return "done", _saved(record).model_dump(mode="json")

    return StreamingResponse(
        event_stream(events, encode, stop),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get(
    "/{document_id}/questions",
    response_model=QuestionHistoryResponse,
    responses=_NOT_FOUND,
    summary="Questions asked about the lease, with their answers (oldest first)",
)
def list_questions(document_id: uuid.UUID, history: QuestionHistoryDep) -> QuestionHistoryResponse:
    return QuestionHistoryResponse(
        document_id=document_id,
        items=[_saved(r) for r in history.entries(document_id)],
    )


@router.delete(
    "/{document_id}/questions",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_NOT_FOUND,
    summary="Clear the lease's question history",
)
def clear_questions(document_id: uuid.UUID, history: QuestionHistoryDep) -> None:
    history.clear(document_id)


@router.put(
    "/{document_id}/questions/{question_id}/feedback",
    response_model=SavedQuestion,
    responses={404: {"model": ErrorResponse, "description": "No such document or question."}},
    summary="Rate a saved answer (thumbs up or down, with an optional note)",
)
def rate_answer(
    document_id: uuid.UUID,
    question_id: uuid.UUID,
    request: FeedbackRequest,
    history: QuestionHistoryDep,
) -> SavedQuestion:
    """Stored locally with the answer, to find answers worth adding to the evaluation set
    (``python -m leaselens.evals feedback export``). A note is kept only with a thumbs-down."""
    return _saved(history.rate(document_id, question_id, request.feedback, request.note))


@router.delete(
    "/{document_id}/analysis",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_NOT_FOUND,
    summary="Stop a running analysis, or remove the saved one",
)
def stop_analysis(document_id: uuid.UUID, service: AnalysisServiceDep) -> None:
    """A running analysis stops before its next step (a request already sent to the model
    finishes first, without being saved)."""
    service.stop(document_id)


@router.post(
    "/{document_id}/analysis",
    response_model=AnalysisResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"model": AnalysisResponse, "description": "Existing analysis (complete or running)."},
        **_NOT_FOUND,
        503: _LLM_ERRORS[503],
    },
    summary="Analyse the lease: key terms and clauses worth a closer look (runs in background)",
)
def start_analysis(
    document_id: uuid.UUID,
    response: Response,
    background: BackgroundTasks,
    service: AnalysisServiceDep,
    runner: AnalysisRunnerDep,
    refresh: Annotated[bool, Query(description="Re-run even if a result exists.")] = False,
) -> AnalysisResponse:
    """Starts an analysis (202) and returns immediately; poll GET .../analysis until status is
    complete or failed. Takes a few minutes with a local model. If a result exists (or a run is in
    progress), returns it with 200 instead, unless refresh=true. A failed analysis is retried."""
    analysis, started = service.start(document_id, refresh=refresh)
    if started:
        background.add_task(runner.run, analysis.id)
    else:
        response.status_code = status.HTTP_200_OK
    return _to_analysis_response(analysis)


@router.get(
    "/{document_id}/analysis",
    response_model=AnalysisResponse,
    responses={404: {"model": ErrorResponse, "description": "No document, or not analysed."}},
    summary="Get the lease analysis and its status",
)
def get_analysis(document_id: uuid.UUID, service: AnalysisServiceDep) -> AnalysisResponse:
    return _to_analysis_response(service.get(document_id))


@router.get(
    "/{document_id}/file",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}, **_NOT_FOUND},
    summary="Download the original PDF",
)
def get_document_file(document_id: uuid.UUID, service: DocumentServiceDep) -> Response:
    document, data = service.read_file(document_id)
    name = safe_display_name(document.filename).replace('"', "")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{name}"'},
    )


@router.get(
    "/{document_id}/pages/{page_number}/highlight",
    response_model=HighlightResponse,
    responses={
        **_NOT_FOUND,
        409: {"model": ErrorResponse, "description": "Stored text no longer matches the PDF."},
    },
    summary="Rectangles on a page covering a range of its text (for highlighting citations)",
)
def highlight(
    document_id: uuid.UUID,
    page_number: int,
    service: DocumentServiceDep,
    settings: SettingsDep,
    start: Annotated[int, Query(ge=0)],
    end: Annotated[int, Query(gt=0)],
) -> HighlightResponse:
    """``start``/``end`` are the character offsets a citation carries (page_start/start_offset,
    page_end/end_offset); a citation spanning two pages is highlighted with one call per page."""
    result = service.highlight(document_id, page_number, start, end, _limits(settings))
    return HighlightResponse(
        page=result.page,
        width=result.width,
        height=result.height,
        rects=[HighlightRect(x0=r.x0, y0=r.y0, x1=r.x1, y1=r.y1) for r in result.rects],
        exact=result.exact,
    )


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_NOT_FOUND,
    summary="Delete a document and its stored file",
)
def delete_document(document_id: uuid.UUID, service: DocumentServiceDep) -> None:
    service.delete(document_id)


@router.post(
    "/extract",
    response_model=ExtractionResponse,
    responses=_UPLOAD_ERRORS,
    summary="Extract text from a lease PDF without storing it",
)
def extract_document(file: UploadedPdf, settings: SettingsDep) -> ExtractionResponse:
    """Validate the PDF and return its text with page numbers. Nothing is stored."""
    limits = _limits(settings)
    data = read_upload(file, limits.max_bytes)
    document = document_service.extract_pdf_document(
        data, filename=safe_display_name(file.filename), limits=limits
    )
    return _to_extraction_response(document)


# --- Mapping between internal models and API schemas -------------------------------------------


def _limits(settings: Settings) -> UploadLimits:
    return UploadLimits(max_bytes=settings.max_upload_bytes, max_pages=settings.max_pages)


def _to_summary(document: Document, embedding_status: EmbeddingStatus) -> DocumentSummary:
    return DocumentSummary(
        id=document.id,
        filename=document.filename,
        sha256=document.sha256,
        size_bytes=document.size_bytes,
        page_count=document.page_count,
        total_characters=document.total_characters,
        warnings=[ExtractionWarningResponse.model_validate(w) for w in document.warnings],
        chunker_version=document.chunker_version,
        embedding_status=embedding_status,
        created_at=document.created_at,
    )


def _chunk(chunk: Chunk) -> ChunkResponse:
    return ChunkResponse(
        index=chunk.chunk_index,
        kind=ChunkKind(chunk.kind),
        section_number=chunk.section_number,
        section_title=chunk.section_title,
        part=chunk.part,
        part_count=chunk.part_count,
        page_start=chunk.page_start,
        start_offset=chunk.start_offset,
        page_end=chunk.page_end,
        end_offset=chunk.end_offset,
        char_count=len(chunk.text),
        text=chunk.text,
    )


def _to_search_response(result: SearchResult) -> SearchResponse:
    return SearchResponse(
        document_id=result.document_id,
        mode=result.mode,
        retrievers=list(result.retrievers),
        score_kind=result.score_kind,
        query_terms=list(result.query_terms),
        notices=list(result.notices),
        embedding_model=result.embedding_model,
        reranker_model=result.reranker_model,
        results=[
            SearchHitResponse(
                rank=hit.rank,
                score=hit.score,
                keyword_rank=hit.keyword_rank,
                semantic_rank=hit.semantic_rank,
                semantic_similarity=hit.semantic_similarity,
                matched_terms=list(hit.matched_terms),
                chunk=_chunk(hit.chunk),
            )
            for hit in result.hits
        ],
    )


def _previous(request: QuestionRequest) -> list[Exchange]:
    return [Exchange(question=e.question, answer=e.answer) for e in request.previous]


def _saved(record: QuestionRecord) -> SavedQuestion:
    return SavedQuestion(
        id=record.id,
        question=record.question,
        answer=QuestionResponse.model_validate(record.answer),
        asked_at=record.created_at,
        feedback=record.feedback,  # type: ignore[arg-type]  # constrained by a CHECK constraint
        feedback_note=record.feedback_note,
    )


def _statement(
    statement: GroundedStatement, chunks: Mapping[uuid.UUID, ChunkLike]
) -> StatementResponse:
    return StatementResponse(
        text=statement.text,
        kind=statement.kind,
        verified=statement.verified,
        citations=[
            CitationResponse(
                sentence_id=sentence.id,
                text=sentence.text,
                chunk_index=chunks[sentence.chunk_id].chunk_index,
                section_number=chunks[sentence.chunk_id].section_number,
                section_title=chunks[sentence.chunk_id].section_title,
                page_start=sentence.start.page,
                start_offset=sentence.start.offset,
                page_end=sentence.end.page,
                end_offset=sentence.end.offset,
            )
            for sentence in statement.citations
        ],
    )


def _to_question_response(result: QuestionAnswer) -> QuestionResponse:
    chunks = {source.chunk.id: source.chunk for source in result.sources}
    return QuestionResponse(
        document_id=result.document_id,
        asked_as=result.asked_as,
        status=result.answer.status,
        grounded=result.answer.grounded,
        statements=[_statement(statement, chunks) for statement in result.answer.statements],
        notices=list(result.notices),
        model=result.model,
        prompt_version=QA_PROMPT_VERSION,
        context=result.context,
        retrievers=list(result.retrieval.retrievers) if result.retrieval else [],
        usage=UsageResponse(
            prompt_tokens=result.usage.prompt_tokens,
            output_tokens=result.usage.output_tokens,
            duration_ms=result.usage.duration_ms,
        )
        if result.usage
        else None,
    )


def _to_analysis_response(analysis: LeaseAnalysis) -> AnalysisResponse:
    return AnalysisResponse(
        document_id=analysis.document_id,
        status=analysis.status,  # type: ignore[arg-type]  # constrained by a CHECK constraint
        model=analysis.model,
        prompt_version=analysis.prompt_version,
        started_at=analysis.started_at,
        completed_at=analysis.completed_at,
        progress=AnalysisProgress.model_validate(analysis.progress) if analysis.progress else None,
        error=analysis.error,
        result=AnalysisResult.model_validate(analysis.result) if analysis.result else None,
    )


def _page(page: Page) -> PageResponse:
    return PageResponse(
        page_number=page.page_number,
        text=page.text,
        char_count=len(page.text),
        has_text=bool(page.text),
    )


def _to_extraction_response(document: ExtractedDocument) -> ExtractionResponse:
    return ExtractionResponse(
        filename=document.filename,
        sha256=document.sha256,
        page_count=document.page_count,
        total_characters=document.total_characters,
        pages=[
            PageResponse(
                page_number=page.page_number,
                text=page.text,
                char_count=page.char_count,
                has_text=page.has_text,
            )
            for page in document.pages
        ],
        warnings=[
            ExtractionWarningResponse(code=w.code, message=w.message, pages=list(w.pages))
            for w in document.warnings
        ],
    )
