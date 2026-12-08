"""Shared FastAPI dependencies."""

from typing import Annotated

from fastapi import Depends, Request

from leaselens.core.config import Settings


def get_app_settings(request: Request) -> Settings:
    """Return the settings the running app was built with (see ``create_app``).

    Reading from ``app.state`` rather than calling ``get_settings()`` means a test app built
    with custom settings is guaranteed to see those settings in every route.
    """
    settings: Settings = request.app.state.settings
    return settings


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
