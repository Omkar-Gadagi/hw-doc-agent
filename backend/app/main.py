from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    routes_auth,
    routes_documents,
    routes_files,
    routes_jobs,
    routes_precedence,
    routes_profile,
    routes_projects,
    routes_system,
    routes_vision,
)
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="hw-doc-agent API", version="0.5.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = APIRouter(prefix="/api")
    for module in (
        routes_system,
        routes_auth,
        routes_projects,
        routes_files,
        routes_jobs,
        routes_profile,
        routes_precedence,
        routes_documents,
        routes_vision,
    ):
        api.include_router(module.router)
    app.include_router(api)
    return app


app = create_app()
