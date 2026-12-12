"""Per-request context: a request id, and one log line per request with its outcome and timing.

The id comes from an incoming ``X-Request-ID`` header if it looks safe (so a proxy's id can be
followed through), otherwise a new one is made; it is returned in the response header and attached
to every log line written while handling the request. Only the method, path, status and duration
are logged: never query strings, bodies or headers, which could carry personal details.
"""

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from leaselens.core.logging import request_id_var

logger = logging.getLogger("leaselens.requests")

HEADER = "X-Request-ID"
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def add_request_context(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get(HEADER, "")
        request_id = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex[:16]
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers[HEADER] = request_id
            return response
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000)
            if not request.url.path.startswith("/assets/"):  # static files would drown the log
                logger.info(
                    "%s %s -> %d in %d ms",
                    request.method,
                    request.url.path,
                    status,
                    duration_ms,
                    extra={
                        "method": request.method,
                        "path": request.url.path,
                        "status": status,
                        "duration_ms": duration_ms,
                    },
                )
            request_id_var.reset(token)
