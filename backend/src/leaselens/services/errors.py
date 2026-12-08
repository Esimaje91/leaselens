"""Errors raised by service-layer use-cases."""

from leaselens.core.exceptions import LeaseLensError


class DocumentNotFoundError(LeaseLensError):
    status_code = 404
    code = "document_not_found"
