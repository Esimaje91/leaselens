"""Top-level API router: every route module is registered here."""

from fastapi import APIRouter

from leaselens.api.routes import documents, health

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(documents.router)
