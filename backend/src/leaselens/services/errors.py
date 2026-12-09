"""Errors raised by service-layer use-cases."""

from leaselens.core.exceptions import LeaseLensError


class DocumentNotFoundError(LeaseLensError):
    status_code = 404
    code = "document_not_found"


class EmbeddingsUnavailableError(LeaseLensError):
    """Semantic search or embedding was requested but cannot run: embeddings are switched off,
    or the document has none yet."""

    status_code = 503
    code = "embeddings_unavailable"
