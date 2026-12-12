"""Serve the built React app from FastAPI, so one container serves the whole application.

``/assets/*`` are the hashed, immutable build files. Any other non-API GET returns a top-level file
if one exists (favicon.svg), otherwise ``index.html``, so client-side routes like ``/leases/<id>``
work on refresh. Paths under the API prefix are never answered with the app.
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


def mount_frontend(app: FastAPI, dist: Path, api_prefix: str) -> None:
    index = dist / "index.html"
    if not index.is_file():
        raise RuntimeError(f"Frontend build not found: {index} (run `npm run build` in frontend/)")
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path == api_prefix.strip("/") or path.startswith(api_prefix.strip("/") + "/"):
            raise HTTPException(status_code=404)
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
