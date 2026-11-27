from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from app.api.routes import router
from app.api.providers import router as providers_router
from app.api.accounts import router as accounts_router
from app.api.usage import router as usage_router
from app.api.backends import router as backends_router
from app.core.logging import setup_logging
from app.core.config import settings
from app.scheduler import start_scheduler, stop_scheduler
from app.services.stream_hub import stream_hub


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    # Startup
    setup_logging()
    start_scheduler()
    await stream_hub.start()
    yield
    # Shutdown
    await stream_hub.stop()
    stop_scheduler()


def create_app() -> FastAPI:
    """Create and configure FastAPI application."""

    app = FastAPI(
        title="Herdr Orchestrator",
        description="Orchestration system for AI coding agents",
        version="0.1.0",
        lifespan=lifespan
    )

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # TODO: configure properly for production
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include routers
    app.include_router(router, prefix="/api/v1")
    app.include_router(providers_router, prefix="/api/v1")
    app.include_router(accounts_router, prefix="/api/v1")
    app.include_router(usage_router, prefix="/api/v1")
    app.include_router(backends_router, prefix="/api/v1")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        log_level=settings.log_level.lower()
    )
