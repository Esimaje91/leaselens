"""Document routes."""

from typing import Annotated, Any

from fastapi import APIRouter, File, UploadFile

from leaselens.api.dependencies import SettingsDep
from leaselens.api.uploads import read_upload, safe_display_name
from leaselens.ingestion.models import ExtractedDocument
from leaselens.ingestion.validation import UploadLimits
from leaselens.schemas.documents import (
    ExtractionResponse,
    ExtractionWarningResponse,
    PageResponse,
)
from leaselens.schemas.errors import ErrorResponse
from leaselens.services import document_service

router = APIRouter(prefix="/documents", tags=["documents"])

_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    413: {"model": ErrorResponse, "description": "The file exceeds the upload size limit."},
    415: {"model": ErrorResponse, "description": "The file is not a PDF."},
    422: {
        "model": ErrorResponse,
        "description": "Empty, corrupt, password-protected, or too many pages.",
    },
}


# A plain `def` (not `async def`): FastAPI runs it in a worker thread, so CPU-bound MuPDF parsing
# doesn't block the event loop and stall other requests.
@router.post(
    "/extract",
    response_model=ExtractionResponse,
    responses=_ERROR_RESPONSES,
    summary="Extract text from a lease PDF, page by page",
)
def extract_document(
    file: Annotated[UploadFile, File(description="The lease agreement, as a PDF.")],
    settings: SettingsDep,
) -> ExtractionResponse:
    """Validate the PDF and return its text with page numbers. Nothing is stored."""
    limits = UploadLimits(max_bytes=settings.max_upload_bytes, max_pages=settings.max_pages)
    data = read_upload(file, limits.max_bytes)
    document = document_service.extract_pdf_document(
        data, filename=safe_display_name(file.filename), limits=limits
    )
    return _to_response(document)


def _to_response(document: ExtractedDocument) -> ExtractionResponse:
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
