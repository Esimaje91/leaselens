"""Logging setup.

Deliberately minimal: stdlib logging with a readable format. Application code should only ever
call ``logging.getLogger(__name__)``, so structured (JSON) output and request IDs can be added in
Phase 7 by changing this module alone.
"""

import logging

from leaselens.core.config import LogLevel

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"


def configure_logging(level: LogLevel) -> None:
    """Configure the root logger. Safe to call more than once (e.g. per test app)."""
    logging.basicConfig(level=level, format=LOG_FORMAT, force=True)
