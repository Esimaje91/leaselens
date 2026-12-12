"""Server-Sent Events from a blocking event iterator.

The iterator (a question being answered) blocks on the model, so each step runs in a worker
thread. When the browser goes away (Stop, a closed tab), the response is cancelled; ``stop`` is
then set, which the iterator polls between pieces of the model's reply, and the iterator is
closed if it is idle. Either way the model's stream is closed and Ollama stops generating.
"""

import json
import logging
import threading
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import suppress
from typing import Any, TypeVar

from starlette.concurrency import run_in_threadpool

from leaselens.core.exceptions import LeaseLensError

logger = logging.getLogger(__name__)

Frame = tuple[str, Any]  # (event name, JSON-serialisable data)
_END = object()
E = TypeVar("E")


def frame(name: str, data: Any) -> str:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


async def event_stream(
    events: Iterator[E], encode: Callable[[E], Frame], stop: threading.Event
) -> AsyncIterator[str]:
    """``encode`` turns an event into a frame; it runs in a worker thread too, so it may use
    the database (e.g. to save the finished answer). Errors become a final ``error`` event."""
    try:
        while True:
            event = await run_in_threadpool(next, events, _END)
            if event is _END:
                return
            name, data = await run_in_threadpool(encode, event)  # type: ignore[arg-type]
            yield frame(name, data)
    except LeaseLensError as exc:
        yield frame("error", {"code": exc.code, "message": exc.message})
    except Exception:
        logger.exception("Streaming failed")
        yield frame("error", {"code": "internal_error", "message": "Something went wrong."})
    finally:
        stop.set()
        with suppress(ValueError):  # ValueError: running in a worker; it will see ``stop``
            close = getattr(events, "close", None)
            if close is not None:
                close()
