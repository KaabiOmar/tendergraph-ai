"""Application FastAPI TenderGraph AI.

uv run --env-file .env --group backend uvicorn backend.app.main:app --reload
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app import account_routes, errors
from backend.app.auth import OriginCheckMiddleware
from backend.app.routes import router


def create_app() -> FastAPI:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    app = FastAPI(
        title="TenderGraph AI",
        version="0.1.0",
        summary="Découverte d'opportunités sur des marchés publics réels (prototype).",
        description=(
            "Les scores ne sont ni une probabilité de gain ni une garantie d'éligibilité. "
            "Authentification par cookie de session (`/auth/login`) ; toutes les données "
            "privées sont filtrées par l'organisation de la session."
        ),
    )
    app.add_middleware(OriginCheckMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000").split(","),
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        allow_credentials=True,
    )
    errors.install(app)
    app.include_router(router)
    app.include_router(account_routes.router)
    return app


app = create_app()
