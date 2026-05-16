"""
PatchPilot — AI DevOps Copilot
================================
Uvicorn entrypoint. Starts the FastAPI server with webhook receivers
and REST API routes.

Usage:
    python main.py
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""
from __future__ import annotations

import logging
import sys

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from core.config import get_settings


def create_app() -> FastAPI:
    """Application factory — builds and wires the FastAPI instance."""
    settings = get_settings()

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, settings.log_level.value),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    logger = logging.getLogger("patchpilot")

    app = FastAPI(
        title=settings.app_name,
        description=(
            "AI DevOps Copilot — autonomous multi-agent system that "
            "diagnoses and fixes broken CI/CD pipelines."
        ),
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # CORS (adjust origins for production)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Register Routers ──────────────────────────────────────────────
    from api.webhook import router as webhook_router
    from api.routes import router as api_router, ui_router

    app.include_router(webhook_router)
    app.include_router(api_router)
    app.include_router(ui_router)

    # ── Root ──────────────────────────────────────────────────────────
    @app.get("/", tags=["root"])
    async def root():
        return {
            "app": settings.app_name,
            "version": "0.1.0",
            "docs": "/docs",
            "health": "/api/health",
            "webhooks": {
                "github": "/webhook/github",
                "gitlab": "/webhook/gitlab",
                "jenkins": "/webhook/jenkins",
                "circleci": "/webhook/circleci",
            },
        }

    # ── Startup / Shutdown Events ─────────────────────────────────────
    @app.on_event("startup")
    async def on_startup():
        logger.info(f"🚀 {settings.app_name} starting on {settings.app_host}:{settings.app_port}")
        logger.info(f"   AI: {settings.primary_provider.value} (fallback: {settings.fallback_provider.value})")
        logger.info(f"   Integrations: {settings.get_enabled_integrations() or 'none enabled'}")
        logger.info(f"   Sandbox: {'enabled' if settings.sandbox.enabled else 'disabled'}")
        logger.info(f"   Dry-run: {settings.pipeline.dry_run}")

    @app.on_event("shutdown")
    async def on_shutdown():
        logger.info(f"🛑 {settings.app_name} shutting down")

    return app


# ── Module-level app instance (for uvicorn main:app) ──────────────────
app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.debug,
        log_level=settings.log_level.value.lower(),
    )
