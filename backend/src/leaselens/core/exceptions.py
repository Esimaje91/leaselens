"""Base class for expected application errors.

Raising a ``LeaseLensError`` subclass means "this is a known failure with a clear cause". The API
layer turns it into a JSON error response using the class's ``status_code`` and ``code``. Anything
that is *not* a ``LeaseLensError`` is treated as a bug: logged with a traceback and returned as a
generic 500.

Keeping an HTTP status on the class is a pragmatic shortcut: it keeps the mapping next to the
error's definition instead of in a separate table that can drift out of sync.
"""

from typing import ClassVar


class LeaseLensError(Exception):
    status_code: ClassVar[int] = 500
    code: ClassVar[str] = "internal_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message
