"""Application FastAPI TenderGraph AI.

uv run --env-file .env --group backend uvicorn backend.app.main:app --reload
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app import account_routes, annotation_routes, bid_routes, errors, feedback_routes
from backend.app.auth import OriginCheckMiddleware
from backend.app.routes import router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Retours restés « received » (arrêt pendant le traitement) : repris au démarrage
    if os.getenv("FEEDBACK_RECOVERY", "true").lower() == "true" and os.getenv("DATABASE_URL"):
        from backend.app.feedback_service import retry_stuck

        threading.Thread(target=retry_stuck, daemon=True, name="feedback-recovery").start()
    yield


def create_app() -> FastAPI:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    app = FastAPI(
        lifespan=lifespan,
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
    # Avant `router` : `/recommendations/events` ne doit pas être pris pour un identifiant
    app.include_router(feedback_routes.router)
    app.include_router(router)
    app.include_router(account_routes.router)
    app.include_router(bid_routes.router)
    app.include_router(annotation_routes.router)
    return app


app = create_app()
