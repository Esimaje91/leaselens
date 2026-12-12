"""Errors raised by service-layer use-cases."""

from leaselens.core.exceptions import LeaseLensError


class DocumentNotFoundError(LeaseLensError):
    status_code = 404
    code = "document_not_found"


class QuestionNotFoundError(LeaseLensError):
    status_code = 404
    code = "question_not_found"


class EmbeddingsUnavailableError(LeaseLensError):
    """Semantic search or embedding was requested but cannot run: embeddings are switched off,
    or the document has none yet."""

    status_code = 503
    code = "embeddings_unavailable"


class PageNotFoundError(LeaseLensError):
    status_code = 404
    code = "page_not_found"


class InvalidTextRangeError(LeaseLensError):
    status_code = 422
    code = "invalid_text_range"


class StoredTextMismatchError(LeaseLensError):
    """Re-reading the stored PDF no longer reproduces the stored page text (the extractor changed
    since upload), so offsets can't be mapped to positions. Re-uploading fixes it."""

    status_code = 409
    code = "stored_text_mismatch"
