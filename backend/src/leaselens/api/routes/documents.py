"""Document routes.

All handlers are plain ``def`` (not ``async def``): FastAPI runs them in a worker thread, so
CPU-bound MuPDF parsing and blocking database calls don't stall the event loop.
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, File, Query, Request, Response, UploadFile, status

from leaselens.api.dependencies import (
    DocumentServiceDep,
    EmbeddingServiceDep,
    SearchServiceDep,
    SettingsDep,
)
from leaselens.api.uploads import read_upload, safe_display_name
from leaselens.core.config import Settings
from leaselens.db.models import Chunk, Document, Page
from leaselens.ingestion.models import ChunkKind, ExtractedDocument
from leaselens.ingestion.validation import UploadLimits
from leaselens.schemas.documents import (
    ChunkList,
    ChunkResponse,
    DocumentDetail,
    DocumentList,
    DocumentSummary,
    EmbeddingReportResponse,
    ExtractionResponse,
    ExtractionWarningResponse,
    PageResponse,
)
from leaselens.schemas.errors import ErrorResponse
from leaselens.schemas.search import SearchHitResponse, SearchRequest, SearchResponse
from leaselens.services import document_service
from leaselens.services.embedding_service import EmbeddingStatus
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
