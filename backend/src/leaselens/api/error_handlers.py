"""Map exceptions to the uniform ``ErrorResponse`` JSON body.

| Exception                     | Status         | Logged as                |
|-------------------------------|----------------|--------------------------|
| LeaseLensError, status < 500  | its own        | warning (client problem) |
| LeaseLensError, status >= 500 | its own        | error with traceback     |
| RequestValidationError        | 422            | info                     |
| Starlette HTTPException       | its own        | not logged (e.g. 404)    |
| SQLAlchemy OperationalError   | 503            | error with traceback     |
| any other Exception           | 500            | error with traceback     |
"""

import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from leaselens.core.exceptions import LeaseLensError
from leaselens.schemas.errors import ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, details=details))
    return JSONResponse(
        status_code=status_code, content=body.model_dump(exclude_none=True), headers=headers
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(LeaseLensError)
    async def handle_domain_error(request: Request, exc: LeaseLensError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.error(
                "%s %s failed: %s", request.method, request.url.path, exc.code, exc_info=exc
            )
        else:
            logger.warning(
                "%s %s rejected: %s (%s)", request.method, request.url.path, exc.code, exc.message
            )
        return error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Keep location/message/type only: "input" can echo back uploaded content.
        details = [
            {"loc": list(err.get("loc", ())), "msg": err.get("msg"), "type": err.get("type")}
            for err in exc.errors()
        ]
        logger.info("%s %s invalid request: %s", request.method, request.url.path, details)
        return error_response(422, "request_validation_error", "The request is invalid.", details)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        phrase = HTTPStatus(exc.status_code).phrase
        message = exc.detail if isinstance(exc.detail, str) else phrase
        code = phrase.lower().replace(" ", "_").replace("-", "_")
        return error_response(exc.status_code, code, message, headers=exc.headers)

    @app.exception_handler(OperationalError)
    async def handle_database_unavailable(request: Request, exc: OperationalError) -> JSONResponse:
        # Connection refused, timeouts, server restarts: retryable infrastructure failures.
        logger.error(
            "Database unavailable on %s %s", request.method, request.url.path, exc_info=exc
        )
        return error_response(
            503, "database_unavailable", "The database is temporarily unavailable. Try again."
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return error_response(500, "internal_error", "An unexpected error occurred.")
