"""LeaseLens: AI-powered residential lease review."""

from importlib.metadata import PackageNotFoundError, version

try:
    # Single source of truth for the version is pyproject.toml.
    __version__ = version("leaselens")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
